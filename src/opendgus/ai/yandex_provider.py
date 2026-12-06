"""Yandex AI Studio endpoint, project-scoped model URIs and in-app tool calls."""
from __future__ import annotations

import re
from typing import Optional

import openai

from .agent import ChatSession, Emit

BASE_URL = "https://ai.api.cloud.yandex.net/v1"
DEFAULT_MODEL = "aliceai-llm-flash"
_FOLDER = re.compile(r"[a-zA-Z0-9]{1,64}")
_MODEL_PATH = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._@-]*(?:/[a-zA-Z0-9][a-zA-Z0-9._@-]*)*")


class YandexConfigError(ValueError):
    pass


def validate_folder(folder_id: Optional[str]) -> str:
    folder = folder_id.strip() if isinstance(folder_id, str) else ""
    if not _FOLDER.fullmatch(folder):
        raise YandexConfigError("Enter your Yandex Cloud folder ID (letters and numbers) in AI settings.")
    return folder


def resolve_model(folder: str, model: Optional[str]) -> str:
    selected = (model or DEFAULT_MODEL).strip()
    prefix = f"gpt://{folder}/"
    if selected.startswith("gpt://") and not selected.startswith(prefix):
        raise YandexConfigError("The model URI belongs to a different Yandex Cloud folder.")
    model_path = selected.removeprefix(prefix)
    if len(model_path) > 400 or not _MODEL_PATH.fullmatch(model_path):
        raise YandexConfigError("Enter a Yandex chat model name or its gpt:// model URI.")
    return prefix + model_path


def _status_message(status: int) -> str:
    # Do not relay the raw provider response, which may include access metadata or project text.
    if status in (401, 403):
        return "Yandex AI Studio denied access. Check the API key, folder and language model permissions."
    if status == 429:
        return "Yandex AI Studio rate limit or quota reached."
    if status in (400, 404, 422):
        return f"Yandex AI Studio rejected the request (HTTP {status}). Check the model in this folder and select one that supports function calling."
    return f"Yandex AI Studio request failed (HTTP {status})."


def chat(session: ChatSession, user_text: str, emit: Emit, *, api_key: Optional[str] = None,
         model: Optional[str] = None, folder_id: Optional[str] = None) -> None:
    try:
        if not isinstance(api_key, str) or not api_key.strip():
            raise YandexConfigError("Enter a Yandex AI Studio API key in AI settings.")
        folder = validate_folder(folder_id)
        model_uri = resolve_model(folder, model)
    except YandexConfigError as exc:
        emit({"type": "error", "message": str(exc)})
        emit({"type": "done", "stop_reason": "error"})
        return

    if session.yandex_scope != model_uri:
        session.yandex_scope = model_uri
        session.history = []

    # Reuse the editor's tools, using the documented non-streaming function-calling flow.
    # The first integration is text only; renders stay in the app and tool results still reach the model.
    from . import openai_provider
    with openai.OpenAI(api_key=api_key.strip(), base_url=BASE_URL, project=folder,
                       http_client=openai.DefaultHttpxClient(follow_redirects=False),
                       timeout=60, max_retries=0) as client:
        openai_provider.chat(session, user_text, emit, model=model_uri, base_url=BASE_URL,
                             client=client, streaming=False, send_images=False,
                             system_note="This provider receives text only. Render previews are visible to the user, not to you. Use project properties and validation instead of claiming you inspected a rendered image.",
                             status_message=_status_message)
