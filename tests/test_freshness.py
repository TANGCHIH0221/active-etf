# -*- coding: utf-8 -*-
"""資料日、補缺口、交易日曆延伸、停更、官方簡稱與分類的回歸測試。"""
import datetime
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import backfill
import outputs
import quotes
import registry
import requests
import trading_calendar as tc
import update_dashboard as ud
from adapters import base, jpmorgan, nomura
from adapters.base import Holding

CAL = {"coverage_start": "2026-08-01", "coverage_end": "2026-12-31",
       "closed_dates": ["2026-12-25"], "open_dates": []}


def holding(code="2330", name="台灣積體電路製造", shares=1000):
    return Holding(code, name, shares, 60.0)


class DateTests(unittest.TestCase):
    def test_probe_starts_from_next_session_and_skips_holiday(self):
        days = [d.isoformat() for d in base.probe_days(3, datetime.date(2026, 12, 24))]
        self.assertEqual(days, ["2026-12-28", "2026-12-24", "2026-12-23"])

    def test_taipei_date_is_ahead_of_utc_overnight(self):
        utc = datetime.timezone.utc

        class Clock(datetime.datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime.datetime(2026, 12, 23, 16, 59, tzinfo=utc).astimezone(tz)
        with patch.object(base.datetime, "datetime", Clock):
            self.assertEqual(base.taipei_today().isoformat(), "2026-12-24")

    def test_nomura_dated_query_uses_publication_day(self):
        with patch.object(nomura, "_query") as q:
            nomura.fetch_on({"code": "00980A"}, "2026-12-11")
        q.assert_called_once_with("00980A", datetime.date(2026, 12, 14))

    def test_jpmorgan_nav_comes_from_next_session_file(self):
        with patch.object(jpmorgan, "_download", return_value=b"") as dl, \
                patch.object(jpmorgan, "read_xlsx", return_value={}), \
                patch.object(jpmorgan, "parse_meta_xlsx", return_value={"scale": 1}):
            jpmorgan._meta_for("ISIN", "2026-12-24")
        dl.assert_called_once_with("ISIN", "m12_pcf", "2026-12-28")

    def test_client_errors_are_not_retried(self):
        resp = requests.Response()
        resp.status_code = 403
        for status, expected in ((403, 1), (503, 3)):
            resp.status_code = status
            with patch.object(base.time, "sleep"), \
                    patch.object(requests.Session, "request", return_value=resp) as req:
                with self.assertRaises(base.AdapterError):
                    base.get("https://example.test/")
            self.assertEqual(req.call_count, expected)


class CalendarTests(unittest.TestCase):
    def rows(self):
        names = {"1160101": "開國紀念日", "1160104": "國曆新年開始交易日",
                 "1160201": "農曆春節前最後交易日", "1161011": "國慶日補假", "1160206": "農曆春節"}
        names.update({d: "農曆春節" for d in ("1160202", "1160203", "1160204", "1160205", "1160208",
                                               "1160209", "1160210", "1160301")})
        return [{"Date": d, "Name": n} for d, n in sorted(names.items())]

    def test_extends_one_year_and_keeps_open_days(self):
        cal = tc.extend_from_schedule(CAL, self.rows())
        self.assertEqual(cal["coverage_end"], "2027-12-31")
        self.assertTrue(tc.adjacent("2026-12-31", "2027-01-04", cal))
        self.assertIn("2027-02-01", tc.sessions("2027-02-01", "2027-02-11", cal))
        self.assertNotIn("2027-02-06", cal["closed_dates"])  # 週末不必列

    def test_partial_or_repeated_feed_changes_nothing(self):
        self.assertIs(tc.extend_from_schedule(CAL, self.rows()[:3]), CAL)
        cal = tc.extend_from_schedule(CAL, self.rows())
        self.assertIs(tc.extend_from_schedule(cal, self.rows()), cal)

    def test_ad_hoc_closure_needs_later_traded_day(self):
        cal = tc.close_untraded(CAL, ["2026-12-21", "2026-12-23"])
        self.assertIn("2026-12-22", cal["closed_dates"])
        self.assertEqual(cal["exceptional_closures"][0]["date"], "2026-12-22")
        self.assertIs(tc.close_untraded(CAL, ["2026-12-21", "2026-12-22"]), CAL)
        self.assertIs(tc.close_untraded(CAL, ["2026-12-01", "2026-12-22"]), CAL)

    def test_bundled_calendar_covers_2027(self):
        cal = json.loads(tc.DEFAULT_PATH.read_text())
        self.assertGreaterEqual(cal["coverage_end"], "2027-12-31")
        self.assertTrue(tc.adjacent("2026-12-24", "2026-12-28", cal))


class BackfillTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.reg = {"A": {"market": "tw", "status": "active", "adapter": "dated"},
                    "B": {"market": "tw", "status": "active", "adapter": "latest-only"}}
        for day in ("2026-12-21", "2026-12-23"):
            entry = {"status": "ok", "data_date": day, "events": [], "meta": {},
                     "holdings": outputs.holdings_to_json([holding()])}
            (self.root / (day + ".json")).write_text(json.dumps(
                {"date": day, "etfs": {"A": entry, "B": entry}}))

    def run_with(self, fetch):
        with patch.dict(base.DATED, {"dated": fetch}):
            return backfill.run(self.root, self.reg, self.root / "tries.json", lambda *_: None)

    def test_fills_only_supported_gap_as_revision(self):
        before = {p.name: p.read_bytes() for p in self.root.glob("*.json")}
        docs, tries = self.run_with(lambda etf, day: (day, [holding(shares=1100)], {}))
        self.assertEqual([(p.name, d["kind"], list(d["etfs"])) for p, d in docs],
                         [("2026-12-22-0001.json", "backfill", ["A"])])
        self.assertEqual(tries, {})
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.root.glob("*.json")})
        base_ = outputs.load_baselines(self.root, {"A": {"data_date": "2026-12-23"}}, docs)
        self.assertEqual(base_["etfs"]["A"]["data_date"], "2026-12-22")

    def test_wrong_date_is_rejected_and_attempts_stop(self):
        docs, tries = self.run_with(lambda etf, day: ("2026-12-21", [holding()], {}))
        self.assertEqual((docs, tries), ([], {"A@2026-12-22": 1}))
        (self.root / "tries.json").write_text(json.dumps({"A@2026-12-22": backfill.MAX_TRIES}))
        self.run_with(lambda *_: self.fail("已放棄的日期不應再查"))

    def test_backfill_revision_does_not_force_duplicate_snapshot(self):
        doc = json.loads((self.root / "2026-12-23.json").read_text())
        (self.root / "revisions").mkdir()
        (self.root / "revisions/2026-12-23-0001.json").write_text(json.dumps(
            {"date": "2026-12-23", "revision": 1, "kind": "backfill", "etfs": {}}))
        self.assertIsNone(outputs.snapshot_destination(self.root, doc))


class PresentationDataTests(unittest.TestCase):
    def active(self, stale_day):
        reg = {c: {"market": "tw", "status": "active", "name": c} for c in ("A", "B")}
        res = {"A": {"status": "ok", "data_date": "2026-12-23", "holdings": [holding()], "events": []},
               "B": {"status": "stale", "data_date": stale_day, "holdings": [holding(name="台積電股份")],
                     "events": []}}
        return outputs.build_active_json("2026-12-23", reg, res, {}, names={"2330": "台積電"})

    def test_long_stale_etf_is_suspended_from_totals(self):
        doc = self.active("2026-12-10")
        self.assertTrue(doc["etfs"]["B"]["suspended"])
        self.assertEqual(doc["etfs"]["B"]["lag_sessions"], 9)
        self.assertTrue(doc["etfs"]["B"]["holdings"])
        self.assertEqual(doc["stocks"]["2330"]["etf_count"], 1)

    def test_short_delay_still_counts_and_names_are_official(self):
        doc = self.active("2026-12-22")
        self.assertFalse(doc["etfs"]["B"]["suspended"])
        self.assertEqual(doc["stocks"]["2330"]["etf_count"], 2)
        self.assertEqual(doc["stocks"]["2330"]["name"], "台積電")
        self.assertEqual({e["holdings"][0]["name"] for e in doc["etfs"].values()}, {"台積電"})

    def test_premium_keeps_same_day_close_after_quotes_move_on(self):
        res = {"A": {"data_date": "2026-12-23", "meta": {"nav_per_unit": 10.0}}}
        q = quotes.QuoteMap({"A": 12.0}, {"A": "2026-12-24"})
        old = {"etfs": {"A": {"close": 10.1, "quote_date": "2026-12-23"}}}
        f = ud.build_fundamentals(res, q, previous=old)["A"]
        self.assertEqual((f["premium_pct"], f["premium_date"], f["close"]), (1.0, "2026-12-23", 12.0))
        old = {"etfs": {"A": {"close": 12.0, "quote_date": "2026-12-24", "nav": 10.0,
                              "premium_pct": 1.0, "premium_date": "2026-12-23"}}}
        self.assertEqual(ud.build_fundamentals(res, q, previous=old)["A"]["premium_pct"], 1.0)
        self.assertIsNone(ud.build_fundamentals(res, q)["A"]["premium_pct"])

    def test_official_type_beats_name_guess_but_not_holdings(self):
        markets = registry.official_markets([
            {"基金代號": "00422A", "基金類型": "國外成分證券主動式交易所交易基金(股票)"},
            {"基金代號": "00981A", "基金類型": "國外成分證券主動式交易所交易基金(股票)"}])
        reg = {"00422A": {"market": "tw"}, "00981A": {"market": "tw", "tw_weight": 97.0}}
        registry.apply_official_markets(reg, markets)
        self.assertEqual((reg["00422A"]["market"], reg["00981A"]["market"]), ("foreign", "tw"))


class HoldingCodeSafetyTests(unittest.TestCase):
    def test_markup_in_code_is_rejected_but_foreign_codes_pass(self):
        from adapters.base import AdapterError, Holding, validate_holdings
        rows = [Holding(code='BA/ LN', name='BAE', shares=1, weight=50.0),
                Holding(code='2330', name='台積電', shares=1, weight=50.0)]
        self.assertEqual([h.code for h in validate_holdings(rows, 'X')], ['BA/ LN', '2330'])
        for bad in ('"><img src=x>', "2330'", '23&30'):
            with self.assertRaises(AdapterError):
                validate_holdings([rows[0], Holding(code=bad, name='x', shares=1, weight=50.0)], 'X')


if __name__ == "__main__":
    unittest.main()
