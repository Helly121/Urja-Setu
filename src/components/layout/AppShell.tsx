import React, { useState } from 'react';
import { WifiOff, Lock } from 'lucide-react';
import { Sidebar } from './Sidebar';
import { Header } from './Header';
import { IndiaGridExplorer } from '../explorer/IndiaGridExplorer';
import { FederatedLearningView } from '../federated/FederatedLearningView';
import { ExperimentsView } from '../experiments/ExperimentsView';
import { DriftHealthView } from '../drift/DriftHealthView';
import { SectionPlaceholder } from '../placeholders/SectionPlaceholder';
import { InvestigationsPage, DataSourcesPage, SettingsPage } from '../placeholders/ExtraPages';
import { StateDeepDive } from '../analysis/StateDeepDive';
import { MeterIntelligencePage } from '../meters/MeterIntelligencePage';
import { EdgeFleetView } from '../platform/EdgeFleetView';
import { LiveOperationsView } from '../platform/LiveOperationsView';
import { IndustrialHealthView } from '../platform/IndustrialHealthView';
import { SmartCityView } from '../platform/SmartCityView';
import { DecisionsView } from '../platform/DecisionsView';
import { PrivacySecurityCenterView } from '../platform/PrivacySecurityCenterView';
import { ImpactKpisView } from '../platform/ImpactKpisView';
import { NAV_ITEMS } from '../../constants/navigation';
import { getDefaultRouteForRoleAndVertical, isNavAllowedForRole } from '../../services/rbac';
import type { NavItemId } from '../../types';
import type { AuthSession } from '../../types/platform';

interface AppShellProps {
  activeItem: NavItemId;
  onSelectItem: (id: NavItemId) => void;
  onReturnToLanding: () => void;
  selectedState?: string;
  session: AuthSession;
  onReplayDetected: () => void;
}

export const AppShell: React.FC<AppShellProps> = ({
  activeItem,
  onSelectItem,
  onReturnToLanding,
  selectedState,
  session,
  onReplayDetected,
}) => {
  const [isSidebarCollapsed, setIsSidebarCollapsed] = useState<boolean>(false);
  const [appSelectedState, setAppSelectedState] = useState<string | undefined>(selectedState);

  const handleNavigateToStateAnalysis = (stateName: string) => {
    setAppSelectedState(stateName);
    onSelectItem('state-analysis');
  };

  const currentNav = NAV_ITEMS.find((item) => item.id === activeItem) || NAV_ITEMS[0];
  const fallbackRoute = getDefaultRouteForRoleAndVertical(session.role, session.selectedVertical);

  const renderMainContent = () => {
    if (!isNavAllowedForRole(activeItem, session.role)) {
      return (
        <div className="h-full flex items-center justify-center p-6 bg-[#050B14]">
          <div className="max-w-md rounded-xl border border-red-500/40 bg-[#081322] p-6 text-center space-y-3">
            <Lock className="w-8 h-8 text-red-400 mx-auto" />
            <h2 className="text-base font-display font-bold text-white">Access Restricted by RBAC</h2>
            <p className="text-xs text-slate-400">
              Role <span className="font-mono text-[#38BDF8]">{session.role}</span> does not have permission to view{' '}
              <span className="font-mono text-white">{activeItem}</span>.
            </p>
            <button
              type="button"
              onClick={() => onSelectItem(fallbackRoute)}
              className="px-4 py-2 rounded-lg bg-[#38BDF8] text-black text-xs font-mono font-bold"
            >
              Go to Permitted Workspace
            </button>
          </div>
        </div>
      );
    }

    switch (activeItem) {
      case 'edge-fleet':
      case 'fleet':
        return <EdgeFleetView session={session} onReplayDetected={onReplayDetected} />;
      case 'live-operations':
      case 'live':
        return (
          <LiveOperationsView
            session={session}
            onReplayDetected={onReplayDetected}
            onNavigateToDecisions={() => onSelectItem('decisions')}
          />
        );
      case 'industrial-health':
      case 'industrial':
        return <IndustrialHealthView session={session} onReplayDetected={onReplayDetected} />;
      case 'smart-city':
      case 'civic':
        return <SmartCityView session={session} />;
      case 'decisions':
      case 'actions':
        return <DecisionsView session={session} onReplayDetected={onReplayDetected} />;
      case 'privacy-security-center':
      case 'security-center':
        return <PrivacySecurityCenterView session={session} onReplayDetected={onReplayDetected} />;
      case 'impact-kpis':
      case 'kpis':
        return <ImpactKpisView session={session} onReplayDetected={onReplayDetected} />;

      // Existing UrjaSetu pages preserved
      case 'india-grid-explorer':
      case 'overview':
      case 'grid-regions':
        return <IndiaGridExplorer onNavigateToStateAnalysis={handleNavigateToStateAnalysis} />;
      case 'anomaly-intelligence':
      case 'meter-intelligence':
        return <MeterIntelligencePage onNavigateToInvestigations={() => onSelectItem('investigations')} />;
      case 'federated-learning':
      case 'fl-lab':
        return <FederatedLearningView session={session} onReplayDetected={onReplayDetected} />;
      case 'experiments':
        return <ExperimentsView />;
      case 'state-analysis':
        return (
          <StateDeepDive
            preselectedState={appSelectedState}
            onNavigateToInvestigations={() => onSelectItem('investigations')}
          />
        );
      case 'trust-model-health':
      case 'drift-health':
      case 'privacy-security':
        return <DriftHealthView />;
      case 'investigations':
      case 'reports':
        return <InvestigationsPage />;
      case 'data-sources':
        return <DataSourcesPage />;
      case 'settings':
        return <SettingsPage />;

      default:
        return (
          <SectionPlaceholder
            item={currentNav}
            onBackToOverview={() => onSelectItem(fallbackRoute)}
          />
        );
    }
  };

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-[#050B14] text-slate-100 font-sans antialiased">
      <Sidebar
        activeItem={activeItem}
        onSelectItem={onSelectItem}
        isCollapsed={isSidebarCollapsed}
        onToggleCollapse={() => setIsSidebarCollapsed(!isSidebarCollapsed)}
        onReturnToLanding={onReturnToLanding}
        role={session.role}
      />

      <div className="flex flex-col flex-1 min-w-0 h-screen overflow-hidden">
        <Header
          onReturnToLanding={onReturnToLanding}
          session={session}
          onSwitchRole={onReturnToLanding}
        />

        {session.isReplayMode && (
          <div
            data-testid="replay-mode-banner"
            className="px-4 py-1.5 bg-amber-500/15 border-b border-amber-500/35 text-amber-200 text-xs font-mono flex items-center justify-center gap-2 shrink-0"
          >
            <WifiOff className="w-3.5 h-3.5 text-amber-300" />
            <span>
              Replay mode — Phase 6 control-plane API unreachable; rendering deterministic simulated telemetry &amp; benchmark replay.
            </span>
          </div>
        )}

        <main className="flex-1 overflow-hidden relative flex flex-col">
          {renderMainContent()}
        </main>
      </div>
    </div>
  );
};
