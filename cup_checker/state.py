"""Stato locale: posti gia' notificati, ultimo errore e registro cambi di stato."""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cup_checker.timeutil import rome_local, rome_now

NOTIFIED_TTL_HOURS = 18
LAST_ERROR_KEY = "_last_error"


def _today() -> str:
    return rome_now().strftime("%Y%m%d")


def _valid_key(key) -> bool:
    return isinstance(key, str) and len(key) >= 8 and key[:8].isdigit()


def _local_naive(dt: datetime | None) -> datetime:
    dt = dt or rome_now()
    return rome_local(dt) if dt.tzinfo is not None else dt


def _parse_ts(value) -> datetime | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            return rome_local(datetime.fromtimestamp(float(value), tz=timezone.utc))
        except (OverflowError, OSError, ValueError):
            return None
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            return rome_local(datetime.fromtimestamp(float(text), tz=timezone.utc))
        except (OverflowError, OSError, ValueError):
            return None
    return rome_local(dt) if dt.tzinfo is not None else dt


def _read_state(path) -> tuple[dict, str | None]:
    """Legge slot (chiave -> timestamp grezzo) e ultimo errore.

    Accetta anche il vecchio formato lista (solo chiavi, considerate recenti).
    """
    path = Path(path)
    if not path.exists():
        return {}, None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, None
    slots: dict = {}
    last_error: str | None = None
    if isinstance(data, dict):
        for key, value in data.items():
            if key == LAST_ERROR_KEY:
                last_error = str(value) if value else None
            elif _valid_key(key):
                slots[key] = value
    elif isinstance(data, list):
        for key in data:
            if _valid_key(key):
                slots[key] = None
    return slots, last_error


def _write_state(path, slots: dict, last_error: str | None) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = rome_now().isoformat(timespec="seconds")
    payload: dict = {}
    for key in sorted(slots):
        value = slots[key]
        if value is None or _parse_ts(value) is None:
            value = stamp
        payload[key] = value
    if last_error:
        payload[LAST_ERROR_KEY] = last_error
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def load_notified(path, today: str | None = None, now: datetime | None = None) -> set[str]:
    path = Path(path)
    now = _local_naive(now)
    today = today or now.strftime("%Y%m%d")
    slots, _ = _read_state(path)
    cutoff = now - timedelta(hours=NOTIFIED_TTL_HOURS)
    active: set[str] = set()
    for key, value in slots.items():
        # Le date passate non possono piu' ricomparire: si possono scartare.
        if key[:8] < today:
            continue
        if value is None:
            # Voce del vecchio formato lista: la consideriamo appena notificata.
            active.add(key)
            continue
        ts = _parse_ts(value)
        if ts is not None and ts >= cutoff:
            active.add(key)
    return active


def save_notified(path, keys, now: datetime | None = None) -> None:
    now = _local_naive(now)
    stamp = now.isoformat(timespec="seconds")
    slots, last_error = _read_state(path)
    cutoff = now - timedelta(hours=NOTIFIED_TTL_HOURS)
    updated: dict = {}
    for key in sorted(set(keys)):
        if not _valid_key(key):
            continue
        old = slots.get(key)
        old_ts = _parse_ts(old)
        if old_ts is not None and old_ts >= cutoff:
            updated[key] = old
        else:
            updated[key] = stamp
    _write_state(path, updated, last_error)


def load_last_error(path) -> str | None:
    return _read_state(path)[1]


def save_last_error(path, error: str) -> None:
    slots, _ = _read_state(path)
    _write_state(path, slots, error)


def clear_last_error(path) -> None:
    slots, last_error = _read_state(path)
    if last_error is not None:
        _write_state(path, slots, None)


def _load_active_events(path) -> set[str]:
    active: set[str] = set()
    path = Path(path)
    if not path.exists():
        return active
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return active
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        slot = event.get("slot")
        if not isinstance(slot, str) or not slot:
            continue
        if event.get("event") == "appeared":
            active.add(slot)
        elif event.get("event") == "disappeared":
            active.discard(slot)
    return active


def record_slot_events(path, slots: dict[str, dict], now: datetime | None = None) -> int:
    """Appende in JSONL solo i posti comparsi/spariti rispetto all'ultimo controllo.

    `slots` mappa chiave_slot -> {"date": ..., "time": ...}. Ritorna quante righe ha scritto.
    """
    if not path:
        return 0
    path = Path(path)
    now = _local_naive(now)
    previous = _load_active_events(path)
    current = set(slots)
    appeared = sorted(current - previous)
    disappeared = sorted(previous - current)
    if not appeared and not disappeared:
        return 0
    stamp = now.isoformat(timespec="seconds")
    lines = []
    for key in appeared:
        info = slots.get(key) or {}
        lines.append(
            json.dumps(
                {
                    "at": stamp,
                    "event": "appeared",
                    "slot": key,
                    "date": info.get("date", ""),
                    "time": info.get("time", ""),
                },
                ensure_ascii=False,
            )
        )
    for key in disappeared:
        parts = key.split("|")
        lines.append(
            json.dumps(
                {
                    "at": stamp,
                    "event": "disappeared",
                    "slot": key,
                    "date": parts[0] if parts else "",
                    "time": parts[1] if len(parts) > 1 else "",
                },
                ensure_ascii=False,
            )
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return len(lines)
