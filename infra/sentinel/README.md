# Sentinel relay → Lambda auth (TD-1, AGE-180)

The Cloudflare Durable Object relay invokes the agent Lambda with a SigV4-signed
request (`aws4fetch`). This replaces the **broad** `github-actions-deploy` key
that was used during the POC with an IAM key scoped to **only**
`lambda:InvokeFunction` on the one function.

## Least-privilege policy
`relay-invoke-policy.json` — allows a single action on a single function ARN.
Nothing else (no deploy, no CloudWatch, no other functions).

## One-time setup (Eric — IAM + secrets)
1. Create an IAM user, e.g. `sentinel-relay-invoke` (programmatic access only).
2. Attach `relay-invoke-policy.json` as an inline policy.
3. Create an access key for that user.
4. Point the relay at the scoped key — overwrite the two Worker secrets:
   ```bash
   npx wrangler secret put AWS_ACCESS_KEY_ID     --name sentinel-gateway-relay-poc
   npx wrangler secret put AWS_SECRET_ACCESS_KEY  --name sentinel-gateway-relay-poc
   ```
5. Verify: `@Sentinel` in `#test` still replies (the scoped key can invoke).
6. **Only after verifying**, revoke the broad key's exposure: the Worker no
   longer references `github-actions-deploy`; that key stays in use for CI
   deploys only, no longer in Cloudflare.

## Rotation
Rotate the scoped key by creating a new access key for `sentinel-relay-invoke`,
updating the two Worker secrets (step 4), verifying (step 5), then deleting the
old key. No code change — the relay reads the key from Worker secrets.

## Accepted residual risk (per SRE review)
Cloudflare Workers don't egress from a static IP (confirmed in the DO spike), so
an IP condition on the policy isn't possible — the scoped key's **secrecy** is
the only control. If the key leaked, the blast radius is bounded to
spam-invoking `analyst-handler` (cost + agent-spam); it cannot deploy, read
logs, or touch any other function. That bounded residual is exactly why we scope
the key to a single action on a single function.

## Note (TD-2 + qualifiers)
When TD-2 moves Sentinel to its own `sentinel-agent` Lambda, update the
`Resource` ARN to that function and re-run steps 4–5.

The `Resource` ARN is currently **unqualified** (resolves to `$LATEST`). Fine
today. If `analyst-handler` ever gains versions or aliases, the ARN needs a
qualifier (`…:function:analyst-handler:*` or a specific alias) or invoke will
break.
