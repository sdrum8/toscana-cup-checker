"""Controlla periodicamente il CUP Toscana per un posto in anticipo sulla visita prenotata.

Uso:
  python main.py                loop continuo (intervallo ±20% + controlli notturni extra)
  python main.py --once         un solo controllo
  python main.py --test-notify  invia una notifica di prova (Telegram / desktop)
"""

from __future__ import annotations

import random
import sys
import time
from datetime import datetime, timedelta

from cup_checker import api, notify, state
from cup_checker.config import ConfigError, load_config, load_env
from cup_checker.timeutil import rome_now

# Il portale pubblica nuove date intorno a mezzanotte: due controlli extra a queste ore locali.
NIGHT_CHECKS = ((0, 10), (0, 45))
NIGHT_JITTER = 600  # secondi (±10 minuti)


def _append_log(cfg, line: str) -> None:
    if not cfg.log_file:
        return
    try:
        with open(cfg.log_file, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError as exc:
        print(f"log non scrivibile: {exc}", file=sys.stderr, flush=True)


def _info(cfg, message: str, error: bool = False) -> None:
    line = f"[{rome_now().isoformat(timespec='seconds')}] {message}"
    print(line, file=sys.stderr if error else sys.stdout, flush=True)
    _append_log(cfg, line)


def _safe_error(cfg, exc: Exception) -> str:
    return api.redact(
        str(exc),
        (cfg.fiscal_code, cfg.health_card_number, cfg.access_code,
         cfg.telegram_bot_token, cfg.telegram_chat_id,
         cfg.github_token, cfg.github_repository),
    )


def _record_slot_events(cfg, appointments) -> None:
    if not cfg.events_file:
        return
    slots = {}
    for appt in appointments:
        details = api.appointment_details(appt)
        slots[api.slot_key(appt)] = {"date": details["date_iso"], "time": details["time"]}
    try:
        state.record_slot_events(cfg.events_file, slots)
    except OSError as exc:
        _info(cfg, f"log eventi non scrivibile: {exc}", error=True)


def _report_error(cfg, text: str, retry_minutes: int | None, last_error: str | None) -> None:
    stamp = rome_now().isoformat(timespec="seconds")
    if text == last_error:
        print(f"[{stamp}] error (repeated): {text}", file=sys.stderr, flush=True)
        _append_log(cfg, f"[{stamp}] error (repeated): {text}")
        return
    notify.notify_error(cfg, text, retry_minutes)
    _append_log(cfg, f"[{stamp}] error: {text}")
    try:
        state.save_last_error(cfg.state_file, text)
    except OSError as exc:
        print(f"stato non scrivibile: {exc}", file=sys.stderr, flush=True)


def _clear_last_error(cfg) -> None:
    try:
        state.clear_last_error(cfg.state_file)
    except OSError as exc:
        print(f"stato non scrivibile: {exc}", file=sys.stderr, flush=True)


def check_once(cfg):
    """Esegue un controllo completo. Ritorna la lista dei nuovi posti notificati."""
    prescriptions = api.fetch_prescriptions(cfg)
    (prescription, current), active_count = api.find_active_booking(prescriptions)
    if active_count > 1:
        _info(
            cfg,
            f"nota: {active_count} appuntamenti attivi trovati; controllo il primo "
            f"({current.get('dataAppuntamento')} {api.normalize_time(current.get('oraAppuntamento'))})",
        )

    result = api.search_all_areas(cfg, prescription, cfg.extend_area_levels)
    available = result["appointments"]
    areas_count = max(1, len(result["areas"]))
    current_details = api.appointment_details(current)
    when = f"{current_details['date']} {current_details['time']}".strip()
    earlier = api.filter_earlier(available, current, cfg.earliest_date)
    services = api.prescription_services(prescription)
    report = dict(current=current_details, available=available, earlier=earlier)
    _record_slot_events(cfg, earlier)
    more = (
        f"; altri livelli di ricerca disponibili (alza EXTEND_AREA_LEVELS, ora {cfg.extend_area_levels})"
        if result["next_level"] is not None
        else ""
    )

    if not earlier:
        if available:
            _info(
                cfg,
                f"nessun posto in anticipo rispetto al {when} "
                f"({len(available)} disponibilita' in altre date; aree controllate: {areas_count}{more})",
            )
        else:
            _info(
                cfg,
                f"nessun posto disponibile al momento "
                f"(appuntamento attuale: {when}; aree controllate: {areas_count}{more})",
            )
        if cfg.notify_every_check:
            notify.send_status(cfg, notify.format_status_report(**report))
        return []

    notified = state.load_notified(cfg.state_file)
    new_slots = [a for a in earlier if api.slot_key(a) not in notified]
    if not new_slots:
        _info(
            cfg,
            f"{len(earlier)} posto/i in anticipo gia' notificati (nessuna nuova segnalazione)",
        )
        if cfg.notify_every_check:
            notify.send_status(cfg, notify.format_status_report(**report))
        return []

    plain, delivered = notify.notify_new_slots(cfg, new_slots, current_details, services, report=report)
    if not delivered:
        _append_log(
            cfg,
            f"[{rome_now().isoformat(timespec='seconds')}] notifica non riuscita: "
            f"stato non aggiornato per {len(new_slots)} nuovo/i posto/i in anticipo",
        )
        if plain:
            _append_log(cfg, plain)
        return []

    _append_log(
        cfg,
        f"[{rome_now().isoformat(timespec='seconds')}] notificati {len(new_slots)} nuovi posti in anticipo",
    )
    if plain:
        _append_log(cfg, plain)

    keys = notified | {api.slot_key(a) for a in new_slots}
    state.save_notified(cfg.state_file, keys)
    return new_slots


def next_sleep(now: datetime, interval: int) -> float:
    """Secondi fino al prossimo controllo: intervallo ±20% oppure il prossimo controllo notturno."""
    regular = interval * random.uniform(0.8, 1.2)
    slots = [
        now.replace(hour=h, minute=m, second=0, microsecond=0) + timedelta(days=d)
        for h, m in NIGHT_CHECKS
        for d in (0, 1)
    ]
    # Salta l'orario di cui siamo gia' dentro la finestra di jitter: quel controllo e' appena partito.
    upcoming = min(t for t in slots if (t - now).total_seconds() > NIGHT_JITTER)
    night = (upcoming - now).total_seconds() + random.uniform(-NIGHT_JITTER, NIGHT_JITTER)
    return max(60.0, min(regular, night))


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--help" in args or "-h" in args:
        print(__doc__.strip())
        return 0

    load_env()
    try:
        cfg = load_config()
    except ConfigError as exc:
        print(f"Configurazione non valida: {exc}", file=sys.stderr)
        return 2

    if "--test-notify" in args:
        return 0 if notify.notify_test(cfg) else 1

    if "--once" in args:
        last_error = state.load_last_error(cfg.state_file)
        try:
            check_once(cfg)
            _clear_last_error(cfg)
            return 0
        except Exception as exc:
            text = _safe_error(cfg, exc)
            _report_error(cfg, text, None, last_error)
            return 1

    _info(
        cfg,
        f"avvio controllo periodico (ogni ~{cfg.check_interval} s, jitter ±20%, controlli notturni extra)",
    )
    last_error = state.load_last_error(cfg.state_file)
    while True:
        try:
            check_once(cfg)
            if last_error is not None:
                _clear_last_error(cfg)
            last_error = None
        except KeyboardInterrupt:
            _info(cfg, "interrotto dall'utente")
            return 0
        except Exception as exc:  # errori di rete/API: si riprova al giro successivo
            text = _safe_error(cfg, exc)
            _report_error(cfg, text, round(cfg.check_interval / 60), last_error)
            last_error = text
        try:
            time.sleep(next_sleep(rome_now(), cfg.check_interval))
        except KeyboardInterrupt:
            _info(cfg, "interrotto dall'utente")
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
