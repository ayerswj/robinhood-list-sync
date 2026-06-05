# Robinhood List Sync

A CLI tool that builds themed stock lists from YAML config and syncs them to your Robinhood account. Curated tickers are pushed as-is; screener definitions are resolved via [Financial Modeling Prep (FMP)](https://financialmodelingprep.com/) (with a **yfinance** fallback), then written to Robinhood Lists through the unofficial API.

**What this repo does:** config → screen (optional) → sync lists to Robinhood.

**What this repo does not do:** trading, quotes, research agents, or MCP integration.

---

## ⚠️ Risk Disclosure

> **READ BEFORE USE.**
>
> This tool uses the **unofficial** Robinhood API via the `robin_stocks` library. Using unofficial API access **violates Robinhood's Terms of Service** and has resulted in account freezes or bans for some users. Watchlist modifications are low-frequency and low-risk relative to automated trading, but **you accept all risk** by running this tool against your live account.
>
> - Always run with `--dry-run` first and review the resolved ticker lists.
> - Store credentials only in `.env` (never commit it).
> - The authors accept no responsibility for account actions taken by Robinhood.

---

## Project layout

```
.
  main.py              ← CLI entry point
  requirements.txt
  .env.example         ← copy to .env and fill in credentials
  config/
    watchlists.yaml    ← static lists (name → [tickers])
    screeners.yaml     ← screener rules (name → criteria + limit)
  src/
    config.py          ← load .env + YAML configs
    fmp.py             ← FMP screener API + enrichment
    screener.py        ← resolve a screener definition → tickers
    yf_screener.py     ← Yahoo screener fallback when FMP is unavailable
    rh_client.py       ← Robinhood login, list CRUD, batch push
    builder.py         ← orchestrate resolve + sync
```

---

## Setup

### 1. Install dependencies

```bash
python -m venv .venv
source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Configure credentials

```bash
cp .env.example .env
# Edit .env with your Robinhood credentials and FMP API key
```

Robinhood login supports optional TOTP via `RH_MFA_SECRET` in `.env`. If omitted, the script prompts for a one-time code interactively.

### 3. Get a free FMP API key

Sign up at <https://financialmodelingprep.com/developer/docs/> — the free tier provides ~250 requests/day, which is enough for daily screening runs. If FMP is unavailable, screeners fall back to yfinance automatically.

---

## Usage

```bash
# Dry-run: resolve all lists and print tickers — no Robinhood API calls
python main.py --dry-run

# Sync all lists (default: add new tickers only)
python main.py

# Sync only specific lists
python main.py --only "Mag7,Semiconductors,High Dividend Yield"

# Full replace: delete each list and recreate from config
python main.py --replace

# Resolve tickers only — no Robinhood push
python main.py --no-push

# List configured watchlist and screener names
python main.py --list

# Enable debug logging
python main.py --verbose
```

### Sync modes

| Mode | Flag | Behavior |
|------|------|----------|
| **Incremental** (default) | — | Creates missing lists; adds new tickers; skips symbols already present |
| **Replace** | `--replace` | Deletes each managed list and recreates it from the resolved config |
| **Dry-run** | `--dry-run` | Resolves and prints tickers; makes zero Robinhood calls |
| **Resolve only** | `--no-push` | Runs screeners but does not contact Robinhood |

Lists are posted in batches of up to 32 symbols. Robinhood caps lists at 100 symbols; excess tickers are truncated with a warning.

---

## How it works

```
config/watchlists.yaml  ─────────────────────────────────────────────┐
config/screeners.yaml   → screener.py → FMP / yfinance → tickers ────┤
                                                                     ↓
                                                              builder.py → rh_client.py → Robinhood Lists API
```

1. **Curated lists** (`watchlists.yaml`): static ticker arrays synced directly.
2. **Screener lists** (`screeners.yaml`): criteria sent to FMP; on 403 or other failures, **yfinance** is used as fallback. Results are deduped and truncated to `limit`.
3. **Builder** merges both sources (screener names override curated names on conflict), then calls `rh_client` to sync each list.

---

## Customization

### Add a curated list

Edit `config/watchlists.yaml`:

```yaml
My Custom List:
  - AAPL
  - MSFT
  - GOOGL
```

### Add a screener

Edit `config/screeners.yaml`:

```yaml
My Screener:
  marketCapMoreThan: 10000000000
  sector: Technology
  limit: 50
```

See [FMP screener docs](https://financialmodelingprep.com/developer/docs/stock-screener-api) for supported FMP parameters.

#### Extra yfinance parameters (fallback engine)

When FMP is unavailable, the yfinance fallback supports additional criteria and sorting:

| Key | Description | Example |
|---|---|---|
| `minRevGrowth` | Min TTM revenue growth (fraction) | `0.25` = 25 % |
| `minQtrRevGrowth` | Min latest-quarter YoY revenue growth | `0.20` |
| `minEpsGrowth` | Min TTM EPS growth (fraction) | `0.15` |
| `min52wkChange` | Min 52-week price change (fraction) | `0.40` = +40 % |
| `max52wkChange` | Max 52-week price change | `2.00` |
| `minRoe` | Min trailing ROE (fraction) | `0.20` = 20 % |
| `minGrossMargin` | Min gross profit margin (fraction) | `0.50` = 50 % |
| `maxPeg` | Max 5-year PEG ratio | `1.5` |
| `sort_by` | Yahoo sort field name | `fiftytwowkpercentchange` |
| `sort_asc` | Sort ascending (default `false`) | `true` |

Common `sort_by` values: `intradaymarketcap` (default), `avgdailyvol3m`, `fiftytwowkpercentchange`, `totalrevenues1yrgrowth.lasttwelvemonths`, `epsgrowth.lasttwelvemonths`, `returnonequity.lasttwelvemonths`.

---

## License

MIT — use at your own risk.
