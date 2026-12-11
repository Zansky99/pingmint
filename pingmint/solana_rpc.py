"""Solana mainnet JSON-RPC helpers (stdlib only).

PingMint uses Solana itself — not just price data about Solana — to make
sure a pasted address really is an SPL token mint before it goes on a
watchlist, and to stamp every alert with the chain slot it was checked at.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request

DEFAULT_RPC_URL = "https://api.mainnet-beta.solana.com"
TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022_PROGRAM = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
_BASE58_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")


def is_base58_address(value: str) -> bool:
    return bool(_BASE58_RE.match((value or "").strip()))


class SolanaRPC:
    def __init__(self, url: str | None = None, timeout: float = 20.0):
        self.url = url or os.environ.get("SOLANA_RPC_URL") or DEFAULT_RPC_URL
        self.timeout = timeout

    def _call(self, method: str, params: list) -> dict:
        body = json.dumps(
            {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        ).encode()
        request = urllib.request.Request(
            self.url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "User-Agent": "pingmint/1.0",
            },
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as resp:
            payload = json.load(resp)
        if payload.get("error"):
            raise RuntimeError(f"Solana RPC {method} error: {payload['error']}")
        return payload.get("result") or {}

    def verify_mint(self, mint: str) -> dict:
        """Confirm `mint` is a real SPL / Token-2022 mint account on mainnet.

        Returns decimals, supply, and whether mint/freeze authority is still
        held (a plain-language safety signal creators actually ask about).
        Raises ValueError with a human-readable message otherwise.
        """
        if not is_base58_address(mint):
            raise ValueError(
                "That does not look like a Solana address. Paste the token's "
                "mint address (32–44 base58 characters)."
            )
        result = self._call(
            "getAccountInfo", [mint, {"encoding": "jsonParsed"}]
        )
        value = result.get("value")
        if not value:
            raise ValueError(
                "No account found at that address on Solana mainnet. "
                "Check the mint address and try again."
            )
        owner = value.get("owner")
        raw_data = value.get("data")
        # jsonParsed gives a dict for known programs; anything else comes
        # back as [base64, "base64"] — definitely not a parsed mint.
        parsed = raw_data.get("parsed") or {} if isinstance(raw_data, dict) else {}
        if owner not in (TOKEN_PROGRAM, TOKEN_2022_PROGRAM) or parsed.get("type") != "mint":
            raise ValueError(
                "That address exists on Solana but is not a token mint "
                "(it may be a wallet or a pool). Paste the token's mint address."
            )
        info = parsed.get("info") or {}
        decimals = info.get("decimals")
        supply_raw = info.get("supply")
        supply = None
        if supply_raw is not None and decimals is not None:
            try:
                supply = int(supply_raw) / (10 ** int(decimals))
            except (TypeError, ValueError):
                supply = None
        return {
            "mint": mint,
            "program": "Token-2022" if owner == TOKEN_2022_PROGRAM else "SPL Token",
            "decimals": decimals,
            "supply": supply,
            "mint_authority_active": info.get("mintAuthority") is not None,
            "freeze_authority_active": info.get("freezeAuthority") is not None,
            "slot": (result.get("context") or {}).get("slot"),
        }

    def current_slot(self) -> int | None:
        try:
            result = self._call("getSlot", [])
            return int(result) if isinstance(result, int) else None
        except Exception:
            return None
