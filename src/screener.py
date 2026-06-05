"""Resolve a screener definition (from screeners.yaml) into a deduped ticker list.

Tries FMP stock-screener first; falls back to yfinance when FMP is unavailable
(403 / missing key / network error).

Post-filters applied after screening:
  min_yield / max_yield   – dividend yield fraction (0.04 = 4 %)
  min_pe / max_pe         – trailing P/E ratio
  min_roe                 – return on equity fraction (legacy; prefer minRoe)

Per-screener sorting:
  sort_by   – Yahoo sortField name, e.g. "fiftytwowkpercentchange"
  sort_asc  – bool (default false); passed straight through to yf_screener
"""

from __future__ import annotations

import logging
from typing import Any

import requests

from src import fmp, yf_screener

logger = logging.getLogger(__name__)

_POST_FILTER_KEYS = {"min_pe", "max_pe", "min_yield", "max_yield", "min_roe"}


def _needs_ratios(criteria: dict[str, Any]) -> bool:
    return bool(_POST_FILTER_KEYS & criteria.keys())


def _run_screen(name: str, criteria: dict[str, Any]) -> list[dict[str, Any]]:
    """Try FMP screener; fall back to yfinance on access errors."""
    try:
        logger.info("[%s] Running FMP screener …", name)
        return fmp.screen(criteria)
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code in (401, 403):
            logger.warning(
                "[%s] FMP screener unavailable (%s) — falling back to yfinance.",
                name,
                exc.response.status_code,
            )
        else:
            logger.warning("[%s] FMP screener failed (%s) — falling back to yfinance.", name, exc)
    except (EnvironmentError, RuntimeError) as exc:
        logger.warning("[%s] FMP screener failed (%s) — falling back to yfinance.", name, exc)

    logger.info("[%s] Running yfinance screener …", name)
    return yf_screener.screen(criteria)


def resolve(name: str, criteria: dict[str, Any]) -> list[str]:
    """Return a list of tickers satisfying *criteria*.

    Steps:
      1. Call FMP screener; fall back to yfinance if unavailable.
      2. yfinance honours sort_by/sort_asc and applies growth/momentum/quality
         filters natively.  FMP results fall back to market-cap order.
      3. If legacy post-filters exist (min_pe/max_pe/min_yield/max_yield/
         min_roe), apply them via the ratios endpoint.
      4. Dedupe, uppercase, truncate to ``limit`` (default 50).
    """
    limit: int = int(criteria.get("limit", 50))
    rows = _run_screen(name, criteria)

    if not rows:
        logger.warning("[%s] Screener returned 0 results", name)
        return []

    tickers: list[str] = [
        row["symbol"].upper()
        for row in rows
        if row.get("symbol")
    ]

    # Apply legacy post-filters when criteria require ratios not handled by
    # the yfinance query itself (only relevant for FMP paths or old configs).
    if _needs_ratios(criteria):
        tickers = _apply_post_filters(name, tickers, criteria, rows)

    seen: set[str] = set()
    deduped: list[str] = []
    for t in tickers:
        if t not in seen:
            seen.add(t)
            deduped.append(t)

    if len(deduped) > limit:
        logger.info("[%s] Truncating from %d → %d results", name, len(deduped), limit)
        deduped = deduped[:limit]

    logger.info("[%s] Resolved %d tickers", name, len(deduped))
    return deduped


def _apply_post_filters(
    name: str,
    tickers: list[str],
    criteria: dict[str, Any],
    rows: list[dict[str, Any]] | None = None,
) -> list[str]:
    """Filter tickers by post-filter criteria using row data or FMP ratios."""
    min_pe: float | None = criteria.get("min_pe")
    max_pe: float | None = criteria.get("max_pe")
    min_yield: float | None = criteria.get("min_yield")
    max_yield: float | None = criteria.get("max_yield")
    min_roe: float | None = criteria.get("min_roe")

    # Build ratio lookup from screener rows first (works for yfinance fallback)
    row_ratios: dict[str, dict[str, Any]] = {}
    if rows:
        for row in rows:
            sym = row.get("symbol", "").upper()
            if sym:
                row_ratios[sym] = row

    # Try FMP ratios for any missing fields; ignore failures
    fmp_ratios: dict[str, dict[str, Any]] = {}
    try:
        logger.info("[%s] Fetching FMP ratios for %d tickers …", name, len(tickers))
        fmp_ratios = fmp.get_ratios(tickers)
    except Exception as exc:
        logger.debug("[%s] FMP ratios unavailable (%s) — using screener row data.", name, exc)

    passing: list[str] = []
    for ticker in tickers:
        r = {**row_ratios.get(ticker, {}), **fmp_ratios.get(ticker, {})}

        pe = r.get("peRatioTTM")
        dy = r.get("dividendYieldPercentageTTM")
        if dy is not None:
            dy = dy / 100.0
        roe = r.get("returnOnEquityTTM")

        if min_pe is not None and (pe is None or pe < min_pe):
            continue
        if max_pe is not None and (pe is None or pe > max_pe):
            continue
        if min_yield is not None and (dy is None or dy < min_yield):
            continue
        if max_yield is not None and (dy is None or dy > max_yield):
            continue
        if min_roe is not None and (roe is None or roe < min_roe):
            continue

        passing.append(ticker)

    logger.info("[%s] Post-filter: %d → %d tickers", name, len(tickers), len(passing))
    return passing
