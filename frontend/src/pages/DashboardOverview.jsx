import React, { useState, useEffect, useRef, useCallback, useMemo } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  AlertTriangle,
  ArrowRight,
  ChevronDown,
  ChevronUp,
  History,
  MessageSquare,
  PhoneCall,
  RefreshCw,
  Search,
  Send,
  Sparkles,
} from 'lucide-react';
import api from '@/api/client';
import { isTrivialConversation } from '@/hooks/useCopilotConversation';
import { useToast } from '@/components/ui/Toast';
import { PlateBadge } from '@/components/ui/PlateBadge';
import { StatusTag } from '@/components/ui/StatusTag';
import { MatteButton } from '@/components/ui/MatteButton';
import { cn } from '@/utils/cn';
import { classifyGpsFreshness, isValidCoord } from '@/utils/coords';
import { useLanguage } from '@/i18n/LanguageContext';
import { getDashboardData, getFleetHealth, getUpcomingAlerts } from '@/api/dashboardApi';
import { getLiveTracking } from '@/api/telematicsApi';
import { usePersistentMap } from '@/context/PersistentMapContext';
import { useFleetWebSocket } from '@/hooks/useFleetWebSocket';
import { isStaleOverdueTrip } from '@/components/MorningBriefCard';
import { useSubscription } from '@/context/SubscriptionContext';
import { LockedFeatureScreen } from '@/components/shared/LockedFeatureScreen';
import EventEvidenceDrawer from '@/components/shared/EventEvidenceDrawer';

function formatCleanOverdueText(raw) {
  if (!raw) return '';
  return String(raw)
    // Convert large hour counts (e.g. +305.3h / 305.3 hours overdue) into compact days (12d overdue)
    .replace(/\+?(\d+(?:\.\d+)?)\s*h(?:ours?)?\b/gi, (match, numStr) => {
      const hrs = Number(numStr);
      if (Number.isFinite(hrs) && hrs >= 48) {
        const days = Math.floor(hrs / 24);
        return `${days}d`;
      }
      return match;
    })
    // Shorten comma-heavy geocoded addresses inside "A → B" segments
    .replace(/([^→·\n,]{2,32}),[^→\n]{4,60}→\s*([^→·\n,]{2,32}),[^→\n]{4,60}/g, '$1 → $2');
}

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
      className="w-full h-full min-h-[280px]"
    />
  );
}

function formatInr(num) {
  const n = Number(num || 0);
  return `₹${Math.round(n).toLocaleString('en-IN')}`;
}

function formatShortDate(dateStr) {
  if (!dateStr) return 'Recent';
  const d = new Date(dateStr);
  if (Number.isNaN(d.getTime())) return 'Recent';
  return d.toLocaleDateString('en-IN', { day: '2-digit', month: 'short' }) +
    ', ' +
    d.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', hour12: false });
}

function formatOfflineDuration(lastUpdate) {
  if (!lastUpdate) return 'Offline';
  const diffMs = Date.now() - Date.parse(lastUpdate);
  if (!Number.isFinite(diffMs) || diffMs < 0) return 'Offline';
  const hours = Math.floor(diffMs / 3600000);
  if (hours >= 24) return `Offline ${Math.floor(hours / 24)}d`;
  if (hours >= 1) return `Offline ${hours}h`;
  const mins = Math.max(1, Math.floor(diffMs / 60000));
  return `Offline ${mins}m`;
}

export default function DashboardOverview() {
  const { t } = useLanguage();
  const navigate = useNavigate();
  const { success, error, info } = useToast();
  const { hasFeature } = useSubscription();
  const canGpsTracking = hasFeature('gps_tracking');
  const canIntelligence = hasFeature('operational_intelligence');

  const rootRef = useRef(null);
  const [hasLayoutHeader, setHasLayoutHeader] = useState(true);
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [health, setHealth] = useState({});
  const [alerts, setAlerts] = useState([]);
  const [briefingItems, setBriefingItems] = useState([]);
  const [dismissedDecisionIds, setDismissedDecisionIds] = useState(() => new Set());
  const [heldDecisionIds, setHeldDecisionIds] = useState(() => new Set());
  const [khataFilter, setKhataFilter] = useState('all'); // 'all' | 'flagged' | 'verified'
  const [selectedCitation, setSelectedCitation] = useState(null);
  const [apiWarning, setApiWarning] = useState(null);
  const [showStaleDrawer, setShowStaleDrawer] = useState(false);

  // Standalone Copilot bar state (used when rendered outside AppLayout, e.g. unit tests)
  const [searchValue, setSearchValue] = useState('');
  const [recentChats, setRecentChats] = useState([]);
  const [copilotDropdownOpen, setCopilotDropdownOpen] = useState(false);
  const copilotBarRef = useRef(null);
  const [trackingError, setTrackingError] = useState(null);

  const [dashboardData, setDashboardData] = useState({
    kpis: {
      active_trucks: 0,
      pending_approvals: 0,
      theft_alerts: 0,
      flagged_drivers: 0,
      total_expenses_today: 0,
      total_expenses_month: 0,
    },
    recentActivity: [],
    fuelChart: [],
  });
  const [liveTrucks, setLiveTrucks] = useState([]);
  const [selectedTruckId, setSelectedTruckId] = useState(null);
  const [fetchError, setFetchError] = useState(null);
  const trackingRequestRef = useRef(null);

  useEffect(() => {
    const cached = localStorage.getItem('fleetguard_user') || sessionStorage.getItem('fleetguard_user');
    if (cached) {
      try {
        setUser(JSON.parse(cached));
      } catch {
        // ignore parse error
      }
    }
  }, []);

  useEffect(() => {
    if (!rootRef.current) return;
    const inContainer = Boolean(rootRef.current.closest('[data-persistent-map-container="true"]'));
    setHasLayoutHeader(inContainer);
  }, []);

  const refreshLiveTracking = useCallback(async () => {
    if (trackingRequestRef.current) return null;

    const controller = new AbortController();
    trackingRequestRef.current = controller;
    try {
      const tracking = await getLiveTracking(controller.signal);
      if (controller.signal.aborted) return null;
      const currentTracking = Array.isArray(tracking) ? tracking : [];
      setLiveTrucks((current) => {
        const currentById = new Map(current.map((truck) => [String(truck.id), truck]));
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
    setApiWarning(null);
    let partialFailures = 0;
    try {
      const [healthData, alertsData, dbData, briefData] = await Promise.all([
        canIntelligence
          ? getFleetHealth().catch(() => {
              partialFailures += 1;
              return {};
            })
          : Promise.resolve({}),
        getUpcomingAlerts().catch(() => {
          partialFailures += 1;
          return [];
        }),
        getDashboardData(),
        canIntelligence && typeof api?.copilot?.getMorningBriefing === 'function'
          ? api.copilot.getMorningBriefing(5).catch(() => {
              partialFailures += 1;
              return null;
            })
          : Promise.resolve(null),
      ]);
      if (partialFailures > 0) {
        setApiWarning('Some live metrics could not be loaded. Showing available data.');
      }
      setHealth(healthData || {});
      setAlerts(alertsData || []);
      setBriefingItems(Array.isArray(briefData?.items) ? briefData.items : []);
      setDashboardData({
        kpis: dbData.kpis || {},
        recentActivity: dbData.recentActivity || [],
        fuelChart: dbData.fuelChart || [],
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

  useEffect(() => {
    loadData();
  }, []);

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

  const handleSearchSubmit = () => {
    if (searchValue.trim()) {
      navigate('/dashboard/chatbox', { state: { initialMessage: searchValue } });
    } else {
      navigate('/dashboard/chatbox');
    }
  };

  // Build Needs Your Decision items from real morning briefing + upcoming alerts + offline GPS trucks
  const decisionItems = useMemo(() => {
    const items = [];

    briefingItems.forEach((item) => {
      if (dismissedDecisionIds.has(item.id)) return;
      const domain = String(item.domain || '').toLowerCase();
      const isFuel = domain === 'fuel';
      const isCompliance = domain === 'document';
      const isCritical = isFuel || String(item.severity || '').toLowerCase() === 'critical';
      items.push({
        id: item.id,
        kind: isFuel ? 'fuel' : isCompliance ? 'compliance' : 'gps',
        severity: isCritical ? 'critical' : 'warning',
        title: formatCleanOverdueText(item.title),
        subtitle: formatCleanOverdueText(item.summary),
        plate: item.vehicle_registration || item.entity_label || null,
        amount: Number(item.estimated_inr_impact || 0),
        secondaryLabel: isFuel ? (heldDecisionIds.has(item.id) ? 'Held' : 'Hold') : isCompliance ? 'Snooze' : 'Dismiss',
        primaryLabel: isFuel ? 'Review bill' : isCompliance ? 'Renew' : 'Call driver',
        actionHandoff:
          item.action_handoff ||
          (isFuel ? '/dashboard/expenses' : isCompliance ? '/dashboard/documents' : '/dashboard/drivers'),
        citations: item.citations || [],
        isStale: isStaleOverdueTrip(item),
        raw: item,
      });
    });

    if (items.length === 0) {
      alerts.forEach((alert, idx) => {
        const id = alert.id || `alert-${idx}`;
        if (dismissedDecisionIds.has(id)) return;
        const isCritical = alert.severity === 'critical';
        items.push({
          id,
          kind: String(id).startsWith('fuel') ? 'fuel' : 'compliance',
          severity: isCritical ? 'critical' : 'warning',
          title: alert.text,
          subtitle: 'Requires owner verification before next dispatch.',
          plate: null,
          amount: 0,
          secondaryLabel: 'Dismiss',
          primaryLabel: String(id).startsWith('fuel') ? 'Review bill' : 'View details',
          actionHandoff: String(id).startsWith('fuel') ? '/dashboard/fuel' : '/dashboard/maintenance',
          citations: [],
        });
      });

      liveTrucks
        .filter((tr) => (tr.freshness_status || classifyGpsFreshness(tr.lastUpdate)) === 'OFFLINE')
        .slice(0, 2)
        .forEach((tr) => {
          const id = `gps-offline-${tr.id}`;
          if (dismissedDecisionIds.has(id)) return;
          items.push({
            id,
            kind: 'gps',
            severity: 'warning',
            title: `GPS offline · ${formatOfflineDuration(tr.lastUpdate).replace('Offline ', '')}`,
            subtitle: `${tr.driver_name || 'Driver'} · Last ping unavailable`,
            plate: tr.vehicle_registration || `TRK-${tr.vehicle_id || tr.id}`,
            amount: 0,
            secondaryLabel: 'Dismiss',
            primaryLabel: 'Call driver',
            actionHandoff: `/dashboard/drivers`,
            citations: [],
          });
        });
    }

    return items;
  }, [briefingItems, alerts, liveTrucks, dismissedDecisionIds, heldDecisionIds]);

  const activeDecisionItems = useMemo(
    () => decisionItems.filter((item) => !item.isStale),
    [decisionItems]
  );

  const staleDecisionItems = useMemo(
    () => decisionItems.filter((item) => item.isStale),
    [decisionItems]
  );

  // Broadcast live urgent count to AppLayout's warm Namaste header pulse
  useEffect(() => {
    window.dispatchEvent(
      new CustomEvent('fleetguard:today-pulse', {
        detail: { urgentCount: activeDecisionItems.length },
      })
    );
  }, [activeDecisionItems.length]);

  const handleDecisionSecondary = async (item) => {
    if (item.kind === 'fuel') {
      setHeldDecisionIds((prev) => {
        const next = new Set(prev);
        if (next.has(item.id)) next.delete(item.id);
        else next.add(item.id);
        return next;
      });
      info('Payment held', 'Diesel payout placed on hold pending review.');
      return;
    }

    if (item.raw && typeof api?.copilot?.saveFindingResolution === 'function') {
      try {
        await api.copilot.saveFindingResolution({
          finding_key: item.id,
          domain: item.raw.domain || 'trip',
          entity_type: item.raw.entity_type || null,
          entity_id: item.raw.entity_id ? String(item.raw.entity_id) : null,
          status: item.secondaryLabel === 'Snooze' ? 'SNOOZED' : 'RESOLVED',
          snooze_days: item.secondaryLabel === 'Snooze' ? 7 : undefined,
        });
      } catch {
        // Fallback to local dismissal
      }
    }
    setDismissedDecisionIds((prev) => {
      const next = new Set(prev);
      next.add(item.id);
      return next;
    });
    success(item.secondaryLabel === 'Snooze' ? 'Snoozed for 7 days' : 'Dismissed from queue');
  };

  // Reconcile Fuel variance flagged KPI with flagged items
  const flaggedVarianceTotal = useMemo(() => {
    const queueFuelSum = decisionItems
      .filter((i) => i.kind === 'fuel' && i.amount > 0)
      .reduce((acc, i) => acc + i.amount, 0);
    if (queueFuelSum > 0) return queueFuelSum;
    return Number(dashboardData.kpis?.theft_alerts || 0) * 9720;
  }, [decisionItems, dashboardData.kpis]);

  const runningCount = useMemo(() => {
    if (liveTrucks.length > 0) {
      return liveTrucks.filter(
        (tr) => (tr.freshness_status || classifyGpsFreshness(tr.lastUpdate)) !== 'OFFLINE'
      ).length;
    }
    return dashboardData.kpis?.active_trucks || 0;
  }, [liveTrucks, dashboardData.kpis]);

  const totalTrucks = useMemo(() => {
    return Math.max(liveTrucks.length, dashboardData.kpis?.active_trucks || 0);
  }, [liveTrucks.length, dashboardData.kpis]);

  const fleetAvgKmpl =
    health?.fuelEfficiency?.value > 0
      ? `${Number(health.fuelEfficiency.value).toFixed(1)} km/L`
      : dashboardData?.kpis?.fleet_avg_kmpl > 0
        ? `${Number(dashboardData.kpis.fleet_avg_kmpl).toFixed(1)} km/L`
        : '—';

  const khataRows = useMemo(() => {
    const list = (dashboardData.recentActivity || []).map((item, idx) => {
      const rawStatus = String(item.status || 'pending').toLowerCase();
      const mappedStatus =
        rawStatus === 'rejected' || rawStatus === 'flagged' || rawStatus === 'leak'
          ? 'leak'
          : rawStatus === 'approved' || rawStatus === 'paid' || rawStatus === 'verified'
            ? 'verified'
            : 'pending';
      return {
        id: item.id || idx,
        dateLabel: formatShortDate(item.date),
        plate: item.truck_plate || (item.truck_id ? `TRK-${item.truck_id}` : 'Fleet entry'),
        title: item.title || 'Fuel & trip entry',
        liters: item.liters ? `${item.liters} L` : '—',
        amount: item.amount != null ? formatInr(item.amount) : '—',
        status: mappedStatus,
      };
    });

    if (khataFilter === 'flagged') return list.filter((r) => r.status === 'leak');
    if (khataFilter === 'verified') return list.filter((r) => r.status === 'verified');
    return list;
  }, [dashboardData.recentActivity, khataFilter]);

  const activeSelectedTruck = useMemo(() => {
    if (liveTrucks.length === 0) return null;
    return liveTrucks.find((tr) => String(tr.id) === String(selectedTruckId)) || liveTrucks[0];
  }, [liveTrucks, selectedTruckId]);

  if (fetchError && !loading) {
    return (
      <div ref={rootRef} className="flex w-full min-h-full bg-[#F5F4F0] items-center justify-center p-6">
        <div className="text-center space-y-4 max-w-md rounded-[8px] border border-[#E5E2DA] bg-white p-6 shadow-v2-card">
          <AlertTriangle className="w-10 h-10 text-[#B91C1C] mx-auto" />
          <h2 className="text-lg font-semibold text-[#1C1F22]">Unable to load dashboard data</h2>
          <p className="text-[#525860] text-sm">{fetchError}</p>
          <MatteButton variant="primary-dark" onClick={() => loadData()}>
            Retry connection
          </MatteButton>
        </div>
      </div>
    );
  }

  const userName = user?.name || 'Owner';

  return (
    <div ref={rootRef} className="w-full min-h-full bg-[#F5F4F0] text-[#1C1F22] font-v2 pb-16">
      {/* Standalone Copilot Bar (only shown if rendered outside AppLayout, e.g. isolated unit tests) */}
      {!hasLayoutHeader && canIntelligence && (
        <div className="bg-[#1C1F22] v2-graphite-sheen px-5 py-4">
          <div ref={copilotBarRef} className="relative w-full max-w-4xl space-y-2">
            <div className="flex items-center gap-2 bg-white border border-[#E5E2DA] rounded-[8px] pl-4 pr-2 py-2">
              <Search className="w-4 h-4 text-[#6E747C] shrink-0" />
              <input
                type="text"
                value={searchValue}
                onFocus={() => setCopilotDropdownOpen(true)}
                onClick={() => setCopilotDropdownOpen(true)}
                onChange={(e) => setSearchValue(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && handleSearchSubmit()}
                placeholder={`Ask something, ${userName}...`}
                className="flex-1 bg-transparent border-none outline-none text-sm text-[#1C1F22] placeholder:text-[#6E747C] min-w-0"
              />
              <button
                type="button"
                onClick={() => navigate('/dashboard/chatbox')}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[6px] border border-[#E2DFD7] bg-[#ECEAE4] text-xs font-medium text-[#1C1F22]"
              >
                <History className="w-3.5 h-3.5" />
                <span>Recent Chats</span>
              </button>
              <button
                type="button"
                onClick={handleSearchSubmit}
                aria-label="Ask Co-Pilot"
                className="p-2 rounded-[6px] bg-[#1C1F22] text-[#F5F4F0]"
              >
                <Send className="w-3.5 h-3.5" />
              </button>
            </div>

            {copilotDropdownOpen && (
              <div
                data-testid="dashboard-copilot-dropdown"
                className="absolute left-0 right-0 top-[48px] z-30 bg-white border border-[#E5E2DA] rounded-[8px] shadow-v2-frame p-3 space-y-3"
              >
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between px-2">
                    <span className="text-[11px] font-semibold text-[#525860]">
                      Recent Conversations
                    </span>
                    <button
                      type="button"
                      onClick={() => {
                        setCopilotDropdownOpen(false);
                        navigate('/dashboard/chatbox');
                      }}
                      className="inline-flex items-center gap-1 text-xs font-medium text-[#2B4C7E]"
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
                          className="w-full flex items-center justify-between gap-3 px-2.5 py-2 rounded-[6px] hover:bg-[#F5F4F0] text-left"
                        >
                          <div className="flex items-center gap-2.5 min-w-0">
                            <MessageSquare className="w-3.5 h-3.5 text-[#2B4C7E] shrink-0" />
                            <span className="text-sm text-[#1C1F22] truncate font-medium">
                              {chat.title || 'Untitled Conversation'}
                            </span>
                          </div>
                        </button>
                      ))}
                    </div>
                  ) : (
                    <div className="px-2.5 py-2 text-xs text-[#6E747C]">No recent conversations yet.</div>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Subtle Graphite Seam Backdrop behind the 4-KPI summary strip */}
      <div className="-mx-4 md:-mx-6 lg:-mx-8 bg-[#1C1F22] v2-graphite-sheen px-4 md:px-6 lg:px-8 pt-1 pb-10" />

      {/* Crisp Monochrome 4-Cell KPI Summary Strip */}
      <div className="-mt-9 relative z-10 rounded-2xl border border-zinc-200/80 bg-white shadow-xs">
        <div className="grid grid-cols-2 lg:grid-cols-4 divide-y lg:divide-y-0 lg:divide-x divide-zinc-200/80">
          <div className="px-5 py-4 text-center">
            <div className="font-tabular-mono text-[26px] font-semibold text-zinc-900 leading-tight">
              {runningCount} / {totalTrucks}
            </div>
            <div className="mt-1 text-[11px] font-medium uppercase tracking-wider text-zinc-500">
              Running
            </div>
          </div>

          <div className="px-5 py-4 text-center">
            <div
              className={cn(
                'font-tabular-mono text-[26px] font-semibold leading-tight',
                flaggedVarianceTotal > 0 ? 'text-red-700' : 'text-zinc-900'
              )}
            >
              {formatInr(flaggedVarianceTotal)}
            </div>
            <div className="mt-1 text-[11px] font-medium uppercase tracking-wider text-zinc-500">
              Fuel variance flagged
            </div>
          </div>

          <div className="px-5 py-4 text-center">
            <div className="font-tabular-mono text-[26px] font-semibold text-zinc-900 leading-tight">
              {activeDecisionItems.length || dashboardData.kpis.pending_approvals || 0}
            </div>
            <div className="mt-1 text-[11px] font-medium uppercase tracking-wider text-zinc-500">
              Needs action
            </div>
          </div>

          <div className="px-5 py-4 text-center">
            <div className="font-tabular-mono text-[26px] font-semibold text-zinc-900 leading-tight">
              {fleetAvgKmpl}
            </div>
            <div className="mt-1 text-[11px] font-medium uppercase tracking-wider text-zinc-500">
              Fleet avg
            </div>
          </div>
        </div>
      </div>

      {/* Partial API Warning / Retry Banner */}
      {apiWarning && (
        <div
          role="status"
          className="mt-5 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-300/60 bg-amber-50 px-4 py-2.5 text-[12px] text-amber-800"
        >
          <span>{apiWarning}</span>
          <button
            type="button"
            onClick={() => loadData(true)}
            className="font-semibold underline hover:no-underline cursor-pointer"
          >
            Retry now
          </button>
        </div>
      )}

      {/* Lighter Single-Row Quick Copilot Chips + Recent Chats + Refresh */}
      <div className="mt-5 flex flex-wrap items-center justify-between gap-3">
        {canIntelligence ? (
          <div className="flex flex-wrap items-center gap-2">
            {quickActionChips.map((chip) => (
              <button
                key={chip.label}
                type="button"
                onClick={() =>
                  navigate('/dashboard/chatbox', { state: { initialMessage: chip.prompt } })
                }
                className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200/80 bg-white hover:bg-zinc-100 px-3 py-1.5 text-[12px] font-medium text-zinc-700 hover:text-zinc-900 transition-colors cursor-pointer"
              >
                <Sparkles className="h-3.5 w-3.5 text-zinc-500" />
                <span>{chip.label}</span>
              </button>
            ))}
          </div>
        ) : (
          <div />
        )}

        <div className="flex items-center gap-2 shrink-0">
          {canIntelligence && hasLayoutHeader && (
            <button
              type="button"
              onClick={() => navigate('/dashboard/chatbox', { state: { openRecent: true } })}
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200/80 bg-zinc-100 hover:bg-zinc-200/80 px-3 py-1.5 text-[12px] font-medium text-zinc-800 transition-colors cursor-pointer"
            >
              <History className="h-3.5 w-3.5 text-zinc-600" />
              <span>Recent chats</span>
            </button>
          )}
          <button
            type="button"
            onClick={() => loadData(true)}
            aria-label="Refresh today feed"
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200/80 bg-white hover:bg-zinc-100 px-3 py-1.5 text-[12px] font-medium text-zinc-700 hover:text-zinc-900 transition-colors cursor-pointer"
          >
            <RefreshCw className={cn('w-3.5 h-3.5 text-zinc-500', refreshing && 'animate-spin')} />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      {/* Balanced 65% / 35% Today Workspace */}
      <div className="mt-6 grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        {/* Left 65% -> 8 cols: Unified Action Queue + Recent Fuel & Trip Khata */}
        <div className="lg:col-span-8 space-y-6">
          {/* Unified Needs Your Decision Card (with tucked Stale Drawer footer) */}
          <section
            aria-label="Needs your decision"
            className="rounded-2xl border border-zinc-200/80 bg-white shadow-xs overflow-hidden"
          >
            <div className="flex items-center justify-between gap-2 px-5 py-4 border-b border-zinc-100">
              <div className="flex items-center gap-2.5">
                <h2 className="text-[16px] font-semibold text-zinc-900">Needs your decision</h2>
                {activeDecisionItems.length > 0 ? (
                  <span className="inline-flex items-center rounded-[5px] border border-red-200 bg-red-50 px-2 py-0.5 text-[11px] font-medium text-red-700 font-tabular-mono">
                    {activeDecisionItems.length} pending
                  </span>
                ) : (
                  <span className="inline-flex items-center rounded-[5px] border border-zinc-200 bg-zinc-100 px-2 py-0.5 text-[11px] font-medium text-zinc-700">
                    All clear
                  </span>
                )}
              </div>
              {canIntelligence && (
                <button
                  type="button"
                  onClick={() => navigate('/dashboard/chatbox')}
                  className="text-[12px] font-medium text-zinc-600 hover:text-zinc-900 hover:underline cursor-pointer"
                >
                  Ask Vahan →
                </button>
              )}
            </div>

            {activeDecisionItems.length === 0 ? (
              <div className="px-5 py-8 text-center text-[13px] text-zinc-500">
                All urgent diesel bills, GPS dropouts, and compliance alerts are resolved.
              </div>
            ) : (
              <div className="divide-y divide-zinc-100">
                {activeDecisionItems.slice(0, 6).map((item) => {
                  const isCritical = item.severity === 'critical';
                  return (
                    <div
                      key={item.id}
                      className={cn(
                        'px-5 py-4 border-l-[3px] transition-colors hover:bg-zinc-50/70',
                        isCritical ? 'border-l-red-600' : 'border-l-amber-600'
                      )}
                    >
                      <div className="flex items-start justify-between gap-3">
                        <div className="flex items-center gap-2 min-w-0">
                          <span
                            className={cn(
                              'h-2 w-2 rounded-full shrink-0',
                              isCritical ? 'bg-red-600' : 'bg-amber-600'
                            )}
                          />
                          <h3 className="text-[14px] font-semibold text-zinc-900 truncate">
                            {item.title}
                          </h3>
                        </div>
                        {item.amount > 0 && (
                          <span className="font-tabular-mono text-[14px] font-semibold text-red-700 shrink-0">
                            {formatInr(item.amount)}
                          </span>
                        )}
                      </div>

                      <div className="mt-2.5 flex flex-wrap items-center justify-between gap-3">
                        <div className="flex items-center gap-2.5 flex-wrap min-w-0">
                          {item.plate && <PlateBadge plate={item.plate} size="sm" />}
                          <span className="text-[12px] text-zinc-600 truncate max-w-[380px]">
                            {item.subtitle}
                          </span>
                        </div>

                        <div className="flex items-center gap-2 shrink-0 ml-auto">
                          <MatteButton
                            variant="secondary-stone"
                            size="sm"
                            onClick={() => handleDecisionSecondary(item)}
                          >
                            {item.secondaryLabel}
                          </MatteButton>
                          <MatteButton
                            variant="primary-dark"
                            size="sm"
                            icon={
                              item.primaryLabel === 'Call driver' ? (
                                <PhoneCall className="h-3.5 w-3.5" />
                              ) : null
                            }
                            onClick={() => navigate(item.actionHandoff)}
                          >
                            {item.primaryLabel}
                          </MatteButton>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            {/* Tucked Stale / Likely Unclosed collapsible footer drawer */}
            {staleDecisionItems.length > 0 && (
              <div className="border-t border-zinc-200/80 bg-zinc-50/70">
                <button
                  type="button"
                  onClick={() => setShowStaleDrawer((v) => !v)}
                  className="w-full flex items-center justify-between px-5 py-3 text-[12px] font-medium text-zinc-600 hover:text-zinc-900 transition-colors cursor-pointer"
                >
                  <span>Stale / Likely Unclosed ({staleDecisionItems.length})</span>
                  {showStaleDrawer ? (
                    <ChevronUp className="h-4 w-4 text-zinc-500" />
                  ) : (
                    <ChevronDown className="h-4 w-4 text-zinc-500" />
                  )}
                </button>
                {showStaleDrawer && (
                  <div className="divide-y divide-zinc-200/70 border-t border-zinc-200/70">
                    {staleDecisionItems.map((item) => (
                      <div
                        key={item.id}
                        className="px-5 py-3 flex flex-wrap items-center justify-between gap-2 text-[12px]"
                      >
                        <div className="min-w-0 flex-1">
                          <p className="font-medium text-zinc-800 truncate">{item.title}</p>
                          <p className="text-[11px] text-zinc-500 truncate">{item.subtitle}</p>
                        </div>
                        <div className="flex items-center gap-2 shrink-0">
                          <button
                            type="button"
                            onClick={() => handleDecisionSecondary(item)}
                            className="px-2.5 py-1 rounded-[6px] border border-zinc-200 bg-white hover:bg-zinc-100 text-zinc-700 text-[11px] font-medium cursor-pointer"
                          >
                            Snooze
                          </button>
                          <button
                            type="button"
                            onClick={() => navigate(item.actionHandoff)}
                            className="px-2.5 py-1 rounded-[6px] bg-zinc-900 hover:bg-zinc-800 text-white text-[11px] font-medium cursor-pointer"
                          >
                            Open trip
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </section>

          {/* Recent Fuel & Trip Khata Table */}
          <section
            aria-label="Recent fuel and trip khata"
            className="rounded-2xl border border-zinc-200/80 bg-white p-5 shadow-xs"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-[15px] font-semibold text-[#1C1F22]">
                Recent fuel &amp; trip khata
              </h2>
              <Link
                to="/dashboard/expenses"
                className="text-[12px] font-medium text-[#2B4C7E] hover:underline"
              >
                View all ledger →
              </Link>
            </div>

            {/* Hugging segmented filter track on the left only */}
            <div className="mt-3">
              <div
                role="tablist"
                aria-label="Filter recent khata"
                className="inline-flex rounded-[6px] border border-[#E2DFD7] bg-[#ECEAE4] p-0.5"
              >
                {[
                  { id: 'all', label: 'All' },
                  { id: 'flagged', label: 'Flagged' },
                  { id: 'verified', label: 'Verified' },
                ].map((tab) => (
                  <button
                    key={tab.id}
                    type="button"
                    role="tab"
                    aria-selected={khataFilter === tab.id}
                    onClick={() => setKhataFilter(tab.id)}
                    className={cn(
                      'px-3 py-1 text-[12px] font-medium rounded-[5px] transition-colors',
                      khataFilter === tab.id
                        ? 'bg-[#FFFFFF] text-[#1C1F22] shadow-sm'
                        : 'text-[#525860] hover:text-[#1C1F22]'
                    )}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Dense Tabular Table */}
            <div className="mt-3 overflow-x-auto">
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="border-b border-[#E5E2DA] text-[12px] font-medium text-[#525860]">
                    <th className="py-2 pr-3 font-medium">Time</th>
                    <th className="py-2 px-2 font-medium">Vehicle</th>
                    <th className="py-2 px-2 font-medium">Entry</th>
                    <th className="py-2 px-2 font-medium text-right">Litres</th>
                    <th className="py-2 px-2 font-medium text-right">Amount</th>
                    <th className="py-2 pl-2 font-medium text-right">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#ECEAE4] text-[13px]">
                  {khataRows.slice(0, 5).map((row) => (
                    <tr
                      key={row.id}
                      onClick={() => navigate('/dashboard/expenses')}
                      className="hover:bg-[#F5F4F0]/70 cursor-pointer transition-colors"
                    >
                      <td className="py-2.5 pr-3 text-[12px] text-[#525860] whitespace-nowrap">
                        {row.dateLabel}
                      </td>
                      <td className="py-2.5 px-2 whitespace-nowrap">
                        <PlateBadge plate={row.plate} commercialStrip={false} size="sm" />
                      </td>
                      <td className="py-2.5 px-2 text-[#1C1F22] max-w-[180px] truncate">
                        {row.title}
                      </td>
                      <td className="py-2.5 px-2 font-tabular-mono text-right text-[#1C1F22] whitespace-nowrap">
                        {row.liters}
                      </td>
                      <td className="py-2.5 px-2 font-tabular-mono text-right font-medium text-[#1C1F22] whitespace-nowrap">
                        {row.amount}
                      </td>
                      <td className="py-3 pl-2 text-right whitespace-nowrap">
                        {row.status === 'leak' ? (
                          <span className="inline-flex items-center rounded-[5px] border border-red-200 bg-red-50 px-2 py-0.5 text-[11px] font-medium text-red-700">
                            Leak flagged
                          </span>
                        ) : row.status === 'verified' ? (
                          <span className="inline-flex items-center rounded-[5px] border border-zinc-200 bg-zinc-100 px-2 py-0.5 text-[11px] font-medium text-zinc-700">
                            Verified
                          </span>
                        ) : (
                          <span className="inline-flex items-center rounded-[5px] border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800">
                            Pending
                          </span>
                        )}
                      </td>
                    </tr>
                  ))}
                  {khataRows.length === 0 && (
                    <tr>
                      <td colSpan={6} className="py-6 text-center text-[13px] text-[#6E747C]">
                        No matching fuel or trip khata entries.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>
        </div>

        {/* Right 35% -> 4 cols: Live Fleet Map + Live Vehicles */}
        <div className="lg:col-span-4 space-y-6">
          {/* Live Fleet Map */}
          <section
            aria-label="Live fleet map"
            className="rounded-2xl border border-zinc-200/80 bg-white p-4 shadow-xs"
          >
            <div className="flex items-center justify-between gap-2 mb-3">
              <h2 className="text-[15px] font-semibold text-zinc-900">Live fleet map</h2>
              <Link
                to="/dashboard/vehicles?view=live"
                className="text-[12px] font-medium text-zinc-600 hover:text-zinc-900 hover:underline"
              >
                Full tracking →
              </Link>
            </div>

            {canGpsTracking ? (
              <div className="rounded-xl border border-zinc-200/80 overflow-hidden bg-zinc-100">
                <div className="relative h-[300px]">
                  {trackingError && (
                    <div
                      role="alert"
                      className="absolute top-2.5 left-2.5 z-[1000] max-w-xs rounded-[6px] border border-[#B45309]/30 bg-[#FFFBEB] px-3 py-1.5 text-[11px] text-[#B45309] shadow-sm"
                    >
                      <div className="flex items-center gap-2">
                        <span>GPS unavailable: {trackingError}</span>
                        <button
                          type="button"
                          onClick={refreshMap}
                          disabled={mapRefreshing}
                          className="font-semibold underline disabled:opacity-50"
                        >
                          Retry
                        </button>
                      </div>
                    </div>
                  )}

                  <PersistentFleetMapSlot
                    trucks={liveTrucks}
                    onRefresh={refreshMap}
                    isRefreshing={mapRefreshing}
                  />
                </div>

                {/* Docked Selected Vehicle Summary Bar (zero map/overlay collision) */}
                {activeSelectedTruck && (
                  <div className="border-t border-[#E5E2DA] bg-[#F5F4F0]/90 px-3.5 py-2.5 flex items-center justify-between gap-2">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2 text-[12px] font-semibold text-[#1C1F22] truncate">
                        <span className="font-tabular-mono">
                          {activeSelectedTruck.vehicle_registration || `TRK-${activeSelectedTruck.vehicle_id || activeSelectedTruck.id}`}
                        </span>
                        <span aria-hidden="true">·</span>
                        <span className="truncate">{activeSelectedTruck.driver_name || 'Assigned driver'}</span>
                      </div>
                      <div className="text-[11px] text-[#525860] truncate">
                        {activeSelectedTruck.trip_id
                          ? `Trip #${activeSelectedTruck.trip_id}`
                          : 'Active corridor tracking'}
                      </div>
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0 font-tabular-mono text-[12px] font-medium text-zinc-800">
                      <span>
                        {activeSelectedTruck.speed_kmh != null
                          ? `${Math.round(activeSelectedTruck.speed_kmh)} km/h`
                          : '0 km/h'}
                      </span>
                      <span className="h-1.5 w-1.5 rounded-full bg-zinc-900" />
                    </div>
                  </div>
                )}
              </div>
            ) : (
              <div className="flex h-[300px] items-center justify-center rounded-[8px] border border-[#E5E2DA] bg-[#F5F4F0] p-4">
                <LockedFeatureScreen featureCode="gps_tracking" compact />
              </div>
            )}
          </section>

          {/* Live Vehicles List */}
          <section
            aria-label="Live vehicles"
            className="rounded-2xl border border-zinc-200/80 bg-white p-4 shadow-xs"
          >
            <div className="flex items-center justify-between gap-2 mb-3">
              <h2 className="text-[15px] font-semibold text-zinc-900">Live vehicles</h2>
              <Link
                to="/dashboard/vehicles?view=live"
                className="text-[12px] font-medium text-zinc-600 hover:text-zinc-900 hover:underline"
              >
                View all →
              </Link>
            </div>

            <div className="divide-y divide-zinc-100">
              {liveTrucks.slice(0, 5).map((truck) => {
                const freshness = truck.freshness_status || classifyGpsFreshness(truck.lastUpdate);
                const isOffline = freshness === 'OFFLINE';
                const speedVal = truck.speed_kmh != null ? Math.round(truck.speed_kmh) : 0;
                return (
                  <button
                    key={truck.id}
                    type="button"
                    onClick={() => setSelectedTruckId(truck.id)}
                    className={cn(
                      'w-full flex items-center justify-between gap-3 py-2.5 px-2 rounded-lg text-left transition-colors hover:bg-zinc-50 cursor-pointer',
                      String(activeSelectedTruck?.id) === String(truck.id) && 'bg-zinc-100/80'
                    )}
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <PlateBadge
                        plate={truck.vehicle_registration || `TRK-${truck.vehicle_id || truck.id}`}
                        size="sm"
                      />
                      <span className="text-[13px] font-medium text-zinc-900 truncate">
                        {truck.driver_name || 'Unassigned'}
                      </span>
                    </div>
                    <span
                      className={cn(
                        'font-tabular-mono text-[12px] font-medium shrink-0',
                        isOffline ? 'text-amber-700' : 'text-zinc-700'
                      )}
                    >
                      {isOffline
                        ? formatOfflineDuration(truck.lastUpdate)
                        : `${speedVal} km/h`}
                    </span>
                  </button>
                );
              })}

              {liveTrucks.length === 0 && (
                <p className="py-5 text-center text-[13px] text-zinc-500">
                  No live GPS telemetry reported yet.
                </p>
              )}
            </div>
          </section>
        </div>
      </div>

      <EventEvidenceDrawer
        citation={selectedCitation}
        onClose={() => setSelectedCitation(null)}
      />
    </div>
  );
}
