/**
 * Tool-argument validation.
 *
 * The agent loop used to `JSON.parse` whatever the model emitted and forward it
 * to `tools/call` untouched. That is an unvalidated write primitive: a model
 * that invents a field, drops `eventId`, or echoes an injected instruction as
 * an argument reached the MCP server raw, and the server had to defend itself
 * against shapes it never declared.
 *
 * `McpTool.inputSchema` is a JSON Schema document, so it is compiled once per
 * tool at discovery and reused for every call. No dependency is added; zod is
 * already a runtime dependency of this package.
 */

import { z } from 'zod';
import type { McpTool } from '../mcp/protocol.js';

type JsonSchema = Record<string, unknown>;

/**
 * Compile a JSON Schema object into a zod validator.
 *
 * Supports the subset MCP tool schemas actually use: `object` (with
 * `properties`, `required`, `additionalProperties: false`), `string`, `number`
 * / `integer`, `boolean`, `array`, `enum`, `null`. Anything unrecognised —
 * including a schema that omits `type` — compiles to `z.unknown()`, which
 * accepts everything: an unrecognised schema must not become a silent reject
 * of every call, because that turns a validation gap into an outage.
 */
function compile(schema: unknown): z.ZodTypeAny {
  if (!schema || typeof schema !== 'object') return z.unknown();
  const node = schema as JsonSchema;

  if (Array.isArray(node.enum)) {
    const values = node.enum;
    // An empty enum is a server bug and z.enum throws on it. Accept anything
    // rather than crash discovery over one malformed tool.
    if (values.length === 0) return z.unknown();
    const first = values[0];
    if (typeof first === 'string') return z.enum(values as [string, ...string[]]);
    return z.any().refine(
      (value: unknown) => values.includes(value),
      { message: `must be one of: ${values.join(', ')}` }
    );
  }

  const type = node.type;

  // `properties` without a declared `type` is still an object to JSON Schema.
  if (type === 'object' || node.properties) {
    const properties = (node.properties ?? {}) as Record<string, unknown>;
    const required = Array.isArray(node.required)
      ? new Set(node.required as string[])
      : new Set<string>();
    const strict = node.additionalProperties === false;

    const shape: Record<string, z.ZodTypeAny> = {};
    for (const [key, sub] of Object.entries(properties)) {
      const compiled = compile(sub);
      shape[key] = required.has(key) ? compiled : compiled.optional();
    }

    const base = z.object(shape);
    // `additionalProperties: false` is a contract statement: a field the schema
    // does not name is a caller bug, so reject it rather than pass it through.
    return strict ? base.strict() : base.passthrough();
  }

  if (type === 'string') {
    let validator = z.string();
    if (typeof node.minLength === 'number') validator = validator.min(node.minLength);
    if (typeof node.maxLength === 'number') validator = validator.max(node.maxLength);
    if (typeof node.pattern === 'string') {
      // A pattern the JS engine cannot compile is a server bug; surface it as
      // an unconstrained string rather than throwing mid-call.
      try {
        validator = validator.regex(new RegExp(node.pattern));
      } catch {
        /* leave the validator unconstrained */
      }
    }
    return validator;
  }

  if (type === 'number' || type === 'integer') {
    let validator = z.number();
    if (type === 'integer') validator = validator.int();
    if (typeof node.minimum === 'number') validator = validator.min(node.minimum);
    if (typeof node.maximum === 'number') validator = validator.max(node.maximum);
    return validator;
  }

  if (type === 'boolean') return z.boolean();
  if (type === 'array') return z.array(compile(node.items ?? {}));
  if (type === 'null') return z.null();

  return z.unknown();
}

/**
 * Compiled validators, keyed by `<server>|<toolName>`.
 *
 * A `Map` rather than a `Record`: keys are composite, built at runtime from
 * discovery output, and lookups happen on every tool call.
 */
export class ToolSchemaRegistry {
  private readonly validators = new Map<string, z.ZodTypeAny>();

  /** Compile and cache every tool's schema. Call once after discovery. */
  register(tools: McpTool[]): void {
    for (const tool of tools) {
      this.validators.set(`${tool.server}|${tool.name}`, compile(tool.inputSchema));
    }
  }

  /**
   * Validate arguments for a named tool.
   *
   * Returns the parsed value on success. On failure the message names the tool
   * and every offending path, so the model can correct its next attempt
   * instead of looping on the same shape.
   *
   * A tool with no registered schema passes through untouched: nothing was
   * declared, so nothing can be enforced, and blocking an undeclared tool
   * would turn a validation gap into an outage.
   */
  validate(
    server: string,
    name: string,
    args: Record<string, unknown>
  ): { ok: true; value: Record<string, unknown> } | { ok: false; error: string } {
    const validator = this.validators.get(`${server}|${name}`);
    if (!validator) return { ok: true, value: args };

    const result = validator.safeParse(args);
    if (!result.success) {
      const issues = result.error.issues
        .map((issue) => `${issue.path.join('.') || '(root)'}: ${issue.message}`)
        .join('; ');
      return { ok: false, error: `Invalid arguments for tool '${name}': ${issues}` };
    }

    // Only objects pass through: a non-object would break the MCP wire shape.
    const value = result.data;
    if (value && typeof value === 'object' && !Array.isArray(value)) {
      return { ok: true, value: value as Record<string, unknown> };
    }
    return { ok: true, value: args };
  }
}