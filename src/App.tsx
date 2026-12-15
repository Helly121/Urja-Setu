import { useState, useRef, useCallback, useEffect } from 'react';
import { AppShell } from './components/layout/AppShell';
import { LandingPage } from './components/landing/LandingPage';
import { NAV_ITEMS, ROUTE_ALIASES } from './constants/navigation';
import { DEMO_ACCOUNTS, getDefaultRouteForRoleAndVertical } from './services/rbac';
import type { NavItemId } from './types';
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
    if (raw) return JSON.parse(raw) as AuthSession;
  } catch {
    // ignore storage failures
  }
  return DEFAULT_FALLBACK_SESSION;
}

function parseRoute(): { view: 'landing' | 'app'; activeItem: NavItemId } {
  if (typeof window === 'undefined') {
    return { view: 'landing', activeItem: 'india-grid-explorer' };
  }
  const rawHash = window.location.hash.replace(/^#\/?/, '').trim();
  if (!rawHash || rawHash === 'landing') {
    return { view: 'landing', activeItem: 'india-grid-explorer' };
  }

  const validNavIds = NAV_ITEMS.map((item) => item.id);
  if (validNavIds.includes(rawHash as NavItemId)) {
    return { view: 'app', activeItem: rawHash as NavItemId };
  }

  if (ROUTE_ALIASES[rawHash]) {
    return { view: 'app', activeItem: ROUTE_ALIASES[rawHash] as NavItemId };
  }

  if (rawHash === 'dashboard') {
    return { view: 'app', activeItem: 'india-grid-explorer' };
  }

  return { view: 'landing', activeItem: 'india-grid-explorer' };
}

export function App() {
  const [routeState, setRouteState] = useState(parseRoute);
  const [session, setSession] = useState<AuthSession>(loadInitialSession);
  const { view, activeItem } = routeState;
  const veilRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const handleHashChange = () => {
      setRouteState(parseRoute());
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
