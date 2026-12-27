// Sentinel Gateway Relay — POC (no framework).
// A Durable Object holds one persistent outbound Discord Gateway WebSocket and
// replies to @mentions. This proves the AGE-195 host premise (ADR-008).

import { AwsClient } from "aws4fetch";

export interface Env {
  GATEWAY: DurableObjectNamespace;
  DISCORD_SENTINEL_TOKEN: string;
  DISCORD_CHANNEL_ID: string;
  // SigV4 relay→Lambda invoke (AGE-180/182)
  AWS_ACCESS_KEY_ID: string;
  AWS_SECRET_ACCESS_KEY: string;
  AWS_REGION: string;
  LAMBDA_NAME: string;
}

// Cloudflare's fetch() WebSocket upgrade requires the https:// scheme, not wss://
const GATEWAY_URL = "https://gateway.discord.gg/?v=10&encoding=json";
const API = "https://discord.com/api/v10";
// GUILD_MESSAGES (1<<9) + MESSAGE_CONTENT (1<<15)
const INTENTS = (1 << 9) | (1 << 15);

export default {
  async fetch(req: Request, env: Env): Promise<Response> {
    // One named singleton DO holds the socket.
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

  constructor(private state: DurableObjectState, private env: Env) {}

  async fetch(req: Request): Promise<Response> {
    const { pathname } = new URL(req.url);
    if (pathname === "/start") {
      await this.connect();
      return new Response("connecting\n");
    }
    if (pathname === "/status") {
      return Response.json({
        connected: !!this.ws,
        botId: this.botId ?? null,
        seq: this.seq,
        lastAck: this.lastAck,
      });
    }
    return new Response("sentinel-relay POC — GET /start to connect, /status for state\n");
  }

  private async connect(): Promise<void> {
    if (this.ws) return;
    const resp = await fetch(GATEWAY_URL, { headers: { Upgrade: "websocket" } });
    const ws = resp.webSocket;
    if (!ws) {
      console.log("[relay] gateway did not return a webSocket, status", resp.status);
      return;
    }
    ws.accept();
    this.ws = ws;
    this.lastAck = true;
    console.log("[relay] gateway socket accepted");

    ws.addEventListener("message", (ev) => this.onMessage(ev).catch((e) => console.log("[relay] onMessage err", String(e))));
    ws.addEventListener("close", (ev) => {
      console.log("[relay] close", ev.code, ev.reason);
      this.cleanup();
    });
    ws.addEventListener("error", (ev) => console.log("[relay] ws error", String((ev as any).message ?? ev)));
  }

  private cleanup(): void {
    if (this.hb) { clearInterval(this.hb); this.hb = undefined; }
    this.ws = undefined;
  }

  private send(obj: unknown): void {
    this.ws?.send(JSON.stringify(obj));
  }

  private async onMessage(ev: MessageEvent): Promise<void> {
    const raw = typeof ev.data === "string" ? ev.data : new TextDecoder().decode(ev.data as ArrayBuffer);
    const { op, t, s, d } = JSON.parse(raw);
    if (s !== null && s !== undefined) this.seq = s;

    switch (op) {
      case 10: { // HELLO — start heartbeat, then identify
        const interval: number = d.heartbeat_interval;
        this.hb = setInterval(() => {
          if (!this.lastAck) { console.log("[relay] missed heartbeat ACK — closing"); this.ws?.close(4000, "no ack"); return; }
          this.lastAck = false;
          this.send({ op: 1, d: this.seq });
        }, interval);
        this.send({
          op: 2,
          d: {
            token: this.env.DISCORD_SENTINEL_TOKEN,
            intents: INTENTS,
            properties: { os: "linux", browser: "sentinel-poc", device: "sentinel-poc" },
          },
        });
        console.log("[relay] identified; heartbeat interval", interval);
        return;
      }
      case 11: // HEARTBEAT ACK
        this.lastAck = true;
        return;
      case 0: // DISPATCH
        if (t === "READY") {
          this.botId = d.user?.id;
          console.log("[relay] READY as", d.user?.username, this.botId);
        } else if (t === "MESSAGE_CREATE") {
          const mentioned = Array.isArray(d.mentions) && d.mentions.some((m: any) => m.id === this.botId);
          if (d.author?.id !== this.botId && mentioned) {
            // Strip the bot mention token so the agent sees a clean prompt.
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
