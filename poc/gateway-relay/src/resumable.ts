// Discord Gateway close-code handling (AGE-182). Pure + unit-tested so the
// reconnect policy is verifiable without a live socket.

// Fatal: reconnecting won't help (bad token / bad intents / bad config). Stop.
const FATAL = new Set([4004, 4010, 4011, 4012, 4013, 4014]);
// Reconnect, but the session is gone — must re-IDENTIFY, not RESUME.
const MUST_REIDENTIFY = new Set([4007, 4009]);

export type CloseAction = "resume" | "identify" | "fatal";

/**
 * What to do when the Gateway socket closes with `code`.
 *  - "fatal":    stop; a reconnect cannot succeed.
 *  - "identify": reconnect with a fresh IDENTIFY (session is gone).
 *  - "resume":   reconnect and RESUME (replay missed events) — the default,
 *                covers network drops (1000/1001/1006) and transient 4000-range.
 */
export function closeAction(code: number): CloseAction {
  if (FATAL.has(code)) return "fatal";
  if (MUST_REIDENTIFY.has(code)) return "identify";
  return "resume";
}

/** Exponential backoff with jitter, capped. */
export function nextDelay(current: number, base = 1000, cap = 30000): number {
  const doubled = Math.min(current * 2, cap);
  // jitter ±20% so many reconnecting clients don't thundering-herd
  const jitter = doubled * 0.2 * (Math.random() * 2 - 1);
  return Math.max(base, Math.round(doubled + jitter));
}
