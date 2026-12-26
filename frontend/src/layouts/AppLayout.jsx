import { useState, useEffect, useRef } from 'react';
import { Outlet, useNavigate } from 'react-router-dom';
import { Menu } from 'lucide-react';
import { useAuth } from '@/context/AuthContext';
import { useSubscription } from '@/context/SubscriptionContext';
import { Sidebar } from '@/components/shared/Sidebar';
import { SubscriptionStatusBlockingScreen, SubscriptionWorkspaceBanner } from '@/components/shared/SubscriptionStatusBanner';
import { Loader } from '@/components/ui/Loader';
import { useIsMobile } from '@/hooks/useMediaQuery';
import { cn } from '@/utils/cn';
import { LanguageSelector } from '@/components/shared/LanguageSelector';
import { NotificationBell } from '@/components/shared/NotificationDropdown';
import { getInitials } from '@/utils/formatters';
import { GoogleMapsProvider } from '@/components/maps/GoogleMapsShell';
import { PersistentMapProvider, usePersistentMap } from '@/context/PersistentMapContext';
import { FleetMap } from '@/pages/dashboard-ai/FleetMap';

const SIDEBAR_WIDTH = 240;

/**
 * Mounts FleetMap ONCE at the stable AppLayout level and toggles visibility via
 * CSS (`hidden` / `display: none`) when operators switch between dashboard tabs
 * so the Google <Map> instance never unmounts or triggers extra Dynamic Map loads.
 */
function PersistentFleetMapLayer() {
  const { isSlotActive, slotRect, mapProps } = usePersistentMap();
  const [isExpanded, setIsExpanded] = useState(false);

  const isVisible = isSlotActive || isExpanded;

  const positionedStyle =
    !isExpanded && isSlotActive && slotRect && slotRect.width > 0 && slotRect.height > 0
      ? {
          position: 'absolute',
          top: `${slotRect.top}px`,
          left: `${slotRect.left}px`,
          width: `${slotRect.width}px`,
          height: `${slotRect.height}px`,
          zIndex: 10,
        }
      : !isExpanded
      ? {
          position: 'absolute',
          top: 0,
          left: 0,
          width: '100%',
          height: '540px',
          zIndex: 10,
        }
      : undefined;

  return (
    <div
      data-testid="persistent-fleet-map-layer"
      className={cn(!isVisible && 'hidden')}
      style={positionedStyle}
      aria-hidden={!isVisible}
    >
      <FleetMap
        trucks={mapProps.trucks}
        onRefresh={mapProps.onRefresh}
        isRefreshing={mapProps.isRefreshing}
        onExpandedChange={setIsExpanded}
      />
    </div>
  );
}

function AppLayoutShell() {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const { user, loading: authChecking } = useAuth();
  const { loading: subLoading, isSuspended, isExpired, hasFeature } = useSubscription();
  const contentWrapperRef = useRef(null);

  const isMobile = useIsMobile();
  const navigate = useNavigate();

  useEffect(() => {
    if (!authChecking) {
      if (!user || user.role === 'DRIVER' || user.user_type === 'DRIVER') {
        navigate('/login', { replace: true });
      }
    }
  }, [authChecking, user, navigate]);

  if (authChecking || subLoading) {
    return (
      <div className="flex items-center justify-center min-h-screen bg-white text-content">
        <Loader size="lg" />
      </div>
    );
  }

  if (isSuspended || isExpired) {
    return <SubscriptionStatusBlockingScreen />;
  }

  return (
    <div className="min-h-screen bg-surface-base text-content relative overflow-x-hidden">
      <Sidebar
        collapsed={false}
        onToggle={() => {}}
        mobileOpen={mobileMenuOpen}
        onMobileClose={() => setMobileMenuOpen(false)}
      />

      <div
        ref={contentWrapperRef}
        data-persistent-map-container="true"
        className={cn(
          'transition-all duration-300 min-h-screen flex flex-col flex-1 min-w-0 max-w-full overflow-x-hidden relative',
          isMobile ? 'ml-0' : `ml-[${SIDEBAR_WIDTH}px]`
        )}
        style={!isMobile ? { marginLeft: `${SIDEBAR_WIDTH}px` } : undefined}
      >
        {/* Dedicated Sticky Top Utility Bar (in-flow, never overlaps content) */}
        <header className="sticky top-0 z-30 h-16 bg-white/90 backdrop-blur-md border-b border-border/70 flex items-center justify-between px-4 md:px-6 lg:px-8 shrink-0">
          {isMobile ? (
            <div className="flex items-center gap-2.5">
              <button
                onClick={() => setMobileMenuOpen(true)}
                className="p-2 rounded-lg text-content-secondary hover:text-content hover:bg-surface-tertiary"
                title="Open Navigation Menu"
                aria-label="Open navigation menu"
              >
                <Menu className="h-5 w-5" />
              </button>
              <div className="flex items-center gap-2">
                <div className="w-6 h-6 flex items-center justify-center">
                  <img src="/assets/the_vahan_logo.png" alt="the vahan" className="w-full h-full object-contain" />
                </div>
                <span className="text-sm font-bold text-content">Fleet<span className="text-brand-500">Guard</span></span>
              </div>
            </div>
          ) : (
            <div className="flex-1" />
          )}

          <div
            className="flex items-center gap-2 p-1 rounded-2xl bg-slate-50/80 border border-border/70"
            role="toolbar"
            aria-label="Utility toolbar"
          >
            {!isMobile && <LanguageSelector variant="adaptive" />}
            <NotificationBell />
            {!isMobile && (
              <button
                onClick={() => navigate('/dashboard/profile')}
                className="flex items-center gap-2 pl-1.5 pr-3 py-1 rounded-xl hover:bg-white transition-colors border-l border-border/60 ml-0.5"
                aria-label="View profile"
              >
                <div className="w-7 h-7 rounded-full bg-brand-50 flex items-center justify-center text-[10px] font-bold text-brand-600 border border-brand-200">
                  {getInitials(user?.name || 'Team Member')}
                </div>
                <div className="hidden lg:block text-left">
                  <p className="text-xs font-medium text-content leading-tight">{user?.name || 'Team Member'}</p>
                  <p className="text-[10px] text-emerald-700 font-medium leading-tight">{user?.role_name || user?.role || ''}</p>
                </div>
              </button>
            )}
          </div>
        </header>

        <main className="p-4 md:p-6 lg:p-8 flex-1 min-w-0 max-w-full fg-scrollbar">
          <SubscriptionWorkspaceBanner />
          <Outlet />
        </main>
        {hasFeature('gps_tracking') && <PersistentFleetMapLayer />}
      </div>
    </div>
  );
}

export default function AppLayout() {
  return (
    <GoogleMapsProvider>
      <PersistentMapProvider>
        <AppLayoutShell />
      </PersistentMapProvider>
    </GoogleMapsProvider>
  );
}
