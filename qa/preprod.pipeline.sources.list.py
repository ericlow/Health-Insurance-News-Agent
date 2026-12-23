#!/usr/bin/env python3
"""preprod.pipeline.sources.list — list the source keys the pipeline monitors.

    python qa/preprod.pipeline.sources.list.py
"""
from lib.preprod_env import load_preprod_env


def main():
    load_preprod_env(require_discord=False)
    import scheduler
    print("Sources:", ", ".join(scheduler.list_sources()))


if __name__ == "__main__":
    main()
