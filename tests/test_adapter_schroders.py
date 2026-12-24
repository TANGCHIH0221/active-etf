# -*- coding: utf-8 -*-
"""施羅德投信 adapter 固定測資測試(fixture 為 2026-12-24 實抓)。"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from adapters import schroders
from adapters.base import ADAPTERS, AdapterError

FIX = Path(__file__).parent / "fixtures" / "schroders" / "pcf_00419A.json"


class SchrodersTests(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads(FIX.read_text())

    def test_parse_uses_valuation_date_and_strips_venue(self):
        day, holdings, meta = schroders.parse_pcf(self.doc, "00419A")
        self.assertEqual(day, "2026-12-23")  # 標題公告日是 24.12.2026,不可取
        self.assertEqual(len(holdings), 34)
        by_code = {h.code: h for h in holdings}
        self.assertEqual((by_code["6223"].name, by_code["6223"].shares, by_code["6223"].weight),
                         ("旺矽", 2000, 2.72))
        self.assertTrue(all("." not in h.code for h in holdings))
        self.assertEqual(meta, {"scale": 218022699.0, "units": 24509000.0,
                                "nav_per_unit": 8.9, "holders": None})

    def test_changed_columns_fail_loudly(self):
        group = self.doc["fxPcfSubscriptionRedemptionSection"]["holdings"]["groups"][0]
        group["columns"].reverse()
        with self.assertRaises(AdapterError):
            schroders.parse_pcf(self.doc, "00419A")

    def test_registered(self):
        self.assertIn("schroders", ADAPTERS)


if __name__ == "__main__":
    unittest.main()
