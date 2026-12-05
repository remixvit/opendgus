"""List the models a provider offers (GET /models), with prices when the API reports them (OpenRouter does).

Every entry: {"id", "name", "context" (tokens or None), "input" / "output" (USD per million tokens or None)}."""
from __future__ import annotations

from typing import Optional

import httpx

ANTHROPIC_URL = "https://api.anthropic.com"
OPENAI_URL = "https://api.openai.com/v1"
OPENROUTER_URL = "https://openrouter.ai/api/v1"
OLLAMA_URL = "http://localhost:11434/v1"


class ModelListError(Exception):
    pass


def _per_million(v) -> Optional[float]:
    """OpenRouter prices are USD per token, as strings; "-1" means variable (router models)."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return round(f * 1_000_000, 4) if f >= 0 else None


def parse(data: dict) -> list[dict]:
    out = []
    for m in data.get("data") or data.get("models") or []:
        mid = m.get("id") or m.get("name") or m.get("model")
        if not mid:
            continue
        price = m.get("pricing") or {}
        out.append({"id": mid, "name": m.get("display_name") or m.get("name") or mid,
                    "context": m.get("context_length") or m.get("context_window"),
                    "input": _per_million(price.get("prompt")), "output": _per_million(price.get("completion"))})
    return sorted(out, key=lambda m: m["id"].lower())


def list_models(provider: str, api_key: Optional[str] = None, base_url: Optional[str] = None,
                timeout: float = 15.0, *, folder_id: Optional[str] = None) -> list[dict]:
    if provider == "yandex":
        return _list_yandex_models(api_key, folder_id, timeout)
    if provider == "anthropic":
        url = (base_url or ANTHROPIC_URL).rstrip("/") + "/v1/models?limit=1000"
        headers = {"x-api-key": api_key or "", "anthropic-version": "2023-06-01"}
    else:
        default = {"openrouter": OPENROUTER_URL, "ollama": OLLAMA_URL}.get(provider, OPENAI_URL)
        url = (base_url or default).rstrip("/") + "/models"
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        r = httpx.get(url, headers=headers, timeout=timeout, follow_redirects=True)
    except httpx.HTTPError as e:
        raise ModelListError(f"cannot reach {url}: {e}") from e
    if r.status_code in (401, 403):
        raise ModelListError("API key rejected")
    if r.status_code >= 400:
        raise ModelListError(f"{url}: HTTP {r.status_code} {r.text[:200]}")
    try:
        return parse(r.json())
    except ValueError as e:
        raise ModelListError(f"{url}: not a JSON model list") from e


def _list_yandex_models(api_key: Optional[str], folder_id: Optional[str], timeout: float) -> list[dict]:
    from .yandex_provider import BASE_URL, YandexConfigError, validate_folder

    try:
        folder = validate_folder(folder_id)
    except YandexConfigError as exc:
        raise ModelListError(str(exc)) from exc
    if not isinstance(api_key, str) or not api_key.strip():
        raise ModelListError("Enter a Yandex AI Studio API key in AI settings.")
    try:
        response = httpx.get(BASE_URL + "/models", headers={"Authorization": f"Api-Key {api_key.strip()}",
                                                           "x-project": folder},
                             timeout=timeout, follow_redirects=False)
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        if status in (401, 403):
            raise ModelListError("Model list access denied. Check the key and folder or enter the model manually.") from exc
        raise ModelListError(f"Yandex AI Studio model list unavailable (HTTP {status}).") from exc
    except httpx.HTTPError as exc:
        raise ModelListError("Could not reach Yandex AI Studio to load models.") from exc
    try:
        models = parse(response.json())
    except (AttributeError, TypeError, ValueError) as exc:
        raise ModelListError("Yandex AI Studio did not return a model list.") from exc
    prefix = f"gpt://{folder}/"
    return [{**model, "name": model["name"].removeprefix(prefix)} for model in models
            if model["id"].startswith(prefix)]
