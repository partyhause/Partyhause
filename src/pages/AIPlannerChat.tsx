import { useState, useRef, useEffect } from 'react';
import { paywallCopy, type PaywallReason } from '@partyhause/core';
import { PageShell, useBackToDashboard } from '@/components/layout/PageShell';
import { Card, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Send, Sparkles } from 'lucide-react';
import { apiPost } from '@/lib/api-client';

// Server limits, mirrored here so a long planning session stays recoverable.
const MAX_MESSAGES = 40;
const MAX_MESSAGE_CHARS = 4000;

interface ChatMessage {
  role: 'user' | 'assistant';
  content: string;
}

interface ChatResponse {
  success: boolean;
  data: {
    reply: string;
    extracted: Record<string, unknown>;
    complete: boolean;
    source: 'llm' | 'heuristic';
  };
}

export default function AIPlannerChat() {
  const handleBack = useBackToDashboard();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [quotaSpent, setQuotaSpent] = useState<PaywallReason | null | false>(false);
  const [startingTrial, setStartingTrial] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => { endRef.current?.scrollIntoView({ behavior: 'smooth' }); }, [messages]);

  const handleStartTrial = async () => {
    setStartingTrial(true);
    const { error: trialError } = await apiPost('/api/billing/trial/start');
    setStartingTrial(false);

    if (trialError) {
      setError(
        trialError.status === 409
          ? 'This account has already used its trial. Manage your subscription in Settings.'
          : 'Could not start the trial. Please try again.',
      );
      return;
    }

    setQuotaSpent(false);
    setError(null);
  };

  const sendMessage = async () => {
    const content = input.trim();
    if (!content || loading) return;
    if (content.length > MAX_MESSAGE_CHARS) {
      setError(`That message is too long. Keep it under ${MAX_MESSAGE_CHARS.toLocaleString()} characters.`);
      return;
    }

    const newMessages: ChatMessage[] = [...messages, { role: 'user', content }];
    // The new user turn is appended before slicing, so the wire history always
    // ends with the user message the server requires.
    const wireMessages = newMessages
      .slice(-MAX_MESSAGES)
      .map(({ role, content: messageContent }) => ({
        role,
        content: messageContent.slice(0, MAX_MESSAGE_CHARS),
      }));

    setMessages(newMessages);
    setInput('');
    setError(null);
    setLoading(true);

    const { data, error: apiError } = await apiPost<ChatResponse>(
      '/api/ai/chat',
      { messages: wireMessages },
    );
    setLoading(false);

    if (apiError || !data?.data) {
      if (apiError?.status === 402) {
        setQuotaSpent(apiError.paywall?.reason ?? null);
        setError(null);
        return;
      }

      setError(
        apiError?.status === 429
          ? 'The planner is rate limited right now. Please wait a few minutes and try again.'
          : apiError?.message || 'The planner could not be reached. Please try again.',
      );
      return;
    }

    const reply = data.data.reply;
    setMessages((current) => [...current, { role: 'assistant', content: reply }]);
  };

  return (
    <PageShell title="AI Event Planner" maxWidth="md" onBack={handleBack}>
      <Card>
        <CardContent className="p-4 space-y-4">
          <div className="mb-2 flex items-center gap-2">
            <Sparkles className="h-4 w-4" />
          </div>
          <div className="h-96 overflow-y-auto space-y-2 border rounded p-2">
            {messages.map((message, index) => (
              <div key={index} className={`p-2 rounded ${message.role === 'user' ? 'bg-muted' : 'bg-orange-50'}`} role="log" aria-live="polite">
                <p className="text-sm whitespace-pre-wrap">{message.content}</p>
              </div>
            ))}
            <div ref={endRef} />
          </div>
          {error && (
            <p role="alert" className="text-sm text-amber-800">{error}</p>
          )}
          {quotaSpent !== false ? (
            <div className="rounded-xl border border-orange-200 bg-orange-50 p-4">
              <h3 className="font-semibold text-gray-900">{paywallCopy(quotaSpent).title}</h3>
              <p className="mt-1 text-sm text-gray-600">{paywallCopy(quotaSpent).body}</p>
              <Button
                onClick={handleStartTrial}
                disabled={startingTrial}
                className="mt-3"
              >
                {startingTrial ? 'Starting trial…' : paywallCopy(quotaSpent).cta}
              </Button>
            </div>
          ) : (
            <div className="flex gap-2">
              <Input
                value={input}
                onChange={event => setInput(event.target.value)}
                placeholder="Ask AI planner..."
                onKeyDown={event => event.key === 'Enter' && !event.shiftKey && sendMessage()}
                maxLength={MAX_MESSAGE_CHARS}
                disabled={loading}
              />
              <Button onClick={sendMessage} disabled={loading || !input.trim()} aria-label="Send message">
                {loading ? '...' : <Send className="h-4 w-4" />}
              </Button>
            </div>
          )}
        </CardContent>
      </Card>
    </PageShell>
  );
}
