#!/usr/bin/env python3
"""Robinhood Watchlists & Screeners — CLI entry point.

Usage:
  python main.py                          # push all lists to Robinhood
  python main.py --dry-run                # resolve + print, no Robinhood calls
  python main.py --only "Mag7,Semiconductors"
  python main.py --no-push               # resolve only, skip Robinhood push
  python main.py --replace              # delete + recreate each list from config
"""

from __future__ import annotations

import argparse
import logging
import sys

from src.builder import build_all
from src.config import load_screeners, load_watchlists


def _setup_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    # Quiet down noisy third-party loggers
    for lib in ("urllib3", "requests", "robin_stocks", "pyotp"):
        logging.getLogger(lib).setLevel(logging.WARNING)


def _print_list_names() -> None:
    curated = load_watchlists()
    screeners = load_screeners()
    print("\nCurated lists:")
    for name in curated:
        print(f"  • {name}  ({len(curated[name])} tickers)")
    print("\nScreener lists:")
    for name in screeners:
        print(f"  • {name}")
    print()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build and push themed watchlists to Robinhood.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Resolve tickers and print them; make NO Robinhood API calls.",
    )
    parser.add_argument(
        "--only",
        metavar="NAME[,NAME,...]",
        help="Comma-separated list of watchlist/screener names to process.",
    )
    parser.add_argument(
        "--no-push",
        action="store_true",
        help="Resolve tickers but skip Robinhood push.",
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help="Delete each managed list and recreate it from scratch (full sync).",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="Print all configured list names and exit.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable DEBUG-level logging.",
    )
    args = parser.parse_args()

    _setup_logging(args.verbose)
    log = logging.getLogger(__name__)

    if args.list:
        _print_list_names()
        return 0

    only: list[str] | None = None
    if args.only:
        only = [n.strip() for n in args.only.split(",") if n.strip()]

    if args.replace and not args.dry_run and not args.no_push:
        log.info("=" * 60)
        log.info("REPLACE MODE — managed lists will be deleted and recreated.")
        log.info("=" * 60)

    if args.dry_run:
        log.info("=" * 60)
        log.info("DRY-RUN MODE — no data will be written to Robinhood.")
        log.info("=" * 60)

    results = build_all(
        dry_run=args.dry_run,
        only=only,
        no_push=args.no_push,
        replace=args.replace,
    )

    print("\n" + "=" * 60)
    print(f"Processed {len(results)} list(s):")
    for name, tickers in sorted(results.items()):
        print(f"  {name:<35} {len(tickers):>3} tickers")
    print("=" * 60 + "\n")

    return 0


if __name__ == "__main__":
    sys.exit(main())
