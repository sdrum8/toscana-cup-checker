"""Client per le API del portale CUP della Toscana (prenota.sanita.toscana.it)."""

from __future__ import annotations

import copy
import gzip
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import zlib
from datetime import datetime

try:
    from compression import zstd  # Python 3.14+
except ImportError:
    zstd = None

try:
    import brotli  # opzionale: pip install -r requirements.txt
except ImportError:
    brotli = None


BASE_URL = (
    "https://prenota.sanita.toscana.it/sis-portalepren/"
    "sis-portale-prenotazione/sis-portale-prenotazione"
)

# Stessi header del frontend del portale. "br"/"zstd" solo se sappiamo decodificarli.
PORTAL_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Encoding": ", ".join(
        ["gzip", "deflate"] + ["br"] * bool(brotli) + ["zstd"] * bool(zstd)
    ),
    "Accept-Language": "it-IT,it;q=0.9,en-US;q=0.8,en;q=0.7",
    "Origin": "https://prenota.sanita.toscana.it",
    "Referer": "https://prenota.sanita.toscana.it/",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-origin",
    "Sec-Fetch-Dest": "empty",
}

SENSITIVE_ENV_KEYS = (
    "FISCAL_CODE",
    "HEALTH_CARD_NUMBER",
    "ACCESS_CODE",
    "ELECTRONIC_PRESCRIPTION_NUMBER",
    "CUP_BOOKING_NUMBER",
    "HEALTH_CARD_PIN",
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_CHAT_ID",
    "GITHUB_TOKEN",
)


class PortalError(RuntimeError):
    """Errore del portale o di rete (testo gia' ripulito da dati sensibili)."""


def redact(text: str, secrets=()) -> str:
    """Sostituisce i dati sensibili con *** prima di scriverli in log o notifiche."""
    text = str(text)
    values = [str(s).strip() for s in secrets if s and len(str(s).strip()) >= 4]
    for key in SENSITIVE_ENV_KEYS:
        value = os.environ.get(key, "").strip()
        if len(value) >= 4:
            values.append(value)
    for value in sorted(set(values), key=len, reverse=True):
        text = re.sub(re.escape(value), "***", text, flags=re.IGNORECASE)
        upper = value.upper()
        if upper != value:
            text = re.sub(re.escape(upper), "***", text)
        lower = value.lower()
        if lower != value:
            text = re.sub(re.escape(lower), "***", text)
    return text


def decode_body(raw: bytes, encoding: str | None) -> bytes:
    encoding = (encoding or "identity").strip().lower()
    if encoding in ("gzip", "x-gzip"):
        return gzip.decompress(raw)
    if encoding == "deflate":
        try:
            return zlib.decompress(raw)  # zlib-wrapped (RFC)
        except zlib.error:
            return zlib.decompress(raw, -zlib.MAX_WBITS)  # raw deflate
    if encoding == "zstd" and zstd:
        return zstd.decompress(raw)
    if encoding == "br" and brotli:
        return brotli.decompress(raw)
    if encoding == "identity":
        return raw
    raise RuntimeError(f"Content-Encoding non supportato: {encoding}")


def _error_detail(raw: bytes, encoding, secrets=()) -> str:
    """Estrae solo un breve messaggio dal corpo d'errore (mai lo stackTrace)."""
    try:
        body = json.loads(decode_body(raw, encoding))
    except Exception:
        return ""
    if not isinstance(body, dict):
        return ""
    parts = []
    message = body.get("message")
    if isinstance(message, dict):
        for key in ("code", "level"):
            if message.get(key):
                parts.append(f"{key}={message[key]}")
        description = message.get("description")
        if description:
            parts.append(str(description)[:200])
    elif message:
        parts.append(str(message)[:200])
    if body.get("areasErrorcode"):
        parts.append(f"aree={body['areasErrorcode']}")
    return redact("; ".join(parts), secrets)


def http_json(url: str, payload=None, headers=None, timeout: int = 60, secrets=()):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            encoding = resp.headers.get("Content-Encoding")
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        detail = _error_detail(raw, exc.headers.get("Content-Encoding"), secrets)
        # Solo il nome dell'operazione: la query string contiene dati personali.
        path = urllib.parse.urlparse(url).path.rsplit("/", 1)[-1]
        message = f"HTTP {exc.code} su {path}"
        if detail:
            message += f": {detail}"
        raise PortalError(redact(message, secrets)) from None
    except urllib.error.URLError as exc:
        raise PortalError(redact(f"Errore di rete: {exc.reason}", secrets)) from None
    except (TimeoutError, OSError) as exc:
        raise PortalError(redact(f"Errore di rete: {exc}", secrets)) from None
    try:
        return json.loads(decode_body(raw, encoding))
    except Exception as exc:
        raise PortalError(
            redact(f"Risposta non valida dal portale ({type(exc).__name__})", secrets)
        ) from None


def _as_list(value):
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _cf_headers(cfg):
    return {**PORTAL_HEADERS, "cf": cfg.fiscal_code.upper()}


def _cfg_secrets(cfg):
    return (cfg.fiscal_code, cfg.health_card_number, cfg.access_code)


def fetch_prescriptions(cfg):
    """Elenca le prescrizioni/appuntamenti del paziente (come 'I tuoi appuntamenti')."""
    query = urllib.parse.urlencode(
        {
            "numbersTeam": cfg.health_card_number,
            "accessType": str(cfg.access_type),
            "accessCode": cfg.access_code.upper(),
        }
    )
    body = http_json(
        f"{BASE_URL}/prescrizione?{query}",
        headers=_cf_headers(cfg),
        secrets=_cfg_secrets(cfg),
    )
    response = body.get("response") if isinstance(body, dict) else None
    prescriptions = _as_list(
        ((response or {}).get("listaPrescrizioni") or {}).get("prescrizione")
        if isinstance(response, dict)
        else None
    )
    prescriptions = [p for p in prescriptions if isinstance(p, dict)]
    if not prescriptions:
        message = body.get("message") if isinstance(body, dict) else None
        code = message.get("code") if isinstance(message, dict) else None
        extra = f" (codice portale {code})" if code else ""
        raise PortalError(f"Nessuna prescrizione trovata per i dati indicati{extra}")
    return prescriptions


def prescription_services(prescription) -> list[str]:
    result: list[str] = []
    for item in _as_list(((prescription.get("listaPrestazioni") or {}).get("prestazione"))):
        if not isinstance(item, dict):
            continue
        name = item.get("descrizionePrestazione") or item.get("descrizioneNomenclatoreRegionale")
        name = str(name or "").strip()
        if name and name not in result:
            result.append(name)
    return result


def normalize_time(value) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if ":" in text:
        parts = text.split(":")
    elif text.isdigit() and len(text) == 4:
        parts = [text[:2], text[2:]]
    else:
        return text
    try:
        return f"{int(parts[0]):02d}:{int(parts[1]):02d}"
    except (ValueError, IndexError):
        return text


def find_active_booking(prescriptions, today: str | None = None):
    """Trova la prenotazione attiva (PRENOTATO, futura) e la sua prescrizione.

    Ritorna ((prescrizione, appuntamento), numero_di_appuntamenti_attivi).
    Se ce n'e' piu' di uno sceglie il primo in ordine di data/ora.
    """
    today = today or datetime.now().strftime("%Y%m%d")
    candidates = []
    for prescription in prescriptions:
        appts = _as_list(
            ((prescription.get("listaAppuntamenti") or {}).get("appuntamento"))
        )
        for appt in appts:
            if not isinstance(appt, dict):
                continue
            state = str(appt.get("statoAppuntamento") or "").upper()
            day = str(appt.get("dataAppuntamento") or "")
            if state != "PRENOTATO":
                continue
            if not (len(day) == 8 and day.isdigit() and day >= today):
                continue
            candidates.append((prescription, appt))
    if not candidates:
        raise PortalError(
            "Nessun appuntamento attivo (PRENOTATO) trovato per questa ricetta"
        )
    candidates.sort(
        key=lambda pair: (
            str(pair[1].get("dataAppuntamento") or ""),
            normalize_time(pair[1].get("oraAppuntamento")),
        )
    )
    return candidates[0], len(candidates)


def _prestazioni(prescription):
    lista = prescription.get("listaPrestazioni") if isinstance(prescription, dict) else None
    if not isinstance(lista, dict):
        return []
    prestazioni = lista.get("prestazione")
    if isinstance(prestazioni, dict):
        prestazioni = [prestazioni]
        lista["prestazione"] = prestazioni
    return [p for p in (prestazioni or []) if isinstance(p, dict)]


def build_availability_request(prescription, level=None):
    """Corpo di getListaDisponibilitaPost.

    level=None -> ricerca iniziale dell'area del paziente (tipo "R", idPrestazione
    azzerati come fa lo "Spostamento prenotazione").
    level=<livello> -> "Estendi Area di ricerca" (tipo "S", livelloSfogliamentoAree).
    """
    rx = copy.deepcopy(prescription)
    items = _prestazioni(rx)
    if level is None:
        for item in items:
            item["idPrestazione"] = None  # il portale li rigenera a ogni ricerca
    body = {
        "listaPrescrizioni": {"prescrizione": [rx]},
        "calcoloOrari": "ORARI_PRIMO_ORARIO",
        "calcoloAppuntamenti": "APP_DISP_UNO_PER_STRUTTURA",
        "tipo": "R" if level is None else "S",
    }
    if level is not None:
        body["livelloSfogliamentoAree"] = level
    return body


def update_prescription_ids(prescription, appointments) -> None:
    """Come il portale: dopo la ricerca iniziale copia gli idPrestazione dagli appuntamenti."""
    items = _prestazioni(prescription)
    for appt in appointments or []:
        if not isinstance(appt, dict):
            continue
        lista = appt.get("listaPrestazioni")
        if not isinstance(lista, dict):
            continue
        for ap in _as_list(lista.get("prestazione")):
            if not isinstance(ap, dict) or ap.get("idPrestazione") is None:
                continue
            for item in items:
                if item.get("codicePrestazione") == ap.get("codicePrestazione"):
                    item["idPrestazione"] = ap.get("idPrestazione")


def _parse_search_response(body) -> dict:
    response = body.get("response") if isinstance(body, dict) else None
    if not isinstance(response, dict):
        message = body.get("message") if isinstance(body, dict) else None
        code = message.get("code") if isinstance(message, dict) else None
        extra = f" (codice portale {code})" if code else ""
        raise PortalError(f"Ricerca disponibilita rifiutata dal portale{extra}")
    esito = (_as_list(response.get("esito")) or [{}])[0]
    if isinstance(esito, dict):
        tipo = str(esito.get("tipo") or "").upper()
        codice = str(esito.get("codice") or "")
        # 127 = "nessun appuntamento disponibile": non e' un errore.
        if tipo == "ERRORE" and codice != "127":
            raise PortalError(
                f"Errore del portale nella ricerca disponibilita (codice {codice or 'n/d'})"
            )
    lista = response.get("listaAppuntamenti")
    appts = _as_list(lista.get("appuntamento")) if isinstance(lista, dict) else []
    sf = response.get("sfogliamentoAree")
    sf = sf if isinstance(sf, dict) else {}
    attuale = sf.get("attuale") if isinstance(sf.get("attuale"), dict) else {}
    successiva = sf.get("successiva") if isinstance(sf.get("successiva"), dict) else {}
    next_level = successiva.get("livello")
    if isinstance(next_level, (dict, list, bool)) or next_level in (None, ""):
        next_level = None
    return {
        "appointments": [a for a in appts if isinstance(a, dict)],
        "next_level": next_level,
        "area": str(attuale.get("descrizione") or "").strip(),
        "next_area": str(successiva.get("descrizione") or "").strip(),
    }


def search_availability_page(cfg, prescription, level=None) -> dict:
    """Una pagina di ricerca disponibilita (area iniziale oppure livello esteso)."""
    body = http_json(
        f"{BASE_URL}/getListaDisponibilitaPost",
        build_availability_request(prescription, level=level),
        headers=_cf_headers(cfg),
        secrets=_cfg_secrets(cfg),
    )
    return _parse_search_response(body)


def search_availability(cfg, prescription) -> list[dict]:
    return search_availability_page(cfg, prescription)["appointments"]


def search_all_areas(cfg, prescription, max_levels: int = 2) -> dict:
    """Ricerca iniziale nell'area del paziente (tipo "R") + "Estendi Area di ricerca".

    Replica il pulsante del portale: dopo la risposta iniziale, se il portale indica un
    livello successivo (`sfogliamentoAree.successiva.livello`) invia la ricerca estesa
    (tipo "S", `livelloSfogliamentoAree`) e ripete fino a `max_levels` volte o a fine livelli.
    """
    # Come il portale: gli idPrestazione vengono azzerati gia' nella ricerca iniziale e la
    # stessa prescrizione (con gli eventuali nuovi id copiati dalla risposta) viene poi
    # usata per le estensioni. Mandare gli id originali alle estensioni fa perdere i posti.
    working = copy.deepcopy(prescription)
    for item in _prestazioni(working):
        item["idPrestazione"] = None
    page = search_availability_page(cfg, working)
    appointments = list(page["appointments"])
    areas = [page["area"]] if page["area"] else []
    update_prescription_ids(working, page["appointments"])
    level = page["next_level"]
    next_area = page["next_area"]
    seen = set()
    extensions = 0
    while level is not None and extensions < max_levels:
        key = str(level)
        if key in seen:
            level = None
            break
        seen.add(key)
        extensions += 1
        page = search_availability_page(cfg, working, level=level)
        if page["area"]:
            areas.append(page["area"])
        appointments.extend(page["appointments"])
        after = page["next_level"]
        if after is None or str(after) == key:
            level = None
            break
        level = after
        next_area = page["next_area"]
    return {
        "appointments": dedupe_slots(appointments),
        "areas": areas,
        "extensions": extensions,
        "next_level": level if level is not None and extensions >= max_levels else None,
        "next_area": next_area if level is not None and extensions >= max_levels else "",
    }


def dedupe_slots(appointments) -> list[dict]:
    """Toglie i doppioni (lo stesso posto puo' comparire in piu' livelli di ricerca)."""
    seen = set()
    result = []
    for appt in appointments:
        if not isinstance(appt, dict):
            continue
        key = slot_key(appt)
        if key in seen:
            continue
        seen.add(key)
        result.append(appt)
    return result


def appointment_details(appointment) -> dict:
    """Data, ora, struttura, indirizzo e telefono di un appuntamento."""
    unit = appointment.get("unita") if isinstance(appointment.get("unita"), dict) else {}
    sede = unit.get("sede") if isinstance(unit.get("sede"), dict) else {}
    day = str(appointment.get("dataAppuntamento") or "")
    street = unit.get("indirizzoUnita") or sede.get("indirizzoSede") or ""
    city = unit.get("nomeComuneUnita") or sede.get("nomeComuneSede") or ""
    province = unit.get("provinciaUnita") or sede.get("provinciaSede") or ""
    address = ", ".join(str(x) for x in (street, city) if x)
    if province and address:
        address += f" ({province})"
    phone = unit.get("telefonoUnita") or sede.get("telefonoUnita") or sede.get("telefonoSede") or ""
    return {
        "date": f"{day[6:8]}/{day[4:6]}/{day[0:4]}" if len(day) == 8 and day.isdigit() else day,
        "date_iso": day,
        "time": normalize_time(appointment.get("oraAppuntamento")),
        "facility": str(unit.get("descUnita") or sede.get("descSede") or "").strip(),
        "address": address,
        "phone": str(phone).strip(),
    }


def filter_earlier(appointments, current, earliest_date: str | None = None) -> list[dict]:
    """Tiene solo i posti che anticipano l'appuntamento attuale (data/ora precedenti)."""
    current_key = (
        str(current.get("dataAppuntamento") or ""),
        normalize_time(current.get("oraAppuntamento")),
    )
    result = []
    for appt in appointments:
        if not isinstance(appt, dict):
            continue
        day = str(appt.get("dataAppuntamento") or "")
        if not (len(day) == 8 and day.isdigit()):
            continue
        if earliest_date and day < earliest_date:
            continue
        if (day, normalize_time(appt.get("oraAppuntamento"))) < current_key:
            result.append(appt)
    result.sort(
        key=lambda a: (
            str(a.get("dataAppuntamento") or ""),
            normalize_time(a.get("oraAppuntamento")),
            appointment_details(a)["facility"],
        )
    )
    return result


def slot_key(appointment) -> str:
    """Chiave stabile di un posto (per non notificarlo due volte): YYYYMMDD|HH:MM|idUnita."""
    unit = appointment.get("unita") if isinstance(appointment.get("unita"), dict) else {}
    sede = unit.get("sede") if isinstance(unit.get("sede"), dict) else {}
    unit_id = (
        unit.get("idUnita")
        or sede.get("idUnita")
        or appointment.get("idAppuntamento")
        or unit.get("descUnita")
        or ""
    )
    return "|".join(
        (
            str(appointment.get("dataAppuntamento") or ""),
            normalize_time(appointment.get("oraAppuntamento")),
            str(unit_id),
        )
    )
