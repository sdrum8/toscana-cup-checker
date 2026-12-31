"""Notifiche: console, file di log, Telegram (opzionale) e toast desktop."""

from __future__ import annotations

import html
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone

from cup_checker.api import appointment_details, http_json, redact, slot_key
from cup_checker.timeutil import rome_local as _rome_local

BOOKING_URL = "https://prenota.sanita.toscana.it/"
MAX_LISTED = 10  # tiene i messaggi Telegram sotto il limite di 4096 caratteri

# Toast di Windows PowerShell 5.1; il testo arriva da variabile d'ambiente, mai come codice.
WINDOWS_TOAST = """
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
$t = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$x = $t.GetElementsByTagName('text')
$x.Item(0).AppendChild($t.CreateTextNode('CUP Toscana')) > $null
$x.Item(1).AppendChild($t.CreateTextNode($env:CUP_MESSAGE)) > $null
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($t))
"""


def desktop_notify(message: str, enabled: bool) -> bool:
    if not enabled:
        return False
    try:
        if sys.platform == "darwin":
            subprocess.run(
                [
                    "osascript",
                    "-e",
                    f'display notification {json.dumps(message)} with title "CUP Toscana" sound name "Glass"',
                ],
                check=True,
                capture_output=True,
                timeout=30,
            )
            return True
        if sys.platform == "win32":
            subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", WINDOWS_TOAST],
                env={**os.environ, "CUP_MESSAGE": message},
                check=True,
                capture_output=True,
                timeout=30,
            )
            return True
        if shutil.which("notify-send"):
            result = subprocess.run(
                ["notify-send", "-u", "critical", "CUP Toscana", message],
                check=False,
                capture_output=True,
                timeout=30,
            )
            return result.returncode == 0
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"notifica desktop non riuscita: {exc}", file=sys.stderr, flush=True)
    return False


def send_telegram(cfg, text_html: str, reply_markup=None) -> bool:
    token, chat_id = cfg.telegram_bot_token, cfg.telegram_chat_id
    if not (token and chat_id):
        return False
    try:
        http_json(
            f"https://api.telegram.org/bot{token}/sendMessage",
            {
                "chat_id": chat_id,
                "text": text_html,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
                **({"reply_markup": reply_markup} if reply_markup else {}),
            },
            secrets=(token, chat_id),
        )
        return True
    except Exception as exc:  # un problema di Telegram non deve nascondere l'avviso
        print(
            f"Telegram: invio non riuscito ({redact(str(exc), (token, chat_id))})",
            file=sys.stderr,
            flush=True,
        )
        return False


def create_github_issue(cfg, title: str, body: str) -> bool:
    """Apre una issue nel repo del workflow (notifica via GitHub + email)."""
    token, repo = cfg.github_token, cfg.github_repository
    if not (token and repo):
        return False
    try:
        http_json(
            f"https://api.github.com/repos/{repo}/issues",
            {"title": title, "body": body},
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "toscana-cup-checker",
            },
            secrets=(token,),
        )
        return True
    except Exception as exc:
        print(
            f"GitHub issue: creazione non riuscita ({redact(str(exc), (token,))})",
            file=sys.stderr,
            flush=True,
        )
        return False


def format_github_issue(details, hidden: int, current, services=()):
    when = f"{current['date']} {current['time']}".strip()
    first = details[0]
    title = f"CUP Toscana: posto libero in anticipo il {first['date']} alle {first['time']}"
    lines = [
        "**Posto libero in anticipo sul CUP Toscana**",
        "",
        f"- Appuntamento attuale: **{when}**",
    ]
    if services:
        lines.append(f"- Prestazione: {', '.join(services)}")
    lines += ["", "### Posti disponibili", ""]
    for d in details:
        parts = [f"**{d['date']} {d['time']}**"]
        if d["facility"]:
            parts.append(d["facility"])
        if d["address"]:
            parts.append(d["address"])
        if d["phone"]:
            parts.append(f"tel. {d['phone']}")
        lines.append("- " + " — ".join(parts))
    if hidden:
        lines += ["", f"_Altri {hidden} posti in anticipo sul portale._"]
    lines += [
        "",
        f"➡️ Apri il portale: {BOOKING_URL} → **I tuoi appuntamenti → Spostamento prenotazione** e conferma il nuovo posto.",
    ]
    return title, "\n".join(lines)


def _slot_line(d: dict) -> str:
    parts = [f"{d['date']} {d['time']}".strip()]
    if d["facility"]:
        parts.append(d["facility"])
    if d["address"]:
        parts.append(d["address"])
    if d["phone"]:
        parts.append(f"tel. {d['phone']}")
    return " | ".join(parts)


def format_console_slots(details, current, services=()) -> str:
    when = f"{current['date']} {current['time']}".strip()
    lines = [f"Posto libero in anticipo! (appuntamento attuale: {when})"]
    if services:
        lines.append("Prestazione: " + ", ".join(services))
    lines += [f"  - {_slot_line(d)}" for d in details]
    lines.append(
        f"  Apri il portale: {BOOKING_URL} (I tuoi appuntamenti -> Spostamento prenotazione)"
    )
    return "\n".join(lines)


def format_telegram_slots(details, hidden: int, current, services=()) -> str:
    when = f"{current['date']} {current['time']}".strip()
    lines = [
        "🩺 <b>CUP Toscana: posto libero in anticipo!</b>",
        "",
        f"📌 Appuntamento attuale: <b>{html.escape(when)}</b>",
    ]
    if services:
        lines.append("🔎 " + html.escape(", ".join(services)))
    for d in details:
        lines += [
            "",
            f"📅 <b>{html.escape(d['date'])}</b> ore <b>{html.escape(d['time'])}</b>",
        ]
        if d["facility"]:
            lines.append(f"🏢 {html.escape(d['facility'])}")
        if d["address"]:
            lines.append(f"📍 {html.escape(d['address'])}")
        if d["phone"]:
            lines.append(f"☎️ {html.escape(d['phone'])}")
    if hidden:
        lines += ["", f"➕ <i>altri {hidden} posti in anticipo sul portale</i>"]
    lines += [
        "",
        "➡️ Vai su <b>I tuoi appuntamenti → Spostamento prenotazione</b> e conferma il nuovo posto.",
    ]
    return "\n".join(lines)


def notify_new_slots(cfg, appointments, current: dict, services=(), report=None) -> tuple[str, bool]:
    """Invia le notifiche e ritorna (testo_console, almeno_un_canale_riuscito)."""
    details = [appointment_details(a) for a in appointments]
    details.sort(key=lambda d: (d["date_iso"], d["time"], d["facility"]))
    shown, hidden = details[:MAX_LISTED], max(0, len(details) - MAX_LISTED)

    console_text = format_console_slots(shown, current, services)
    print(console_text, flush=True)

    telegram_sent = False
    if cfg.telegram_bot_token and cfg.telegram_chat_id:
        tg_text = format_telegram_slots(shown, hidden, current, services)
        markup = {"inline_keyboard": [[{"text": "📅 Apri il portale CUP", "url": BOOKING_URL}]]}
        telegram_sent = send_telegram(cfg, tg_text, markup)

    first = shown[0]
    toast = (
        f"Posto libero in anticipo: {first['date']} {first['time']}"
        + (f" - {first['facility']}" if first["facility"] else "")
    )
    desktop_sent = bool(desktop_notify(toast, cfg.notify_desktop))

    github_created = False
    if cfg.create_github_issues and cfg.github_token and cfg.github_repository:
        title, body = format_github_issue(shown, hidden, current, services)
        if create_github_issue(cfg, title, body):
            github_created = True
            print("GitHub: issue di notifica creata", flush=True)

    return console_text, bool(telegram_sent or desktop_sent or github_created)


def _sorted_details(appointments) -> list[dict]:
    details = [appointment_details(a) for a in appointments or []]
    details.sort(key=lambda d: (d["date_iso"], d["time"], d["facility"]))
    return details


def _slot_place(d: dict) -> str:
    parts = []
    if d.get("facility"):
        parts.append(d["facility"])
    address = d.get("address") or ""
    if address:
        city = address.rsplit(",", 1)[-1].strip() if "," in address else address.strip()
        if city:
            parts.append(city)
    return ", ".join(parts)


def _slot_lines(details) -> list[str]:
    lines = []
    for d in details[:MAX_LISTED]:
        line = f"• {d['date']} {d['time']}".rstrip()
        place = _slot_place(d)
        if place:
            line += f" — {place}"
        lines.append(line)
    hidden = len(details) - MAX_LISTED
    if hidden > 0:
        lines.append(f"• … altri {hidden}")
    return lines


def format_status_report(
    *,
    current: dict,
    available=(),
    earlier=(),
    checked_at: datetime | None = None,
) -> str:
    """Report Telegram: pallino verde se ci sono posti anticipabili, rosso altrimenti."""
    if checked_at is None:
        checked_at = datetime.now(timezone.utc)
    checked = _rome_local(checked_at).strftime("%d/%m/%Y %H:%M")
    when = f"{current.get('date', '')} {current.get('time', '')}".strip() or "n/d"
    earlier_keys = {slot_key(a) for a in earlier or []}
    available_details = _sorted_details(available)
    earlier_details = _sorted_details(earlier)
    later_details = _sorted_details(
        [a for a in available or [] if slot_key(a) not in earlier_keys]
    )

    if earlier_details:
        title = "🟢 CUP — anticipo trovato"
    elif available_details:
        title = "🔴 CUP — nessun anticipo"
    else:
        title = "🔴 CUP — nessun posto"
    lines = [title, checked, "", f"Appuntamento attuale: {when}", "", f"Trovate: {len(available_details)}"]
    if earlier_details:
        lines.append(f"Anticipabili ({len(earlier_details)}):")
        lines += _slot_lines(earlier_details)
    if later_details:
        lines.append(f"Successive ({len(later_details)}):")
        lines += _slot_lines(later_details)
    return "\n".join(lines)


def send_status(cfg, message: str) -> bool:
    """Feedback su Telegram ad ogni controllo (anche senza novita')."""
    if not (cfg.telegram_bot_token and cfg.telegram_chat_id):
        return False
    return send_telegram(cfg, html.escape(message))


def notify_error(cfg, message: str, retry_minutes: int | None = None) -> None:
    text = redact(str(message))[:500]
    print(f"error: {text}", file=sys.stderr, flush=True)
    if cfg.telegram_bot_token and cfg.telegram_chat_id:
        retry = (
            f"🔁 <i>Nuovo tentativo tra circa {retry_minutes} minuti.</i>"
            if retry_minutes
            else "🔁 <i>Nuovo tentativo al prossimo controllo.</i>"
        )
        tg = "\n".join(
            [
                "⚠️ <b>CUP Toscana: errore durante il controllo</b>",
                "",
                f"<code>{html.escape(text)}</code>",
                "",
                retry,
            ]
        )
        send_telegram(cfg, tg)


def notify_test(cfg) -> bool:
    message = "Test notifiche CUP Toscana: funziona! Nessun controllo eseguito."
    print(message, flush=True)
    ok = True
    if cfg.telegram_bot_token and cfg.telegram_chat_id:
        sent = send_telegram(
            cfg,
            "✅ <b>Test notifiche CUP Toscana</b>\n\nFunziona! Nessun controllo è stato eseguito.",
        )
        print("Telegram: inviato" if sent else "Telegram: invio non riuscito", flush=True)
        ok = ok and sent
    else:
        print("Telegram: non configurato", flush=True)
    if cfg.notify_desktop:
        desktop_notify(message, True)
        print(
            "Notifica desktop: inviata (se non la vedi, controlla le notifiche di Windows)",
            flush=True,
        )
    else:
        print("Notifica desktop: disattivata", flush=True)
    if not cfg.create_github_issues:
        print("GitHub: creazione issue disattivata", flush=True)
    elif cfg.github_token and cfg.github_repository:
        created = create_github_issue(
            cfg,
            "Test notifiche CUP Toscana",
            "✅ **Test notifiche GitHub: funziona!**\n\n"
            "Nessun controllo è stato eseguito. Puoi chiudere questa issue.",
        )
        print(
            "GitHub: issue di prova creata"
            if created
            else "GitHub: creazione issue di prova non riuscita",
            flush=True,
        )
        ok = ok and created
    else:
        print("GitHub: non configurato", flush=True)
    return ok
