# Robinhood Watchlists & Screeners

A self-contained Python engine that screens stocks via [Financial Modeling Prep (FMP)](https://financialmodelingprep.com/) and pushes comprehensive, themed watchlists into your Robinhood account using the current Lists API.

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

## Folder Structure

```
robinhood/
  README.md            ← this file
  requirements.txt     ← Python dependencies
  .env.example         ← copy to .env and fill in your secrets
  config/
    watchlists.yaml    ← curated thematic baskets (name → [tickers])
    screeners.yaml     ← FMP screener defs (name → criteria + limit)
  src/
    config.py          ← load .env + yaml configs
    fmp.py             ← FMP screener API calls + enrichment + backoff
    screener.py        ← resolve a screener def → ticker list
    rh_client.py       ← Robinhood login, list CRUD, chunk + push
    builder.py         ← orchestrate all lists → Robinhood
  main.py              ← CLI entry point
```

---

## Setup

### 1. Install dependencies

```bash
cd robinhood
python -m venv .venv
source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Configure credentials

```bash
cp .env.example .env
# Edit .env with your Robinhood credentials and FMP API key
```

### 3. (Optional) Get a free FMP API key

Sign up at <https://financialmodelingprep.com/developer/docs/> — the free tier provides ~250 requests/day which is more than enough for daily screening runs.

---

## Usage

```bash
# Dry-run: resolve all lists, print tickers, make NO Robinhood API calls
python main.py --dry-run

# Push all lists to Robinhood
python main.py

# Push only specific lists (comma-separated)
python main.py --only "Mag7,Semiconductors,High Dividend Yield"

# List all configured watchlist/screener names without running
python main.py --list

# Skip Robinhood push (resolve only, useful for CI/testing)
python main.py --no-push
```

Re-runs are **idempotent**: tickers already in a list are skipped; only new additions are posted.

---

## How It Works

```
config/watchlists.yaml  ──────────────────────────────────┐
config/screeners.yaml   → screener.py → FMP API → tickers → builder.py → rh_client.py → Robinhood Lists API
```

1. **Curated lists** (`watchlists.yaml`): static ticker arrays pushed directly.
2. **Screener lists** (`screeners.yaml`): FMP stock-screener API called with your criteria; if FMP returns 403 (plan limit), **yfinance** Yahoo screener is used automatically as fallback. Results enriched with ratios if needed, then deduped and truncated to `limit`.
3. **Builder** merges both, dedupes, chunks into batches of ≤ 32 symbols, and calls `rh_client` to upsert each list.

---

## Official Robinhood MCP (Cursor)

Robinhood publishes an official MCP server for research and agentic trading at:

```
https://agent.robinhood.com/mcp/trading
```

> **Note:** This MCP connects to a **separate, isolated agentic account** — it is NOT your main Robinhood account. It exposes research and trading tools (quotes, movers, symbol search, place/cancel orders) but does NOT manage your main-account watchlists. The Python script in this repo handles watchlist management.

### Setup in Cursor

1. Open **Cursor Settings → Tools & MCPs**.
2. Click **+ Add MCP** → choose **HTTP/SSE**.
3. Set URL to `https://agent.robinhood.com/mcp/trading`.
4. Complete the OAuth flow in the browser popup.
5. Cursor adds an entry to `~/.cursor/mcp.json` automatically.

### Available MCP Tools (confirmed)

After connecting, you can ask Cursor's AI to:
- Get real-time quotes and fundamentals
- Find top movers and gainers/losers
- Search for stocks by keyword
- Place or cancel orders on the agentic account
- Research earnings, news, and analyst ratings

Use these tools via natural language in the Cursor chat: *"What are the top movers today?"*, *"Get me a quote for NVDA"*, etc.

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

See [FMP screener docs](https://financialmodelingprep.com/developer/docs/stock-screener-api) for the original FMP parameters.

#### Extra yfinance-native parameters (free tier / fallback engine)

When FMP is unavailable the yfinance fallback engine supports additional criteria and sorting:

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
# robinhood-watchlists
