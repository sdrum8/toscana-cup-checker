"""Lettura configurazione da .env (i valori non vengono mai stampati)."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_env(path: Path | None = None) -> None:
    """Carica il file .env nella root del progetto; le variabili gia' presenti vincono."""
    path = Path(path) if path is not None else ROOT / ".env"
    if not path.exists():
        return
    # utf-8-sig: tollera il BOM che Blocco note puo' aggiungere all'inizio del file.
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            value = value.strip()
            if not (len(value) >= 2 and value[0] in ("'", '"') and value[-1] == value[0]):
                for marker in (" #", "\t#"):
                    if marker in value:
                        value = value.split(marker, 1)[0].rstrip()
                if len(value) >= 2 and value[0] in ("'", '"') and value[-1] == value[0]:
                    value = value[1:-1]
            else:
                value = value[1:-1]
            os.environ.setdefault(key.strip(), value)


class ConfigError(ValueError):
    pass


def _truthy(value, default: bool) -> bool:
    if value is None or str(value).strip() == "":
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "si", "sì", "on")


def _resolve_path(value, default: Path) -> Path:
    if value is None or str(value).strip() == "":
        return default
    path = Path(str(value).strip()).expanduser()
    return path if path.is_absolute() else ROOT / path


@dataclass
class Config:
    fiscal_code: str = field(repr=False)
    health_card_number: str = field(repr=False)
    access_type: str = "3"
    access_code: str = field(default="", repr=False)
    check_interval: int = 1800
    earliest_date: str | None = None
    extend_area_levels: int = 2
    telegram_bot_token: str | None = field(default=None, repr=False)
    telegram_chat_id: str | None = field(default=None, repr=False)
    github_token: str | None = field(default=None, repr=False)
    github_repository: str | None = field(default=None, repr=False)
    create_github_issues: bool = True
    notify_every_check: bool = False
    notify_desktop: bool = False
    state_file: Path = ROOT / "notified.json"
    log_file: Path | None = ROOT / "cup-checker.log"
    events_file: Path | None = None


def load_config(env=None) -> Config:
    env = os.environ if env is None else env
    fiscal_code = str(env.get("FISCAL_CODE", "")).strip().upper()
    health_card_number = str(env.get("HEALTH_CARD_NUMBER", "")).strip()
    if not fiscal_code or not health_card_number:
        raise ConfigError("Mancano FISCAL_CODE e/o HEALTH_CARD_NUMBER nel file .env")

    access_type = str(env.get("ACCESS_TYPE", "")).strip()
    access_code = str(env.get("ACCESS_CODE", "")).strip()
    if not (access_type and access_code):
        nre = str(env.get("ELECTRONIC_PRESCRIPTION_NUMBER", "")).strip()
        cup = str(env.get("CUP_BOOKING_NUMBER", "")).strip()
        pin = str(env.get("HEALTH_CARD_PIN", "")).strip()
        if nre:
            access_type, access_code = "3", nre
        elif cup:
            access_type, access_code = "2", cup
        elif pin:
            access_type, access_code = "1", pin
    if access_type not in ("1", "2", "3") or not access_code:
        raise ConfigError(
            "Manca il codice di accesso: imposta ELECTRONIC_PRESCRIPTION_NUMBER (NRE) "
            "oppure CUP_BOOKING_NUMBER nel file .env"
        )

    try:
        interval = int(str(env.get("CHECK_INTERVAL_SECONDS", "1800")).strip() or "1800")
    except ValueError:
        raise ConfigError("CHECK_INTERVAL_SECONDS deve essere un numero intero") from None
    if interval < 60:
        raise ConfigError("CHECK_INTERVAL_SECONDS troppo basso (minimo 60 secondi)")

    earliest = str(env.get("EARLIEST_DATE", "")).strip()
    if earliest and not (len(earliest) == 8 and earliest.isdigit()):
        raise ConfigError("EARLIEST_DATE deve essere nel formato YYYYMMDD")

    try:
        extend_levels = int(str(env.get("EXTEND_AREA_LEVELS", "2")).strip() or "2")
    except ValueError:
        raise ConfigError("EXTEND_AREA_LEVELS deve essere un numero intero (0-10)") from None
    if not 0 <= extend_levels <= 10:
        raise ConfigError("EXTEND_AREA_LEVELS deve essere tra 0 e 10")

    token = str(env.get("TELEGRAM_BOT_TOKEN", "")).strip() or None
    chat_id = str(env.get("TELEGRAM_CHAT_ID", "")).strip() or None
    if bool(token) != bool(chat_id):
        raise ConfigError("TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID vanno impostati entrambi")

    github_token = str(env.get("GITHUB_TOKEN", "")).strip() or None
    github_repository = str(env.get("GITHUB_REPOSITORY", "")).strip() or None
    if bool(github_token) != bool(github_repository):
        raise ConfigError("GITHUB_TOKEN e GITHUB_REPOSITORY vanno impostati entrambi")
    if github_repository:
        parts = github_repository.split("/")
        if len(parts) != 2 or not all(parts):
            raise ConfigError("GITHUB_REPOSITORY deve avere il formato proprietario/nome")

    return Config(
        fiscal_code=fiscal_code,
        health_card_number=health_card_number,
        access_type=access_type,
        access_code=access_code.upper(),
        check_interval=interval,
        earliest_date=earliest or None,
        extend_area_levels=extend_levels,
        telegram_bot_token=token,
        telegram_chat_id=chat_id,
        github_token=github_token,
        github_repository=github_repository,
        create_github_issues=_truthy(env.get("CREATE_GITHUB_ISSUES"), True),
        notify_every_check=_truthy(env.get("NOTIFY_EVERY_CHECK"), False),
        notify_desktop=_truthy(env.get("NOTIFY_DESKTOP"), sys.platform == "win32"),
        state_file=_resolve_path(env.get("STATE_FILE"), ROOT / "notified.json"),
        log_file=_resolve_path(env.get("LOG_FILE"), ROOT / "cup-checker.log"),
        events_file=_resolve_path(env.get("EVENTS_FILE"), ROOT / "events.jsonl"),
    )
