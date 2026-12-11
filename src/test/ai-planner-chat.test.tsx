import type { ReactNode } from 'react';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import AIPlannerChat from '@/pages/AIPlannerChat';
import { apiPost } from '@/lib/api-client';

vi.mock('@/lib/api-client', () => ({ apiPost: vi.fn() }));
vi.mock('@/components/layout/PageShell', () => ({
  PageShell: ({ children }: { children: ReactNode }) => <div>{children}</div>,
  useBackToDashboard: () => vi.fn(),
}));

const mockApiPost = vi.mocked(apiPost);

describe('AIPlannerChat', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    Element.prototype.scrollIntoView = vi.fn();
  });

  it('renders the reply from the JSON chat envelope', async () => {
    mockApiPost.mockResolvedValue({
      data: {
        success: true,
        data: {
          reply: 'Your rooftop party plan is ready.',
          extracted: {},
          complete: false,
          source: 'llm',
        },
      },
      error: null,
    });
    const user = userEvent.setup();
    render(<AIPlannerChat />);

    await user.type(screen.getByPlaceholderText('Ask AI planner...'), 'Plan a rooftop party');
    await user.click(screen.getByRole('button', { name: 'Send message' }));

    expect(await screen.findByText('Your rooftop party plan is ready.')).toBeInTheDocument();
    expect(mockApiPost).toHaveBeenCalledWith('/api/ai/chat', {
      messages: [{ role: 'user', content: 'Plan a rooftop party' }],
    });
  });

  it('shows the paywall for a 402 instead of a service error', async () => {
    mockApiPost.mockResolvedValue({
      data: null,
      error: Object.assign(
        { message: 'Payment required', status: 402 },
        { paywall: { reason: 'free_quota_exhausted' as const } },
      ),
    });
    const user = userEvent.setup();
    render(<AIPlannerChat />);

    await user.type(screen.getByPlaceholderText('Ask AI planner...'), 'Plan another party');
    await user.click(screen.getByRole('button', { name: 'Send message' }));

    expect(await screen.findByText('You have used your free planning turns')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Start 14-day free trial' })).toBeInTheDocument();
    expect(screen.queryByText('Error contacting AI service')).not.toBeInTheDocument();
  });
});
