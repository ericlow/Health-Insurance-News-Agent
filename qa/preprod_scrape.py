#!/usr/bin/env python3
"""Thin trigger to run the project's pipeline against the PREPROD environment.

This does two things only: point the environment at preprod (its own DB + the
PreProduction Discord channels) and call the project's own pipeline code. It holds
no pipeline logic of its own — which sources exist, how to run them, and how the
Discord header is built all live in the project (agent/sources.py, scheduler.py).

It refuses to run unless the resolved config really is preprod (see qa/preprod_env.py),
so it can never touch production.

Usage (from the repo root, with the project venv):
    python qa/preprod_scrape.py --list            # list the source keys
    python qa/preprod_scrape.py --source kff      # run one source (scrape + health check, no triage)
    python qa/preprod_scrape.py --full            # run the whole pipeline (all sources + triage + alerts)

Inspect results with psql ("$DATABASE_URL") and the PreProduction Discord channels.
"""
import argparse
import sys

from preprod_env import load_preprod_env


def main():
    ap = argparse.ArgumentParser(description="Run the pipeline against the preprod environment.")
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--source", metavar="KEY", help="run a single source (scrape + health check)")
    group.add_argument("--full", action="store_true", help="run the whole pipeline")
    group.add_argument("--list", action="store_true", help="list the source keys")
    args = ap.parse_args()

    load_preprod_env()
    import scheduler  # imported after env is set so it resolves the preprod DB

    if args.list:
        print("Sources:", ", ".join(scheduler.list_sources()))
    elif args.source:
        if args.source not in scheduler.list_sources():
            sys.exit(f"Unknown source '{args.source}'. Run with --list to see options.")
        scheduler.run_source(args.source)
    else:  # --full
        scheduler.run_pipeline()


if __name__ == "__main__":
    main()
