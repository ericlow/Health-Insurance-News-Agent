#!/usr/bin/env python3
"""preprod.pipeline.run — run the WHOLE pipeline against preprod.

All sources + triage + Discord alerts, by calling the project's scheduler.run_pipeline().
This is only a trigger: it points the environment at preprod, then calls project code.

    python qa/preprod.pipeline.run.py
"""
from lib.preprod_env import load_preprod_env


def main():
    load_preprod_env()
    import scheduler  # imported after env is set so it resolves the preprod DB
    scheduler.run_pipeline()


if __name__ == "__main__":
    main()
