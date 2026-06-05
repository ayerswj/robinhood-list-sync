"""Load environment variables and YAML configuration files."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

# Resolve paths relative to the project root (one level above src/)
_PROJECT_ROOT = Path(__file__).parent.parent
_ENV_FILE = _PROJECT_ROOT / ".env"
_CONFIG_DIR = _PROJECT_ROOT / "config"

load_dotenv(_ENV_FILE)


def get_env(key: str, required: bool = True) -> str:
    """Return an environment variable, raising clearly if missing and required."""
    value = os.environ.get(key, "").strip()
    if required and not value:
        raise EnvironmentError(
            f"Missing required environment variable: {key}. "
            f"Copy .env.example to .env and fill in your credentials."
        )
    return value


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")
    with path.open("r") as fh:
        data = yaml.safe_load(fh)
    return data or {}


def load_watchlists() -> dict[str, list[str]]:
    """Return curated watchlists: {list_name: [ticker, ...]}."""
    raw = _load_yaml(_CONFIG_DIR / "watchlists.yaml")
    return {name: [str(t).upper().strip() for t in tickers] for name, tickers in raw.items()}


def load_screeners() -> dict[str, dict[str, Any]]:
    """Return screener definitions: {list_name: {fmp_param: value, ...}}."""
    return _load_yaml(_CONFIG_DIR / "screeners.yaml")


# Convenience accessors used by other modules
def fmp_api_key() -> str:
    return get_env("FMP_API_KEY")


def rh_credentials() -> tuple[str, str]:
    return get_env("RH_USERNAME"), get_env("RH_PASSWORD")


def rh_mfa_secret() -> str:
    """Return the optional TOTP secret (empty string if not configured)."""
    return get_env("RH_MFA_SECRET", required=False)
