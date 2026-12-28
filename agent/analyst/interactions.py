"""Analyst Discord interactions handler — Lambda A (AGE-94/95).

Verifies Discord's Ed25519 signature, answers the verification PING, and
for /analysis commands: sends a deferred response (type 5) directly to Discord
via HTTP (keeping the handler alive), then synchronously invokes the engine Lambda.

Engine mode: when the Lambda is invoked with {"mode": "engine", ...}, this
handler delegates to agent.analyst.engine.handler. This lets a single Lambda
function serve both roles, avoiding a second function and its infra.
"""
import base64
import json
import logging
import os

import requests
from nacl.exceptions import BadSignatureError
from nacl.signing import VerifyKey

log = logging.getLogger()
log.setLevel(logging.INFO)

DISCORD_API = "https://discord.com/api/v10"

# Discord interaction + response type codes
PING = 1
APPLICATION_COMMAND = 2
PONG = 1
DEFERRED_CHANNEL_MESSAGE_WITH_SOURCE = 5


def _verify_signature(public_key: str, signature: str, timestamp: str, body: str) -> bool:
    """Return True if the Ed25519 signature matches the raw request body."""
    try:
        VerifyKey(bytes.fromhex(public_key)).verify(
            f"{timestamp}{body}".encode(), bytes.fromhex(signature)
        )
        return True
    except (BadSignatureError, ValueError):
        return False


def _raw_body(event: dict) -> str:
    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode()
    return body


def _response(status: int, payload: dict | None = None) -> dict:
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json"},
        "body": json.dumps(payload) if payload is not None else "",
    }


def _defer_interaction(interaction_id: str, token: str):
    """Send type 5 deferred response directly to Discord, keeping the handler alive."""
    requests.post(
        f"{DISCORD_API}/interactions/{interaction_id}/{token}/callback",
        json={"type": DEFERRED_CHANNEL_MESSAGE_WITH_SOURCE},
        timeout=5,
    )


def _invoke_engine(payload: dict):
    """Invoke Lambda B synchronously (fire-and-forget). Handler is still alive so no freeze risk."""
    import boto3  # pre-installed in Lambda runtime; not in local venv
    region = os.environ.get("AWS_REGION", "us-west-1")
    fn = os.environ.get("AWS_LAMBDA_FUNCTION_NAME", "analyst-handler")
    boto3.client("lambda", region_name=region).invoke(
        FunctionName=fn,
        InvocationType="Event",
        Payload=json.dumps(payload).encode(),
    )


def handler(event, context):
    # Engine mode: async self-invocation from Lambda A
    if event.get("mode") == "engine":
        log.info("[A] engine mode → delegating")
        from agent.analyst import engine
        return engine.handler(event, context)

    # Sentinel mode: AGE-195 POC piggyback. Run the v1 agent on {message} and
    # post the reply to channel_id. Temporary adapter — real Discord events
    # never carry "mode", so this cannot affect the live /analysis flow.
    if event.get("mode") == "sentinel":
        log.info("[A] sentinel mode → agent")
        from agent.sentinel import agent as sentinel
        from agent.sentinel import dedup
        from agent.sentinel import discord as sentinel_discord
        channel_id = event.get("channel_id", "")
        message = event.get("message", "")
        message_id = event.get("message_id")
        # Redelivery dedup (AGE-226): the relay is at-least-once. A message id is
        # a no-op ONLY if a prior attempt SUCCEEDED (mark_done runs after the
        # side-effects below). A redelivery after a failed attempt still
        # processes — no claim-then-fail silent drop.
        if message_id and dedup.is_done(message_id):
            log.info("[A] sentinel duplicate (already done) message_id=%s — no-op", message_id)
            return {"skipped": "duplicate", "message_id": message_id}
        # Per-channel memory when we have a channel; stateless otherwise. The
        # Discord post happens inside run_in_conversation (post-before-persist +
        # per-message_id idempotency, AGE-229). May raise on LLM/DB failure — in
        # which case we do NOT mark done.
        if channel_id:
            reply = sentinel.run_in_conversation(
                channel_id, message, message_id=message_id or "",
                post_fn=lambda r: sentinel_discord.post(channel_id, r),
            )
        else:
            reply = sentinel.run(message)
        # Mark done ONLY after the reply + memory side-effects have committed.
        if message_id:
            dedup.mark_done(message_id, channel_id)
        return {"reply": reply}

    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    signature = headers.get("x-signature-ed25519", "")
    timestamp = headers.get("x-signature-timestamp", "")
    body = _raw_body(event)

    if not _verify_signature(os.environ["DISCORD_PUBLIC_KEY"], signature, timestamp, body):
        log.warning("[A] invalid signature")
        return _response(401, {"error": "invalid request signature"})

    interaction = json.loads(body)

    if interaction.get("type") == PING:
        return _response(200, {"type": PONG})

    if interaction.get("type") == APPLICATION_COMMAND:
        options = (interaction.get("data") or {}).get("options") or []
        input_text = next((o["value"] for o in options if o["name"] == "input"), "")
        token = interaction.get("token", "")
        interaction_id = interaction.get("id", "")
        channel_id = interaction.get("channel_id", "")

        parts = input_text.split()
        if parts and parts[0].isdigit():
            conversation_id = int(parts[0])
            payload = {
                "mode": "engine",
                "interaction_token": token,
                "channel_id": channel_id,
                "input_text": " ".join(parts[1:]),
                "conversation_id": conversation_id,
            }
        else:
            conversation_id = None
            payload = {
                "mode": "engine",
                "interaction_token": token,
                "channel_id": channel_id,
                "input_text": input_text,
            }

        log.info("[A] command: cid=%s input=%r", conversation_id, input_text[:80])
        _defer_interaction(interaction_id, token)
        log.info("[A] deferred interaction %s", interaction_id)
        _invoke_engine(payload)
        log.info("[A] engine invoked async")
        return _response(200, {})

    return _response(200, {"type": PONG})
