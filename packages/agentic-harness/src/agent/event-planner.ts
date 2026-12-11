import { z } from 'zod';

import { Harness } from '../harness.js';
import type { AgentMessage } from './loop.js';

const eventPlanSchema = z.object({
  steps: z.array(z.object({
    tool: z.string(),
    args: z.record(z.unknown()),
    rationale: z.string(),
  })),
});

export type EventPlan = z.infer<typeof eventPlanSchema>;

export interface AgentSession {
  id: string;
  userId: string;
  eventId?: string;
  messages: AgentMessage[];
  plan?: EventPlan;
  lastCritique?: string;
}

export class EventPlannerAgent {
  private harness: Harness;
  private sessions = new Map<string, AgentSession>();

  constructor(harness: Harness) {
    this.harness = harness;
  }

  private getSession(userId: string, eventId?: string): AgentSession {
    const id = `${userId}:${eventId ?? 'global'}`;
    if (!this.sessions.has(id)) {
      this.sessions.set(id, { id, userId, eventId, messages: [] });
    }
    return this.sessions.get(id)!;
  }

  private async critiquePlan(plan: EventPlan, context: string): Promise<string> {
    const critiquePrompt = `Critique this event planning plan for correctness, missing data, and conflicts. Context: ${context}\nPlan: ${JSON.stringify(plan)}\nReturn a short critique.`;
    const res = await this.harness.run([{ role: 'user', content: critiquePrompt }], { maxSteps: 2 });
    return res.finalAnswer ?? 'No critique';
  }

  async converse(userId: string, userMessage: string, eventId?: string): Promise<string> {
    const session = this.getSession(userId, eventId);
    session.messages.push({ role: 'user', content: userMessage });

    // Advertise only tools discovered from connected MCP servers. The previous
    // fixed prompt claimed timeline and liveday access even when neither was
    // configured, which invited the model to hallucinate unavailable calls.
    const availableTools = this.harness.tools.map((tool) => tool.name).join(', ') || 'none';
    const eventScope = eventId
      ? `The current event id is ${eventId}; use it for event-scoped tools unless the user explicitly names another event they own.`
      : 'No event is selected. Ask for one before calling an event-scoped tool.';
    const system = `You are an intelligent event planning assistant for PartyHause. Available tools: ${availableTools}. ${eventScope} Read current state before changing it, ask clarifying questions when needed, and never claim a change succeeded unless its tool result confirms it.`;

    const messages: AgentMessage[] = [
      { role: 'system', content: system },
      ...session.messages
    ];

    const result = await this.harness.run(messages, { maxSteps: 10 });
    session.messages.push({ role: 'assistant', content: result.finalAnswer ?? '' });
    return result.finalAnswer ?? '';
  }

  async planEvent(userId: string, goal: string, eventId?: string): Promise<{ plan: EventPlan; critique: string }> {
    const planPrompt = `Create a step-by-step plan to achieve: ${goal}. Use only the available MCP tools. Output JSON with steps.`;
    const planResult = await this.harness.run([{ role: 'user', content: planPrompt }], { maxSteps: 5 });
    let plan: EventPlan;
    try {
      plan = eventPlanSchema.parse(JSON.parse(planResult.finalAnswer ?? '{}'));
    } catch {
      // Prose around JSON used to become an uncaught SyntaxError; an invalid
      // shape used to flow into executePlan as if it were a real plan.
      throw new Error('Planner did not return a valid event plan');
    }
    this.getSession(userId, eventId).plan = plan;
    const critique = await this.critiquePlan(plan, goal);
    return { plan, critique };
  }

  async executePlan(userId: string, eventId: string): Promise<string> {
    const session = this.getSession(userId, eventId);
    if (!session.plan) return 'No plan exists';
    const result = await this.harness.run([{ role: 'user', content: `Execute plan: ${JSON.stringify(session.plan)}` }], { maxSteps: 15 });
    return result.finalAnswer ?? '';
  }
}
