"""Sentinel regression smoke harness (AGE-217).

Invokes the DEPLOYED analyst-handler Lambda (mode=sentinel) from the outside and
asserts behaviour QE can check independently — the repeatable guard that later
changes (scanner, ambient, framework swaps) don't silently break memory.

Deterministic checks only (no dependence on live web content):
  1. memory recall — a fact planted in turn 1 is recalled in turn 2.
  2. isolation — a different channel does NOT see that fact.

Run (needs AWS creds in the environment + the analyst-handler function):
    AWS_ACCESS_KEY_ID=... AWS_SECRET_ACCESS_KEY=... python qa/sentinel_smoke.py

Uses a fake channel_id so the Lambda's Discord post 404s harmlessly; the smoke
reads the agent's reply from the invoke payload, not from Discord. QE owns this
file and extends it with new scenarios as capabilities land.
"""
import json
import sys

import boto3
from botocore.config import Config

FUNCTION = "analyst-handler"
REGION = "us-west-1"
TOKEN = "SMOKE-TOKEN-ZEBRA-42"  # a fact no web search could supply

# Long read timeout + no retries: the agent loop can run ~20s, and a client
# retry would double-invoke (and double any side effects).
_CFG = Config(read_timeout=300, connect_timeout=15, retries={"max_attempts": 1})


def invoke(channel_id: str, message: str) -> str:
    resp = boto3.client("lambda", region_name=REGION, config=_CFG).invoke(
        FunctionName=FUNCTION,
        InvocationType="RequestResponse",
        Payload=json.dumps({"mode": "sentinel", "channel_id": channel_id, "message": message}).encode(),
    )
    payload = json.loads(resp["Payload"].read())
    return payload.get("reply", "")


def check(name: str, ok: bool, detail: str = "") -> bool:
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    return ok


def main() -> int:
    ch = "qa-smoke-memory"
    other = "qa-smoke-other"

    invoke(ch, f"Remember for our chat: the smoke token is {TOKEN}. Reply 'Noted.' only — do NOT search the web.")
    recall = invoke(ch, "Without searching the web: what is the smoke token?")
    other_reply = invoke(other, "Without searching: what is the smoke token for this channel, if any?")

    results = [
        check("memory recall", TOKEN in recall, f"reply={recall[:120]!r}"),
        check("channel isolation", TOKEN not in other_reply, f"other-channel reply={other_reply[:120]!r}"),
    ]
    passed = all(results)
    print("ALL PASS" if passed else "FAILURES PRESENT")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
