"""Robinhood client — login, list management, idempotent symbol push.

Uses robin_stocks for authentication (handles device-approval and MFA/TOTP flows)
and direct calls to the Lists API (POST midlands/lists/ + midlands/lists/items/).

Key behaviours:
  - dry_run=True  → log all actions but make zero network calls to Robinhood.
  - Symbols are deduped against existing list contents before posting.
  - Batches are capped at CHUNK_SIZE (32) symbols per request.
  - Lists exceeding MAX_LIST_SIZE (100) symbols emit a warning and are truncated.
"""

from __future__ import annotations

import logging
import time
from typing import Any

import pyotp
import robin_stocks.robinhood as rh
from robin_stocks.robinhood.helper import request_delete, request_post
from robin_stocks.robinhood.stocks import get_instruments_by_symbols

from src.config import rh_credentials, rh_mfa_secret

logger = logging.getLogger(__name__)

CHUNK_SIZE = 32
MAX_LIST_SIZE = 100
_LISTS_URL = "https://api.robinhood.com/midlands/lists/"
_ITEMS_URL = "https://api.robinhood.com/midlands/lists/items/"
_logged_in = False


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

def login(dry_run: bool = False) -> None:
    """Log in to Robinhood. No-op if already authenticated."""
    global _logged_in
    if _logged_in:
        return

    if dry_run:
        logger.info("[dry-run] Skipping Robinhood login.")
        _logged_in = True
        return

    username, password = rh_credentials()
    mfa_secret = rh_mfa_secret()

    if mfa_secret:
        totp_code = pyotp.TOTP(mfa_secret).now()
        logger.info("Generated TOTP code for MFA.")
        rh.login(username, password, mfa_code=totp_code, store_session=True)
    else:
        rh.login(username, password, store_session=True)

    _logged_in = True
    logger.info("Logged in to Robinhood as %s", username)


def logout() -> None:
    """Log out and clear the session token."""
    global _logged_in
    if _logged_in:
        rh.logout()
        _logged_in = False


# ---------------------------------------------------------------------------
# Watchlist helpers
# ---------------------------------------------------------------------------

def _all_lists() -> list[dict[str, Any]]:
    """Return raw list metadata from the Lists API."""
    data = rh.get_all_watchlists()
    if isinstance(data, dict):
        return data.get("results") or []
    return []


def _list_id(list_name: str) -> str | None:
    """Return the list UUID for *list_name*, or None if not found."""
    for wl in _all_lists():
        if wl.get("display_name") == list_name:
            return wl.get("id")
    return None


def _get_existing_symbols(list_name: str) -> set[str]:
    """Return symbols already present in a Robinhood list."""
    try:
        data = rh.get_watchlist_by_name(list_name)
        if not isinstance(data, dict):
            return set()
        results = data.get("results") or []
        return {item["symbol"].upper() for item in results if item.get("symbol")}
    except Exception as exc:
        logger.warning("Could not fetch existing symbols for '%s': %s", list_name, exc)
        return set()


def _create_list(list_name: str) -> str:
    """Create a new Robinhood list and return its ID."""
    payload = {"display_name": list_name, "icon_emoji": "📋"}
    resp = request_post(_LISTS_URL, payload, json=True)
    if not resp or "id" not in resp:
        raise RuntimeError(f"Failed to create list '{list_name}': {resp}")
    logger.info("Created Robinhood list '%s' (id=%s)", list_name, resp["id"])
    return resp["id"]


def _ensure_list_exists(list_name: str) -> str:
    """Return list ID, creating the list if it doesn't exist."""
    list_id = _list_id(list_name)
    if list_id:
        return list_id
    logger.info("Creating new Robinhood list: '%s'", list_name)
    list_id = _create_list(list_name)
    time.sleep(0.3)
    return list_id


def _post_symbol_batch(list_id: str, symbols: list[str]) -> None:
    """Add a batch of symbols to a list in a single API call."""
    instrument_ids = get_instruments_by_symbols(symbols, info="id")
    if not instrument_ids:
        raise RuntimeError(f"No instrument IDs resolved for symbols: {symbols}")

    operations = [
        {"object_type": "instrument", "object_id": inst_id, "operation": "create"}
        for inst_id in instrument_ids
    ]
    payload = {list_id: operations}
    resp = request_post(_ITEMS_URL, payload, json=True)
    if resp is None:
        raise RuntimeError(f"Empty response posting symbols to list {list_id}")


def _delete_list(list_name: str) -> bool:
    """Delete a Robinhood list by name. Returns True if a list was deleted."""
    list_id = _list_id(list_name)
    if not list_id:
        return False
    url = f"{_LISTS_URL}{list_id}/"
    request_delete(url)
    logger.info("Deleted Robinhood list '%s' (id=%s)", list_name, list_id)
    time.sleep(0.3)
    return True


def replace_list(
    list_name: str,
    symbols: list[str],
    dry_run: bool = False,
) -> None:
    """Replace a list wholesale: delete if it exists, recreate, push all symbols."""
    symbols = [s.upper() for s in symbols if s]
    if not symbols:
        logger.info("[%s] No symbols to push.", list_name)
        return

    if dry_run:
        logger.info(
            "[dry-run] '%s' — would replace list with %d symbols: %s%s",
            list_name,
            len(symbols),
            ", ".join(symbols[:8]),
            " …" if len(symbols) > 8 else "",
        )
        return

    if _list_id(list_name):
        _delete_list(list_name)

    if len(symbols) > MAX_LIST_SIZE:
        logger.warning(
            "[%s] %d symbols exceeds %d cap — truncating.",
            list_name,
            len(symbols),
            MAX_LIST_SIZE,
        )
        symbols = symbols[:MAX_LIST_SIZE]

    list_id = _create_list(list_name)
    time.sleep(0.3)
    logger.info("[%s] Replacing with %d symbols.", list_name, len(symbols))

    for i in range(0, len(symbols), CHUNK_SIZE):
        chunk = symbols[i : i + CHUNK_SIZE]
        try:
            _post_symbol_batch(list_id, chunk)
            logger.info("[%s] Posted chunk %d–%d (%d symbols).", list_name, i, i + len(chunk), len(chunk))
        except Exception as exc:
            logger.error("[%s] Failed to post chunk %d–%d: %s", list_name, i, i + len(chunk), exc)
        time.sleep(0.3)


def push_symbols(
    list_name: str,
    symbols: list[str],
    dry_run: bool = False,
) -> None:
    """Idempotently push *symbols* to the named Robinhood watchlist."""
    if not symbols:
        logger.info("[%s] No symbols to push.", list_name)
        return

    symbols = [s.upper() for s in symbols]

    if dry_run:
        logger.info(
            "[dry-run] '%s' — would push %d symbols: %s",
            list_name,
            len(symbols),
            symbols[:10],
        )
        if len(symbols) > 10:
            logger.info("[dry-run] … and %d more.", len(symbols) - 10)
        return

    list_id = _ensure_list_exists(list_name)
    existing = _get_existing_symbols(list_name)

    new_symbols = [s for s in symbols if s not in existing]
    if not new_symbols:
        logger.info("[%s] All %d symbols already present — nothing to add.", list_name, len(symbols))
        return

    projected_total = len(existing) + len(new_symbols)
    if projected_total > MAX_LIST_SIZE:
        logger.warning(
            "[%s] Projected total %d exceeds %d-symbol cap — truncating to %d new symbols.",
            list_name,
            projected_total,
            MAX_LIST_SIZE,
            MAX_LIST_SIZE - len(existing),
        )
        new_symbols = new_symbols[: MAX_LIST_SIZE - len(existing)]

    if not new_symbols:
        logger.info("[%s] List is full — no new symbols added.", list_name)
        return

    logger.info("[%s] Adding %d new symbols (existing=%d).", list_name, len(new_symbols), len(existing))

    for i in range(0, len(new_symbols), CHUNK_SIZE):
        chunk = new_symbols[i : i + CHUNK_SIZE]
        try:
            _post_symbol_batch(list_id, chunk)
            logger.info("[%s] Posted chunk %d–%d (%d symbols).", list_name, i, i + len(chunk), len(chunk))
        except Exception as exc:
            logger.error("[%s] Failed to post chunk %d–%d: %s", list_name, i, i + len(chunk), exc)
        time.sleep(0.3)
