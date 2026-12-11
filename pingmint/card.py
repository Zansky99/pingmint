"""Shareable alert cards (SVG) + copy-ready post text.

Creators do not screenshot dashboards; they post cards. Every alert can be
turned into a 1200x675 SVG card (the X/Twitter card size) and a post of at
most 280 characters, generated locally with zero dependencies.
"""
from __future__ import annotations

import html
import time

from .engine import fmt_pct, fmt_price, short_mint


def post_text(alert: dict) -> str:
    handle = (alert.get("handle") or "").strip()
    byline = f" — via {handle}" if handle else ""
    arrow = "▲" if (alert.get("change_pct") or 0) >= 0 else "▼"
    text = (
        f"{arrow} {alert['headline']}\n"
        f"{alert['symbol']} is now {fmt_price(alert['price'])} "
        f"({fmt_pct(alert.get('change_pct'))} "
        f"{'in the last 24 hours' if alert.get('kind') == 'snapshot' else 'since my last alert ping'}).\n"
        f"Mint: {short_mint(alert['mint'])}{byline}\n"
        f"Data by CoinGecko API · Solana mainnet\n"
        f"Not financial advice."
    )
    return text[:280]


def snapshot_alert(item: dict) -> dict:
    """Build a card-ready dict from a watch item's current state."""
    price = item.get("last_price") or item.get("baseline_price") or 0
    if item.get("change_h24_pct") is not None:
        # Daily creator card: real 24h move from CoinGecko markets data.
        change = float(item["change_h24_pct"])
        baseline = price / (1 + change / 100.0) if change > -100 else price
        headline = f"{item['symbol']} — last 24 hours on Solana"
    else:
        baseline = item.get("baseline_price") or price
        change = ((price - baseline) / baseline * 100.0) if baseline else 0.0
        headline = f"Watching {item['symbol']} on Solana"
    return {
        "mint": item["mint"],
        "symbol": item["symbol"],
        "name": item.get("name") or item["symbol"],
        "kind": "snapshot",
        "headline": headline,
        "price": price,
        "baseline_price": baseline,
        "change_pct": round(change, 4),
        "created_at": int(time.time()),
        "slot": item.get("slot"),
        "handle": item.get("handle") or "",
    }


def card_svg(alert: dict) -> str:
    up = (alert.get("change_pct") or 0) >= 0
    accent = "#2ee6a8" if up else "#ff6b81"
    arrow = "▲" if up else "▼"
    when = time.strftime("%d %b %Y · %H:%M UTC", time.gmtime(alert["created_at"]))
    handle = (alert.get("handle") or "").strip()
    byline = f"Alert by {html.escape(handle)}" if handle else "Creator price alert"
    slot = f" · Solana slot {alert['slot']:,}" if alert.get("slot") else ""
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="675" viewBox="0 0 1200 675">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#0b1020"/>
      <stop offset="0.55" stop-color="#131a33"/>
      <stop offset="1" stop-color="#1b1035"/>
    </linearGradient>
    <linearGradient id="bar" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0" stop-color="#9945FF"/>
      <stop offset="1" stop-color="#14F195"/>
    </linearGradient>
  </defs>
  <rect width="1200" height="675" fill="url(#bg)"/>
  <rect width="1200" height="10" fill="url(#bar)"/>
  <circle cx="1050" cy="90" r="190" fill="{accent}" opacity="0.10"/>
  <circle cx="120" cy="620" r="150" fill="#9945FF" opacity="0.12"/>
  <text x="72" y="108" font-family="DejaVu Sans, Arial, sans-serif" font-size="30" font-weight="bold" fill="#ffffff">◎ PingMint</text>
  <text x="1128" y="108" text-anchor="end" font-family="DejaVu Sans, Arial, sans-serif" font-size="24" fill="#9aa7c7">{html.escape(byline)}</text>
  <text x="72" y="215" font-family="DejaVu Sans, Arial, sans-serif" font-size="34" fill="#c7d2fe">{html.escape(alert['name'])}</text>
  <text x="72" y="320" font-family="DejaVu Sans, Arial, sans-serif" font-size="104" font-weight="bold" fill="#ffffff">{html.escape(alert['symbol'])}</text>
  <text x="72" y="425" font-family="DejaVu Sans, Arial, sans-serif" font-size="72" font-weight="bold" fill="{accent}">{arrow} {fmt_pct(alert.get('change_pct'))}</text>
  <text x="72" y="505" font-family="DejaVu Sans, Arial, sans-serif" font-size="44" fill="#e5e9f5">Now {fmt_price(alert['price'])} <tspan fill="#9aa7c7" font-size="30">(was {fmt_price(alert.get('baseline_price'))})</tspan></text>
  <text x="72" y="580" font-family="DejaVu Sans, Arial, sans-serif" font-size="27" fill="#9aa7c7">{html.escape(alert['headline'])} · mint {short_mint(alert['mint'])}</text>
  <text x="72" y="628" font-family="DejaVu Sans, Arial, sans-serif" font-size="23" fill="#72809f">{when}{slot} · Data by CoinGecko API · Not financial advice</text>
</svg>
"""
