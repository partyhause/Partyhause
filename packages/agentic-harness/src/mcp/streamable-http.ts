/**
 * MCP Streamable HTTP transport.
 *
 * A single HTTP endpoint accepts JSON-RPC POSTs and answers either JSON or an
 * SSE event stream. Unlike `SseMcpTransport`, this needs no browser
 * `EventSource`, so it works in the Node process that hosts the planning agent
 * and matches the Django-native MCP endpoints.
 */

import { BaseMcpTransport } from './transport.js';

export interface StreamableHttpMcpTransportOptions {
  /** Absolute MCP endpoint URL. */
  url: string;
  /** Authentication and any other caller-supplied headers. */
  headers?: Record<string, string>;
  /** Milliseconds to wait for a response. Default 30s. */
  requestTimeoutMs?: number;
}

export class StreamableHttpMcpTransport extends BaseMcpTransport {
  private sessionId: string | null = null;

  constructor(private readonly options: StreamableHttpMcpTransportOptions) {
    super(options);
  }

  protected async doConnect(): Promise<void> {
    // Streamable HTTP has no persistent connection to open. The initialize
    // request performs the handshake and may return a session id.
  }

  protected async doClose(): Promise<void> {
    this.sessionId = null;
  }

  protected async sendRaw(payload: string): Promise<void> {
    const headers: Record<string, string> = {
      Accept: 'application/json, text/event-stream',
      'Content-Type': 'application/json',
      ...this.options.headers,
    };
    if (this.sessionId) headers['Mcp-Session-Id'] = this.sessionId;

    const response = await fetch(this.options.url, {
      method: 'POST',
      headers,
      body: payload,
    });

    const sessionId = response.headers.get('mcp-session-id');
    if (sessionId) this.sessionId = sessionId;

    if (!response.ok) {
      const body = await response.text().catch(() => '');
      throw new Error(
        `MCP HTTP request failed: ${response.status} ${response.statusText}${
          body ? `: ${body}` : ''
        }`
      );
    }

    // Notifications commonly answer 202/204 with no body.
    const body = await response.text();
    if (!body) return;

    const contentType = response.headers.get('content-type') ?? '';
    if (contentType.includes('text/event-stream')) {
      for (const event of body.split(/\r?\n\r?\n/)) {
        const data = event
          .split(/\r?\n/)
          .filter((line) => line.startsWith('data:'))
          .map((line) => line.slice(5).trimStart())
          .join('\n');
        if (data && data !== '[DONE]') this.handleIncoming(data);
      }
      return;
    }

    this.handleIncoming(body);
  }

  static create(
    url: string,
    headers?: Record<string, string>
  ): StreamableHttpMcpTransport {
    return new StreamableHttpMcpTransport({ url, headers });
  }
}