import { Suspense, useState, useEffect, useRef } from 'react';
import { Outlet, useLocation, useNavigate } from 'react-router-dom';
import {
  ArrowRight,
  History,
  Menu,
  MessageSquare,
  Mic,
  Plus,
  Search,
  Sparkles,
} from 'lucide-react';
import { useAuth } from '@/context/AuthContext';
import { useSubscription } from '@/context/SubscriptionContext';
import { useLanguage } from '@/i18n/LanguageContext';
import { Sidebar, SIDEBAR_WIDTH } from '@/components/shared/Sidebar';
import { MorningBriefAudioPill } from '@/components/shared/MorningBriefAudioPill';
import {
  SubscriptionStatusBlockingScreen,
  SubscriptionWorkspaceBanner,
} from '@/components/shared/SubscriptionStatusBanner';
import { TruckLoader } from '@/components/ui/TruckLoader';
import { MatteButton } from '@/components/ui/MatteButton';
import { useIsMobile } from '@/hooks/useMediaQuery';
import { cn } from '@/utils/cn';
import { BRAND_NAME } from '@/config/brand';
import { LanguageSelector } from '@/components/shared/LanguageSelector';
import { NotificationBell } from '@/components/shared/NotificationDropdown';
import { GoogleMapsProvider } from '@/components/maps/GoogleMapsShell';
import { PersistentMapProvider, usePersistentMap } from '@/context/PersistentMapContext';
import { FleetMap } from '@/pages/dashboard-ai/FleetMap';
import api, { API_BASE } from '@/api/client';
import { isTrivialConversation } from '@/hooks/useCopilotConversation';

function getGreeting() {
  const hour = new Date().getHours();
  if (hour >= 5 && hour < 12) return 'Good morning';
  if (hour >= 12 && hour < 16) return 'Good afternoon';
  return 'Good evening';
}

function getTodayFormatted() {
  return new Date().toLocaleDateString('en-IN', {
    weekday: 'long',
    day: 'numeric',
    month: 'short',
  });
}

function buildWarmPulseSubtitle(urgentCount, language) {
  const dateStr = getTodayFormatted();
  const hour = new Date().getHours();
  const isHindi = language === 'hi';

  if (urgentCount > 0) {
    if (isHindi) {
      return `${dateStr} · ${urgentCount} ${urgentCount === 1 ? 'चीज़' : 'चीज़ें'} आज आपके ध्यान के लिए हैं।`;
    }
    return `${dateStr} · ${urgentCount} ${urgentCount === 1 ? 'item needs' : 'items need'} your nod today.`;
  }

  if (hour >= 19 || hour < 5) {
    return isHindi
      ? `${dateStr} · आज का हिसाब तैयार है।`
      : `${dateStr} · Today's wrap-up is ready.`;
  }

  return isHindi
    ? `${dateStr} · सब गाड़ियां smooth चल रही हैं — कोई urgent alert नहीं।`
    : `${dateStr} · Everything’s running smoothly — no urgent alerts.`;
}

function resolveHeaderMeta(pathname, search, userName, { language = 'en', urgentCount = 0 } = {}) {
  const isLiveFleet =
    pathname.startsWith('/dashboard/vehicles') &&
    new URLSearchParams(search).get('view') === 'live';

  if (isLiveFleet) {
    return {
      title: 'Live fleet tracking',
      subtitle: `${getTodayFormatted()} · ${BRAND_NAME}`,
    };
  }
  if (pathname === '/dashboard' || pathname === '/dashboard/') {
    const isHindi = language === 'hi';
    return {
      isToday: true,
      title: isHindi ? `नमस्ते, ${userName} जी` : `Namaste, ${userName} ji`,
      subtitle: buildWarmPulseSubtitle(urgentCount, language),
    };
  }
  if (pathname.startsWith('/dashboard/trips')) {
    return { title: 'Trips & dispatch', subtitle: `${getTodayFormatted()} · ${BRAND_NAME}` };
  }
  if (
    pathname.startsWith('/dashboard/fuel') ||
    pathname.startsWith('/dashboard/expenses') ||
    pathname.startsWith('/dashboard/payments')
  ) {
    return { title: 'Khata & fuel', subtitle: `${getTodayFormatted()} · ${BRAND_NAME}` };
  }
  if (
    pathname.startsWith('/dashboard/vehicles') ||
    pathname.startsWith('/dashboard/maintenance') ||
    pathname.startsWith('/dashboard/assets') ||
    pathname.startsWith('/dashboard/documents') ||
    pathname.startsWith('/dashboard/alerts') ||
    pathname.startsWith('/dashboard/opportunities')
  ) {
    return { title: 'Fleet operations', subtitle: `${getTodayFormatted()} · ${BRAND_NAME}` };
  }
  if (pathname.startsWith('/dashboard/drivers')) {
    return { title: 'Drivers', subtitle: `${getTodayFormatted()} · ${BRAND_NAME}` };
  }
  if (pathname.startsWith('/dashboard/reports')) {
    return { title: 'Reports & analytics', subtitle: `${getTodayFormatted()} · ${BRAND_NAME}` };
  }
  if (pathname.startsWith('/dashboard/chatbox')) {
    return { title: 'Ask Vahan', subtitle: `${getTodayFormatted()} · ${BRAND_NAME}` };
  }
  if (
    pathname.startsWith('/dashboard/settings') ||
    pathname.startsWith('/dashboard/admin') ||
    pathname.startsWith('/dashboard/support') ||
    pathname.startsWith('/dashboard/profile')
  ) {
    return { title: 'Settings & governance', subtitle: `${getTodayFormatted()} · ${BRAND_NAME}` };
  }
  return {
    title: `${getGreeting()}, ${userName}`,
    subtitle: `${getTodayFormatted()} · ${BRAND_NAME}`,
  };
}

const QUICK_COPILOT_CHIPS = [
  {
    label: "Summarize today's delays",
    prompt: "Summarize today's overdue and delayed trips with concrete next steps",
  },
  {
    label: 'Trips missing GPS',
    prompt: 'Which active trips or trucks are missing GPS pings or location updates?',
  },
  {
    label: 'Clear stale trips',
    prompt: 'List unclosed stale trips overdue by more than 7 days so I can clear or snooze them',
  },
  {
    label: 'Fuel spend spikes',
    prompt: 'Check fuel efficiency anomalies and unusual diesel spend across the fleet',
  },
];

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
  const { language } = useLanguage();
  const contentWrapperRef = useRef(null);
  const askInputRef = useRef(null);
  const copilotBarRef = useRef(null);

  const [askValue, setAskValue] = useState('');
  const [copilotOpen, setCopilotOpen] = useState(false);
  const [recentChats, setRecentChats] = useState([]);
  const [todayUrgentCount, setTodayUrgentCount] = useState(0);

  const isMobile = useIsMobile();
  const navigate = useNavigate();
  const location = useLocation();

  const canIntelligence = hasFeature('operational_intelligence');
  const canCreateTrip = hasFeature('trip_management');

  useEffect(() => {
    if (!authChecking) {
      if (!user || user.role === 'DRIVER' || user.user_type === 'DRIVER') {
        navigate('/login', { replace: true });
      }
    }
  }, [authChecking, user, navigate]);

  // Global Cmd+K / Ctrl+K shortcut focuses Ask Vahan
  useEffect(() => {
    const onKeyDown = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        askInputRef.current?.focus();
        setCopilotOpen(true);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  // Load top 3 recent chats for Ask Vahan dropdown
  useEffect(() => {
    if (!canIntelligence || typeof api?.copilot?.getConversations !== 'function') return;
    let cancelled = false;
    api.copilot
      .getConversations({ limit: 8, offset: 0 })
      .then((data) => {
        if (cancelled) return;
        const list = (data?.conversations || [])
          .filter((c) => !isTrivialConversation(c))
          .slice(0, 3);
        setRecentChats(list);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [canIntelligence]);

  // Close Ask Vahan dropdown on outside click or Escape
  useEffect(() => {
    if (!copilotOpen) return undefined;
    const onMouseDown = (e) => {
      if (copilotBarRef.current && !copilotBarRef.current.contains(e.target)) {
        setCopilotOpen(false);
      }
    };
    const onKeyDown = (e) => {
      if (e.key === 'Escape') setCopilotOpen(false);
    };
    document.addEventListener('mousedown', onMouseDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onMouseDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [copilotOpen]);

  // Sync live urgent action count from Today dashboard (single source of truth)
  useEffect(() => {
    const onPulse = (e) => {
      const count = Number(e?.detail?.urgentCount ?? 0);
      if (Number.isFinite(count) && count >= 0) {
        setTodayUrgentCount(count);
      }
    };
    window.addEventListener('fleetguard:today-pulse', onPulse);
    return () => window.removeEventListener('fleetguard:today-pulse', onPulse);
  }, []);

  const handleAskSubmit = (promptText) => {
    const query = (promptText ?? askValue).trim();
    setCopilotOpen(false);
    if (query) {
      navigate('/dashboard/chatbox', { state: { initialMessage: query } });
    } else {
      navigate('/dashboard/chatbox');
    }
  };

  // Only render a full-viewport TruckLoader on the initial cold auth boot
  if (authChecking) {
    return (
      <div className="flex items-center justify-center min-h-screen bg-[#F5F4F0] text-[#1C1F22]">
        <TruckLoader
          message="Preparing your fleet workspace..."
          subtext="Verifying session securely"
          fullHeight
        />
      </div>
    );
  }

  if (isSuspended || isExpired) {
    return <SubscriptionStatusBlockingScreen />;
  }

  const userName = user?.name?.split(' ')[0] || user?.name || 'Owner';
  const headerMeta = resolveHeaderMeta(location.pathname, location.search, userName, {
    language,
    urgentCount: todayUrgentCount,
  });
  const isTodayRoute =
    location.pathname === '/dashboard' || location.pathname === '/dashboard/';

  return (
    <div className="min-h-screen bg-[#F5F4F0] text-[#1C1F22] font-v2 relative overflow-x-hidden">
      <Sidebar
        collapsed={false}
        onToggle={() => {}}
        mobileOpen={mobileMenuOpen}
        onMobileClose={() => setMobileMenuOpen(false)}
      />

      <div
        ref={contentWrapperRef}
        data-persistent-map-container="true"
        className="transition-all duration-300 min-h-screen flex flex-col flex-1 min-w-0 max-w-full overflow-x-hidden relative"
        style={!isMobile ? { marginLeft: `${SIDEBAR_WIDTH}px` } : undefined}
      >
        {/* Compact #1C1F22 Anodized Graphite Header with subtle warm ambient glow */}
        <header
          className={cn(
            'sticky top-0 z-30 bg-[#1C1F22] v2-graphite-sheen text-[#FAFAF9] px-4 md:px-6 lg:px-8 shrink-0 relative overflow-visible',
            isTodayRoute ? 'pt-4 pb-5' : 'py-3 border-b border-white/[0.08]'
          )}
          style={{
            backgroundImage: isTodayRoute
              ? 'radial-gradient(ellipse 52% 130% at 0% 0%, rgba(217, 161, 27, 0.085), transparent 65%)'
              : undefined,
          }}
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            {/* Left: Mobile toggle + Warm Namaste Greeting / Page Title */}
            <div className="flex items-center gap-3 min-w-0">
              {isMobile && (
                <button
                  type="button"
                  onClick={() => setMobileMenuOpen(true)}
                  className="p-2 rounded-[8px] border border-white/[0.14] text-[#FAFAF9] hover:bg-white/[0.06]"
                  title="Open Navigation Menu"
                  aria-label="Open navigation menu"
                >
                  <Menu className="h-4 w-4" />
                </button>
              )}
              <div className="min-w-0">
                <h1
                  className={cn(
                    'font-semibold tracking-tight text-[#FAFAF9] leading-tight truncate',
                    headerMeta.isToday ? 'text-[22px] sm:text-[24px]' : 'text-[18px] sm:text-[20px]'
                  )}
                >
                  {headerMeta.title}
                </h1>
                <p className="text-[12px] text-[#B8B4AC] truncate mt-0.5">
                  {headerMeta.subtitle}
                </p>
              </div>
            </div>

            {/* Right: Ask Vahan command input, Play morning brief, + New trip, Bell & Language */}
            <div className="flex items-center gap-2 sm:gap-2.5 flex-wrap">
              {/* Ask Vahan Command Input */}
              {canIntelligence && (
                <div ref={copilotBarRef} className="relative">
                  <div className="flex items-center gap-2 rounded-[8px] border border-white/[0.14] bg-white/[0.06] px-2.5 py-1.5 text-[12px] text-[#F5F4F0] focus-within:border-white/[0.28] focus-within:bg-white/[0.09] transition-colors w-[210px] sm:w-[270px] lg:w-[310px]">
                    <Search className="h-3.5 w-3.5 text-[#A8ADB5] shrink-0" />
                    <input
                      ref={askInputRef}
                      type="text"
                      value={askValue}
                      onFocus={() => setCopilotOpen(true)}
                      onClick={() => setCopilotOpen(true)}
                      onChange={(e) => setAskValue(e.target.value)}
                      onKeyDown={(e) => e.key === 'Enter' && handleAskSubmit()}
                      placeholder='Ask Vahan... "where is UP 12 AZ 2390?"'
                      aria-label="Ask Vahan command bar"
                      className="flex-1 bg-transparent border-none outline-none text-[12px] text-[#F5F4F0] placeholder:text-[#A8ADB5] min-w-0"
                    />
                    <button
                      type="button"
                      onClick={() => navigate('/dashboard/chatbox', { state: { startVoice: true } })}
                      aria-label="Voice input for Ask Vahan"
                      className="text-[#A8ADB5] hover:text-[#F5F4F0] shrink-0"
                    >
                      <Mic className="h-3.5 w-3.5" />
                    </button>
                    <kbd className="hidden xl:inline-flex items-center rounded-[4px] border border-white/[0.14] bg-white/[0.05] px-1.5 py-0.5 font-tabular-mono text-[10px] text-[#A8ADB5]">
                      ⌘K
                    </kbd>
                  </div>

                  {copilotOpen && (
                    <div
                      data-testid="dashboard-copilot-dropdown"
                      className="absolute right-0 top-[44px] z-40 w-[330px] sm:w-[380px] rounded-[8px] border border-[#E5E2DA] bg-[#FFFFFF] p-3 text-[#1C1F22] shadow-v2-frame space-y-3"
                    >
                      <div className="space-y-1.5">
                        <div className="flex items-center justify-between px-1.5">
                          <span className="text-[11px] font-semibold text-[#525860]">
                            Recent conversations
                          </span>
                          <button
                            type="button"
                            onClick={() => {
                              setCopilotOpen(false);
                              navigate('/dashboard/chatbox');
                            }}
                            className="inline-flex items-center gap-1 text-[11px] font-medium text-[#2B4C7E] hover:underline"
                          >
                            <History className="h-3 w-3" />
                            <span>Recent Chats</span>
                            <ArrowRight className="h-3 w-3" />
                          </button>
                        </div>

                        {recentChats.length > 0 ? (
                          <div className="space-y-1">
                            {recentChats.map((chat) => (
                              <button
                                key={chat.id}
                                type="button"
                                onClick={() => {
                                  setCopilotOpen(false);
                                  navigate('/dashboard/chatbox', { state: { conversationId: chat.id } });
                                }}
                                className="w-full flex items-center justify-between gap-2 px-2 py-1.5 rounded-[6px] hover:bg-[#F5F4F0] text-left transition-colors"
                              >
                                <div className="flex items-center gap-2 min-w-0">
                                  <MessageSquare className="h-3.5 w-3.5 text-[#2B4C7E] shrink-0" />
                                  <span className="text-[12px] font-medium text-[#1C1F22] truncate">
                                    {chat.title || 'Untitled conversation'}
                                  </span>
                                </div>
                                <span className="text-[10px] text-[#6E747C] shrink-0">
                                  {chat.updated_at
                                    ? new Date(chat.updated_at).toLocaleDateString([], {
                                        month: 'short',
                                        day: 'numeric',
                                      })
                                    : ''}
                                </span>
                              </button>
                            ))}
                          </div>
                        ) : (
                          <div className="px-2 py-1.5 text-[12px] text-[#6E747C] flex items-center justify-between">
                            <span>No recent conversations yet.</span>
                            <button
                              type="button"
                              onClick={() => {
                                setCopilotOpen(false);
                                navigate('/dashboard/chatbox');
                              }}
                              className="text-[#2B4C7E] font-medium hover:underline"
                            >
                              Open Ask Vahan
                            </button>
                          </div>
                        )}
                      </div>

                      <div className="border-t border-[#ECEAE4] pt-2.5 space-y-1.5">
                        <span className="px-1.5 text-[11px] font-semibold text-[#525860] block">
                          Quick fleet prompts
                        </span>
                        <div className="flex flex-wrap gap-1.5 px-1">
                          {QUICK_COPILOT_CHIPS.map((chip) => (
                            <button
                              key={chip.label}
                              type="button"
                              onClick={() => handleAskSubmit(chip.prompt)}
                              className="inline-flex items-center gap-1 rounded-[5px] border border-[#E2DFD7] bg-[#F5F4F0] hover:bg-[#ECEAE4] px-2.5 py-1 text-[11px] font-medium text-[#1C1F22] transition-colors"
                            >
                              <Sparkles className="h-3 w-3 text-[#2B4C7E]" />
                              <span>{chip.label}</span>
                            </button>
                          ))}
                        </div>
                      </div>
                    </div>
                  )}
                </div>
              )}

              {/* Morphing Morning Brief Audio Pill */}
              {canIntelligence && <MorningBriefAudioPill lang={language} />}

              {/* + New trip Primary Inverted Key */}
              {canCreateTrip && (
                <MatteButton
                  variant="primary-inverted"
                  size="sm"
                  onClick={() => navigate('/dashboard/trips/new')}
                  icon={<Plus className="h-3.5 w-3.5" />}
                >
                  New trip
                </MatteButton>
              )}

              {/* Compact Header Utilities */}
              <div className="hidden sm:flex items-center gap-1.5 pl-1 border-l border-white/[0.1]">
                <LanguageSelector variant="light" />
                <div className="[&_button]:text-[#F5F4F0]/80 [&_button]:hover:text-[#F5F4F0] [&_button]:hover:bg-white/[0.08]">
                  <NotificationBell />
                </div>
              </div>
            </div>
          </div>
        </header>

        <main
          className={cn(
            'flex-1 min-w-0 max-w-full fg-scrollbar',
            isTodayRoute ? 'px-4 md:px-6 lg:px-8 pb-8' : 'p-4 md:p-6 lg:p-8'
          )}
        >
          <SubscriptionWorkspaceBanner />
          <Suspense
            fallback={
              <div className="space-y-4 py-4 animate-pulse" aria-label="Loading page">
                <div className="h-7 w-48 rounded-lg bg-zinc-200/70" />
                <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
                  <div className="h-24 rounded-2xl bg-zinc-200/60" />
                  <div className="h-24 rounded-2xl bg-zinc-200/60" />
                  <div className="h-24 rounded-2xl bg-zinc-200/60" />
                  <div className="h-24 rounded-2xl bg-zinc-200/60" />
                </div>
                <div className="h-64 rounded-2xl bg-zinc-200/50" />
              </div>
            }
          >
            <Outlet />
          </Suspense>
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
