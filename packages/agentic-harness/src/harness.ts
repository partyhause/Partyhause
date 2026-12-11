/**
 * Agentic harness.
 *
 * Owns a registry of MCP clients (stdio + SSE), discovers their tools, and runs
 * the agent loop against an LLM. The harness itself never speaks directly to a
 * tool — it routes every call through the matching MCP client.
 */

import { randomUUID } from 'node:crypto';

import type { McpTransport } from './mcp/transport.js';
import { StdioMcpTransport } from './mcp/stdio.js';
import { SseMcpTransport } from './mcp/sse.js';
import { StreamableHttpMcpTransport } from './mcp/streamable-http.js';
import type { CallToolParams, McpTool } from './mcp/protocol.js';
import { initialize } from './mcp/client.js';
import { OpenAIRuntime } from './agent/llm.js';
import { ToolSchemaRegistry } from './agent/validate-args.js';
import type { AgentMessage, AgentRuntime, AgentTurnResult } from './agent/loop.js';
import { runAgentLoop } from './agent/loop.js';

export interface HarnessOptions {
  /** LLM provider options. */
  llm: {
    baseUrl: string;
    apiKey: string;
    model: string;
    temperature?: number;
    topP?: number;
    maxTokens?: number;
    seed?: number;
  };
  /** MCP clients to connect. */
  clients: Record<string, McpClientConfig>;
  /** Agent loop options. */
  loop?: { maxSteps?: number; echoToolResults?: boolean };
}

export interface McpClientConfig {
  /** Stdio server: command + args. */
  stdio?: { command: string; args?: string[]; env?: Record<string, string> };
  /** SSE server: base URL. */
  sse?: { baseUrl: string; headers?: Record<string, string> };
  /** Streamable HTTP server: MCP endpoint URL. */
  http?: { url: string; headers?: Record<string, string> };
  /** Human name used to attribute tools. Defaults to the transport kind. */
  name?: string;
}

/** One connected MCP client with its discovered tools. */
interface ConnectedClient {
  transport: McpTransport;
  tools: McpTool[];
}

/** The harness: connect clients, run agents, shut down cleanly. */
export class Harness implements AgentRuntime {
  private readonly clients = new Map<string, ConnectedClient>();
  private readonly options: Required<HarnessOptions>;
  private readonly schemas = new ToolSchemaRegistry();
  private llm: OpenAIRuntime | null = null;

  constructor(options: HarnessOptions) {
    this.options = {
      llm: {
        baseUrl: options.llm.baseUrl,
        apiKey: options.llm.apiKey,
        model: options.llm.model,
        temperature: options.llm.temperature ?? 1,
        topP: options.llm.topP ?? 0.95,
        maxTokens: options.llm.maxTokens ?? 16384,
        seed: options.llm.seed ?? 42,
      },
      clients: options.clients,
      loop: { maxSteps: options.loop?.maxSteps ?? 10, echoToolResults: options.loop?.echoToolResults ?? true },
    };
  }

  /** Connect to every configured MCP client and discover their tools. */
  async connect(): Promise<void> {
    const entries = Object.entries(this.options.clients);
    await Promise.all(
      entries.map(async ([key, cfg]: [string, McpClientConfig]) => {
        let transport: McpTransport;
        let name = cfg.name ?? key;

        if (cfg.stdio) {
          transport = StdioMcpTransport.create(cfg.stdio.command, cfg.stdio.args, cfg.stdio.env);
          name = cfg.name ?? `stdio:${cfg.stdio.command}`;
        } else if (cfg.http) {
          transport = StreamableHttpMcpTransport.create(cfg.http.url, cfg.http.headers);
          name = cfg.name ?? `http:${cfg.http.url}`;
        } else if (cfg.sse) {
          transport = SseMcpTransport.create(cfg.sse.baseUrl, cfg.sse.headers);
          name = cfg.name ?? `sse:${cfg.sse.baseUrl}`;
        } else {
          throw new Error(`MCP client '${key}' must specify stdio, http or sse`);
        }

        await transport.connect();
        const initialized = await initialize(transport);
        // `<key>|<name>` rather than the display name: two stdio clients can
        // both resolve to the same command-and-name pair, and a collision here
        // silently hides one client's tools (see `resolveServer`).
        const server = `${key}|${name}`;
        const tools = initialized.tools.map((t) => ({ ...t, server }));

        this.clients.set(key, { transport, tools });
        this.schemas.register(tools);
      })
    );

    // Tool names are what the LLM sees, so they must identify one implementation
    // across the whole registry. Reject a collision at discovery rather than
    // letting the loop's name lookup silently choose whichever client connected
    // first.
    const owners = new Map<string, string>();
    for (const [key, client] of this.clients) {
      for (const tool of client.tools) {
        const previous = owners.get(tool.name);
        if (previous && previous !== key) {
          throw new Error(
            `MCP tool '${tool.name}' is exposed by both '${previous}' and '${key}'. ` +
              'Tool names must be unique across connected clients.'
          );
        }
        owners.set(tool.name, key);
      }
    }
  }

  /** All discovered tools across all connected clients, with server attribution. */
  get tools(): McpTool[] {
    return [...this.clients.values()].flatMap((c) => c.tools);
  }

  /**
   * Execute a tool call routed to the MCP client that owns it.
   *
   * `server` is the value `McpTool.server` carries, which discovery sets to the
   * client KEY plus its resolved name (`<key>|<name>`). Accepting the legacy
   * `''` is deliberate so old callers do not crash, but it resolves by scanning
   * every client for the first tool of that name — the insertion-order
   * behaviour that made a second server's identically-named tool unreachable.
   *
   * A name owned by two clients is a configuration error, not something to
   * silently resolve: it throws, so the collision is caught at connect time
   * (see `connect`) rather than at a random tool call.
   */
  async callTool(server: string, name: string, args: Record<string, unknown>): Promise<unknown> {
    const requested = this.resolveServer(server, name);

    const client = this.clients.get(requested.key);
    if (!client) {
      throw new Error(`Tool '${name}' not found on any connected MCP client`);
    }

    const result = await client.transport.request<{
      content: Array<{ type: string; text?: string }>;
      isError?: boolean;
    }>({
      jsonrpc: '2.0',
      id: randomUUID(),
      method: 'tools/call',
      params: { name, arguments: args } as CallToolParams,
    });
    const content = result.content?.map((c) => c.text ?? c).join('\n') ?? result;
    // Preserve MCP's error channel. Returning the same text shape for success
    // and failure let the model treat a denied write as an accomplished one.
    if (result.isError) return { error: content };
    return content;
  }

  /**
   * Map a `(server, name)` pair onto the client that owns that tool.
   *
   * `server` is normally the exact `McpTool.server` string; a bare server name
   * or an empty string still resolves so a hand-written caller keeps working.
   */
  private resolveServer(server: string, name: string): { key: string } {
    if (server) {
      // Exact key or the derived "<key>|<name>" form.
      if (this.clients.has(server)) return { key: server };
      const beforePipe = server.split('|')[0];
      if (this.clients.has(beforePipe)) return { key: beforePipe };
      throw new Error(`Unknown MCP server '${server}' for tool '${name}'`);
    }

    // Legacy path: find every client exposing this tool name.
    const owners = [...this.clients.entries()].filter(([, c]) =>
      c.tools.some((t) => t.name === name)
    );
    if (owners.length === 0) {
      throw new Error(`Tool '${name}' not found on any connected MCP client`);
    }
    if (owners.length > 1) {
      // Not a silent first-wins: name the colliding clients so the operator
      // can rename one, and so the failure is diagnosable from the error
      // alone without reading the config.
      throw new Error(
        `Tool '${name}' is exposed by multiple MCP clients (${owners
          .map(([k]) => k)
          .join(', ')}). Rename it on one server or route the call with its server.`
      );
    }
    return { key: owners[0][0] };
  }

  /** Ask the LLM for the next assistant message given the conversation. */
  async complete(messages: AgentMessage[], tools: McpTool[]): Promise<AgentMessage> {
    if (!this.llm) {
      this.llm = new OpenAIRuntime(this.options.llm);
    }
    return this.llm.complete(messages, tools);
  }

  /** Run one agent turn: LLM decides tools, harness executes them via MCP. */
  async run(messages: AgentMessage[], options?: { maxSteps?: number }): Promise<AgentTurnResult> {
    return runAgentLoop(this, messages, this.tools, {
      ...this.options.loop,
      ...options,
      schemas: this.schemas,
    });
  }

  /** One-shot: system + user, run to completion, return final answer. */
  async ask(system: string, user: string, options?: { maxSteps?: number }): Promise<string> {
    const result = await this.run(
      [
        { role: 'system', content: system },
        { role: 'user', content: user },
      ],
      options
    );
    if (!result.finished || !result.finalAnswer) {
      throw new Error('Agent did not produce a final answer');
    }
    return result.finalAnswer;
  }

  /** Close every MCP transport. */
  async close(): Promise<void> {
    await Promise.all([...this.clients.values()].map((c) => c.transport.close()));
    this.clients.clear();
  }
}
