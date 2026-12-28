// Sentinel Gateway Relay.
// A Durable Object holds one persistent outbound Discord Gateway WebSocket and
// forwards @mentions to the agent Lambda. AGE-182 adds self-healing: when the
// socket drops (Discord reconnect, eviction, network), the relay automatically
// reconnects — RESUMEing the session where possible — instead of going
// silently deaf until a human runs /start.

import { AwsClient } from "aws4fetch";

import { closeAction, nextDelay } from "./resumable";

export interface Env {
  GATEWAY: DurableObjectNamespace;
  DISCORD_SENTINEL_TOKEN: string;
  DISCORD_CHANNEL_ID: string;
  // SigV4 relay→Lambda invoke (AGE-180)
  AWS_ACCESS_KEY_ID: string;
  AWS_SECRET_ACCESS_KEY: string;
  AWS_REGION: string;
  LAMBDA_NAME: string;
}

const GATEWAY_URL = "https://gateway.discord.gg/?v=10&encoding=json";
const API = "https://discord.com/api/v10";
// GUILD_MESSAGES (1<<9) + MESSAGE_CONTENT (1<<15)
const INTENTS = (1 << 9) | (1 << 15);

export default {
  async fetch(req: Request, env: Env): Promise<Response> {
    const id = env.GATEWAY.idFromName("sentinel");
    return env.GATEWAY.get(id).fetch(req);
  },
};

export class GatewayRelay implements DurableObject {
  private ws?: WebSocket;
  private seq: number | null = null;
  private botId?: string;
  private hb?: ReturnType<typeof setInterval>;
  private lastAck = true;

  // AGE-182 reconnect/resume state.
  private sessionId?: string;
  private resumeGatewayUrl?: string;
  private resuming = false;        // is the *current* connect() a RESUME attempt
  private reconnecting = false;    // a reconnect is already scheduled
  private reconnectDelay = 1000;   // backoff, reset on READY/RESUMED
  private stopped = false;         // fatal close — do not reconnect
  private reconnectCount = 0;      // observability (QE/AGE-218): total reconnects
  private lastEventAt = 0;         // observability: ts (ms) of last Gateway event

  constructor(private state: DurableObjectState, private env: Env) {}

  async fetch(req: Request): Promise<Response> {
    const { pathname } = new URL(req.url);
    if (pathname === "/start") {
      this.stopped = false;
      await this.connect(false);
      return new Response("connecting\n");
    }
    if (pathname === "/disconnect") {
      // Test affordance (QE): force the socket closed to exercise auto-reconnect.
      // Harmless in prod — the relay should self-heal within the backoff window.
      this.ws?.close(4000, "manual disconnect (test)");
      return new Response("disconnected — auto-reconnect should recover\n");
    }
    if (pathname === "/status") {
      return Response.json({
        connected: !!this.ws,
        botId: this.botId ?? null,
        seq: this.seq,
        lastAck: this.lastAck,
        hasSession: !!this.sessionId,
        reconnecting: this.reconnecting,
        stopped: this.stopped,
        reconnectCount: this.reconnectCount,
        lastEventAt: this.lastEventAt || null,
        msSinceLastEvent: this.lastEventAt ? Date.now() - this.lastEventAt : null,
      });
    }
    return new Response("sentinel-relay — GET /start to connect, /status, /disconnect (test)\n");
  }

  private gatewayUrl(resume: boolean): string {
    if (resume && this.resumeGatewayUrl) {
      // resume_gateway_url is a bare wss host; add version/encoding + use https for fetch.
      const base = this.resumeGatewayUrl.replace(/^wss:/, "https:");
      return `${base}/?v=10&encoding=json`;
    }
    return GATEWAY_URL;
  }

  private async connect(resume: boolean): Promise<void> {
    if (this.ws) return;
    this.resuming = resume;
    const resp = await fetch(this.gatewayUrl(resume), { headers: { Upgrade: "websocket" } });
    const ws = resp.webSocket;
    if (!ws) {
      console.log("[relay] gateway did not return a webSocket, status", resp.status);
      this.scheduleReconnect(resume);  // transient — try again
      return;
    }
    ws.accept();
    this.ws = ws;
    this.lastAck = true;
    console.log("[relay] socket accepted", resume ? "(resume)" : "(fresh)");

    ws.addEventListener("message", (ev) => this.onMessage(ev).catch((e) => console.log("[relay] onMessage err", String(e))));
    ws.addEventListener("close", (ev) => this.onClose(ev.code, ev.reason));
    ws.addEventListener("error", (ev) => console.log("[relay] ws error", String((ev as any).message ?? ev)));
  }

  private onClose(code: number, reason: string): void {
    console.log("[relay] close", code, reason);
    this.cleanupSocket();
    if (this.stopped) return;

    const action = closeAction(code);
    if (action === "fatal") {
      console.log("[relay] fatal close — not reconnecting (check token/intents)");
      this.stopped = true;
      return;
    }
    if (action === "identify") {
      this.sessionId = undefined;  // session gone — reconnect fresh
    }
    this.scheduleReconnect(action === "resume");
  }

  private scheduleReconnect(resume: boolean): void {
    if (this.reconnecting || this.stopped) return;
    this.reconnecting = true;
    this.reconnectCount += 1;
    const delay = this.reconnectDelay;
    this.reconnectDelay = nextDelay(this.reconnectDelay);
    console.log("[relay] reconnecting in", delay, "ms", resume ? "(resume)" : "(fresh)");
    setTimeout(() => {
      this.reconnecting = false;
      this.connect(resume && !!this.sessionId).catch((e) => {
        console.log("[relay] reconnect failed", String(e));
        this.scheduleReconnect(resume);
      });
    }, delay);
  }

  private cleanupSocket(): void {
    if (this.hb) { clearInterval(this.hb); this.hb = undefined; }
    this.ws = undefined;
  }

  private send(obj: unknown): void {
    this.ws?.send(JSON.stringify(obj));
  }

  private async onMessage(ev: MessageEvent): Promise<void> {
    this.lastEventAt = Date.now();
    const raw = typeof ev.data === "string" ? ev.data : new TextDecoder().decode(ev.data as ArrayBuffer);
    const { op, t, s, d } = JSON.parse(raw);
    if (s !== null && s !== undefined) this.seq = s;

    switch (op) {
      case 10: { // HELLO — start heartbeat, then RESUME or IDENTIFY
        const interval: number = d.heartbeat_interval;
        this.hb = setInterval(() => {
          if (!this.lastAck) { console.log("[relay] missed heartbeat ACK — closing"); this.ws?.close(4000, "no ack"); return; }
          this.lastAck = false;
          this.send({ op: 1, d: this.seq });
        }, interval);
        if (this.resuming && this.sessionId) {
          this.send({ op: 6, d: { token: this.env.DISCORD_SENTINEL_TOKEN, session_id: this.sessionId, seq: this.seq } });
          console.log("[relay] resuming session; hb", interval);
        } else {
          this.send({
            op: 2,
            d: {
              token: this.env.DISCORD_SENTINEL_TOKEN,
              intents: INTENTS,
              properties: { os: "linux", browser: "sentinel", device: "sentinel" },
            },
          });
          console.log("[relay] identified; hb", interval);
        }
        return;
      }
      case 1: // Discord asked us to heartbeat now
        this.send({ op: 1, d: this.seq });
        return;
      case 7: // Reconnect — close and resume
        console.log("[relay] op 7 reconnect requested");
        this.ws?.close(4901, "reconnect");
        return;
      case 9: // Invalid Session — d is whether it's resumable
        console.log("[relay] op 9 invalid session, resumable:", d);
        if (!d) this.sessionId = undefined;
        this.ws?.close(d ? 4902 : 4007, "invalid session");
        return;
      case 11: // HEARTBEAT ACK
        this.lastAck = true;
        return;
      case 0: // DISPATCH
        if (t === "READY") {
          this.botId = d.user?.id;
          this.sessionId = d.session_id;
          this.resumeGatewayUrl = d.resume_gateway_url;
          this.reconnectDelay = 1000;
          console.log("[relay] READY as", d.user?.username, this.botId);
        } else if (t === "RESUMED") {
          this.reconnectDelay = 1000;
          console.log("[relay] RESUMED");
        } else if (t === "MESSAGE_CREATE") {
          const mentioned = Array.isArray(d.mentions) && d.mentions.some((m: any) => m.id === this.botId);
          if (d.author?.id !== this.botId && mentioned) {
            const prompt = String(d.content || "").replace(new RegExp(`<@!?${this.botId}>`, "g"), "").trim();
            console.log("[relay] mention from", d.author?.username, "-", prompt);
            await this.reply(d.channel_id, "🔎 _Sentinel is looking into that…_");
            await this.invokeAgent(d.channel_id, prompt);
          }
        }
        return;
    }
  }

  private async reply(channelId: string, content: string): Promise<void> {
    const r = await fetch(`${API}/channels/${channelId}/messages`, {
      method: "POST",
      headers: {
        Authorization: `Bot ${this.env.DISCORD_SENTINEL_TOKEN}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ content }),
    });
    console.log("[relay] reply status", r.status);
  }

  // SigV4-signed async invoke of the agent Lambda. The Lambda runs the tool
  // loop and posts the final reply to the channel itself (Event = fire-and-
  // forget, so the DO's event loop isn't blocked for the ~20s agent run).
  private async invokeAgent(channelId: string, message: string): Promise<void> {
    const aws = new AwsClient({
      accessKeyId: this.env.AWS_ACCESS_KEY_ID,
      secretAccessKey: this.env.AWS_SECRET_ACCESS_KEY,
      region: this.env.AWS_REGION,
      service: "lambda",
    });
    const url = `https://lambda.${this.env.AWS_REGION}.amazonaws.com/2015-03-31/functions/${this.env.LAMBDA_NAME}/invocations`;
    const r = await aws.fetch(url, {
      method: "POST",
      headers: { "X-Amz-Invocation-Type": "Event" },
      body: JSON.stringify({ mode: "sentinel", channel_id: channelId, message }),
    });
    console.log("[relay] lambda invoke status", r.status);
  }
}
