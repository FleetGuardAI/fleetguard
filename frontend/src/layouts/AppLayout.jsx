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

      {/* Floating Utility Cluster — pinned top-right */}
      {!isMobile && (
        <div
          className="fixed top-4 right-6 z-40 flex items-center gap-2 p-1.5 rounded-2xl bg-white/80 backdrop-blur-xl border border-border shadow-card hover:shadow-elevated transition-all duration-300"
          role="toolbar"
          aria-label="Utility toolbar"
        >
          <LanguageSelector variant="adaptive" />
          <NotificationBell />
          <button
            onClick={() => navigate('/dashboard/profile')}
            className="flex items-center gap-2 pl-1 pr-3 py-1 rounded-xl hover:bg-surface-tertiary transition-colors border-l border-border/50 ml-1"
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
        </div>
      )}

      <div
        ref={contentWrapperRef}
        data-persistent-map-container="true"
        className={cn(
          'transition-all duration-300 min-h-screen flex flex-col relative',
          isMobile ? 'ml-0' : `ml-[${SIDEBAR_WIDTH}px]`
        )}
        style={!isMobile ? { marginLeft: `${SIDEBAR_WIDTH}px` } : undefined}
      >
        {isMobile && (
          <header className="sticky top-0 z-20 h-14 bg-white/90 backdrop-blur-md border-b border-border flex items-center px-4 justify-between md:hidden">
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
            <div className="flex items-center gap-1">
              <NotificationBell />
            </div>
          </header>
        )}
        <main className="p-4 md:p-6 lg:p-8 lg:pt-24 flex-1 fg-scrollbar">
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
