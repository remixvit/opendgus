"""Offline catalogue: HMI adaptations of public VoltAgent DESIGN.md references."""
from __future__ import annotations

import json
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

SOURCE = "https://github.com/VoltAgent/awesome-design-md/blob/main/design-md/"
CATALOG = {
    "industrial-dark": {
        "title": "Industrial dark", "source": "linear.app",
        "keywords": "industrial factory dark dashboard instrument gauges distance readable large digits "
                    "промышлен прибор цех темн черн контраст крупн показан издалек двух метр датчик",
        "summary": "Dark panels, a restrained accent, strong contrast and large numerical readings.",
        "rules": ["Use a sparse grid and one emphasis colour.", "Put units next to readings without crowding the digits.",
                  "Use text or a symbol alongside colour for alarms; make touch actions visibly separate."],
        "colors": {"background":"#111318","surface":"#20242E","surface2":"#32394A","text":"#F9FAFB",
                   "muted":"#BAC3D6","primary":"#A7A5FF","primary_dark":"#6864BF","on_primary":"#101015"},
        "radius": 10,
    },
    "quiet-light": {
        "title": "Quiet light", "source": "notion",
        "keywords": "quiet light neutral minimal calm simple warm family clean "
                    "спокой светл бел минимал прост чист беж пожил ребен",
        "summary": "Warm white, neutral panels and simple labels. Useful for everyday settings screens.",
        "rules": ["Use whitespace and clear headings, not decorative chrome.",
                  "Keep one obvious action per panel and keep controls large."],
        "colors": {"background":"#FBFAF7","surface":"#F0EDE7","surface2":"#E3DFD7","text":"#262521",
                   "muted":"#605C53","primary":"#355D93","primary_dark":"#24446C","on_primary":"#FFFFFF",
                   "danger":"#9A2525","warning":"#824700","success":"#20643A"},
        "radius": 8,
    },
    "guided-accent": {
        "title": "Guided accent", "source": "stripe",
        "keywords": "accent color purple wizard onboarding contrast tiles "
                    "ярк акцент фиолет плит маст настроек пошаг цвет",
        "summary": "Light surfaces with a strong violet accent for a clear primary action.",
        "rules": ["Use the accent for the next action, not for every value.",
                  "Prefer solid fills to web effects. Group settings into short steps."],
        "colors": {"background":"#F6F5FB","surface":"#FFFFFF","surface2":"#EAE6F8","text":"#17152E",
                   "muted":"#585374","primary":"#5741BF","primary_dark":"#382486","on_primary":"#FFFFFF",
                   "danger":"#962944","warning":"#804600","success":"#1E653F"},
        "radius": 14,
    },
}
STATE = "design_reference.json"


def reference(ref: str) -> dict:
    item = CATALOG[ref]
    return {"id": ref, "title": item["title"], "summary": item["summary"], "rules": list(item["rules"]),
            "colors": dict(item["colors"]), "radius": item["radius"],
            "source": SOURCE + item["source"] + "/DESIGN.md"}


def search(query: str, limit: int = 3) -> list[dict]:
    terms = set(re.findall(r"[^\W\d_]{3,}", query.casefold()[:500].replace("ё", "е")))
    ranked = []
    for ref, item in CATALOG.items():
        words = (item["keywords"] + " " + ref.replace("-", " ") + " " + item["source"]).split()
        score = sum(any(t == word or (len(word) >= 4 and t.startswith(word)) for word in words) for t in terms)
        if score or not query.strip():
            ranked.append((-score, ref))
    return [reference(ref) for _, ref in sorted(ranked, key=lambda match: match[0])[:max(1, min(3, limit))]]


def selected(folder: Path) -> dict | None:
    try:
        # Project-side data is not instructions; read only a bounded catalogue ID.
        with (folder / STATE).open(encoding="utf-8") as f:
            raw = json.loads(f.read(1025))
        ref = raw.get("id") if isinstance(raw, dict) else None
        return reference(ref) if isinstance(ref, str) and ref in CATALOG else None
    except (OSError, ValueError):
        return None


def remember(folder: Path, ref: str) -> dict:
    result = reference(ref)
    path = None
    try:
        with NamedTemporaryFile("w", dir=folder, prefix=".design-reference-", delete=False, encoding="utf-8") as f:
            path = Path(f.name)
            json.dump({"id": ref}, f)
        path.replace(folder / STATE)
    finally:
        if path is not None:
            path.unlink(missing_ok=True)
    return result
