import React, { useState, useEffect, useRef, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import { motion } from 'framer-motion';
import {
  RefreshCw, Bell, Search, Mic, Send, Globe, User,
  Truck, Package, CheckCircle2, Wrench, Route, Fuel,
  CreditCard, AlertTriangle, ShieldAlert, ChevronRight,
  ArrowRight, ChevronDown, ChevronUp, Sparkles, Clock, XCircle,
  History, MessageSquare,
} from 'lucide-react';
import {
  AreaChart, Area, XAxis, YAxis, Tooltip, ResponsiveContainer,
} from 'recharts';
import api from '@/api/client';
import { isTrivialConversation } from '@/hooks/useCopilotConversation';
import { useToast } from '@/components/ui/Toast';
import { cn } from '@/utils/cn';
import { classifyGpsFreshness, isValidCoord } from '@/utils/coords';
import { useLanguage } from '@/i18n/LanguageContext';
import { getDashboardData, getFleetHealth, getUpcomingAlerts } from '@/api/dashboardApi';
import { getLiveTracking } from '@/api/telematicsApi';
import { usePersistentMap } from '@/context/PersistentMapContext';
import { OperationsEngine } from '@/components/dashboard/OperationsEngine';
import { useFleetWebSocket } from '@/hooks/useFleetWebSocket';
import MorningBriefCard from '@/components/MorningBriefCard';
import { useSubscription } from '@/context/SubscriptionContext';
import { LockedFeatureScreen } from '@/components/shared/LockedFeatureScreen';

function PersistentFleetMapSlot({ trucks, onRefresh, isRefreshing }) {
  const slotRef = useRef(null);
  const { registerSlot, updateSlotRect, setMapProps } = usePersistentMap();

  useEffect(() => {
    setMapProps({ trucks, onRefresh, isRefreshing });
  }, [trucks, onRefresh, isRefreshing, setMapProps]);

  useEffect(() => {
    registerSlot(true);

    const syncRect = () => {
      const slotEl = slotRef.current;
      if (!slotEl) return;
      const containerEl = slotEl.closest('[data-persistent-map-container="true"]');
      if (!containerEl) return;
      const slotBounds = slotEl.getBoundingClientRect();
      const containerBounds = containerEl.getBoundingClientRect();
      updateSlotRect({
        top: Math.round(slotBounds.top - containerBounds.top),
        left: Math.round(slotBounds.left - containerBounds.left),
        width: Math.round(slotBounds.width),
        height: Math.round(slotBounds.height),
      });
    };

    syncRect();
    let observer = null;
    if (typeof ResizeObserver !== 'undefined' && slotRef.current) {
      observer = new ResizeObserver(syncRect);
      observer.observe(slotRef.current);
      const containerEl = slotRef.current.closest('[data-persistent-map-container="true"]');
      if (containerEl) observer.observe(containerEl);
    }
    window.addEventListener('resize', syncRect);
    const rafId = requestAnimationFrame(syncRect);

    return () => {
      cancelAnimationFrame(rafId);
      window.removeEventListener('resize', syncRect);
      if (observer) observer.disconnect();
      registerSlot(false);
    };
  }, [registerSlot, updateSlotRect]);

  return (
    <div
      ref={slotRef}
      data-testid="fleet-map-slot"
      className="w-full h-full min-h-[400px]"
    />
  );
}
// ── KPI Icon Map ──
const kpiIcons = {
  Truck: Truck,
  Package: Package,
  CheckCircle2: CheckCircle2,
  Wrench: Wrench,
};

// ── Activity Icon Map ──
const activityIcons = {
  Route: Route,
  Fuel: Fuel,
  Package: Package,
  CreditCard: CreditCard,
};

function MiniTooltip({ active, payload }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="bg-white border border-border px-2.5 py-1.5 rounded-lg text-xs font-medium text-content shadow-elevated">
      ₹{payload[0].value?.toLocaleString('en-IN')}
    </div>
  );
}

export default function DashboardOverview() {
  const { t } = useLanguage();
  const navigate = useNavigate();
  const { success, error, info } = useToast();
  const { hasFeature } = useSubscription();
  const canGpsTracking = hasFeature('gps_tracking');
  const canIntelligence = hasFeature('operational_intelligence');
  
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [health, setHealth] = useState({});
  const [alerts, setAlerts] = useState([]);
  const [searchValue, setSearchValue] = useState('');
  const [recentChats, setRecentChats] = useState([]);
  const [copilotDropdownOpen, setCopilotDropdownOpen] = useState(false);
  const copilotBarRef = useRef(null);
  const [trackingError, setTrackingError] = useState(null);

  // Real data state
  const [dashboardData, setDashboardData] = useState({
    kpis: { active_trucks: 0, pending_approvals: 0, theft_alerts: 0, flagged_drivers: 0, total_expenses_today: 0, total_expenses_month: 0 },
    recentActivity: [],
    fuelChart: []
  });
  const [liveTrucks, setLiveTrucks] = useState([]);

  useEffect(() => {
    const cached = localStorage.getItem('fleetguard_user') || sessionStorage.getItem('fleetguard_user');
    if (cached) setUser(JSON.parse(cached));
  }, []);

  const getGreeting = () => {
    const hour = new Date().getHours();
    if (hour >= 5 && hour < 12) return 'Good morning';
    if (hour >= 12 && hour < 16) return 'Good afternoon';
    return 'Good evening';
  };

  const [fetchError, setFetchError] = useState(null);
  const trackingRequestRef = useRef(null);

  const refreshLiveTracking = useCallback(async () => {
    if (trackingRequestRef.current) return null;

    const controller = new AbortController();
    trackingRequestRef.current = controller;
    try {
      const tracking = await getLiveTracking(controller.signal);
      if (controller.signal.aborted) return null;
      const currentTracking = Array.isArray(tracking) ? tracking : [];
      setLiveTrucks((current) => {
        const currentById = new Map(
          current.map((truck) => [String(truck.id), truck]),
        );
        return currentTracking.map((truck) => {
          const currentTruck = currentById.get(String(truck.id));
          const responseTime = Date.parse(truck.lastUpdate || '');
          const currentTime = Date.parse(currentTruck?.lastUpdate || '');
          return Number.isFinite(currentTime) &&
            (!Number.isFinite(responseTime) || currentTime > responseTime)
            ? currentTruck
            : truck;
        });
      });
      setTrackingError(null);
      return true;
    } catch (err) {
      if (controller.signal.aborted || err?.name === 'AbortError') return null;
      setTrackingError(err?.message || 'Live GPS locations are unavailable.');
      return false;
    } finally {
      if (trackingRequestRef.current === controller) {
        trackingRequestRef.current = null;
      }
    }
  }, []);

  const handleLocationUpdate = useCallback((message) => {
    if (
      message?.type !== 'location_update' ||
      message.driver_id == null ||
      !Number.isFinite(Number(message.driver_id)) ||
      !isValidCoord(message.latitude, message.longitude)
    ) {
      return;
    }

    const timestamp = message.last_updated || message.received_at;
    const updateTime = Date.parse(timestamp);
    if (!Number.isFinite(updateTime) || updateTime > Date.now() + 2 * 60 * 1000) return;

    const speed =
      message.speed != null && Number.isFinite(Number(message.speed))
        ? Number(message.speed)
        : null;
    const speedKmh =
      message.speed_kmh != null && Number.isFinite(Number(message.speed_kmh))
        ? Number(message.speed_kmh)
        : speed === null
        ? null
        : Math.round(speed * 36) / 10;

    setLiveTrucks((current) => {
      let found = false;
      const updated = current.map((truck) => {
        if (String(truck.id) !== String(message.driver_id)) return truck;
        found = true;
        const currentTime = Date.parse(truck.lastUpdate || '');
        if (Number.isFinite(currentTime) && currentTime > updateTime) return truck;
        const dutyStatus = message.duty_status ?? truck.duty_status;
        return {
          ...truck,
          driver_name: message.driver_name ?? truck.driver_name,
          vehicle_id: message.vehicle_id ?? truck.vehicle_id,
          vehicle_registration: message.vehicle_registration ?? truck.vehicle_registration,
          lat: Number(message.latitude),
          lng: Number(message.longitude),
          speed,
          speed_kmh: speedKmh,
          heading: message.heading ?? truck.heading,
          battery: message.battery_percent ?? truck.battery,
          trip_id: message.trip_id ?? truck.trip_id,
          duty_status: dutyStatus,
          status: dutyStatus === 'ON_DUTY' ? 'active' : dutyStatus ? 'idle' : truck.status,
          lastUpdate: timestamp,
          freshness_status: message.freshness_status || classifyGpsFreshness(timestamp),
        };
      });

      if (!found) {
        const dutyStatus = message.duty_status ?? null;
        return [
          ...updated,
          {
            id: Number(message.driver_id),
            driver_name: message.driver_name || `Driver #${message.driver_id}`,
            vehicle_id: message.vehicle_id ?? null,
            vehicle_registration: message.vehicle_registration ?? null,
            lat: Number(message.latitude),
            lng: Number(message.longitude),
            speed,
            speed_kmh: speedKmh,
            heading: message.heading ?? null,
            battery: message.battery_percent ?? null,
            trip_id: message.trip_id ?? null,
            duty_status: dutyStatus,
            status: dutyStatus === 'ON_DUTY' ? 'active' : dutyStatus ? 'idle' : 'unknown',
            lastUpdate: timestamp,
            freshness_status: message.freshness_status || classifyGpsFreshness(timestamp),
          },
        ];
      }
      return updated;
    });
    setTrackingError(null);
  }, []);

  useFleetWebSocket(handleLocationUpdate, { enabled: canGpsTracking });

  useEffect(() => {
    if (!canGpsTracking) return undefined;
    void refreshLiveTracking();
    const interval = window.setInterval(() => {
      void refreshLiveTracking();
    }, 30_000);
    return () => {
      window.clearInterval(interval);
      trackingRequestRef.current?.abort();
      trackingRequestRef.current = null;
    };
  }, [refreshLiveTracking, canGpsTracking]);

  const loadData = async (isSilent = false) => {
    if (isSilent) setRefreshing(true);
    else setLoading(true);
    setFetchError(null);
    try {
      const [healthData, alertsData, dbData] = await Promise.all([
        canIntelligence ? getFleetHealth().catch(() => ({})) : Promise.resolve({}),
        getUpcomingAlerts().catch(() => []),
        getDashboardData(), // Throws error now if real API fails
      ]);
      setHealth(healthData || {});
      setAlerts(alertsData || []);
      setDashboardData({
        kpis: dbData.kpis || {},
        recentActivity: dbData.recentActivity || [],
        fuelChart: dbData.fuelChart || []
      });
    } catch (e) {
      console.error('[Dashboard] Failed to load real data:', e);
      setFetchError(e.message || 'Unable to load dashboard data. Check network connection.');
      error(e.message || 'Unable to load dashboard data.');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  };

  useEffect(() => { loadData(); }, []);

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

  useEffect(() => {
    if (!copilotDropdownOpen) return undefined;
    const handleClickOutside = (e) => {
      if (copilotBarRef.current && !copilotBarRef.current.contains(e.target)) {
        setCopilotDropdownOpen(false);
      }
    };
    const handleKeyDown = (e) => {
      if (e.key === 'Escape') setCopilotDropdownOpen(false);
    };
    document.addEventListener('mousedown', handleClickOutside);
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [copilotDropdownOpen]);

  const [mapRefreshing, setMapRefreshing] = useState(false);
  const refreshMap = async () => {
    setMapRefreshing(true);
    try {
      const wasSuccessful = await refreshLiveTracking();
      if (wasSuccessful === true) success('Driver locations updated');
      if (wasSuccessful === false) error('Failed to refresh map locations');
    } finally {
      setMapRefreshing(false);
    }
  };

  if (fetchError && !loading) {
    return (
      <div className="flex w-full min-h-full bg-surface-base items-center justify-center p-6">
        <div className="text-center space-y-4 max-w-md">
          <AlertTriangle className="w-12 h-12 text-red-500 mx-auto" />
          <h2 className="text-xl font-semibold text-content">Unable to load dashboard data</h2>
          <p className="text-content-secondary text-sm">{fetchError}</p>
          <button onClick={() => loadData()} className="mt-4 px-4 py-2 bg-brand-500 text-white rounded-lg hover:bg-brand-600 transition-colors">
            Retry Connection
          </button>
        </div>
      </div>
    );
  }



  const handleSearchSubmit = () => {
    if (searchValue.trim()) {
      navigate('/dashboard/chatbox', { state: { initialMessage: searchValue } });
    } else {
      navigate('/dashboard/chatbox');
    }
  };

  const quickActionChips = [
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

  const userName = user?.name || 'Owner';

  const kpiItems = [
    { id: 'trucks', label: 'Active Trucks', value: dashboardData.kpis.active_trucks || 0, icon: 'Truck', trend: 'Online now', color: '#3B82F6' },
    { id: 'approvals', label: 'Pending Approvals', value: dashboardData.kpis.pending_approvals || 0, icon: 'CheckCircle2', trend: 'Needs review', color: '#EAB308' },
    { id: 'theft', label: 'Theft Alerts', value: dashboardData.kpis.theft_alerts || 0, icon: 'ShieldAlert', trend: 'Last 24h', color: '#EF4444' },
    { id: 'expenses', label: 'Monthly Expenses', value: `₹${(dashboardData.kpis.total_expenses_month || 0).toLocaleString('en-IN')}`, icon: 'CreditCard', trend: 'This month', color: '#22C55E' },
  ];

  return (
    <div className="flex w-full min-h-full bg-surface-base overflow-x-hidden">
      <div className="flex-1 overflow-y-auto px-5 lg:px-8 py-6 space-y-6 fg-scrollbar animate-fade-in pb-24">
        
        {/* Header */}
        <div className="space-y-4">
          <div className="flex flex-col lg:flex-row lg:items-end lg:justify-between gap-4">
            <div>
              <h1 className="text-2xl font-light text-content tracking-tight">
                {t(getGreeting())}, <span className="font-semibold">{userName}</span> 👋
              </h1>
            </div>
            <div className="flex items-center gap-2 flex-shrink-0">
              <button onClick={() => loadData(true)} className="p-2 rounded-xl border border-border bg-surface hover:bg-surface-secondary text-content-secondary transition-colors shadow-sm">
                <RefreshCw className={cn("w-4 h-4", refreshing && "animate-spin")} />
              </button>
            </div>
          </div>

          {canIntelligence && (
            <div ref={copilotBarRef} className="relative group w-full max-w-5xl space-y-2.5">
              <div className="flex items-center gap-2.5 bg-white border border-border rounded-2xl pl-5 pr-2.5 py-2.5 hover:border-brand-300 focus-within:border-[#16A34A] focus-within:ring-2 focus-within:ring-[#16A34A]/15 transition-all duration-300">
                <Search className="w-5 h-5 text-content-muted flex-shrink-0" />
                <input
                  type="text"
                  value={searchValue}
                  onFocus={() => setCopilotDropdownOpen(true)}
                  onClick={() => setCopilotDropdownOpen(true)}
                  onChange={(e) => setSearchValue(e.target.value)}
                  onKeyDown={(e) => e.key === 'Enter' && handleSearchSubmit()}
                  placeholder={`Ask something, ${userName}...`}
                  className="flex-1 bg-transparent border-none outline-none text-sm text-content placeholder:text-content-muted font-light min-w-0"
                />
                <button
                  type="button"
                  onClick={() => navigate('/dashboard/chatbox')}
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-200 bg-slate-50/80 hover:bg-emerald-50 hover:border-[#16A34A]/40 hover:text-[#16A34A] text-xs font-medium text-slate-600 transition-colors flex-shrink-0 cursor-pointer"
                  title="Open AI Co-Pilot & Past Conversations"
                >
                  <History className="w-3.5 h-3.5" />
                  <span className="hidden sm:inline">Recent Chats</span>
                </button>
                <button
                  type="button"
                  onClick={handleSearchSubmit}
                  aria-label="Ask Co-Pilot"
                  className="p-2 rounded-xl bg-[#16A34A] hover:bg-[#15803D] text-white transition-colors shadow-sm cursor-pointer flex-shrink-0"
                >
                  <Send className="w-4 h-4" />
                </button>
              </div>

              {copilotDropdownOpen && (
                <div
                  data-testid="dashboard-copilot-dropdown"
                  className="absolute left-0 right-0 top-[54px] z-30 bg-white border border-slate-200 rounded-2xl shadow-lg p-3 space-y-3"
                >
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between px-2">
                      <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                        Recent Conversations
                      </span>
                      <button
                        type="button"
                        onClick={() => {
                          setCopilotDropdownOpen(false);
                          navigate('/dashboard/chatbox');
                        }}
                        className="inline-flex items-center gap-1 text-xs font-medium text-[#16A34A] hover:text-[#15803D] cursor-pointer"
                      >
                        <span>Open Co-Pilot</span>
                        <ArrowRight className="w-3 h-3" />
                      </button>
                    </div>
                    {recentChats.length > 0 ? (
                      <div className="space-y-1">
                        {recentChats.map((chat) => (
                          <button
                            key={chat.id}
                            type="button"
                            onClick={() => {
                              setCopilotDropdownOpen(false);
                              navigate('/dashboard/chatbox', { state: { conversationId: chat.id } });
                            }}
                            className="w-full flex items-center justify-between gap-3 px-2.5 py-2 rounded-xl hover:bg-emerald-50/70 text-left transition-colors group/item cursor-pointer"
                          >
                            <div className="flex items-center gap-2.5 min-w-0">
                              <MessageSquare className="w-3.5 h-3.5 text-[#16A34A] flex-shrink-0" />
                              <span className="text-sm text-slate-700 group-hover/item:text-slate-900 truncate font-medium">
                                {chat.title || 'Untitled Conversation'}
                              </span>
                            </div>
                            <span className="text-[11px] text-slate-400 flex-shrink-0">
                              {chat.updated_at ? new Date(chat.updated_at).toLocaleDateString([], { month: 'short', day: 'numeric' }) : ''}
                            </span>
                          </button>
                        ))}
                      </div>
                    ) : (
                      <div className="px-2.5 py-2 text-xs text-slate-400 flex items-center justify-between">
                        <span>No recent conversations yet.</span>
                        <button
                          type="button"
                          onClick={() => {
                            setCopilotDropdownOpen(false);
                            navigate('/dashboard/chatbox');
                          }}
                          className="text-[#16A34A] font-medium hover:underline cursor-pointer"
                        >
                          Start a chat
                        </button>
                      </div>
                    )}
                  </div>

                  <div className="border-t border-slate-100 pt-2.5 space-y-1.5">
                    <span className="px-2 text-[11px] font-semibold uppercase tracking-wider text-slate-400 block">
                      Quick Fleet Prompts
                    </span>
                    <div className="flex flex-wrap gap-1.5 px-1">
                      {quickActionChips.map((chip) => (
                        <button
                          key={`dd-${chip.label}`}
                          type="button"
                          onClick={() => {
                            setCopilotDropdownOpen(false);
                            navigate('/dashboard/chatbox', { state: { initialMessage: chip.prompt } });
                          }}
                          className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full border border-slate-200 bg-slate-50/70 hover:bg-emerald-50 hover:border-[#16A34A]/40 text-xs font-medium text-slate-600 hover:text-[#16A34A] transition-colors cursor-pointer"
                        >
                          <Sparkles className="w-3 h-3 text-[#16A34A]" />
                          <span>{chip.label}</span>
                        </button>
                      ))}
                    </div>
                  </div>
                </div>
              )}

              <div className="flex flex-wrap items-center gap-2 pl-1">
                {quickActionChips.map((chip) => (
                  <button
                    key={chip.label}
                    type="button"
                    onClick={() => navigate('/dashboard/chatbox', { state: { initialMessage: chip.prompt } })}
                    className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full border border-border/80 bg-white hover:bg-emerald-50/70 hover:border-[#16A34A]/40 text-xs font-medium text-content-secondary hover:text-[#16A34A] transition-colors cursor-pointer shadow-2xs"
                  >
                    <Sparkles className="w-3 h-3 text-[#16A34A]" />
                    <span>{chip.label}</span>
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* Proactive Morning Briefing */}
        {canIntelligence && <MorningBriefCard dismissible limit={5} />}

        {/* KPIs */}
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mt-6">
          {kpiItems.map((kpi, i) => {
            const Icon = kpiIcons[kpi.icon] || Truck;
            return (
              <motion.div key={kpi.id} initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: i * 0.06, duration: 0.4 }} className="group relative overflow-hidden bg-white border border-border rounded-2xl p-4 transition-all hover:shadow-elevated hover:border-brand-200 cursor-default">
                <div className="flex items-start justify-between relative z-10">
                  <div className="space-y-1">
                    <p className="text-[10px] text-content-secondary uppercase tracking-widest font-semibold">{t(kpi.label)}</p>
                    <p className="text-2xl font-bold text-content tracking-tight">{kpi.value}</p>
                  </div>
                  <div className="p-2 rounded-xl bg-surface-tertiary border border-border/50 group-hover:scale-110 transition-transform">
                    <Icon className="w-4 h-4" style={{ color: kpi.color }} strokeWidth={2} />
                  </div>
                </div>
              </motion.div>
            );
          })}
        </div>

        {/* ═══════════ OPERATIONS ENGINE ═══════════ */}
        {canIntelligence && (
          <div className="mt-6">
            <OperationsEngine />
          </div>
        )}

        {/* ═══════════ FINANCIAL OVERVIEW & MAP ═══════════ */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 mt-6">
          <div className="lg:col-span-5 h-[540px]">
            <div className="w-full h-full bg-white border border-border rounded-2xl p-6 shadow-sm flex flex-col">
              <h3 className="text-sm font-semibold text-content-secondary uppercase tracking-widest mb-6">
                {t("Financial Overview")}
              </h3>
              
              <div className="space-y-6 flex-1">
                {(() => {
                  const rev = dashboardData?.kpis?.monthly_revenue || 0;
                  const exp = dashboardData?.kpis?.monthly_expenses || 0;
                  const netProfit = rev - exp;
                  const margin = rev > 0 ? ((netProfit / rev) * 100).toFixed(1) : 0;
                  return (
                    <>
                      <div className="flex items-center justify-between py-3 border-b border-border/50">
                        <span className="text-[13px] text-content-secondary font-medium">{t("Total Revenue")}</span>
                        <span className="text-sm font-bold text-content">₹{rev.toLocaleString('en-IN')}</span>
                      </div>
                      <div className="flex items-center justify-between py-3 border-b border-border/50">
                        <span className="text-[13px] text-content-secondary font-medium">{t("Total Expenses")}</span>
                        <span className="text-sm font-bold text-content text-red-600">-₹{exp.toLocaleString('en-IN')}</span>
                      </div>
                      <div className="flex items-center justify-between py-3 border-b border-border/50">
                        <span className="text-[13px] text-content-secondary font-medium">{t("Net Profit")}</span>
                        <span className={`text-sm font-bold ${netProfit >= 0 ? 'text-green-600' : 'text-red-600'}`}>
                          {netProfit >= 0 ? '+' : ''}₹{netProfit.toLocaleString('en-IN')}
                        </span>
                      </div>
                      <div className="flex items-center justify-between py-3">
                        <span className="text-[13px] text-content-secondary font-medium">{t("Profit Margin")}</span>
                        <span className={`text-sm font-bold ${netProfit >= 0 ? 'text-green-600' : 'text-red-600'}`}>
                          {margin}%
                        </span>
                      </div>
                    </>
                  );
                })()}
              </div>
            </div>
          </div>
          <div className="lg:col-span-7 h-[540px] relative">
             {canGpsTracking ? (
               <>
                 {trackingError && (
                   <div
                     role="alert"
                     className="absolute top-3 right-3 z-[1000] max-w-sm rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900 shadow-md"
                   >
                     <div className="flex items-center gap-2">
                       <span>Live GPS unavailable: {trackingError}</span>
                       <button
                         type="button"
                         onClick={refreshMap}
                         disabled={mapRefreshing}
                         className="shrink-0 font-semibold underline disabled:opacity-50"
                       >
                         Retry
                       </button>
                     </div>
                   </div>
                 )}
                 <PersistentFleetMapSlot trucks={liveTrucks} onRefresh={refreshMap} isRefreshing={mapRefreshing} />
               </>
             ) : (
               <div className="flex h-full items-center justify-center rounded-2xl border border-emerald-200 bg-white p-6">
                 <LockedFeatureScreen featureCode="gps_tracking" compact />
               </div>
             )}
          </div>
        </div>

        {/* Bottom Section */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
          <div className="bg-white border border-border rounded-2xl p-5 shadow-card">
            <div className="flex items-center justify-between mb-4">
              <h4 className="text-[10px] font-semibold text-content-secondary uppercase tracking-widest">{t("Recent Activity")}</h4>
            </div>
            <div className="space-y-3">
              {dashboardData.recentActivity.slice(0, 5).map((item, i) => {
                const Icon = activityIcons[item.category] || Route;
                return (
                  <div key={item.id || i} className="flex items-start gap-3 py-1.5 group cursor-default">
                    <div className="mt-0.5 p-1.5 rounded-lg bg-surface-tertiary border border-border">
                      <Icon className="w-3.5 h-3.5 text-brand-500" strokeWidth={1.5} />
                    </div>
                    <div className="flex-1 min-w-0">
                      <p className="text-[13px] text-content font-light leading-snug">{item.title}</p>
                      <p className="text-[11px] text-content-muted mt-0.5">{item.date ? new Date(item.date).toLocaleDateString() : 'Recent'}</p>
                    </div>
                  </div>
                );
              })}
              {dashboardData.recentActivity.length === 0 && (
                <p className="text-xs text-content-muted">No recent activity.</p>
              )}
            </div>
          </div>

          <div className="bg-surface/40 backdrop-blur-md border border-border rounded-2xl p-5 shadow-sm">
            <div className="flex items-center justify-between mb-4">
              <h4 className="text-[10px] font-semibold text-content-secondary uppercase tracking-widest">{t("Alerts")}</h4>
            </div>
            <div className="space-y-3">
              {alerts.slice(0, 5).map((alert, i) => (
                <div key={alert.id || i} className="flex items-start gap-3 py-1.5 cursor-pointer group">
                  <div className={cn('mt-0.5 p-1.5 rounded-lg border transition-colors', alert.severity === 'critical' ? 'bg-red-500/10 border-red-500/20' : 'bg-amber-500/10 border-amber-500/20')}>
                    <AlertTriangle className={cn('w-3.5 h-3.5', alert.severity === 'critical' ? 'text-red-500' : 'text-amber-500')} strokeWidth={1.5} />
                  </div>
                  <div className="flex-1 min-w-0">
                    <p className="text-[13px] text-content font-medium">{alert.text}</p>
                  </div>
                </div>
              ))}
              {alerts.length === 0 && (
                <p className="text-xs text-content-muted">No active alerts.</p>
              )}
            </div>
          </div>
        </div>

      </div>
    </div>
  );
}
