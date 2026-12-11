"""Watchlist store + alert engine.

A watch item is one token a creator cares about, with plain-language rules:

- ``alert_pct``   ping me if it moves this many percent from the last ping
- ``price_above`` ping me if it crosses above this USD price
- ``price_below`` ping me if it crosses below this USD price

After a move alert fires, the baseline resets to the alert price, so a token
that keeps running pings again on the *next* leg instead of spamming every
check. A per-token cooldown adds a second layer of spam protection.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path

DEFAULT_STORE = os.environ.get("PINGMINT_STORE", "pingmint-data.json")

SEED_TOKENS = [
    # mint, symbol, name, default move threshold %
    ("So11111111111111111111111111111111111111112", "SOL", "Wrapped SOL", 5.0),
    ("EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", "USDC", "USD Coin", 1.0),
    ("DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263", "BONK", "Bonk", 10.0),
    ("JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN", "JUP", "Jupiter", 8.0),
]


def fmt_price(price: float | None) -> str:
    if price is None:
        return "n/a"
    if price >= 1000:
        return f"${price:,.2f}"
    if price >= 1:
        return f"${price:,.4f}".rstrip("0").rstrip(".")
    if price >= 0.01:
        return f"${price:.4f}"
    if price >= 0.0001:
        return f"${price:.6f}"
    # Memecoin territory: keep significant digits readable, e.g. $0.00000186
    return f"${price:.8f}".rstrip("0")


def fmt_pct(pct: float | None) -> str:
    if pct is None:
        return "n/a"
    sign = "+" if pct > 0 else ""
    return f"{sign}{pct:.2f}%"


def short_mint(mint: str) -> str:
    return f"{mint[:4]}…{mint[-4:]}" if len(mint) > 10 else mint


class Store:
    """JSON file store: watchlist + alert history. Human-readable on purpose."""

    def __init__(self, path: str | Path = DEFAULT_STORE):
        self.path = Path(path)
        self.data = {"watchlist": [], "alerts": []}
        if self.path.exists():
            try:
                loaded = json.loads(self.path.read_text())
                if isinstance(loaded, dict):
                    self.data["watchlist"] = loaded.get("watchlist") or []
                    self.data["alerts"] = loaded.get("alerts") or []
            except (ValueError, OSError):
                pass

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2))
        tmp.replace(self.path)

    # -- watchlist ---------------------------------------------------------
    def get(self, mint: str) -> dict | None:
        for item in self.data["watchlist"]:
            if item["mint"] == mint:
                return item
        return None

    def add(self, item: dict) -> dict:
        existing = self.get(item["mint"])
        if existing:
            existing.update({k: v for k, v in item.items() if v is not None})
            self.save()
            return existing
        item.setdefault("id", uuid.uuid4().hex[:8])
        item.setdefault("created_at", int(time.time()))
        item.setdefault("alerts_fired", 0)
        item.setdefault("cooldown_minutes", 30)
        item.setdefault("last_alert_at", None)
        item.setdefault("last_price", item.get("baseline_price"))
        item.setdefault("last_checked_at", None)
        self.data["watchlist"].append(item)
        self.save()
        return item

    def remove(self, mint: str) -> bool:
        before = len(self.data["watchlist"])
        self.data["watchlist"] = [
            i for i in self.data["watchlist"] if i["mint"] != mint
        ]
        if len(self.data["watchlist"]) != before:
            self.save()
            return True
        return False

    def add_alert(self, alert: dict) -> dict:
        self.data["alerts"].insert(0, alert)
        self.data["alerts"] = self.data["alerts"][:200]
        self.save()
        return alert


def evaluate(item: dict, price: float, now: int | None = None,
             slot: int | None = None) -> dict | None:
    """Pure alert decision for one watch item at one price.

    Mutates the item's last_price/baseline the way the live checker does, and
    returns an alert dict when a rule fires (else None).
    """
    now = int(time.time()) if now is None else now
    baseline = item.get("baseline_price")
    item["last_price"] = price
    item["last_checked_at"] = now
    if baseline is None or baseline <= 0:
        item["baseline_price"] = price
        return None

    change_pct = (price - baseline) / baseline * 100.0
    kind = None
    headline = None
    above = item.get("price_above")
    below = item.get("price_below")
    alert_pct = item.get("alert_pct")

    if above and price >= above and baseline < above:
        kind = "above"
        headline = f"{item['symbol']} crossed above {fmt_price(above)}"
    elif below and price <= below and baseline > below:
        kind = "below"
        headline = f"{item['symbol']} dropped below {fmt_price(below)}"
    elif alert_pct and abs(change_pct) >= alert_pct:
        kind = "move_up" if change_pct > 0 else "move_down"
        direction = "up" if change_pct > 0 else "down"
        headline = f"{item['symbol']} moved {direction} {fmt_pct(change_pct)}"

    if not kind:
        return None

    last_alert = item.get("last_alert_at")
    cooldown = (item.get("cooldown_minutes") or 0) * 60
    if last_alert and now - last_alert < cooldown:
        return None  # still cooling down; baseline stays put

    alert = {
        "id": uuid.uuid4().hex[:8],
        "mint": item["mint"],
        "symbol": item["symbol"],
        "name": item.get("name") or item["symbol"],
        "kind": kind,
        "headline": headline,
        "price": price,
        "baseline_price": baseline,
        "change_pct": round(change_pct, 4),
        "created_at": now,
        "slot": slot,
        "handle": item.get("handle") or "",
    }
    # Re-baseline so the next ping needs a fresh move from here.
    item["baseline_price"] = price
    item["last_alert_at"] = now
    item["alerts_fired"] = (item.get("alerts_fired") or 0) + 1
    return alert
