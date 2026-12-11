"""Offline unit tests — no API key, no network."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pingmint.card import card_svg, post_text, snapshot_alert
from pingmint.engine import Store, evaluate, fmt_pct, fmt_price, short_mint
from pingmint.render import dashboard
from pingmint.solana_rpc import is_base58_address

BONK = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"


def make_item(**overrides):
    item = {
        "mint": BONK, "symbol": "BONK", "name": "Bonk",
        "baseline_price": 0.000002, "last_price": 0.000002,
        "alert_pct": 10.0, "price_above": None, "price_below": None,
        "handle": "@creator", "cooldown_minutes": 30,
        "last_alert_at": None, "alerts_fired": 0,
    }
    item.update(overrides)
    return item


class EngineTests(unittest.TestCase):
    def test_no_alert_inside_threshold(self):
        item = make_item()
        self.assertIsNone(evaluate(item, 0.0000021, now=1000))  # +5% < 10%
        self.assertEqual(item["baseline_price"], 0.000002)

    def test_move_up_alert_rebaselines(self):
        item = make_item()
        alert = evaluate(item, 0.0000024, now=1000, slot=123)  # +20%
        self.assertIsNotNone(alert)
        self.assertEqual(alert["kind"], "move_up")
        self.assertAlmostEqual(alert["change_pct"], 20.0, places=3)
        self.assertEqual(alert["slot"], 123)
        self.assertEqual(item["baseline_price"], 0.0000024)
        self.assertEqual(item["alerts_fired"], 1)

    def test_cooldown_blocks_spam(self):
        item = make_item(last_alert_at=1000)
        # +50% but only 60s after the last ping (cooldown 30 min)
        self.assertIsNone(evaluate(item, 0.000003, now=1060))

    def test_price_above_crossing(self):
        item = make_item(baseline_price=90.0, last_price=90.0,
                         alert_pct=None, price_above=100.0, symbol="SOL")
        alert = evaluate(item, 101.0, now=1000)
        self.assertEqual(alert["kind"], "above")
        # Already above: no repeat ping on the next check.
        self.assertIsNone(evaluate(item, 102.0, now=5000))

    def test_price_below_crossing(self):
        item = make_item(baseline_price=1.0, alert_pct=None, price_below=0.9)
        alert = evaluate(item, 0.85, now=1000)
        self.assertEqual(alert["kind"], "below")

    def test_first_price_sets_baseline(self):
        item = make_item(baseline_price=None)
        self.assertIsNone(evaluate(item, 1.23, now=1000))
        self.assertEqual(item["baseline_price"], 1.23)


class FormatTests(unittest.TestCase):
    def test_fmt_price_scales(self):
        self.assertEqual(fmt_price(1234.5), "$1,234.50")
        self.assertEqual(fmt_price(57.8583), "$57.8583")
        self.assertEqual(fmt_price(0.00000186), "$0.00000186")
        self.assertEqual(fmt_price(None), "n/a")

    def test_fmt_pct_and_short_mint(self):
        self.assertEqual(fmt_pct(5.2), "+5.20%")
        self.assertEqual(fmt_pct(-3.0), "-3.00%")
        self.assertEqual(short_mint(BONK), "DezX…B263")


class CardTests(unittest.TestCase):
    def test_post_text_fits_280_and_attributes(self):
        item = make_item()
        alert = evaluate(item, 0.0000024, now=1000)
        text = post_text(alert)
        self.assertLessEqual(len(text), 280)
        self.assertIn("CoinGecko", text)
        self.assertIn("@creator", text)
        self.assertIn("Not financial advice", text)

    def test_card_svg_is_1200x675(self):
        svg = card_svg(snapshot_alert(make_item()))
        self.assertIn('width="1200"', svg)
        self.assertIn('height="675"', svg)
        self.assertIn("BONK", svg)
        self.assertIn("Data by CoinGecko API", svg)


class StoreAndRenderTests(unittest.TestCase):
    def test_store_roundtrip_and_dashboard(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "data.json")
            store.add(make_item())
            alert = evaluate(store.data["watchlist"][0], 0.0000024, now=1000)
            store.add_alert(alert)
            reloaded = Store(Path(tmp) / "data.json")
            self.assertEqual(len(reloaded.data["watchlist"]), 1)
            self.assertEqual(len(reloaded.data["alerts"]), 1)
            page = dashboard(reloaded, slot=42)
            self.assertIn("PingMint", page)
            self.assertIn("BONK", page)
            self.assertIn("CoinGecko API", page)
            self.assertTrue(reloaded.remove(BONK))
            self.assertFalse(reloaded.remove(BONK))

    def test_base58_validation(self):
        self.assertTrue(is_base58_address(BONK))
        self.assertFalse(is_base58_address("not an address!"))
        self.assertFalse(is_base58_address("0OIl" * 10))  # non-base58 chars
        self.assertFalse(is_base58_address(""))


if __name__ == "__main__":
    unittest.main()
