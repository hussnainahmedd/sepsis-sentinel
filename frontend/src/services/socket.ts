import type { WsEvent } from "../types/contracts";

type Handler = (event: WsEvent) => void;

/** Single WebSocket to /ws/clinical-stream with backoff reconnect.
 *  The UI is honest about connection state: if the socket drops, the
 *  top bar says so and polling keeps the app usable. */
export class ClinicalSocket {
  private ws: WebSocket | null = null;
  private handlers = new Set<Handler>();
  private statusHandlers = new Set<(connected: boolean) => void>();
  private retries = 0;
  private stopped = false;
  private pingTimer: number | undefined;

  connect(): void {
    this.stopped = false;
    const base = import.meta.env.VITE_API_URL as string | undefined;
    const url = base
      ? `${base.replace(/^http/, "ws")}/ws/clinical-stream`
      : `${window.location.protocol === "https:" ? "wss" : "ws"}://${window.location.host}/ws/clinical-stream`;
    this.ws = new WebSocket(url);

    this.ws.onopen = () => {
      this.retries = 0;
      this.statusHandlers.forEach((h) => h(true));
      this.pingTimer = window.setInterval(() => {
        this.ws?.readyState === WebSocket.OPEN && this.ws.send("ping");
      }, 25000);
    };
    this.ws.onmessage = (msg) => {
      try {
        const event = JSON.parse(msg.data) as WsEvent;
        this.handlers.forEach((h) => h(event));
      } catch {
        /* non-JSON keep-alive */
      }
    };
    this.ws.onclose = () => {
      window.clearInterval(this.pingTimer);
      this.statusHandlers.forEach((h) => h(false));
      if (!this.stopped) {
        this.retries += 1;
        const delay = Math.min(8000, 800 * this.retries);
        window.setTimeout(() => !this.stopped && this.connect(), delay);
      }
    };
    this.ws.onerror = () => this.ws?.close();
  }

  disconnect(): void {
    this.stopped = true;
    this.ws?.close();
  }

  onEvent(handler: Handler): () => void {
    this.handlers.add(handler);
    return () => this.handlers.delete(handler);
  }

  onStatus(handler: (connected: boolean) => void): () => void {
    this.statusHandlers.add(handler);
    return () => this.statusHandlers.delete(handler);
  }
}

export const clinicalSocket = new ClinicalSocket();
