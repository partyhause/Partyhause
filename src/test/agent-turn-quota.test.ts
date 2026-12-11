import { afterEach, describe, expect, it, vi } from 'vitest';

import { AgentQuotaError, Harness } from '@partyhause/agentic-harness';

function harness() {
  return new Harness({
    llm: { baseUrl: 'http://llm.invalid', apiKey: 'unused', model: 'unused' },
    clients: {},
    quota: {
      baseUrl: 'http://partyhause.invalid',
      headers: { Authorization: 'Bearer user-token' },
    },
  });
}

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('agent turn quota lifecycle', () => {
  it('claims once before the loop and settles completed once after it', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(json(201, { success: true, turn_id: 'turn-1' }))
      .mockResolvedValueOnce(json(200, { success: true, settled: true, source: 'llm' }));
    vi.stubGlobal('fetch', fetchMock);
    const agent = harness();
    agent.complete = async () => ({ role: 'assistant', content: 'Done' });

    const result = await agent.run([{ role: 'user', content: 'Plan it' }]);

    expect(result.finalAnswer).toBe('Done');
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock.mock.calls[0][0]).toBe('http://partyhause.invalid/api/ai/agent/turns/');
    expect(fetchMock.mock.calls[0][1].method).toBe('POST');
    expect(fetchMock.mock.calls[1][0]).toBe('http://partyhause.invalid/api/ai/agent/turns/turn-1/');
    expect(fetchMock.mock.calls[1][1].method).toBe('PATCH');
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({ outcome: 'completed' });
  });

  it('settles failed when the LLM loop throws', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(json(201, { success: true, turn_id: 'turn-2' }))
      .mockResolvedValueOnce(json(200, { success: true, settled: true, source: 'failed' }));
    vi.stubGlobal('fetch', fetchMock);
    const agent = harness();
    agent.complete = async () => { throw new Error('Provider unavailable'); };

    await expect(agent.run([{ role: 'user', content: 'Plan it' }])).rejects.toThrow('Provider unavailable');

    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({ outcome: 'failed' });
  });

  it('surfaces a 402 before any LLM call and does not settle an unclaimed turn', async () => {
    const fetchMock = vi.fn().mockResolvedValue(json(402, {
      error: 'Your free turns are used up.',
      code: 'PAYMENT_REQUIRED',
      paywall: { reason: 'free_quota_exhausted' },
    }));
    vi.stubGlobal('fetch', fetchMock);
    const agent = harness();
    let completions = 0;
    agent.complete = async () => {
      completions += 1;
      return { role: 'assistant', content: 'Should not run' };
    };

    const failure = await agent.run([{ role: 'user', content: 'Plan it' }]).catch((error: unknown) => error);

    expect(failure).toBeInstanceOf(AgentQuotaError);
    expect(failure).toMatchObject({ status: 402 });
    expect(completions).toBe(0);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('does not settle an entitled turn with no usage row', async () => {
    const fetchMock = vi.fn().mockResolvedValue(json(200, {
      success: true,
      turn_id: null,
      entitled: true,
    }));
    vi.stubGlobal('fetch', fetchMock);
    const agent = harness();
    agent.complete = async () => ({ role: 'assistant', content: 'Done' });

    await agent.run([{ role: 'user', content: 'Plan it' }]);

    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
