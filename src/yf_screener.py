"""yfinance fallback screener when FMP stock-screener is unavailable.

Maps screeners.yaml criteria to Yahoo Finance EquityQuery / ETFQuery and
returns rows shaped like FMP results so screener.py can consume them uniformly.

New criteria keys supported (beyond the original FMP params):
  minRevGrowth        – min TTM revenue growth (fraction, e.g. 0.25 = 25 %)
  minQtrRevGrowth     – min latest-quarter YoY revenue growth (fraction)
  minEpsGrowth        – min TTM EPS growth (fraction)
  min52wkChange       – min 52-week price change (fraction, e.g. 0.40 = +40 %)
  max52wkChange       – max 52-week price change (fraction)
  minRoe              – min trailing ROE (fraction, e.g. 0.20 = 20 %)
  minGrossMargin      – min gross profit margin (fraction)
  maxPeg              – max 5-year PEG ratio
  sort_by             – Yahoo sortField name (default: intradaymarketcap)
  sort_asc            – bool, ascending sort (default: false)
"""

from __future__ import annotations

import logging
from typing import Any

import yfinance as yf
from yfinance import EquityQuery
from yfinance.screener.query import ETFQuery, QueryBase

logger = logging.getLogger(__name__)

# Major US listings (NYSE / NASDAQ) — filters out most OTC / foreign-only tickers.
_US_MAJOR_EXCHANGES = ("NMS", "NYQ", "NGM", "NCM")

# Keys consumed locally; never forwarded to FMP or used as EquityQuery operands
_SKIP_KEYS = {
    "min_pe", "max_pe", "min_yield", "max_yield", "min_roe",
    "limit", "sort_by", "sort_asc",
    # new growth/quality keys (handled below)
    "minRevGrowth", "minQtrRevGrowth", "minEpsGrowth",
    "min52wkChange", "max52wkChange",
    "minRoe", "minGrossMargin", "maxPeg",
}

# Default sort for equity screens
_DEFAULT_EQUITY_SORT = "intradaymarketcap"


def screen(criteria: dict[str, Any]) -> list[dict[str, Any]]:
    """Run a Yahoo Finance screener query and return FMP-shaped rows."""
    limit = int(criteria.get("limit", 50))
    is_etf = bool(criteria.get("isEtf", False))

    sort_field = criteria.get("sort_by", _DEFAULT_EQUITY_SORT if not is_etf else "avgdailyvol3m")
    sort_asc = bool(criteria.get("sort_asc", False))

    if is_etf:
        query = _build_etf_query(criteria)
    else:
        query = _build_equity_query(criteria)

    fetch_size = min(max(limit * 3, 100), 250)
    logger.info("yfinance screener: sortField=%s asc=%s limit=%d", sort_field, sort_asc, limit)

    response = yf.screen(
        query,
        size=fetch_size,
        sortField=sort_field,
        sortAsc=sort_asc,
    )
    quotes = response.get("quotes") or []

    rows: list[dict[str, Any]] = [_quote_to_row(q) for q in quotes if q.get("symbol")]

    # Apply any remaining post-filters (PE, yield) that require ratio data
    rows = _apply_post_filters(rows, criteria)

    if not sort_asc:
        rows.sort(key=lambda r: _sort_key(r, sort_field), reverse=True)
    else:
        rows.sort(key=lambda r: _sort_key(r, sort_field))

    if len(rows) > limit:
        rows = rows[:limit]

    logger.info("yfinance screener returned %d rows after post-filters", len(rows))
    return rows


# ---------------------------------------------------------------------------
# Query builders
# ---------------------------------------------------------------------------

def _build_equity_query(criteria: dict[str, Any]) -> QueryBase:
    clauses: list[QueryBase] = [
        EquityQuery("eq", ["region", "us"]),
        EquityQuery("is-in", ["exchange", *_US_MAJOR_EXCHANGES]),
    ]

    # ── Market cap ──────────────────────────────────────────────────────────
    mc_min = criteria.get("marketCapMoreThan")
    mc_max = criteria.get("marketCapLowerThan")
    if mc_min is not None and mc_max is not None:
        clauses.append(EquityQuery("btwn", ["intradaymarketcap", float(mc_min), float(mc_max)]))
    elif mc_min is not None:
        clauses.append(EquityQuery("gt", ["intradaymarketcap", float(mc_min)]))
    elif mc_max is not None:
        clauses.append(EquityQuery("lt", ["intradaymarketcap", float(mc_max)]))

    # ── Price ────────────────────────────────────────────────────────────────
    if (price_min := criteria.get("priceMoreThan")) is not None:
        clauses.append(EquityQuery("gt", ["intradayprice", float(price_min)]))
    if (price_max := criteria.get("priceLowerThan")) is not None:
        clauses.append(EquityQuery("lt", ["intradayprice", float(price_max)]))

    # ── Beta ─────────────────────────────────────────────────────────────────
    if (beta_min := criteria.get("betaMoreThan")) is not None:
        clauses.append(EquityQuery("gt", ["beta", float(beta_min)]))
    if (beta_max := criteria.get("betaLowerThan")) is not None:
        clauses.append(EquityQuery("lt", ["beta", float(beta_max)]))

    # ── Volume ───────────────────────────────────────────────────────────────
    if (vol_min := criteria.get("volumeMoreThan")) is not None:
        clauses.append(EquityQuery("gt", ["avgdailyvol3m", float(vol_min)]))

    # ── Sector ───────────────────────────────────────────────────────────────
    if sector := criteria.get("sector"):
        clauses.append(EquityQuery("eq", ["sector", str(sector)]))

    # ── Dividend presence ────────────────────────────────────────────────────
    if criteria.get("dividendMoreThan", 0):
        clauses.append(EquityQuery("gt", ["forward_dividend_yield", 0.01]))

    # ── Dividend yield (fraction, e.g. 0.04 = 4 %) ──────────────────────────
    # Yahoo stores yield as a fraction directly in forward_dividend_yield
    if (min_yield := criteria.get("min_yield")) is not None:
        clauses.append(EquityQuery("gt", ["forward_dividend_yield", float(min_yield)]))

    # ── Growth filters ───────────────────────────────────────────────────────
    if (v := criteria.get("minRevGrowth")) is not None:
        # Yahoo field is a fraction (0.25 = 25 %)
        clauses.append(EquityQuery("gt", ["totalrevenues1yrgrowth.lasttwelvemonths", float(v)]))

    if (v := criteria.get("minQtrRevGrowth")) is not None:
        clauses.append(EquityQuery("gt", ["quarterlyrevenuegrowth.quarterly", float(v)]))

    if (v := criteria.get("minEpsGrowth")) is not None:
        clauses.append(EquityQuery("gt", ["epsgrowth.lasttwelvemonths", float(v)]))

    # ── Momentum (52-week change) ─────────────────────────────────────────────
    if (v := criteria.get("min52wkChange")) is not None:
        clauses.append(EquityQuery("gt", ["fiftytwowkpercentchange", float(v)]))

    if (v := criteria.get("max52wkChange")) is not None:
        clauses.append(EquityQuery("lt", ["fiftytwowkpercentchange", float(v)]))

    # ── Quality / profitability ───────────────────────────────────────────────
    if (v := criteria.get("minRoe")) is not None:
        clauses.append(EquityQuery("gt", ["returnonequity.lasttwelvemonths", float(v)]))

    if (v := criteria.get("minGrossMargin")) is not None:
        clauses.append(EquityQuery("gt", ["grossprofitmargin.lasttwelvemonths", float(v)]))

    if (v := criteria.get("maxPeg")) is not None:
        # pegratio_5y can be negative for loss-makers — require it to be positive and below cap
        clauses.append(EquityQuery("gt", ["pegratio_5y", 0.0]))
        clauses.append(EquityQuery("lt", ["pegratio_5y", float(v)]))

    # Ensure Yahoo always gets at least one substantive filter beyond region/exchange
    if len(clauses) == 2:
        clauses.append(EquityQuery("gt", ["intradaymarketcap", 1_000_000_000]))

    return EquityQuery("and", clauses)


def _build_etf_query(criteria: dict[str, Any]) -> QueryBase:
    clauses: list[QueryBase] = [
        ETFQuery("eq", ["region", "us"]),
    ]
    vol_min = criteria.get("volumeMoreThan", 500_000)
    clauses.append(ETFQuery("gt", ["avgdailyvol3m", float(vol_min)]))
    return ETFQuery("and", clauses)


# ---------------------------------------------------------------------------
# Row normalisation
# ---------------------------------------------------------------------------

def _quote_to_row(quote: dict[str, Any]) -> dict[str, Any]:
    """Normalise a Yahoo quote dict to FMP-compatible row fields."""
    dy = quote.get("dividendYield")
    return {
        "symbol": quote.get("symbol", "").upper(),
        "marketCap": quote.get("marketCap"),
        "beta": quote.get("beta"),
        "price": quote.get("regularMarketPrice"),
        "volume": quote.get("averageDailyVolume3Month"),
        # Valuation
        "peRatioTTM": quote.get("trailingPE"),
        "dividendYieldPercentageTTM": (dy * 100) if dy is not None else None,
        # Growth / momentum / quality (surfaced for dry-run inspection)
        "returnOnEquityTTM": quote.get("returnOnEquity"),
        "revenueGrowthTTM": quote.get("revenueGrowth"),
        "earningsGrowthTTM": quote.get("earningsGrowth"),
        "fiftyTwoWeekChange": quote.get("52WeekChange"),
        "grossMarginTTM": quote.get("grossMargins"),
        "pegRatio": quote.get("pegRatio") or quote.get("trailingPegRatio"),
    }


# ---------------------------------------------------------------------------
# Sort key helper
# ---------------------------------------------------------------------------

_SORT_FIELD_TO_ROW_KEY: dict[str, str] = {
    "intradaymarketcap": "marketCap",
    "avgdailyvol3m": "volume",
    "fiftytwowkpercentchange": "fiftyTwoWeekChange",
    "totalrevenues1yrgrowth.lasttwelvemonths": "revenueGrowthTTM",
    "quarterlyrevenuegrowth.quarterly": "revenueGrowthTTM",
    "epsgrowth.lasttwelvemonths": "earningsGrowthTTM",
    "returnonequity.lasttwelvemonths": "returnOnEquityTTM",
    "grossprofitmargin.lasttwelvemonths": "grossMarginTTM",
    "pegratio_5y": "pegRatio",
}


def _sort_key(row: dict[str, Any], sort_field: str) -> float:
    """Return a numeric sort key, falling back to 0 for missing values."""
    key = _SORT_FIELD_TO_ROW_KEY.get(sort_field, "marketCap")
    v = row.get(key)
    return float(v) if v is not None else 0.0


# ---------------------------------------------------------------------------
# Post-filters (PE / yield)
# ---------------------------------------------------------------------------

def _apply_post_filters(rows: list[dict[str, Any]], criteria: dict[str, Any]) -> list[dict]:
    """Apply min/max PE and yield post-filters using data already on each row."""
    min_pe = criteria.get("min_pe")
    max_pe = criteria.get("max_pe")
    min_yield = criteria.get("min_yield")
    max_yield = criteria.get("max_yield")

    if not any(v is not None for v in (min_pe, max_pe, min_yield, max_yield)):
        return rows

    passing: list[dict[str, Any]] = []
    for row in rows:
        pe = row.get("peRatioTTM")
        dy_pct = row.get("dividendYieldPercentageTTM")
        dy = (dy_pct / 100.0) if dy_pct is not None else None

        if min_pe is not None and (pe is None or pe < min_pe):
            continue
        if max_pe is not None and (pe is None or pe > max_pe):
            continue
        if min_yield is not None and (dy is None or dy < min_yield):
            continue
        if max_yield is not None and (dy is None or dy > max_yield):
            continue
        passing.append(row)

    return passing
