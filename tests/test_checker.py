"""Test con dati finti: nessun dato reale, nessuna chiamata al portale vero."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.parse
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import main as app_main
from cup_checker import api, notify, state
from cup_checker.config import Config, ConfigError, load_config

CF = "AAAAAA00A00A000A"
TS = "00000000000000000000"
NRE = "000000000000000"


def prescription_fixture(bookings=None):
    if bookings is None:
        bookings = [booked_appointment()]
    return {
        "idPrescrizione": "123456789",
        "listaPrestazioni": {
            "prestazione": [
                {
                    "codicePrestazione": "89.01",
                    "descrizionePrestazione": "VISITA CARDIOLOGICA",
                    "idPrestazione": "555",
                }
            ]
        },
        "listaAppuntamenti": {"appuntamento": bookings},
    }


def booked_appointment(day="20300310", time="09:00", state_name="PRENOTATO", unit_id="777777"):
    return {
        "idAppuntamento": "999",
        "dataAppuntamento": day,
        "oraAppuntamento": time,
        "statoAppuntamento": state_name,
        "unita": {
            "idUnita": unit_id,
            "descUnita": "OSPEDALE DI PROVA",
            "indirizzoUnita": "VIA ESEMPIO 1",
            "nomeComuneUnita": "Firenze",
            "provinciaUnita": "FI",
            "telefonoUnita": "055 0000000",
        },
    }


def available_slot(day, time, unit_id="888888", facility="AMBULATORIO DI PROVA"):
    return {
        "idAppuntamento": f"id-{day}-{time}",
        "dataAppuntamento": day,
        "oraAppuntamento": time,
        "statoAppuntamento": "DISPONIBILE",
        "unita": {
            "idUnita": unit_id,
            "descUnita": facility,
            "indirizzoUnita": "VIA PROVA 2",
            "nomeComuneUnita": "Prato",
            "provinciaUnita": "PO",
            "telefonoUnita": "0574 000000",
        },
    }


class PortalStub:
    def __init__(self):
        self.prescription_requests = []
        self.availability_requests = []
        self.prescriptions_status = 200
        self.availability_status = 200
        self.prescriptions_raw = None
        self.availability_raw = None
        self.availability_responses = []
        self.prescriptions_response = {
            "response": {"listaPrescrizioni": {"prescrizione": [prescription_fixture()]}}
        }
        self.availability_response = {
            "response": {
                "esito": [{"tipo": "WRN"}],
                "listaAppuntamenti": {"appuntamento": []},
            }
        }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # niente rumore nei test
        pass

    @property
    def stub(self) -> PortalStub:
        return self.server.stub

    def _send(self, status, payload, raw=False):
        data = payload if raw else json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/prescrizione":
            self._send(404, {"message": "not found"})
            return
        query = {k: v[0] for k, v in urllib.parse.parse_qs(parsed.query).items()}
        self.stub.prescription_requests.append({"query": query, "cf": self.headers.get("cf")})
        if self.stub.prescriptions_raw is not None:
            self._send(self.stub.prescriptions_status, self.stub.prescriptions_raw, raw=True)
        else:
            self._send(self.stub.prescriptions_status, self.stub.prescriptions_response)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        if self.path != "/getListaDisponibilitaPost":
            self._send(404, {"message": "not found"})
            return
        self.stub.availability_requests.append({"body": body, "cf": self.headers.get("cf")})
        if self.stub.availability_responses:
            self._send(self.stub.availability_status, self.stub.availability_responses.pop(0))
        elif self.stub.availability_raw is not None:
            self._send(self.stub.availability_status, self.stub.availability_raw, raw=True)
        else:
            self._send(self.stub.availability_status, self.stub.availability_response)


def make_cfg(tmp, **overrides):
    values = dict(
        fiscal_code=CF,
        health_card_number=TS,
        access_type="3",
        access_code=NRE,
        check_interval=1800,
        earliest_date=None,
        extend_area_levels=2,
        telegram_bot_token=None,
        telegram_chat_id=None,
        notify_desktop=False,
        state_file=Path(tmp) / "notified.json",
        log_file=None,
    )
    values.update(overrides)
    return Config(**values)


class PortalTestCase(unittest.TestCase):
    def setUp(self):
        self.stub = PortalStub()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.stub = self.stub
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.old_base = api.BASE_URL
        api.BASE_URL = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = make_cfg(self.tmp.name)

    def tearDown(self):
        api.BASE_URL = self.old_base
        self.httpd.shutdown()
        self.httpd.server_close()
        self.tmp.cleanup()


class ConfigTests(unittest.TestCase):
    def test_nre_and_cup_variants(self):
        cfg = load_config(
            {"FISCAL_CODE": "aaaaaa00a00a000a", "HEALTH_CARD_NUMBER": "123", "ELECTRONIC_PRESCRIPTION_NUMBER": "nre123"}
        )
        self.assertEqual((cfg.access_type, cfg.access_code), ("3", "NRE123"))
        self.assertEqual(cfg.fiscal_code, "AAAAAA00A00A000A")
        self.assertEqual(cfg.check_interval, 1800)
        self.assertEqual(cfg.extend_area_levels, 2)
        self.assertNotIn("NRE123", repr(cfg))
        self.assertNotIn("AAAAAA00A00A000A", repr(cfg))

        cfg = load_config({"FISCAL_CODE": CF, "HEALTH_CARD_NUMBER": TS, "CUP_BOOKING_NUMBER": "cup999"})
        self.assertEqual((cfg.access_type, cfg.access_code), ("2", "CUP999"))

        cfg = load_config(
            {"FISCAL_CODE": CF, "HEALTH_CARD_NUMBER": TS, "ACCESS_TYPE": "3", "ACCESS_CODE": "abc"}
        )
        self.assertEqual(cfg.access_code, "ABC")

    def test_invalid_configs(self):
        with self.assertRaises(ConfigError):
            load_config({})
        with self.assertRaises(ConfigError):
            load_config({"FISCAL_CODE": CF, "HEALTH_CARD_NUMBER": TS})
        with self.assertRaises(ConfigError):
            load_config(
                {"FISCAL_CODE": CF, "HEALTH_CARD_NUMBER": TS, "ELECTRONIC_PRESCRIPTION_NUMBER": NRE, "CHECK_INTERVAL_SECONDS": "30"}
            )
        with self.assertRaises(ConfigError):
            load_config(
                {"FISCAL_CODE": CF, "HEALTH_CARD_NUMBER": TS, "ELECTRONIC_PRESCRIPTION_NUMBER": NRE, "EARLIEST_DATE": "2026"}
            )
        with self.assertRaises(ConfigError):
            load_config(
                {"FISCAL_CODE": CF, "HEALTH_CARD_NUMBER": TS, "ELECTRONIC_PRESCRIPTION_NUMBER": NRE, "TELEGRAM_BOT_TOKEN": "x"}
            )
        for bad in ("x", "-1", "11"):
            with self.assertRaises(ConfigError):
                load_config(
                    {
                        "FISCAL_CODE": CF,
                        "HEALTH_CARD_NUMBER": TS,
                        "ELECTRONIC_PRESCRIPTION_NUMBER": NRE,
                        "EXTEND_AREA_LEVELS": bad,
                    }
                )
        cfg = load_config(
            {
                "FISCAL_CODE": CF,
                "HEALTH_CARD_NUMBER": TS,
                "ELECTRONIC_PRESCRIPTION_NUMBER": NRE,
                "EXTEND_AREA_LEVELS": "0",
            }
        )
        self.assertEqual(cfg.extend_area_levels, 0)
        self.assertFalse(cfg.notify_every_check)
        cfg = load_config(
            {
                "FISCAL_CODE": CF,
                "HEALTH_CARD_NUMBER": TS,
                "ELECTRONIC_PRESCRIPTION_NUMBER": NRE,
                "NOTIFY_EVERY_CHECK": "1",
            }
        )
        self.assertTrue(cfg.notify_every_check)

    def test_load_env_bom_quotes_and_inline_comments(self):
        from cup_checker.config import load_env

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_bytes(
                (
                    "\ufeffFISCAL_CODE=AAAAAA00A00A000A\n"
                    'HEALTH_CARD_NUMBER="000 111" # commento\n'
                    "ELECTRONIC_PRESCRIPTION_NUMBER=NRE123 # altro commento\n"
                ).encode("utf-8")
            )
            backup = dict(os.environ)
            try:
                for key in ("FISCAL_CODE", "HEALTH_CARD_NUMBER", "ELECTRONIC_PRESCRIPTION_NUMBER"):
                    os.environ.pop(key, None)
                load_env(path)
                self.assertEqual(os.environ["FISCAL_CODE"], "AAAAAA00A00A000A")
                self.assertEqual(os.environ["HEALTH_CARD_NUMBER"], "000 111")
                self.assertEqual(os.environ["ELECTRONIC_PRESCRIPTION_NUMBER"], "NRE123")
            finally:
                os.environ.clear()
                os.environ.update(backup)

    def test_telegram_both_or_none(self):
        cfg = load_config(
            {
                "FISCAL_CODE": CF,
                "HEALTH_CARD_NUMBER": TS,
                "ELECTRONIC_PRESCRIPTION_NUMBER": NRE,
                "TELEGRAM_BOT_TOKEN": "tok",
                "TELEGRAM_CHAT_ID": "42",
            }
        )
        self.assertEqual((cfg.telegram_bot_token, cfg.telegram_chat_id), ("tok", "42"))

    def test_github_config(self):
        base = {
            "FISCAL_CODE": CF,
            "HEALTH_CARD_NUMBER": TS,
            "ELECTRONIC_PRESCRIPTION_NUMBER": NRE,
        }
        cfg = load_config({**base, "GITHUB_TOKEN": "ghs_segretissimo", "GITHUB_REPOSITORY": "alessio/repo"})
        self.assertEqual((cfg.github_token, cfg.github_repository), ("ghs_segretissimo", "alessio/repo"))
        self.assertNotIn("ghs_segretissimo", repr(cfg))
        self.assertEqual(cfg.notify_desktop, sys.platform == "win32")
        with self.assertRaises(ConfigError):
            load_config({**base, "GITHUB_TOKEN": "ghs_x"})
        with self.assertRaises(ConfigError):
            load_config({**base, "GITHUB_REPOSITORY": "alessio/repo"})
        with self.assertRaises(ConfigError):
            load_config({**base, "GITHUB_TOKEN": "ghs_x", "GITHUB_REPOSITORY": "senza_slash"})


class PureFunctionTests(unittest.TestCase):
    def test_normalize_time(self):
        self.assertEqual(api.normalize_time("9:05"), "09:05")
        self.assertEqual(api.normalize_time("09:05"), "09:05")
        self.assertEqual(api.normalize_time("0905"), "09:05")
        self.assertEqual(api.normalize_time("10:30:00"), "10:30")
        self.assertEqual(api.normalize_time(None), "")

    def test_details_and_slot_key(self):
        details = api.appointment_details(available_slot("20300201", "8:30", "888888"))
        self.assertEqual(
            details,
            {
                "date": "01/02/2030",
                "date_iso": "20300201",
                "time": "08:30",
                "facility": "AMBULATORIO DI PROVA",
                "address": "VIA PROVA 2, Prato (PO)",
                "phone": "0574 000000",
            },
        )
        self.assertEqual(api.slot_key(available_slot("20300201", "8:30", "888888")), "20300201|08:30|888888")

        # Le prenotazioni esistenti possono avere i dati della sede dentro "sede".
        appt = {
            "dataAppuntamento": "20300310",
            "oraAppuntamento": "09:00",
            "unita": {"idUnita": "1", "sede": {"descSede": "POLIAMBULATORIO", "indirizzoSede": "VIA A 1", "nomeComuneSede": "Pisa", "provinciaSede": "PI"}},
        }
        d = api.appointment_details(appt)
        self.assertEqual((d["facility"], d["address"]), ("POLIAMBULATORIO", "VIA A 1, Pisa (PI)"))
        self.assertEqual(api.slot_key(appt), "20300310|09:00|1")

    def test_filter_earlier(self):
        current = booked_appointment()
        slots = [
            available_slot("20300201", "08:30", "1"),
            available_slot("20300310", "08:30", "2"),  # stesso giorno, ora prima
            available_slot("20300310", "09:00", "3"),  # uguale: escluso
            available_slot("20300310", "09:30", "4"),
            available_slot("20300320", "07:00", "5"),
            {"dataAppuntamento": "bad"},
        ]
        earlier = api.filter_earlier(slots, current)
        self.assertEqual([api.slot_key(a) for a in earlier], ["20300201|08:30|1", "20300310|08:30|2"])
        earlier = api.filter_earlier(slots, current, earliest_date="20300215")
        self.assertEqual([api.slot_key(a) for a in earlier], ["20300310|08:30|2"])

    def test_build_request_nulls_ids_without_mutating(self):
        rx = prescription_fixture()
        body = api.build_availability_request(rx)
        sent = body["listaPrescrizioni"]["prescrizione"][0]
        self.assertIsNone(sent["listaPrestazioni"]["prestazione"][0]["idPrestazione"])
        self.assertEqual(rx["listaPrestazioni"]["prestazione"][0]["idPrestazione"], "555")
        self.assertEqual(body["tipo"], "R")
        self.assertEqual(body["calcoloOrari"], "ORARI_PRIMO_ORARIO")
        self.assertEqual(body["calcoloAppuntamenti"], "APP_DISP_UNO_PER_STRUTTURA")
        self.assertNotIn("livelloSfogliamentoAree", body)

    def test_build_extension_request_keeps_ids(self):
        rx = prescription_fixture()
        body = api.build_availability_request(rx, level=2147483647)
        sent = body["listaPrescrizioni"]["prescrizione"][0]
        self.assertEqual(sent["listaPrestazioni"]["prestazione"][0]["idPrestazione"], "555")
        self.assertEqual(body["tipo"], "S")
        self.assertEqual(body["livelloSfogliamentoAree"], 2147483647)
        self.assertEqual(body["calcoloOrari"], "ORARI_PRIMO_ORARIO")
        self.assertEqual(body["calcoloAppuntamenti"], "APP_DISP_UNO_PER_STRUTTURA")
        self.assertEqual(rx["listaPrestazioni"]["prestazione"][0]["idPrestazione"], "555")

    def test_parse_search_response_levels(self):
        page = api._parse_search_response(
            {
                "response": {
                    "esito": [{"tipo": "ERRORE", "codice": "127"}],
                    "listaAppuntamenti": {"appuntamento": []},
                    "sfogliamentoAree": {
                        "attuale": {"livello": 0, "descrizione": "Area A"},
                        "successiva": {"livello": 1, "descrizione": "Area B"},
                    },
                }
            }
        )
        self.assertEqual(page["appointments"], [])
        self.assertEqual((page["next_level"], page["area"], page["next_area"]), (1, "Area A", "Area B"))

        page = api._parse_search_response(
            {"response": {"listaAppuntamenti": {"appuntamento": [{"dataAppuntamento": "20300201"}]}}}
        )
        self.assertEqual(page["next_level"], None)
        self.assertEqual(len(page["appointments"]), 1)

        page = api._parse_search_response(
            {"response": {"sfogliamentoAree": {"successiva": {"livello": 2147483647, "descrizione": "ALL"}}}}
        )
        self.assertEqual(page["next_level"], 2147483647)

    def test_find_active_booking(self):
        rxs = [
            prescription_fixture([booked_appointment("20300101", "09:00")]),  # passata
            prescription_fixture([booked_appointment("20300310", "09:00", "DISDETTO")]),
            prescription_fixture([booked_appointment("20300401", "10:00")]),
            prescription_fixture([booked_appointment("20300310", "09:00")]),
        ]
        (prescription, appt), count = api.find_active_booking(rxs, today="20300201")
        self.assertEqual(count, 2)
        self.assertEqual(api.normalize_time(appt["oraAppuntamento"]), "09:00")
        self.assertEqual(appt["dataAppuntamento"], "20300310")
        self.assertEqual(api.slot_key(appt), "20300310|09:00|777777")
        self.assertIs(prescription["listaAppuntamenti"]["appuntamento"][0], appt)

        with self.assertRaises(api.PortalError):
            api.find_active_booking([prescription_fixture([booked_appointment(state_name="DISDETTO")])], today="20300201")

    def test_http_json_content_type_only_with_payload_and_short_timeout(self):
        captured = []

        class DummyResponse:
            headers = {}

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return b"{}"

        def fake_urlopen(req, timeout=None):
            captured.append((req, timeout))
            return DummyResponse()

        with patch.object(api.urllib.request, "urlopen", side_effect=fake_urlopen):
            api.http_json("http://example.invalid/get", headers={"Accept": "*/*"})
            api.http_json("http://example.invalid/post", {"a": 1}, headers={"Accept": "*/*"})
        get_req, get_timeout = captured[0]
        post_req, post_timeout = captured[1]
        self.assertEqual((get_timeout, post_timeout), (20, 20))
        self.assertIsNone(get_req.get_header("Content-type"))
        self.assertEqual(post_req.get_header("Content-type"), "application/json")

    def test_redact_is_case_insensitive(self):
        self.assertEqual(api.redact("valore AbCd1234 e abcd1234", ("AbCd1234",)), "valore *** e ***")

    def test_next_sleep_bounds(self):
        now_midday = datetime(2026, 11, 12, 15, 0)
        for _ in range(100):
            self.assertTrue(2880 <= app_main.next_sleep(now_midday, 3600) <= 4320)
        now_late = datetime(2026, 11, 12, 23, 30)
        for _ in range(100):
            self.assertTrue(1800 <= app_main.next_sleep(now_late, 3600) <= 3000)
        now_after = datetime(2026, 11, 13, 0, 46)
        for _ in range(100):
            self.assertTrue(2880 <= app_main.next_sleep(now_after, 3600) <= 4320)


class StateTests(unittest.TestCase):
    def test_state_roundtrip_corruption_and_pruning(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "notified.json"
            self.assertEqual(state.load_notified(path, today="20260201"), set())
            state.save_notified(path, {"20260201|08:30|1", "20250101|09:00|2"})
            self.assertEqual(state.load_notified(path, today="20260201"), {"20260201|08:30|1"})
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertIn("20260201|08:30|1", saved)
            self.assertIsInstance(saved["20260201|08:30|1"], str)
            path.write_text("not json", encoding="utf-8")
            self.assertEqual(state.load_notified(path, today="20260201"), set())

    def test_state_timestamps_expire_after_ttl(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "notified.json"
            now = datetime(2026, 12, 31, 12, 0)
            fresh = (now - timedelta(hours=6)).isoformat(timespec="seconds")
            expired = (now - timedelta(hours=state.NOTIFIED_TTL_HOURS + 1)).isoformat(timespec="seconds")
            path.write_text(
                json.dumps(
                    {
                        "20300101|08:30|1": fresh,
                        "20300102|09:00|2": expired,
                        "20260101|10:00|3": fresh,
                    }
                ),
                encoding="utf-8",
            )
            self.assertEqual(
                state.load_notified(path, today="20261231", now=now),
                {"20300101|08:30|1"},
            )
            # Un posto ri-notificato dopo la scadenza riceve un timestamp nuovo.
            state.save_notified(path, {"20300102|09:00|2"}, now=now)
            self.assertEqual(
                state.load_notified(path, today="20261231", now=now),
                {"20300102|09:00|2"},
            )

    def test_state_accepts_legacy_list_and_preserves_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "notified.json"
            path.write_text(json.dumps(["20300101|08:30|1", "bad"]), encoding="utf-8")
            self.assertEqual(state.load_notified(path, today="20261231"), {"20300101|08:30|1"})
            state.save_last_error(path, "errore di prova")
            self.assertEqual(state.load_last_error(path), "errore di prova")
            state.save_notified(path, {"20300102|09:00|2"})
            self.assertEqual(state.load_last_error(path), "errore di prova")
            self.assertEqual(state.load_notified(path, today="20261231"), {"20300102|09:00|2"})
            state.clear_last_error(path)
            self.assertIsNone(state.load_last_error(path))

    def test_slot_events_only_log_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.jsonl"
            now = datetime(2026, 12, 31, 9, 0)
            slot_a = {"date": "20300201", "time": "08:30"}
            slot_b = {"date": "20300305", "time": "10:00"}
            self.assertEqual(state.record_slot_events(path, {"20300201|08:30|1": slot_a}, now=now), 1)
            self.assertEqual(state.record_slot_events(path, {"20300201|08:30|1": slot_a}, now=now), 0)
            self.assertEqual(
                state.record_slot_events(
                    path, {"20300305|10:00|2": slot_b}, now=now + timedelta(minutes=5)
                ),
                2,
            )
            lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(
                [(e["event"], e["slot"]) for e in lines],
                [
                    ("appeared", "20300201|08:30|1"),
                    ("appeared", "20300305|10:00|2"),
                    ("disappeared", "20300201|08:30|1"),
                ],
            )


class FlowTests(PortalTestCase):
    def run_check(self, cfg=None, deliver=True):
        cfg = cfg or self.cfg
        calls = []

        def fake_notify(cfg_arg, appointments, current, services, report=None):
            calls.append(
                {
                    "cfg": cfg_arg,
                    "appointments": appointments,
                    "current": current,
                    "services": services,
                    "report": report,
                }
            )
            return "notifica di prova", deliver

        with patch.object(notify, "notify_new_slots", side_effect=fake_notify), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            new_slots = app_main.check_once(cfg)
        return new_slots, calls

    def test_flow_notifies_only_earlier_and_dedupes(self):
        self.stub.availability_response = {
            "response": {
                "esito": [{"tipo": "WRN"}],
                "listaAppuntamenti": {
                    "appuntamento": [
                        available_slot("20300201", "08:30", "111", "AMBULATORIO A"),
                        available_slot("20300310", "09:00", "777777", "OSPEDALE DI PROVA"),
                        available_slot("20300320", "10:00", "222", "AMBULATORIO B"),
                    ]
                },
            }
        }

        new_slots, calls = self.run_check()
        self.assertEqual([api.slot_key(a) for a in new_slots], ["20300201|08:30|111"])
        self.assertEqual(len(calls), 1)
        self.assertEqual([api.slot_key(a) for a in calls[0]["appointments"]], ["20300201|08:30|111"])
        self.assertEqual(calls[0]["current"]["date"], "10/03/2030")
        self.assertEqual(calls[0]["services"], ["VISITA CARDIOLOGICA"])

        # Richieste fatte come il portale
        req = self.stub.prescription_requests[0]
        self.assertEqual(
            req,
            {
                "query": {"numbersTeam": TS, "accessType": "3", "accessCode": NRE},
                "cf": CF,
            },
        )
        post = self.stub.availability_requests[0]
        self.assertEqual(post["cf"], CF)
        body = post["body"]
        self.assertEqual(body["tipo"], "R")
        self.assertEqual(body["calcoloOrari"], "ORARI_PRIMO_ORARIO")
        self.assertEqual(body["calcoloAppuntamenti"], "APP_DISP_UNO_PER_STRUTTURA")
        sent_rx = body["listaPrescrizioni"]["prescrizione"][0]
        self.assertIsNone(sent_rx["listaPrestazioni"]["prestazione"][0]["idPrestazione"])
        self.assertEqual(sent_rx["listaAppuntamenti"]["appuntamento"][0]["statoAppuntamento"], "PRENOTATO")

        # Stato salvato: al controllo successivo non si ripete la notifica
        self.assertEqual(state.load_notified(self.cfg.state_file, today="20260101"), {"20300201|08:30|111"})
        new_again, calls_again = self.run_check()
        self.assertEqual(new_again, [])
        self.assertEqual(calls_again, [])

        # Compare un nuovo posto in anticipo: si notifica solo quello nuovo
        self.stub.availability_response["response"]["listaAppuntamenti"]["appuntamento"].insert(
            0, available_slot("20300125", "10:00", "333", "AMBULATORIO C")
        )
        new_third, calls_third = self.run_check()
        self.assertEqual([api.slot_key(a) for a in new_third], ["20300125|10:00|333"])
        self.assertEqual(len(calls_third), 1)
        self.assertEqual(
            state.load_notified(self.cfg.state_file, today="20260101"),
            {"20300201|08:30|111", "20300125|10:00|333"},
        )

    def test_no_availability_and_only_later_availability(self):
        self.stub.availability_response = {
            "response": {
                "esito": [{"tipo": "ERRORE", "codice": "127"}],
                "listaAppuntamenti": {"appuntamento": []},
            }
        }
        new_slots, calls = self.run_check()
        self.assertEqual((new_slots, calls), ([], []))
        self.assertFalse(self.cfg.state_file.exists())

        self.stub.availability_response = {
            "response": {
                "esito": [{"tipo": "WRN"}],
                "listaAppuntamenti": {"appuntamento": [available_slot("20300401", "09:00")]},
            }
        }
        new_slots, calls = self.run_check()
        self.assertEqual((new_slots, calls), ([], []))

    def test_earliest_date_filter(self):
        self.cfg = make_cfg(self.tmp.name, earliest_date="20300215")
        self.stub.availability_response = {
            "response": {
                "listaAppuntamenti": {
                    "appuntamento": [
                        available_slot("20300201", "08:30", "111"),
                        available_slot("20300301", "08:30", "222"),
                    ]
                }
            }
        }
        new_slots, calls = self.run_check()
        self.assertEqual([api.slot_key(a) for a in new_slots], ["20300301|08:30|222"])

    @staticmethod
    def search_page(appointments, attuale=None, successiva=None):
        sf = {}
        if attuale is not None:
            sf["attuale"] = {"livello": attuale[0], "descrizione": attuale[1]}
        if successiva is not None:
            sf["successiva"] = {"livello": successiva[0], "descrizione": successiva[1]}
        return {
            "response": {
                "esito": [{"tipo": "ERRORE" if not appointments else "WRN", "codice": "127" if not appointments else ""}],
                "listaAppuntamenti": {"appuntamento": appointments},
                "sfogliamentoAree": sf,
            }
        }

    def test_extends_area_replicates_estendi_area_and_collects_all_levels(self):
        slot1 = available_slot("20300201", "08:30", "111", "AMBULATORIO A")
        slot1_bar = available_slot("20300405", "08:30", "999", "AMBULATORIO Z")
        slot2 = available_slot("20300305", "10:00", "222", "AMBULATORIO B")
        slot2_dup = available_slot("20300201", "08:30", "111", "AMBULATORIO A")  # stesso posto del livello 1
        self.stub.availability_responses = [
            self.search_page([], (0, "Empolese"), (1, "Fiorentina Sud-Est")),
            self.search_page([slot1_bar, slot1], (1, "Fiorentina Nord-Ovest"), (2147483647, "Area fittizia di ultimo livello")),
            self.search_page([slot2, slot2_dup], (2147483647, "Area fittizia di ultimo livello"), None),
        ]
        new_slots, calls = self.run_check()
        self.assertEqual(
            [api.slot_key(a) for a in new_slots],
            ["20300201|08:30|111", "20300305|10:00|222"],
        )
        self.assertEqual(len(calls), 1)
        bodies = [r["body"] for r in self.stub.availability_requests]
        self.assertEqual(len(bodies), 3)
        self.assertEqual((bodies[0]["tipo"], "livelloSfogliamentoAree" in bodies[0]), ("R", False))
        self.assertEqual((bodies[1]["tipo"], bodies[1]["livelloSfogliamentoAree"]), ("S", 1))
        self.assertEqual((bodies[2]["tipo"], bodies[2]["livelloSfogliamentoAree"]), ("S", 2147483647))
        for body in bodies[1:]:
            self.assertEqual(body["calcoloOrari"], "ORARI_PRIMO_ORARIO")
            self.assertEqual(body["calcoloAppuntamenti"], "APP_DISP_UNO_PER_STRUTTURA")
            # Senza appuntamenti nella risposta iniziale, anche le estensioni vanno
            # senza idPrestazione (gli id originali facevano tornare 0 posti).
            self.assertIsNone(
                body["listaPrescrizioni"]["prescrizione"][0]["listaPrestazioni"]["prestazione"][0]["idPrestazione"]
            )
        self.assertEqual(
            state.load_notified(self.cfg.state_file, today="20300101"),
            {"20300201|08:30|111", "20300305|10:00|222"},
        )

    def test_failed_notification_does_not_mark_slot_notified(self):
        self.stub.availability_response = {
            "response": {
                "esito": [{"tipo": "WRN"}],
                "listaAppuntamenti": {
                    "appuntamento": [available_slot("20300201", "08:30", "111")]
                },
            }
        }
        new_slots, calls = self.run_check(deliver=False)
        self.assertEqual((new_slots, len(calls)), ([], 1))
        self.assertFalse(self.cfg.state_file.exists())

        # Al giro successivo, con invio riuscito, lo slot viene notificato e salvato.
        new_slots, calls = self.run_check(deliver=True)
        self.assertEqual([api.slot_key(a) for a in new_slots], ["20300201|08:30|111"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(
            state.load_notified(self.cfg.state_file, today="20260101"),
            {"20300201|08:30|111"},
        )

    def test_extension_ids_updated_from_initial_response(self):
        # Il portale, dopo la ricerca iniziale, copia idPrestazione dagli appuntamenti restituiti.
        first_later = available_slot("20300401", "09:00", "111")
        first_later["listaPrestazioni"] = {
            "prestazione": [{"codicePrestazione": "89.01", "idPrestazione": "ID-DALLA-RISPOSTA"}]
        }
        self.stub.availability_responses = [
            self.search_page([first_later], (0, "Area A"), (1, "Area B")),
            self.search_page([], (1, "Area B"), None),
        ]
        self.run_check()
        bodies = [r["body"] for r in self.stub.availability_requests]
        self.assertEqual(len(bodies), 2)
        self.assertIsNone(bodies[0]["listaPrescrizioni"]["prescrizione"][0]["listaPrestazioni"]["prestazione"][0]["idPrestazione"])
        self.assertEqual(
            bodies[1]["listaPrescrizioni"]["prescrizione"][0]["listaPrestazioni"]["prestazione"][0]["idPrestazione"],
            "ID-DALLA-RISPOSTA",
        )

    def test_extension_ids_updated_inside_extension_loop(self):
        first_later = available_slot("20300401", "09:00", "111")
        second_later = available_slot("20300402", "09:00", "222")
        second_later["listaPrestazioni"] = {
            "prestazione": [{"codicePrestazione": "89.01", "idPrestazione": "ID-LIVELLO-1"}]
        }
        self.stub.availability_responses = [
            self.search_page([first_later], (0, "Area A"), (1, "Area B")),
            self.search_page([second_later], (1, "Area B"), (2, "Area C")),
            self.search_page([], (2, "Area C"), None),
        ]
        self.run_check()
        bodies = [r["body"] for r in self.stub.availability_requests]
        self.assertEqual(len(bodies), 3)
        self.assertEqual(
            bodies[2]["listaPrescrizioni"]["prescrizione"][0]["listaPrestazioni"]["prestazione"][0]["idPrestazione"],
            "ID-LIVELLO-1",
        )

    def test_extension_respects_limit_and_stops_on_loop_or_end(self):
        self.stub.availability_responses = [
            self.search_page([], (0, "Area A"), (1, "Area B")),
            self.search_page([], (1, "Area B"), (2147483647, "Area ALL")),
            self.search_page([], (2147483647, "Area ALL"), None),
        ]
        self.cfg = make_cfg(self.tmp.name, extend_area_levels=0)
        self.run_check()
        self.assertEqual(len(self.stub.availability_requests), 1)

        self.stub.availability_requests.clear()
        self.stub.availability_responses = [
            self.search_page([], (0, "Area A"), (1, "Area B")),
            self.search_page([], (1, "Area B"), (2147483647, "Area ALL")),
        ]
        self.cfg = make_cfg(self.tmp.name, extend_area_levels=1)
        out, err = io.StringIO(), io.StringIO()
        with patch.object(notify, "notify_new_slots"), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            app_main.check_once(self.cfg)
        self.assertEqual(len(self.stub.availability_requests), 2)
        self.assertIn("altri livelli di ricerca disponibili", out.getvalue())

        # Livello successivo uguale a quello appena chiesto: niente loop infinito.
        self.stub.availability_requests.clear()
        self.stub.availability_responses = [
            self.search_page([], (0, "Area A"), (7, "Area X")),
            self.search_page([], (7, "Area X"), (7, "Area X")),
        ]
        self.cfg = make_cfg(self.tmp.name, extend_area_levels=5)
        self.run_check()
        self.assertEqual(len(self.stub.availability_requests), 2)
        self.assertEqual(self.stub.availability_requests[1]["body"]["livelloSfogliamentoAree"], 7)

    def test_notify_every_check_sends_telegram_status(self):
        cfg = make_cfg(self.tmp.name, notify_every_check=True, telegram_bot_token="t", telegram_chat_id="c")
        with patch.object(notify, "send_status") as status:
            new_slots, calls = self.run_check(cfg)
        self.assertEqual((new_slots, calls), ([], []))
        status.assert_called_once()
        msg = status.call_args[0][1]
        self.assertIn("🔴 CUP — nessun posto", msg)
        self.assertIn("Appuntamento attuale: 10/03/2030 09:00", msg)
        self.assertIn("Trovate: 0", msg)

        # Disattivato di default: nessun messaggio di stato.
        with patch.object(notify, "send_status") as status:
            self.run_check()
        status.assert_not_called()

        # Se ci sono nuovi posti in anticipo parte l'avviso, non un doppio messaggio di stato.
        self.stub.availability_response = {
            "response": {
                "listaAppuntamenti": {
                    "appuntamento": [available_slot("20300201", "08:30", "111", "AMBULATORIO A")]
                }
            }
        }
        with patch.object(notify, "send_status") as status:
            new_slots, calls = self.run_check(cfg)
        self.assertEqual([api.slot_key(a) for a in new_slots], ["20300201|08:30|111"])
        self.assertEqual(len(calls), 1)
        status.assert_not_called()

        # Posti gia' notificati: arriva il feedback di stato.
        with patch.object(notify, "send_status") as status:
            new_slots, calls = self.run_check(cfg)
        self.assertEqual((new_slots, calls), ([], []))
        status.assert_called_once()
        msg = status.call_args[0][1]
        self.assertIn("🟢 CUP — anticipo trovato", msg)
        self.assertIn("Anticipabili (1):\n• 01/02/2030 08:30 — AMBULATORIO A, Prato (PO)", msg)
        self.assertNotIn("VIA PROVA 2", msg)

    def test_status_report_red_when_only_later_slots(self):
        later = available_slot("20300401", "11:33", "333", "BREATH TEST (PRIMO ACCESSO) NSL")
        self.stub.availability_response = {
            "response": {
                "esito": [{"tipo": "WRN"}],
                "listaAppuntamenti": {"appuntamento": [later]},
            }
        }
        cfg = make_cfg(
            self.tmp.name,
            notify_every_check=True,
            state_file=Path(self.tmp.name) / "notified_red.json",
        )
        with patch.object(notify, "send_status") as status:
            new_slots, calls = self.run_check(cfg)
        self.assertEqual((new_slots, calls), ([], []))
        status.assert_called_once()
        lines = status.call_args[0][1].splitlines()
        self.assertEqual(lines[0], "🔴 CUP — nessun anticipo")
        self.assertEqual(
            lines[2:],
            [
                "",
                "Appuntamento attuale: 10/03/2030 09:00",
                "",
                "Trovate: 1",
                "Successive (1):",
                "• 01/04/2030 11:33 — BREATH TEST (PRIMO ACCESSO) NSL, Prato (PO)",
            ],
        )

    def test_status_report_green_with_earlier_already_notified(self):
        earlier1 = available_slot("20270414", "09:15")
        earlier2 = available_slot("20270628", "14:20")
        later = available_slot("20300401", "11:33")
        self.stub.availability_response = {
            "response": {
                "esito": [{"tipo": "WRN"}],
                "listaAppuntamenti": {"appuntamento": [later, earlier2, earlier1]},
            }
        }
        cfg = make_cfg(
            self.tmp.name,
            notify_every_check=True,
            state_file=Path(self.tmp.name) / "notified_green.json",
        )
        state.save_notified(cfg.state_file, {api.slot_key(earlier1), api.slot_key(earlier2)})
        with patch.object(notify, "send_status") as status:
            new_slots, calls = self.run_check(cfg)
        self.assertEqual((new_slots, calls), ([], []))
        status.assert_called_once()
        lines = status.call_args[0][1].splitlines()
        self.assertEqual(lines[0], "🟢 CUP — anticipo trovato")
        self.assertEqual(
            lines[2:],
            [
                "",
                "Appuntamento attuale: 10/03/2030 09:00",
                "",
                "Trovate: 3",
                "Anticipabili (2):",
                "• 14/04/2027 09:15 — AMBULATORIO DI PROVA, Prato (PO)",
                "• 28/06/2027 14:20 — AMBULATORIO DI PROVA, Prato (PO)",
                "Successive (1):",
                "• 01/04/2030 11:33 — AMBULATORIO DI PROVA, Prato (PO)",
            ],
        )

    def test_error_sanitized(self):
        raw = json.dumps(
            {
                "message": f"Errore per {CF} / {TS} / {NRE}",
                "stackTrace": ["segreto stack"],
            }
        ).encode("utf-8")
        self.stub.prescriptions_status = 500
        self.stub.prescriptions_raw = raw
        with self.assertRaises(api.PortalError) as ctx:
            api.fetch_prescriptions(self.cfg)
        text = str(ctx.exception)
        self.assertIn("HTTP 500 su prescrizione", text)
        self.assertIn("***", text)
        for secret in (CF, TS, NRE, "segreto stack"):
            self.assertNotIn(secret, text)

        self.stub.prescriptions_status = 200
        self.stub.prescriptions_raw = None
        self.stub.prescriptions_response = {
            "response": None,
            "message": {"code": "999", "description": f"dato sensibile {CF}"},
        }
        with self.assertRaises(api.PortalError) as ctx:
            api.fetch_prescriptions(self.cfg)
        text = str(ctx.exception)
        self.assertIn("codice portale 999", text)
        self.assertNotIn(CF, text)
        self.assertNotIn("dato sensibile", text)

    def test_availability_error_codes(self):
        self.stub.availability_response = {
            "response": {"esito": [{"tipo": "ERRORE", "codice": "500"}], "listaAppuntamenti": None}
        }
        prescription = prescription_fixture()
        with self.assertRaises(api.PortalError) as ctx:
            api.search_availability(self.cfg, prescription)
        self.assertIn("codice 500", str(ctx.exception))

    def test_once_cli_returns_zero_without_config_file(self):
        # main() legge .env solo dalla root del progetto; qui simuliamo l'ambiente.
        fake_env = {
            "FISCAL_CODE": CF,
            "HEALTH_CARD_NUMBER": TS,
            "ELECTRONIC_PRESCRIPTION_NUMBER": NRE,
            "NOTIFY_DESKTOP": "0",
            "STATE_FILE": str(Path(self.tmp.name) / "notified.json"),
            "LOG_FILE": str(Path(self.tmp.name) / "checker.log"),
        }
        with patch.dict("os.environ", fake_env, clear=True), \
                patch.object(notify, "notify_new_slots") as mocked_notify, \
                patch.object(notify, "desktop_notify"), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            # load_env non deve sovrascrivere le variabili gia' presenti
            from cup_checker.config import load_env
            load_env()
            self.assertEqual(app_main.main(["--once"]), 0)
            self.assertFalse(mocked_notify.called)

    def test_once_error_is_deduplicated_and_cleared_on_success(self):
        state_path = Path(self.tmp.name) / "notified_error.json"
        log_path = Path(self.tmp.name) / "checker_error.log"
        fake_env = {
            "FISCAL_CODE": CF,
            "HEALTH_CARD_NUMBER": TS,
            "ELECTRONIC_PRESCRIPTION_NUMBER": NRE,
            "NOTIFY_DESKTOP": "0",
            "STATE_FILE": str(state_path),
            "LOG_FILE": str(log_path),
        }
        with patch.dict("os.environ", fake_env, clear=True), \
                patch.object(app_main, "load_env"), \
                patch.object(app_main, "check_once", side_effect=RuntimeError("portale in manutenzione")), \
                patch.object(notify, "notify_error") as mocked_error, \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(app_main.main(["--once"]), 1)
            self.assertEqual(app_main.main(["--once"]), 1)
            self.assertEqual(mocked_error.call_count, 1)
            self.assertIsNone(mocked_error.call_args[0][2])
            self.assertIn("portale in manutenzione", state.load_last_error(state_path))

            with patch.object(app_main, "check_once", return_value=[]):
                self.assertEqual(app_main.main(["--once"]), 0)
            self.assertIsNone(state.load_last_error(state_path))


class NotifyFormatTests(unittest.TestCase):
    def test_messages(self):
        details = [
            api.appointment_details(available_slot("20300201", "08:30", "111", "AMBULATORIO A")),
            api.appointment_details(available_slot("20300202", "09:00", "222", "AMBULATORIO B")),
        ]
        current = api.appointment_details(booked_appointment())
        console = notify.format_console_slots(details[:1], current, ["VISITA CARDIOLOGICA"])
        self.assertIn("Posto libero in anticipo!", console)
        self.assertIn("01/02/2030 08:30", console)
        self.assertIn("AMBULATORIO A", console)
        self.assertNotIn("<", console)

        tg = notify.format_telegram_slots(details, 0, current, ["VISITA CARDIOLOGICA"])
        self.assertIn("01/02/2030", tg)
        self.assertIn("AMBULATORIO B", tg)
        self.assertIn("Spostamento prenotazione", tg)
        tg_many = notify.format_telegram_slots(details, 5, current, [])
        self.assertIn("altri 5", tg_many)

    def test_status_report_exact_template(self):
        current = api.appointment_details(booked_appointment(day="20270929", time="11:32"))
        earlier = [
            available_slot("20270414", "09:15"),
            available_slot("20270628", "14:20"),
        ]
        later = available_slot("20271229", "11:33")
        checked_at = datetime(2026, 12, 30, 21, 27)
        msg = notify.format_status_report(
            current=current,
            available=[later, *earlier],
            earlier=earlier,
            checked_at=checked_at,
        )
        self.assertEqual(
            msg,
            "\n".join(
                [
                    "🟢 CUP — anticipo trovato",
                    "30/12/2026 21:27",
                    "",
                    "Appuntamento attuale: 29/09/2027 11:32",
                    "",
                    "Trovate: 3",
                    "Anticipabili (2):",
                    "• 14/04/2027 09:15 — AMBULATORIO DI PROVA, Prato (PO)",
                    "• 28/06/2027 14:20 — AMBULATORIO DI PROVA, Prato (PO)",
                    "Successive (1):",
                    "• 29/12/2027 11:33 — AMBULATORIO DI PROVA, Prato (PO)",
                ]
            ),
        )

        red = notify.format_status_report(
            current=current, available=[later], earlier=[], checked_at=checked_at
        )
        self.assertTrue(red.startswith("🔴 CUP — nessun anticipo\n30/12/2026 21:27\n"))
        self.assertIn(
            "Trovate: 1\nSuccessive (1):\n"
            "• 29/12/2027 11:33 — AMBULATORIO DI PROVA, Prato (PO)",
            red,
        )
        self.assertNotIn("Anticipabili", red)

        empty = notify.format_status_report(current=current, available=[], earlier=[], checked_at=checked_at)
        self.assertTrue(empty.startswith("🔴 CUP — nessun posto\n30/12/2026 21:27\n"))
        self.assertTrue(empty.endswith("Appuntamento attuale: 29/09/2027 11:32\n\nTrovate: 0"))

        # Gli orari arrivano da GitHub Actions in UTC: il report deve mostrare l'ora italiana.
        from datetime import timezone

        winter = notify.format_status_report(
            current=current,
            available=[],
            earlier=[],
            checked_at=datetime(2026, 12, 30, 21, 27, tzinfo=timezone.utc),
        )
        self.assertTrue(winter.startswith("🔴 CUP — nessun posto\n30/12/2026 22:27\n"))
        summer = notify.format_status_report(
            current=current,
            available=[],
            earlier=[],
            checked_at=datetime(2027, 7, 1, 21, 27, tzinfo=timezone.utc),
        )
        self.assertTrue(summer.startswith("🔴 CUP — nessun posto\n01/07/2027 23:27\n"))

    def test_send_telegram_redacts_token_in_error(self):
        cfg = make_cfg(tempfile.gettempdir(), telegram_bot_token="123:SECRET", telegram_chat_id="42")
        with patch.object(notify, "http_json", side_effect=RuntimeError("boom 123:SECRET")), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            ok = notify.send_telegram(cfg, "ciao")
        self.assertFalse(ok)
        self.assertNotIn("SECRET", err.getvalue())

    def test_notify_new_slots_sends_telegram_and_toast(self):
        cfg = make_cfg(tempfile.gettempdir(), telegram_bot_token="123:SECRET", telegram_chat_id="42", notify_desktop=True)
        current = api.appointment_details(booked_appointment())
        with patch.object(notify, "send_telegram", return_value=True) as tg, \
                patch.object(notify, "desktop_notify", return_value=True) as toast, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            console, delivered = notify.notify_new_slots(
                cfg, [available_slot("20300201", "08:30")], current, ["VISITA CARDIOLOGICA"]
            )
        self.assertTrue(delivered)
        self.assertIn("Posto libero in anticipo!", console)
        self.assertIn("Posto libero in anticipo!", out.getvalue())
        args, _ = tg.call_args
        tg_text = args[1]
        self.assertIn("CUP Toscana: posto libero in anticipo!", tg_text)
        self.assertIn("VISITA CARDIOLOGICA", tg_text)
        self.assertIn("01/02/2030", tg_text)
        self.assertIn("08:30", tg_text)
        self.assertIn("AMBULATORIO DI PROVA", tg_text)
        self.assertIn("VIA PROVA 2, Prato (PO)", tg_text)
        self.assertIn("0574 000000", tg_text)
        self.assertIn("Spostamento prenotazione", tg_text)
        self.assertIn("inline_keyboard", args[2])
        toast.assert_called_once()
        self.assertIn("01/02/2030 08:30", toast.call_args[0][0])

    def test_notify_new_slots_reports_all_channels_failed(self):
        cfg = make_cfg(
            tempfile.gettempdir(),
            telegram_bot_token="123:SECRET",
            telegram_chat_id="42",
            github_token="ghs_SECRET",
            github_repository="me/repo",
        )
        current = api.appointment_details(booked_appointment())
        with patch.object(notify, "send_telegram", return_value=False), \
                patch.object(notify, "create_github_issue", return_value=False), \
                patch.object(notify, "desktop_notify", return_value=False), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            _, delivered = notify.notify_new_slots(
                cfg, [available_slot("20300201", "08:30")], current, []
            )
        self.assertFalse(delivered)

    def test_github_issue_creation_can_be_disabled(self):
        cfg = make_cfg(
            tempfile.gettempdir(),
            github_token="ghs_SECRET",
            github_repository="me/repo",
            create_github_issues=False,
        )
        current = api.appointment_details(booked_appointment())
        with patch.object(notify, "create_github_issue") as gh, \
                patch.object(notify, "desktop_notify", return_value=False), \
                contextlib.redirect_stdout(io.StringIO()):
            _, delivered = notify.notify_new_slots(
                cfg, [available_slot("20300201", "08:30")], current, []
            )
        gh.assert_not_called()
        self.assertFalse(delivered)
        with patch.object(notify, "create_github_issue") as gh, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertTrue(notify.notify_test(cfg))
        gh.assert_not_called()
        self.assertIn("creazione issue disattivata", out.getvalue())

    def test_notify_error_once_uses_generic_retry(self):
        cfg = make_cfg(tempfile.gettempdir(), telegram_bot_token="t", telegram_chat_id="c")
        with patch.object(notify, "send_telegram") as tg, contextlib.redirect_stderr(io.StringIO()):
            notify.notify_error(cfg, "guasto")
            text_once = tg.call_args[0][1]
            notify.notify_error(cfg, "guasto", 30)
            text_loop = tg.call_args[0][1]
        self.assertIn("al prossimo controllo", text_once)
        self.assertNotIn("30 minuti", text_once)
        self.assertIn("30 minuti", text_loop)

    def test_github_issue_format_and_creation(self):
        details = [
            api.appointment_details(available_slot("20300201", "08:30", "111", "AMBULATORIO A")),
            api.appointment_details(available_slot("20300202", "09:00", "222", "AMBULATORIO B")),
        ]
        current = api.appointment_details(booked_appointment())
        title, body = notify.format_github_issue(details, 3, current, ["VISITA CARDIOLOGICA"])
        self.assertIn("01/02/2030", title)
        self.assertIn("08:30", title)
        self.assertIn("10/03/2030", body)
        self.assertIn("VISITA CARDIOLOGICA", body)
        self.assertIn("AMBULATORIO B", body)
        self.assertIn("Altri 3", body)
        self.assertIn("Spostamento prenotazione", body)

        cfg = make_cfg(
            tempfile.gettempdir(),
            github_token="ghs_SECRET",
            github_repository="me/repo",
        )
        with patch.object(notify, "http_json", return_value={"html_url": "https://github.com/me/repo/issues/1"}) as hj:
            self.assertTrue(notify.create_github_issue(cfg, title, body))
        args, kwargs = hj.call_args
        self.assertEqual(args[0], "https://api.github.com/repos/me/repo/issues")
        self.assertEqual(args[1], {"title": title, "body": body})
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer ghs_SECRET")
        self.assertEqual(kwargs["headers"]["Accept"], "application/vnd.github+json")

        with patch.object(notify, "http_json", side_effect=RuntimeError("boom ghs_SECRET")), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertFalse(notify.create_github_issue(cfg, title, body))
        self.assertNotIn("SECRET", err.getvalue())

    def test_send_status_escapes_and_requires_telegram(self):
        cfg = make_cfg(tempfile.gettempdir(), telegram_bot_token="t", telegram_chat_id="c")
        with patch.object(notify, "send_telegram", return_value=True) as tg:
            self.assertTrue(notify.send_status(cfg, "ciao <b> & test"))
        tg.assert_called_once()
        text = tg.call_args[0][1]
        self.assertEqual(text, "ciao &lt;b&gt; &amp; test")

        cfg_no_tg = make_cfg(tempfile.gettempdir())
        with patch.object(notify, "send_telegram") as tg:
            self.assertFalse(notify.send_status(cfg_no_tg, "ciao"))
        tg.assert_not_called()

    def test_notify_test_reports_status(self):
        cfg = make_cfg(
            tempfile.gettempdir(),
            telegram_bot_token="t",
            telegram_chat_id="c",
            github_token="g",
            github_repository="me/repo",
        )
        with patch.object(notify, "send_telegram", return_value=True) as tg, \
                patch.object(notify, "create_github_issue", return_value=True) as gh, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertTrue(notify.notify_test(cfg))
        tg.assert_called_once()
        gh.assert_called_once()
        self.assertIn("Telegram: inviato", out.getvalue())
        self.assertIn("GitHub: issue di prova creata", out.getvalue())

        with patch.object(notify, "send_telegram", return_value=False), \
                patch.object(notify, "create_github_issue", return_value=True), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertFalse(notify.notify_test(cfg))

        cfg_console_only = make_cfg(tempfile.gettempdir())
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertTrue(notify.notify_test(cfg_console_only))
        self.assertIn("Telegram: non configurato", out.getvalue())
        self.assertIn("GitHub: non configurato", out.getvalue())

    def test_notify_new_slots_creates_github_issue(self):
        cfg = make_cfg(
            tempfile.gettempdir(),
            github_token="ghs_SECRET",
            github_repository="me/repo",
        )
        current = api.appointment_details(booked_appointment())
        with patch.object(notify, "create_github_issue", return_value=True) as gh, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            _, delivered = notify.notify_new_slots(
                cfg, [available_slot("20300201", "08:30")], current, ["VISITA CARDIOLOGICA"]
            )
        self.assertTrue(delivered)
        gh.assert_called_once()
        self.assertEqual(gh.call_args[0][0], cfg)
        self.assertIn("01/02/2030", gh.call_args[0][1])
        self.assertIn("Spostamento prenotazione", gh.call_args[0][2])
        self.assertIn("GitHub: issue di notifica creata", out.getvalue())


if __name__ == "__main__":
    unittest.main()
