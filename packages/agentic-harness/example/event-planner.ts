import { Harness } from '@partyhause/agentic-harness';
import { EventPlannerAgent } from '../src/agent/event-planner.js';

// Django-native MCP uses the caller's JWT. EventAccess runs inside Django on
// every tool call, so this example can only read or change events this user
// may already access through the app.
const userJwt = process.env.PARTYHAUSE_USER_JWT;
if (!userJwt) throw new Error('PARTYHAUSE_USER_JWT is required');
const apiUrl = process.env.PARTYHAUSE_API_URL || 'http://localhost:8001';

const harness = new Harness({
  llm: {
    baseUrl: process.env.NVIDIA_BASE_URL || 'https://integrate.api.nvidia.com/v1',
    apiKey: process.env.NVIDIA_API_KEY || '',
    model: process.env.NVIDIA_MODEL || 'nvidia/nemotron-3.5-lightning-30b-a3b',
    temperature: 1,
    topP: 0.95,
    maxTokens: 16384,
    seed: 42,
  },
  clients: {
    partyboard: {
      http: {
        url:
          process.env.PARTYHAUSE_PARTYBOARD_MCP_URL ||
          `${apiUrl}/api/mcp/partyboard/`,
        headers: { Authorization: `Bearer ${userJwt}` },
      },
    },
  },
  // One Harness.run claims and settles one billable turn for this same user.
  quota: {
    baseUrl: apiUrl,
    headers: { Authorization: `Bearer ${userJwt}` },
  },
});

await harness.connect();

const agent = new EventPlannerAgent(harness);
const userId = process.env.PARTYHAUSE_USER_ID || 'local-user';
const eventId = process.env.PARTYHAUSE_EVENT_ID;

const response = await agent.converse(
  userId,
  'Read my partyboard and create one welcome sticky if none exists',
  eventId
);
console.log(response);

await harness.close();
