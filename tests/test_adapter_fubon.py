# -*- coding: utf-8 -*-
"""富邦投信 adapter 固定測資測試(fixture 為 2026-08-05 實抓)。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from adapters import fubon
from adapters.base import ADAPTERS

FIX = Path(__file__).parent / "fixtures" / "fubon"


class FubonTests(unittest.TestCase):
    def test_parse_assets(self):
        html_text = (FIX / "assets_00405A.html").read_text()
        data_date, holdings = fubon.parse_assets(html_text, "00405A")
        self.assertEqual(data_date, "2026-08-05")
        self.assertEqual(len(holdings), 49)
        by_code = {h.code: h for h in holdings}
        self.assertIn("2330", by_code)
        self.assertEqual(by_code["2330"].shares, 179000)
        self.assertAlmostEqual(by_code["2330"].weight, 1.4173, places=4)
        total = sum(h.weight for h in holdings)
        self.assertTrue(50 <= total <= 105, total)

    def test_parse_pcf_meta(self):
        html_text = (FIX / "pcf_00405A.html").read_text()
        meta = fubon.parse_pcf_meta(html_text)
        self.assertEqual(meta["scale"], 30372771968.0)
        self.assertEqual(meta["nav_per_unit"], 8.10)
        self.assertEqual(meta["holders"], 171105.0)
        self.assertEqual(meta["units"], 3749745000.0)

    def test_nav_comes_from_the_holdings_page(self):
        meta = fubon.parse_assets_meta((FIX / "assets_00405A.html").read_text())
        self.assertEqual((meta["scale"], meta["units"], meta["nav_per_unit"]),
                         (30372771968.0, 3749745000.0, 8.10))

    def test_registered(self):
        self.assertIn("fubon", ADAPTERS)


if __name__ == "__main__":
    unittest.main()
