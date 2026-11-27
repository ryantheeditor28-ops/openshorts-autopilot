#!/usr/bin/env python3
"""CLI entrypoint for the auto-clip-and-post pipeline.

Usage:
    python cli.py                 # one scheduled cycle: fetch, clip, post
    python cli.py --limit 1       # explicit: 1 clip this run (default)
    python cli.py --dry-run       # everything except actually posting
"""
from __future__ import annotations

import argparse
import sys

from src import config, pipeline
from src.publishers import KNOWN_PLATFORMS


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="cli.py",
        description="Fetch a trending/source video, cut vertical clips with "
                    "OpenShorts, and publish to YouTube/Instagram/Facebook.",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Run ingestion, clipping and caption generation but do not post "
             "anything. The video is still marked in state.json.",
    )
    parser.add_argument(
        "--limit", type=int, default=1, metavar="N",
        help="How many clips to generate and post this run (default: 1).",
    )
    parser.add_argument(
        "--platforms", default=None, metavar="a,b,c",
        help=f"Comma-separated subset of {', '.join(KNOWN_PLATFORMS)} "
             "(default: all configured in sources.yaml).",
    )
    parser.add_argument("--config", default=None, help="Path to sources.yaml.")
    parser.add_argument("--verbose", "-v", action="store_true", help="Debug logging.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    cfg = config.load_config(args.config)
    platforms = [p.strip() for p in args.platforms.split(",")] if args.platforms else None
    return pipeline.run(
        cfg,
        limit=max(1, args.limit),
        dry_run=args.dry_run,
        platforms=platforms,
        verbose=args.verbose,
    )


if __name__ == "__main__":
    sys.exit(main())
