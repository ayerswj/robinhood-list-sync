"""Financial Modeling Prep (FMP) API client.

Provides:
  - screen()       – call the FMP stock-screener endpoint
  - get_ratios()   – fetch key ratios for a list of tickers (used for post-filters)
  - get_profile()  – fetch basic profile/dividend info
"""

from __future__ import annotations

import logging
import time
from typing import Any

import requests

from src.config import fmp_api_key

logger = logging.getLogger(__name__)

_BASE = "https://financialmodelingprep.com/api/v3"
_DEFAULT_TIMEOUT = 15  # seconds per request
_MAX_RETRIES = 4
_RETRY_BACKOFF_BASE = 2.0  # seconds; doubled each retry


def _get(endpoint: str, params: dict[str, Any] | None = None) -> Any:
    """GET request with exponential back-off on 429 / 5xx."""
    url = f"{_BASE}{endpoint}"
    params = params or {}
    params["apikey"] = fmp_api_key()

    for attempt in range(_MAX_RETRIES):
        try:
            resp = requests.get(url, params=params, timeout=_DEFAULT_TIMEOUT)
        except requests.RequestException as exc:
            wait = _RETRY_BACKOFF_BASE ** attempt
            logger.warning("Network error (attempt %d/%d): %s — retrying in %.0fs", attempt + 1, _MAX_RETRIES, exc, wait)
            time.sleep(wait)
            continue

        if resp.status_code == 429:
            wait = _RETRY_BACKOFF_BASE ** (attempt + 1)
            logger.warning("Rate-limited by FMP (attempt %d/%d) — sleeping %.0fs", attempt + 1, _MAX_RETRIES, wait)
            time.sleep(wait)
            continue

        if resp.status_code in (401, 403):
            # Auth/plan errors won't succeed on retry — fail fast for fallback.
            resp.raise_for_status()

        if resp.status_code >= 500:
            wait = _RETRY_BACKOFF_BASE ** attempt
            logger.warning("FMP server error %d (attempt %d/%d) — retrying in %.0fs", resp.status_code, attempt + 1, _MAX_RETRIES, wait)
            time.sleep(wait)
            continue

        resp.raise_for_status()
        return resp.json()

    raise RuntimeError(f"FMP request failed after {_MAX_RETRIES} attempts: {url}")


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

_SCREENER_BOOL_PARAMS = {"isEtf", "isActivelyTrading", "isFund"}
_SCREENER_SKIP_PARAMS = {
    # Post-filter keys handled in Python, not sent to FMP
    "min_pe", "max_pe", "min_yield", "max_yield", "min_roe",
    # yfinance-only growth/momentum/quality keys — not FMP screener params
    "minRevGrowth", "minQtrRevGrowth", "minEpsGrowth",
    "min52wkChange", "max52wkChange",
    "minRoe", "minGrossMargin", "maxPeg",
    # Per-screener sort control
    "sort_by", "sort_asc",
}


def screen(criteria: dict[str, Any]) -> list[dict[str, Any]]:
    """Call the FMP stock-screener and return raw result rows.

    ``criteria`` is a dict matching screeners.yaml structure. Post-filter
    keys (min_yield, min_pe, etc.) are stripped before the HTTP call.
    """
    params: dict[str, Any] = {}
    for key, val in criteria.items():
        if key in _SCREENER_SKIP_PARAMS:
            continue
        # FMP expects booleans as lowercase strings
        if key in _SCREENER_BOOL_PARAMS:
            params[key] = str(val).lower()
        else:
            params[key] = val

    logger.debug("FMP screener params: %s", params)
    results = _get("/stock-screener", params)
    if not isinstance(results, list):
        logger.warning("Unexpected FMP screener response type: %s", type(results))
        return []
    logger.info("FMP screener returned %d rows", len(results))
    return results


def get_ratios(tickers: list[str]) -> dict[str, dict[str, Any]]:
    """Fetch trailing key-ratios for a batch of tickers.

    Returns {ticker: {peRatioTTM, dividendYielPercentageTTM, returnOnEquityTTM, ...}}.
    Uses the bulk ratios-ttm endpoint to minimise API calls.
    """
    if not tickers:
        return {}

    # FMP bulk endpoint accepts a comma-separated list
    ticker_str = ",".join(tickers)
    data = _get("/ratios-ttm", {"symbol": ticker_str})

    if not isinstance(data, list):
        return {}

    return {row.get("symbol", "").upper(): row for row in data if row.get("symbol")}


def get_profile(ticker: str) -> dict[str, Any]:
    """Fetch company profile (includes dividendYield, beta, mktCap, etc.)."""
    data = _get(f"/profile/{ticker}")
    if isinstance(data, list) and data:
        return data[0]
    return {}
