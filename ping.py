#!/usr/bin/env python3
"""PingMint — Solana creator price alerts.

Watch the Solana tokens you post about, get pinged when they move, and
share a ready-made card + post. Prices and token data come from the
CoinGecko API; mint verification and alert slot stamps come from Solana
mainnet RPC. Python 3.10+ standard library only — zero dependencies.

Examples:
    export COINGECKO_API_KEY=...        # never commit this
    python3 ping.py seed                # starter watchlist (SOL/USDC/BONK/JUP)
    python3 ping.py serve               # dashboard at http://127.0.0.1:8790/
    python3 ping.py add <MINT> --pct 10 --handle @you
    python3 ping.py import-wallet <WALLET>
    python3 ping.py check               # one price check, prints any alerts
    python3 ping.py watch --interval 300  # keep checking every 5 minutes
    python3 ping.py card <MINT> -o card.svg
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pingmint.card import card_svg, post_text, snapshot_alert
from pingmint.coingecko import CoinGecko, CoinGeckoError
from pingmint.engine import SEED_TOKENS, Store, evaluate, fmt_pct, fmt_price
from pingmint.render import dashboard
from pingmint.solana_rpc import SolanaRPC, is_base58_address


def make_clients():
    return CoinGecko(), SolanaRPC()


def build_item(cg: CoinGecko, rpc: SolanaRPC, mint: str, alert_pct=None,
               price_above=None, price_below=None, handle="",
               known: dict | None = None) -> dict:
    """Verify the mint on Solana, then enrich it with CoinGecko data."""
    mint = mint.strip()
    verified = rpc.verify_mint(mint)  # raises ValueError with a friendly msg
    info = {}
    try:
        info = cg.token_info(mint)
    except CoinGeckoError:
        info = {}
    price = (known or {}).get("price_usd")
    if price is None:
        price = cg.token_prices([mint]).get(mint)
    if price is None:
        raise ValueError(
            "That mint is real, but CoinGecko has no USD price for it yet "
            "(no liquid pool). Try a token that trades on a Solana DEX."
        )
    return {
        "mint": mint,
        "symbol": (known or {}).get("symbol") or info.get("symbol") or "?",
        "name": (known or {}).get("name") or info.get("name") or "Unknown token",
        "image_url": info.get("image_url"),
        "alert_pct": alert_pct,
        "price_above": price_above,
        "price_below": price_below,
        "handle": handle or "",
        "baseline_price": price,
        "last_price": price,
        "last_checked_at": int(time.time()),
        "program": verified["program"],
        "decimals": verified["decimals"],
        "mint_authority_active": verified["mint_authority_active"],
        "freeze_authority_active": verified["freeze_authority_active"],
        "slot": verified.get("slot"),
        "coingecko_coin_id": info.get("coingecko_coin_id"),
        "change_h24_pct": None,
    }


def run_check(store: Store, cg: CoinGecko, rpc: SolanaRPC) -> list[dict]:
    items = store.data["watchlist"]
    if not items:
        return []
    prices = cg.token_prices([i["mint"] for i in items])
    try:
        market = cg.markets([i.get("coingecko_coin_id") for i in items])
    except CoinGeckoError:
        market = {}
    for item in items:
        row = market.get(item.get("coingecko_coin_id")) or {}
        if row.get("change_h24_pct") is not None:
            item["change_h24_pct"] = row["change_h24_pct"]
            item["volume_h24_usd"] = row.get("volume_h24_usd")
    slot = rpc.current_slot()
    fired = []
    for item in items:
        price = prices.get(item["mint"])
        if price is None:
            continue
        alert = evaluate(item, price, slot=slot)
        if alert:
            alert["post"] = post_text(alert)
            store.add_alert(alert)
            fired.append(alert)
    store.save()
    return fired


def notify_webhook(alerts: list[dict]) -> None:
    """Optional: POST each alert as JSON to ALERT_WEBHOOK_URL.

    Works with Discord/Slack incoming webhooks ({"content"/"text"}) and any
    generic endpoint that accepts JSON. Off unless the env var is set.
    """
    url = os.environ.get("ALERT_WEBHOOK_URL", "").strip()
    if not url:
        return
    for alert in alerts:
        payload = {
            "content": alert["post"],
            "text": alert["post"],
            "alert": {k: v for k, v in alert.items() if k != "post"},
        }
        request = urllib.request.Request(
            url,
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json",
                     "User-Agent": "pingmint/1.0"},
        )
        try:
            urllib.request.urlopen(request, timeout=15).read()
        except Exception as exc:  # webhook failure must not kill the watcher
            print(f"  (webhook failed: {exc})", file=sys.stderr)


def print_alert(alert: dict) -> None:
    print(f"\n🔔 {alert['headline']} — now {fmt_price(alert['price'])} "
          f"({fmt_pct(alert.get('change_pct'))})")
    print(alert.get("post") or post_text(alert))


# --------------------------------------------------------------------------
# CLI commands
# --------------------------------------------------------------------------

def cmd_seed(args) -> int:
    store, (cg, rpc) = Store(args.store), make_clients()
    for mint, symbol, name, pct in SEED_TOKENS:
        if store.get(mint):
            print(f"  already watching {symbol}")
            continue
        item = build_item(cg, rpc, mint, alert_pct=pct,
                          known={"symbol": symbol, "name": name})
        store.add(item)
        print(f"  👀 {symbol} at {fmt_price(item['baseline_price'])} "
              f"(ping on ±{pct:g}%)")
    print("Seeded. Run `python3 ping.py serve` or `python3 ping.py check`.")
    return 0


def cmd_add(args) -> int:
    store, (cg, rpc) = Store(args.store), make_clients()
    item = build_item(cg, rpc, args.mint, alert_pct=args.pct,
                      price_above=args.above, price_below=args.below,
                      handle=args.handle or "")
    store.add(item)
    print(f"👀 Watching {item['symbol']} ({item['name']}) at "
          f"{fmt_price(item['baseline_price'])} — {item['program']} mint "
          f"verified on Solana mainnet.")
    return 0


def cmd_import_wallet(args) -> int:
    if not is_base58_address(args.wallet):
        raise ValueError("That does not look like a Solana wallet address.")
    store, (cg, rpc) = Store(args.store), make_clients()
    holdings = cg.wallet_balances(args.wallet, limit=args.limit)
    added = []
    for holding in holdings:
        if store.get(holding["mint"]) or not holding.get("price_usd"):
            continue
        try:
            item = build_item(cg, rpc, holding["mint"], alert_pct=args.pct,
                              known=holding)
        except ValueError as exc:
            print(f"  skipped {holding['symbol']}: {exc}")
            continue
        store.add(item)
        added.append(item)
        print(f"  👀 {item['symbol']} {fmt_price(item['baseline_price'])} "
              f"(holding ≈ ${holding['value_usd']:,.2f})"
              if holding.get("value_usd") else f"  👀 {item['symbol']}")
    print(f"Imported {len(added)} token(s) from wallet "
          f"{args.wallet[:4]}…{args.wallet[-4:]} (read-only, no signing).")
    return 0


def cmd_list(args) -> int:
    store = Store(args.store)
    if not store.data["watchlist"]:
        print("Watchlist is empty. Try `python3 ping.py seed`.")
        return 0
    for item in store.data["watchlist"]:
        print(f"{item['symbol']:<8} {fmt_price(item.get('last_price')):>14}  "
              f"±{item.get('alert_pct') or '—'}%  {item['mint']}")
    return 0


def cmd_check(args) -> int:
    store, (cg, rpc) = Store(args.store), make_clients()
    fired = run_check(store, cg, rpc)
    notify_webhook(fired)
    for alert in fired:
        print_alert(alert)
    if not fired:
        print(f"Checked {len(store.data['watchlist'])} token(s) — no alerts. "
              "Prices by CoinGecko API.")
    return 0


def cmd_watch(args) -> int:
    store, (cg, rpc) = Store(args.store), make_clients()
    print(f"Watching {len(store.data['watchlist'])} token(s) every "
          f"{args.interval}s. Ctrl-C to stop.")
    try:
        while True:
            fired = run_check(store, cg, rpc)
            notify_webhook(fired)
            stamp = time.strftime("%H:%M:%S")
            if fired:
                for alert in fired:
                    print_alert(alert)
            else:
                print(f"[{stamp}] checked — no alerts")
            if args.once:
                break
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\nStopped.")
    return 0


def cmd_card(args) -> int:
    store = Store(args.store)
    item = store.get(args.mint.strip())
    if not item:
        raise ValueError("That mint is not on the watchlist. Add it first.")
    alert = next((a for a in store.data["alerts"]
                  if a["mint"] == item["mint"]), None) or snapshot_alert(item)
    svg = card_svg(alert)
    if args.output:
        Path(args.output).write_text(svg)
        print(f"Wrote share card to {args.output}")
        print(post_text(alert))
    else:
        print(svg)
    return 0


# --------------------------------------------------------------------------
# Web server
# --------------------------------------------------------------------------

def make_handler(store_path: str):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # keep the console friendly
            pass

        def _send(self, code, body, content_type="application/json"):
            data = body.encode() if isinstance(body, str) else body
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _json_body(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if not length:
                return {}
            try:
                return json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                return {}

        def do_GET(self):
            parsed = urlparse(self.path)
            store = Store(store_path)
            if parsed.path == "/":
                slot = None
                try:
                    slot = SolanaRPC().current_slot()
                except Exception:
                    pass
                return self._send(200, dashboard(store, slot=slot),
                                  "text/html; charset=utf-8")
            if parsed.path == "/api/state":
                return self._send(200, json.dumps(store.data))
            if parsed.path.startswith("/card/") and parsed.path.endswith(".svg"):
                mint = parsed.path[len("/card/"):-len(".svg")]
                item = store.get(mint)
                if not item:
                    return self._send(404, json.dumps({"error": "not watched"}))
                alert_id = (parse_qs(parsed.query).get("alert") or [None])[0]
                alert = next(
                    (a for a in store.data["alerts"]
                     if a["mint"] == mint and (not alert_id or a["id"] == alert_id)),
                    None,
                ) or snapshot_alert(item)
                return self._send(200, card_svg(alert), "image/svg+xml")
            return self._send(404, json.dumps({"error": "not found"}))

        def do_POST(self):
            parsed = urlparse(self.path)
            body = self._json_body()
            store = Store(store_path)
            try:
                cg, rpc = make_clients()
                if parsed.path == "/api/check":
                    fired = run_check(store, cg, rpc)
                    notify_webhook(fired)
                    return self._send(200, json.dumps(
                        {"checked": len(store.data["watchlist"]),
                         "alerts": fired}))
                if parsed.path == "/api/watch":
                    pct = body.get("alert_pct")
                    item = build_item(
                        cg, rpc, str(body.get("mint") or ""),
                        alert_pct=float(pct) if pct else None,
                        price_above=body.get("price_above"),
                        price_below=body.get("price_below"),
                        handle=str(body.get("handle") or ""),
                    )
                    store.add(item)
                    return self._send(200, json.dumps({"item": item}))
                if parsed.path == "/api/wallet":
                    wallet = str(body.get("wallet") or "").strip()
                    if not is_base58_address(wallet):
                        raise ValueError(
                            "That does not look like a Solana wallet address.")
                    added = []
                    for holding in cg.wallet_balances(wallet, limit=8):
                        if store.get(holding["mint"]) or not holding.get("price_usd"):
                            continue
                        try:
                            item = build_item(cg, rpc, holding["mint"],
                                              alert_pct=5.0, known=holding)
                        except ValueError:
                            continue
                        store.add(item)
                        added.append(item["symbol"])
                    return self._send(200, json.dumps({"added": added}))
                if parsed.path == "/api/remove":
                    removed = store.remove(str(body.get("mint") or ""))
                    return self._send(200, json.dumps({"removed": removed}))
                return self._send(404, json.dumps({"error": "not found"}))
            except (ValueError, CoinGeckoError) as exc:
                return self._send(400, json.dumps({"error": str(exc)}))
            except Exception as exc:  # never leak a stack trace to the browser
                return self._send(500, json.dumps(
                    {"error": f"Something went wrong: {exc}"}))

    return Handler


def cmd_serve(args) -> int:
    # Fail fast with a clear message if the key is missing.
    CoinGecko()
    server = ThreadingHTTPServer((args.host, args.port),
                                 make_handler(args.store))
    print(f"◎ PingMint dashboard: http://{args.host}:{args.port}/  (Ctrl-C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="ping.py", description="PingMint — Solana creator price alerts")
    parser.add_argument("--store", default=os.environ.get(
        "PINGMINT_STORE", "pingmint-data.json"),
        help="watchlist JSON file (default: pingmint-data.json)")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("seed", help="add a starter watchlist (SOL/USDC/BONK/JUP)")
    p = sub.add_parser("add", help="watch a token by mint address")
    p.add_argument("mint")
    p.add_argument("--pct", type=float, default=5.0,
                   help="ping on a move of this many %% (default 5)")
    p.add_argument("--above", type=float, help="ping above this USD price")
    p.add_argument("--below", type=float, help="ping below this USD price")
    p.add_argument("--handle", help="your @handle, shown on share cards")
    p = sub.add_parser("import-wallet",
                       help="watch a wallet's biggest holdings (read-only)")
    p.add_argument("wallet")
    p.add_argument("--limit", type=int, default=8)
    p.add_argument("--pct", type=float, default=5.0)
    sub.add_parser("list", help="show the watchlist")
    sub.add_parser("check", help="check prices once and print any alerts")
    p = sub.add_parser("watch", help="keep checking on an interval")
    p.add_argument("--interval", type=int, default=300)
    p.add_argument("--once", action="store_true")
    p = sub.add_parser("card", help="write a shareable SVG card for a mint")
    p.add_argument("mint")
    p.add_argument("-o", "--output")
    p = sub.add_parser("serve", help="run the dashboard web server")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8790)

    args = parser.parse_args(argv)
    handlers = {
        "seed": cmd_seed, "add": cmd_add, "import-wallet": cmd_import_wallet,
        "list": cmd_list, "check": cmd_check, "watch": cmd_watch,
        "card": cmd_card, "serve": cmd_serve,
    }
    try:
        return handlers[args.command](args)
    except (ValueError, CoinGeckoError) as exc:
        print(f"⚠️  {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
