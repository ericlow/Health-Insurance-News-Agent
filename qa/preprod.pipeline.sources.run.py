#!/usr/bin/env python3
"""preprod.pipeline.sources.run — run ONE source against preprod.

Scrapes that source and posts its health check (no triage, no alerts), by calling the
project's scheduler.run_source(). Only a trigger: points the environment at preprod,
then calls project code.

    python qa/preprod.pipeline.sources.run.py <source>
    python qa/preprod.pipeline.sources.run.py kff
"""
import argparse
import sys

from lib.preprod_env import load_preprod_env


def main():
    ap = argparse.ArgumentParser(description="Run one source against preprod.")
    ap.add_argument("source", help="source key (see preprod.pipeline.sources.list.py)")
    args = ap.parse_args()

    load_preprod_env()
    import scheduler
    if args.source not in scheduler.list_sources():
        sys.exit(f"Unknown source '{args.source}'. Run preprod.pipeline.sources.list.py to see options.")
    scheduler.run_source(args.source)


if __name__ == "__main__":
    main()
