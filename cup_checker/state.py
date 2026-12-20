"""Stato locale: posti gia' notificati (per non ripetere lo stesso avviso)."""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path


def _today() -> str:
    return datetime.now().strftime("%Y%m%d")


def _valid_key(key) -> bool:
    return isinstance(key, str) and len(key) >= 8 and key[:8].isdigit()


def load_notified(path, today: str | None = None) -> set[str]:
    path = Path(path)
    today = today or _today()
    if not path.exists():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    if isinstance(data, dict):
        data = list(data.keys())
    if not isinstance(data, list):
        return set()
    # Le date passate non possono piu' ricomparire: si possono scartare.
    return {k for k in data if _valid_key(k) and k[:8] >= today}


def save_notified(path, keys) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(sorted(set(keys)), ensure_ascii=False, indent=1), encoding="utf-8"
    )
    os.replace(tmp, path)
