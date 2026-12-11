"""CoinGecko Pro API client (stdlib only).

The API key is read from the COINGECKO_API_KEY environment variable and is
only ever sent in the x-cg-pro-api-key header. It is never logged or written
to any output file.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

BASE_URL = "https://pro-api.coingecko.com/api/v3"
NETWORK = "solana"
# CoinGecko reports native SOL under the system-program address in wallet
# balances; price lookups use the wrapped-SOL mint instead.
NATIVE_SOL_ADDRESS = "11111111111111111111111111111111"
WRAPPED_SOL_MINT = "So11111111111111111111111111111111111111112"


class CoinGeckoError(RuntimeError):
    pass


class CoinGecko:
    def __init__(self, api_key: str | None = None, timeout: float = 30.0):
        self.api_key = api_key or os.environ.get("COINGECKO_API_KEY", "").strip()
        self.timeout = timeout
        if not self.api_key:
            raise CoinGeckoError(
                "COINGECKO_API_KEY is not set. Copy .env.example, add your key, "
                "and export it before running PingMint."
            )

    def _get(self, path: str) -> dict:
        url = BASE_URL + path
        last_error: Exception | None = None
        for attempt in range(3):
            request = urllib.request.Request(
                url,
                headers={
                    "x-cg-pro-api-key": self.api_key,
                    "Accept": "application/json",
                    "User-Agent": "pingmint/1.0 (+https://github.com/Zansky99/pingmint)",
                },
            )
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as resp:
                    return json.load(resp)
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", "replace")[:300]
                if exc.code in (401, 403):
                    raise CoinGeckoError(
                        f"CoinGecko rejected the API key (HTTP {exc.code}). "
                        "Check COINGECKO_API_KEY."
                    ) from exc
                if exc.code == 404:
                    raise CoinGeckoError(f"CoinGecko: not found (HTTP 404) for {path}") from exc
                last_error = CoinGeckoError(f"CoinGecko HTTP {exc.code}: {body}")
                if exc.code != 429 and exc.code < 500:
                    raise last_error from exc
            except (urllib.error.URLError, TimeoutError) as exc:
                last_error = CoinGeckoError(f"CoinGecko request failed: {exc}")
            time.sleep(1.5 * (attempt + 1))
        raise last_error or CoinGeckoError("CoinGecko request failed")

    def ping(self) -> bool:
        return bool(self._get("/ping"))

    def token_prices(self, mints: list[str]) -> dict[str, float]:
        """Batch USD prices for Solana mints.

        GET /onchain/simple/networks/solana/token_price/{addresses}
        """
        if not mints:
            return {}
        prices: dict[str, float] = {}
        # The endpoint accepts a comma-separated list; chunk defensively.
        for i in range(0, len(mints), 30):
            chunk = mints[i : i + 30]
            data = self._get(
                f"/onchain/simple/networks/{NETWORK}/token_price/{','.join(chunk)}"
            )
            raw = (
                data.get("data", {})
                .get("attributes", {})
                .get("token_prices", {})
            )
            for mint, value in raw.items():
                try:
                    if value is not None:
                        prices[mint] = float(value)
                except (TypeError, ValueError):
                    continue
        return prices

    def token_info(self, mint: str) -> dict:
        """Name/symbol/logo/socials for a mint.

        GET /onchain/networks/solana/tokens/{address}/info
        """
        data = self._get(f"/onchain/networks/{NETWORK}/tokens/{mint}/info")
        attrs = data.get("data", {}).get("attributes", {}) or {}
        return {
            "mint": mint,
            "name": attrs.get("name") or "Unknown token",
            "symbol": (attrs.get("symbol") or "?").upper(),
            "decimals": attrs.get("decimals"),
            "image_url": attrs.get("image_url"),
            "twitter_handle": attrs.get("twitter_handle"),
            "websites": attrs.get("websites") or [],
            "coingecko_coin_id": attrs.get("coingecko_coin_id"),
        }

    def token_market(self, mint: str) -> dict:
        """Price, FDV/market cap, 24h volume and reserve depth for a mint.

        GET /onchain/networks/solana/tokens/{address}
        """
        data = self._get(f"/onchain/networks/{NETWORK}/tokens/{mint}")
        attrs = data.get("data", {}).get("attributes", {}) or {}

        def num(key):
            try:
                return float(attrs[key]) if attrs.get(key) is not None else None
            except (TypeError, ValueError):
                return None

        volume = attrs.get("volume_usd") or {}
        return {
            "mint": mint,
            "name": attrs.get("name"),
            "symbol": (attrs.get("symbol") or "").upper() or None,
            "price_usd": num("price_usd"),
            "fdv_usd": num("fdv_usd"),
            "market_cap_usd": num("market_cap_usd"),
            "volume_h24_usd": float(volume["h24"]) if volume.get("h24") else None,
            "total_reserve_usd": num("total_reserve_in_usd"),
        }

    def markets(self, coin_ids: list[str]) -> dict[str, dict]:
        """24h change / volume / market cap for known CoinGecko coin ids.

        GET /coins/markets?vs_currency=usd&ids=...
        """
        ids = [c for c in dict.fromkeys(coin_ids) if c]
        if not ids:
            return {}
        rows = self._get(
            "/coins/markets?vs_currency=usd&price_change_percentage=24h&ids="
            + ",".join(ids)
        )
        out = {}
        if isinstance(rows, list):
            for row in rows:
                out[row.get("id")] = {
                    "price_usd": row.get("current_price"),
                    "change_h24_pct": row.get("price_change_percentage_24h"),
                    "volume_h24_usd": row.get("total_volume"),
                    "market_cap_usd": row.get("market_cap"),
                }
        return out

    def wallet_balances(self, wallet: str, limit: int = 12) -> list[dict]:
        """Top Solana holdings of a wallet, already priced.

        GET /onchain/wallets/{address}/balances?networks=solana
        """
        data = self._get(f"/onchain/wallets/{wallet}/balances?networks={NETWORK}")
        attrs = data.get("data", {}).get("attributes", {}) or {}
        holdings = []
        for row in attrs.get("balances") or []:
            if row.get("network") not in (None, NETWORK):
                continue
            address = row.get("address") or ""
            mint = WRAPPED_SOL_MINT if address == NATIVE_SOL_ADDRESS else address
            if not mint:
                continue

            def num(key):
                try:
                    return float(row[key]) if row.get(key) is not None else None
                except (TypeError, ValueError):
                    return None

            holdings.append(
                {
                    "mint": mint,
                    "name": row.get("name") or "Unknown token",
                    "symbol": (row.get("symbol") or "?").upper(),
                    "balance": num("balance"),
                    "price_usd": num("price_usd"),
                    "value_usd": num("value_usd"),
                    "change_h24_pct": num("h24_price_change_percentage"),
                }
            )
        holdings.sort(key=lambda h: h["value_usd"] or 0, reverse=True)
        return holdings[:limit]
