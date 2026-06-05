"""Orchestrate curated watchlists + screener results → Robinhood lists.

This module is the central coordinator:
  1. Load curated lists from watchlists.yaml.
  2. Load screener definitions from screeners.yaml and resolve each via fmp/screener.
  3. Push all resolved lists to Robinhood (or just print them in dry-run mode).
"""

from __future__ import annotations

import logging
from typing import Any

from src import rh_client, screener as screener_mod
from src.config import load_screeners, load_watchlists

logger = logging.getLogger(__name__)


def build_all(
    dry_run: bool = False,
    only: list[str] | None = None,
    no_push: bool = False,
    replace: bool = False,
) -> dict[str, list[str]]:
    """Build and push all watchlists.

    Args:
        dry_run: If True, resolve tickers but do not call Robinhood.
        only:    If provided, only process lists whose names are in this list.
        no_push: If True, resolve tickers but skip Robinhood push.
        replace: If True, delete each managed list and recreate from scratch.

    Returns:
        A dict of {list_name: [resolved_tickers]}.
    """
    curated: dict[str, list[str]] = load_watchlists()
    screener_defs: dict[str, dict[str, Any]] = load_screeners()

    # Merge all sources; screener-resolved lists override curated if same name
    all_lists: dict[str, list[str]] = dict(curated)

    logger.info("Resolving %d screener(s) …", len(screener_defs))
    for screen_name, criteria in screener_defs.items():
        if only and screen_name not in only:
            continue
        try:
            tickers = screener_mod.resolve(screen_name, criteria)
            all_lists[screen_name] = tickers
        except Exception as exc:
            logger.error("Screener '%s' failed: %s — skipping.", screen_name, exc)

    # Filter by --only if requested
    if only:
        all_lists = {k: v for k, v in all_lists.items() if k in only}

    logger.info("Total lists to process: %d", len(all_lists))

    # Login once (no-op in dry-run)
    if not dry_run and not no_push:
        rh_client.login(dry_run=False)

    results: dict[str, list[str]] = {}
    for list_name, tickers in all_lists.items():
        if not tickers:
            logger.warning("'%s' resolved to 0 tickers — skipping.", list_name)
            continue

        results[list_name] = tickers

        if dry_run:
            logger.info(
                "[dry-run] '%s' → %d ticker(s): %s%s",
                list_name,
                len(tickers),
                ", ".join(tickers[:8]),
                " …" if len(tickers) > 8 else "",
            )
        elif no_push:
            logger.info(
                "[no-push] '%s' → %d ticker(s): %s%s",
                list_name,
                len(tickers),
                ", ".join(tickers[:8]),
                " …" if len(tickers) > 8 else "",
            )
        else:
            push_fn = rh_client.replace_list if replace else rh_client.push_symbols
            push_fn(list_name, tickers, dry_run=False)

    if not dry_run and not no_push:
        rh_client.logout()

    return results
