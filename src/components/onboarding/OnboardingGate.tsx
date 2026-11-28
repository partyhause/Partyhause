/**
 * Stands between a signed-in user and the app until their handle is settled.
 *
 * WHERE IT SITS, AND WHY THERE
 *   Inside `ProtectedRoute`, so every authenticated surface is covered by
 *   construction rather than by remembering to wrap each one. `src/App.tsx`
 *   reaches its pages through two separate mechanisms, a React Router table and
 *   a `currentPage` string switch, and a gate wired into only one of them would
 *   be trivially walked around by using the other.
 *
 * WHAT IT DOES NOT DO
 *   It never decides for itself whether to show. `show_picker` is computed by
 *   the server from four columns, and this component renders it. Two clients
 *   deriving the same boolean from the same four fields is two chances to
 *   derive it differently, and the failure modes are a user nagged forever or
 *   one never asked at all.
 *
 * ERROR HANDLING
 *   On error, we show a retry button rather than failing open. A flaky network
 *   must not silently bypass the username picker. The user can retry or the
 *   error will clear on the next successful load.
 *
 *   A 401 SESSION_REVOKED is the exception: the session is gone, so retry can
 *   only re-ask the question the server has just refused to answer. That case
 *   offers "Sign in again" instead, which ends the loop rather than repeating
 *   it. `useOnboardingState` therefore carries the server's own classification
 *   and this component branches on it.
 *   */
import { useState, type ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import { Loading } from '@/components/ui/loading';
import { useOnboardingState } from '@/hooks/use-onboarding';
import { UsernamePicker } from '@/components/onboarding/UsernamePicker';
import { Button } from '@/components/ui/button';
import { authService } from '@/lib/auth';
import { RefreshCw, LogIn } from 'lucide-react';

interface OnboardingGateProps {
  children: ReactNode;
}

export function OnboardingGate({ children }: OnboardingGateProps) {
  const { state, isLoading, error, errorKind, refresh } = useOnboardingState();
  const navigate = useNavigate();
  const [justClaimed, setJustClaimed] = useState(false);

  // A dead session is the one failure retry cannot repair: the server answers
  // 401 SESSION_REVOKED for a token it has stopped accepting, so every retry
  // re-asks the same question and returns the same answer. Sign in again —
  // the same pair `Logout.tsx` uses — instead of a control that appears to
  // work and does not.
  const handleSessionEnded = async () => {
    await authService.signOut();
    navigate('/auth');
  };

  // First load. A brief spinner here is the same one every other authenticated
  // surface already shows, so the transition does not read as a new screen.
  if (isLoading) {
    return <Loading fullScreen size="lg" />;
  }

  // Error state: show retry instead of failing open. A flaky network must not
  // silently bypass the username picker.
  if (error) {
    const sessionDead = errorKind?.status === 401;
    return (
      <div className="flex min-h-screen w-full items-center justify-center bg-background px-4 py-12">
        <div className="text-center space-y-4 max-w-md">
          <p className="text-lg font-medium text-foreground">
            {sessionDead ? 'Your session has ended' : 'Unable to load onboarding status'}
          </p>
          <p className="text-sm text-muted-foreground">
            {sessionDead
              ? 'You were signed out, either here or on another device. Sign in again to pick up where you left off.'
              : error}
          </p>
          {sessionDead ? (
            <Button
              variant="outline"
              onClick={() => void handleSessionEnded()}
              className="w-fit mx-auto"
            >
              <LogIn className="h-4 w-4 mr-2" />
              Sign in again
            </Button>
          ) : (
            <Button
              variant="outline"
              onClick={() => refresh()}
              className="w-fit mx-auto"
            >
              <RefreshCw className="h-4 w-4 mr-2" />
              Retry
            </Button>
          )}
        </div>
      </div>
    );
  }

  // Fail open only for truly missing state (not errors) or when picker not needed
  if (!state || !state.show_picker || justClaimed) {
    return <>{children}</>;
  }
  return (
    <div className="flex min-h-screen w-full items-center justify-center bg-background px-4 py-12">
      <UsernamePicker
        state={state}
        heading="Pick your username"
        description={
          state.skippable
            ? 'This is how people find you and tag you across PartyHause. You can set it later from Settings if you would rather not now.'
            : 'This is how people find you and tag you across PartyHause. Choose one to continue.'
        }
        submitLabel="Continue"
        onSkip={state.skippable ? () => undefined : undefined}
        onDone={() => setJustClaimed(true)}
      />
    </div>
  );
}
