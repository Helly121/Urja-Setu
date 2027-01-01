import { useState, useRef, useCallback, useEffect } from 'react';
import { AppShell } from './components/layout/AppShell';
import { LandingPage } from './components/landing/LandingPage';
import { resolveHashRoute, type AmravatiSection } from './constants/navigation';
import { DEMO_ACCOUNTS, getDefaultRouteForRoleAndVertical } from './services/rbac';
import type { NavItemId } from './types';
import { isAuthSession } from './services/controlPlaneApi';
import type { AuthSession } from './types/platform';

const DEFAULT_FALLBACK_SESSION: AuthSession = {
  accessToken: 'replay-offline-admin',
  username: DEMO_ACCOUNTS[0].username,
  role: DEMO_ACCOUNTS[0].role,
  allowedVerticals: DEMO_ACCOUNTS[0].allowedVerticals,
  allowedNodes: DEMO_ACCOUNTS[0].allowedNodes,
  isReplayMode: true,
  selectedVertical: 'all',
};

function loadInitialSession(): AuthSession {
  if (typeof window === 'undefined') return DEFAULT_FALLBACK_SESSION;
  try {
    const raw = window.sessionStorage.getItem('urjasetu_auth_session');
    if (raw) {
      const parsed: unknown = JSON.parse(raw);
      if (isAuthSession(parsed)) return parsed;
      window.sessionStorage.removeItem('urjasetu_auth_session');
    }
  } catch {
    // ignore storage failures
  }
  return DEFAULT_FALLBACK_SESSION;
}

function parseRoute(): { view: 'landing' | 'app'; activeItem: NavItemId; section?: AmravatiSection; redirectHash?: string } {
  if (typeof window === 'undefined') {
    return { view: 'landing', activeItem: 'india-grid-explorer' };
  }
  return resolveHashRoute(window.location.hash);
}

export function App() {
  const [routeState, setRouteState] = useState(parseRoute);
  const [session, setSession] = useState<AuthSession>(loadInitialSession);
  const { view, activeItem, section } = routeState;
  const veilRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (routeState.redirectHash && window.location.hash !== routeState.redirectHash) {
      window.location.hash = routeState.redirectHash;
    }
  }, [routeState.redirectHash]);

  useEffect(() => {
    const handleHashChange = () => {
      const next = parseRoute();
      setRouteState(next);
    };
    window.addEventListener('hashchange', handleHashChange);
    return () => window.removeEventListener('hashchange', handleHashChange);
  }, []);

  const persistSession = useCallback((nextSession: AuthSession) => {
    setSession(nextSession);
    if (typeof window !== 'undefined') {
      try {
        window.sessionStorage.setItem('urjasetu_auth_session', JSON.stringify(nextSession));
      } catch {
        // ignore storage failures
      }
    }
  }, []);

  const handleReplayDetected = useCallback(() => {
    setSession((prev) => {
      if (prev.isReplayMode) return prev;
      const updated = { ...prev, isReplayMode: true };
      try {
        window.sessionStorage.setItem('urjasetu_auth_session', JSON.stringify(updated));
      } catch {
        // ignore
      }
      return updated;
    });
  }, []);

  const handleExplore = useCallback(
    (incomingSession?: AuthSession) => {
      const nextSession = incomingSession ?? session;
      if (incomingSession) {
        persistSession(incomingSession);
      }
      const targetRoute = getDefaultRouteForRoleAndVertical(
        nextSession.role,
        nextSession.selectedVertical,
      );

      const veil = veilRef.current;
      if (veil) {
        veil.classList.add('visible');
      }

      requestAnimationFrame(() => {
        setRouteState({ view: 'app', activeItem: targetRoute });
        window.location.hash = `#/${targetRoute}`;

        requestAnimationFrame(() => {
          setTimeout(() => {
            if (veil) veil.classList.remove('visible');
          }, 180);
        });
      });
    },
    [persistSession, session],
  );

  const handleSelectItem = useCallback((id: NavItemId) => {
    setRouteState({ view: 'app', activeItem: id });
    window.location.hash = `#/${id}`;
  }, []);

  const handleReturnToLanding = useCallback(() => {
    setSession(DEFAULT_FALLBACK_SESSION);
    try {
      window.sessionStorage.removeItem('urjasetu_auth_session');
    } catch {
      // Storage can be disabled by the browser.
    }
    setRouteState((prev) => ({ ...prev, view: 'landing' }));
    window.location.hash = '#/';
  }, []);

  return (
    <>
      <div ref={veilRef} className="cinematic-veil" aria-hidden="true" />

      {view === 'landing' ? (
        <LandingPage onExplore={handleExplore} />
      ) : (
        <AppShell
          activeItem={activeItem}
          initialSection={section}
          onSelectItem={handleSelectItem}
          onReturnToLanding={handleReturnToLanding}
          session={session}
          onReplayDetected={handleReplayDetected}
        />
      )}
    </>
  );
}

export default App;
