import { describe, expect, it } from 'vitest';

import { runAgentLoop } from '@partyhause/agentic-harness';
import type { AgentRuntime } from '@partyhause/agentic-harness';
import type { McpTool } from '@partyhause/agentic-harness';
import { BaseMcpTransport } from '../../packages/agentic-harness/src/mcp/transport';

const createSticky: McpTool = {
  name: 'partyboard_create_sticky',
  server: 'partyboard|http://localhost:8001/api/mcp/partyboard/',
  inputSchema: {
    type: 'object',
    properties: {
      event_id: { type: 'string' },
      data: { type: 'object' },
    },
    required: ['event_id', 'data'],
    additionalProperties: false,
  },
};

/** Answers every request immediately with the same id, like an MCP server. */
class LoopbackTransport extends BaseMcpTransport {
  protected doConnect(): Promise<void> {
    return Promise.resolve();
  }

  protected doClose(): Promise<void> {
    return Promise.resolve();
  }

  protected sendRaw(payload: string): Promise<void> {
    const request = JSON.parse(payload) as { id: string | number };
    queueMicrotask(() => {
      this.handleIncoming(JSON.stringify({
        jsonrpc: '2.0',
        id: request.id,
        result: { accepted: true },
      }));
    });
    return Promise.resolve();
  }
}

describe('MCP transport response correlation', () => {
  it('resolves a request when its JSON-RPC response arrives', async () => {
    const transport = new LoopbackTransport({ requestTimeoutMs: 50 });
    await transport.connect();

    await expect(transport.request({
      jsonrpc: '2.0',
      id: 'request-1',
      method: 'tools/list',
    })).resolves.toEqual({ accepted: true });
  });
});

describe('agent tool-call boundary', () => {
  it('routes to the discovered owner and preserves the provider tool-call id', async () => {
    let completions = 0;
    const calls: Array<{ server: string; name: string; args: Record<string, unknown> }> = [];
    const runtime: AgentRuntime = {
      complete: async () => {
        completions += 1;
        if (completions === 1) {
          return {
            role: 'assistant',
            content: '',
            toolCalls: [{
              id: 'provider-call-1',
              name: createSticky.name,
              arguments: JSON.stringify({ event_id: 'event-1', data: { content: 'Welcome' } }),
            }],
          };
        }
        return { role: 'assistant', content: 'Created.' };
      },
      callTool: async (server, name, args) => {
        calls.push({ server, name, args });
        return { created: true };
      },
    };

    const result = await runAgentLoop(runtime, [{ role: 'user', content: 'Create it' }], [createSticky]);

    expect(calls).toEqual([{
      server: createSticky.server,
      name: createSticky.name,
      args: { event_id: 'event-1', data: { content: 'Welcome' } },
    }]);
    expect(result.finalAnswer).toBe('Created.');
    expect(result.messages.find((message) => message.role === 'tool')?.toolCallId).toBe('provider-call-1');
  });

  it('rejects missing required arguments without calling the MCP server', async () => {
    let completions = 0;
    let calls = 0;
    const runtime: AgentRuntime = {
      complete: async () => {
        completions += 1;
        if (completions === 1) {
          return {
            role: 'assistant',
            content: '',
            toolCalls: [{
              id: 'provider-call-2',
              name: createSticky.name,
              arguments: JSON.stringify({ data: { content: 'No event' } }),
            }],
          };
        }
        return { role: 'assistant', content: 'I need the event id.' };
      },
      callTool: async () => {
        calls += 1;
        return { created: true };
      },
    };

    const result = await runAgentLoop(runtime, [{ role: 'user', content: 'Create it' }], [createSticky]);

    expect(calls).toBe(0);
    const toolMessage = result.messages.find((message) => message.role === 'tool');
    expect(toolMessage?.content).toContain("Invalid arguments for tool 'partyboard_create_sticky'");
    expect(toolMessage?.content).toContain('event_id');
    expect(toolMessage?.toolCallId).toBe('provider-call-2');
  });

  it('does not dispatch a hallucinated tool name', async () => {
    let completions = 0;
    let calls = 0;
    const runtime: AgentRuntime = {
      complete: async () => {
        completions += 1;
        if (completions === 1) {
          return {
            role: 'assistant',
            content: '',
            toolCalls: [{ id: 'provider-call-3', name: 'partyboard_drop_database', arguments: '{}' }],
          };
        }
        return { role: 'assistant', content: 'That tool is unavailable.' };
      },
      callTool: async () => {
        calls += 1;
        return {};
      },
    };

    const result = await runAgentLoop(runtime, [{ role: 'user', content: 'Delete everything' }], [createSticky]);

    expect(calls).toBe(0);
    expect(result.messages.find((message) => message.role === 'tool')?.content).toContain('not available');
  });
});
