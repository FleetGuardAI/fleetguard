import React, { useState, useEffect, useRef, useMemo } from 'react';
import { useNavigate } from 'react-router-dom';
import { useLanguage } from '@/i18n/LanguageContext';
import { cn } from '@/utils/cn';
import { 
  AlertTriangle, 
  ChevronRight, 
  ChevronLeft, 
  Banknote,
  TrendingUp, 
  Activity, 
  Zap, 
  Wrench, 
  CreditCard, 
  Info,
  RefreshCw,
  Truck,
  Route,
  Fuel,
  Users,
  ShieldAlert,
  CheckCircle2,
  ArrowUpRight,
  Clock,
  Sparkles,
  Radio
} from 'lucide-react';
import api from '@/api/client';

const INSIGHT_ICONS = {
  revenue: Banknote,
  cashflow: TrendingUp,
  efficiency: Zap,
  performance: Activity,
  maintenance: Wrench,
  payment: CreditCard,
  fleet: Truck,
  trip: Route,
  fuel: Fuel,
  driver: Users,
  telemetry: Radio,
  default: Info
};

const SEVERITY_STYLES = {
  critical: {
    bg: 'bg-[#B91C1C]/[0.05]',
    border: 'border-[#B91C1C]/25 border-l-[3px] border-l-[#B91C1C]',
    text: 'text-[#1C1F22]',
    badge: 'bg-[#B91C1C]/[0.08] text-[#B91C1C] border border-[#B91C1C]/25'
  },
  high: {
    bg: 'bg-[#B45309]/[0.05]',
    border: 'border-[#B45309]/25 border-l-[3px] border-l-[#B45309]',
    text: 'text-[#1C1F22]',
    badge: 'bg-[#B45309]/[0.08] text-[#B45309] border border-[#B45309]/25'
  },
  medium: {
    bg: 'bg-[#2B4C7E]/[0.05]',
    border: 'border-[#2B4C7E]/25 border-l-[3px] border-l-[#2B4C7E]',
    text: 'text-[#1C1F22]',
    badge: 'bg-[#2B4C7E]/[0.08] text-[#2B4C7E] border border-[#2B4C7E]/25'
  },
  info: {
    bg: 'bg-[#F5F4F0]',
    border: 'border-[#E5E2DA]',
    text: 'text-[#1C1F22]',
    badge: 'bg-[#ECEAE4] text-[#525860] border border-[#E2DFD7]'
  }
};

export function OperationsEngine() {
  const { t } = useLanguage();
  const navigate = useNavigate();
  
  const [data, setData] = useState(null);
  const [insights, setInsights] = useState([]);
  const [loading, setLoading] = useState(true);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [error, setError] = useState(null);
  const [canScrollLeft, setCanScrollLeft] = useState(false);
  const [canScrollRight, setCanScrollRight] = useState(false);
  const [showAlertsSection, setShowAlertsSection] = useState(true);
  
  const scrollContainerRef = useRef(null);

  const checkScroll = () => {
    if (scrollContainerRef.current) {
      const { scrollLeft, scrollWidth, clientWidth } = scrollContainerRef.current;
      setCanScrollLeft(scrollLeft > 0);
      setCanScrollRight(Math.ceil(scrollLeft + clientWidth) < scrollWidth);
    }
  };

  useEffect(() => {
    checkScroll();
    window.addEventListener('resize', checkScroll);
    return () => window.removeEventListener('resize', checkScroll);
  }, [insights]);

  const loadData = async (refresh = false) => {
    if (refresh) {
      setIsRefreshing(true);
    } else {
      setLoading(true);
    }
    setError(null);
    try {
      let res;
      try {
        res = await api.operationsEngine.getDashboard();
      } catch (err1) {
        // Fallback to getInsights endpoint
        res = await api.operationsEngine.getInsights();
      }
      
      const payload = res?.data || res || {};
      setData(payload);
      setInsights(payload?.insights || res?.insights || []);
    } catch (err) {
      console.error('[OperationsEngine] Failed to load operations intelligence:', err);
      setError(err.message || 'Failed to retrieve operations data.');
    } finally {
      setLoading(false);
      setIsRefreshing(false);
    }
  };

  useEffect(() => {
    loadData();
  }, []);

  const scroll = (direction) => {
    if (scrollContainerRef.current) {
      const scrollAmount = 340;
      scrollContainerRef.current.scrollBy({
        left: direction === 'left' ? -scrollAmount : scrollAmount,
        behavior: 'smooth'
      });
    }
  };

  // Determine whether this is a genuine empty state (zero operational assets)
  const isGenuineEmpty = useMemo(() => {
    if (!data) return false;
    const totalVehicles = data.fleet?.total_vehicles || 0;
    const totalTrips = data.trips?.total || 0;
    const totalRevenue = data.financials?.revenue || 0;
    const totalExpenses = data.financials?.expenses || 0;
    const totalDrivers = data.drivers?.total || 0;

    return (
      totalVehicles === 0 &&
      totalTrips === 0 &&
      totalRevenue === 0 &&
      totalExpenses === 0 &&
      totalDrivers === 0 &&
      insights.length === 0
    );
  }, [data, insights]);

  if (loading) {
    return (
      <div className="w-full border border-border rounded-2xl bg-white flex flex-col p-6 shadow-sm space-y-4 animate-pulse">
        <div className="flex justify-between items-center mb-2">
          <div className="space-y-2">
            <div className="h-6 bg-surface-secondary rounded w-52"></div>
            <div className="h-4 bg-surface-secondary rounded w-72"></div>
          </div>
          <div className="h-8 bg-surface-secondary rounded-lg w-28"></div>
        </div>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          {[1, 2, 3, 4].map(i => (
            <div key={i} className="h-20 bg-surface-secondary rounded-xl"></div>
          ))}
        </div>
        <div className="flex gap-4 overflow-hidden pt-2">
          {[1, 2, 3].map(i => (
            <div key={i} className="min-w-[300px] h-36 bg-surface-secondary rounded-xl"></div>
          ))}
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="w-full p-6 border border-red-200 rounded-2xl bg-red-50/70 flex flex-col justify-center shadow-sm">
        <div className="flex items-center gap-3 mb-2">
          <AlertTriangle className="h-5 w-5 text-red-500" />
          <h3 className="text-base font-semibold text-red-900">{t("Operations Engine unavailable")}</h3>
        </div>
        <p className="text-sm text-red-700 mb-4">{t("We couldn't retrieve the latest operational insights.")} {error}</p>
        <div>
          <button 
            onClick={() => loadData(false)}
            className="px-4 py-2 bg-white text-red-700 border border-red-200 rounded-lg text-sm font-medium hover:bg-red-50 transition-colors shadow-xs inline-flex items-center gap-2"
          >
            <RefreshCw className="w-4 h-4" />
            {t("Retry Analysis")}
          </button>
        </div>
      </div>
    );
  }

  const alerts = data?.alerts || [];
  const fleet = data?.fleet || {};
  const trips = data?.trips || {};
  const financials = data?.financials || {};
  const drivers = data?.drivers || {};
  const telemetry = data?.telemetry || {};

  return (
    <div className="w-full bg-[#FFFFFF] border border-[#E5E2DA] shadow-v2-card rounded-[8px] p-5 sm:p-6 relative font-v2">
      {/* ── Top Header ── */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 mb-5">
        <div>
          <div className="flex items-center gap-2.5">
            <h2 className="text-[16px] font-semibold text-[#1C1F22] flex items-center gap-2 tracking-tight">
              <span className="p-1.5 rounded-[6px] bg-[#ECEAE4] border border-[#E2DFD7] text-[#1C1F22]">
                <Zap className="w-4 h-4" />
              </span>
              {t("Operations Engine")}
            </h2>
            <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-[5px] text-[11px] font-medium bg-[#166534]/[0.07] text-[#166534] border border-[#166534]/25">
              <span className="w-1.5 h-1.5 rounded-full bg-[#166534] animate-pulse"></span>
              {telemetry.coverage_percentage != null ? `${telemetry.coverage_percentage}% Live Telemetry` : 'Live Telemetry'}
            </span>
          </div>
          <p className="text-[13px] text-[#525860] mt-1">
            {t("Live operational insights across your fleet.")}
          </p>
        </div>
        
        <div className="flex items-center gap-2">
          {/* Manual Refresh Button */}
          <button
            onClick={() => loadData(true)}
            disabled={isRefreshing}
            title="Refresh Operations Engine"
            className="p-2 rounded-xl border border-border bg-surface text-content-secondary hover:text-content hover:bg-surface-secondary transition-all disabled:opacity-50"
          >
            <RefreshCw className={cn("w-4 h-4", isRefreshing && "animate-spin text-brand-600")} />
          </button>

          {/* Carousel Arrows */}
          {insights.length > 1 && (
            <div className="flex items-center gap-1.5">
              <button 
                onClick={() => scroll('left')} 
                disabled={!canScrollLeft}
                aria-label="Previous insights"
                className="p-2 rounded-xl border border-border bg-surface text-content-secondary hover:bg-surface-secondary disabled:opacity-30 disabled:cursor-not-allowed transition-all"
              >
                <ChevronLeft className="w-4 h-4" />
              </button>
              <button 
                onClick={() => scroll('right')} 
                disabled={!canScrollRight}
                aria-label="Next insights"
                className="p-2 rounded-xl border border-border bg-surface text-content-secondary hover:bg-surface-secondary disabled:opacity-30 disabled:cursor-not-allowed transition-all"
              >
                <ChevronRight className="w-4 h-4" />
              </button>
            </div>
          )}
        </div>
      </div>

      {/* ── Operational Performance Quick-Stats Ribbon ── */}
      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-5 gap-3 mb-5">
        <div className="p-3.5 rounded-[8px] border border-[#E5E2DA] bg-[#F5F4F0]/60">
          <div className="flex items-center justify-between text-xs text-[#525860] mb-1">
            <span className="font-medium text-[11px]">Fleet Utilization</span>
            <Truck className="w-3.5 h-3.5 text-[#2B4C7E]" />
          </div>
          <div className="text-xl font-bold text-[#1C1F22] font-tabular-mono">
            {fleet.utilization_percentage != null ? `${fleet.utilization_percentage}%` : '0%'}
          </div>
          <p className="text-[11px] text-[#525860] mt-0.5 truncate">
            {fleet.vehicles_on_trip || 0} active · {fleet.idle_vehicles || 0} idle
          </p>
        </div>

        <div className="p-3.5 rounded-[8px] border border-[#E5E2DA] bg-[#F5F4F0]/60">
          <div className="flex items-center justify-between text-xs text-[#525860] mb-1">
            <span className="font-medium text-[11px]">Active Trips</span>
            <Route className="w-3.5 h-3.5 text-[#2B4C7E]" />
          </div>
          <div className="text-xl font-bold text-[#1C1F22] font-tabular-mono">
            {trips.ongoing || 0}
          </div>
          <p className="text-[11px] text-[#525860] mt-0.5 truncate">
            {trips.completed || 0} delivered ({trips.completion_rate || 0}%)
          </p>
        </div>

        <div className="p-3.5 rounded-[8px] border border-[#E5E2DA] bg-[#F5F4F0]/60">
          <div className="flex items-center justify-between text-xs text-[#525860] mb-1">
            <span className="font-medium text-[11px]">Net Profit Margin</span>
            <TrendingUp className="w-3.5 h-3.5 text-[#166534]" />
          </div>
          <div className={cn("text-xl font-bold font-tabular-mono", (financials.net_profit || 0) >= 0 ? "text-[#166534]" : "text-[#B91C1C]")}>
            {financials.profit_margin != null ? `${financials.profit_margin}%` : '0%'}
          </div>
          <p className="text-[11px] text-[#525860] mt-0.5 truncate font-tabular-mono">
            Net ₹{(financials.net_profit || 0).toLocaleString('en-IN')}
          </p>
        </div>

        <div className="p-3.5 rounded-[8px] border border-[#E5E2DA] bg-[#F5F4F0]/60">
          <div className="flex items-center justify-between text-xs text-[#525860] mb-1">
            <span className="font-medium text-[11px]">Workforce Ready</span>
            <Users className="w-3.5 h-3.5 text-[#1C1F22]" />
          </div>
          <div className="text-xl font-bold text-[#1C1F22] font-tabular-mono">
            {drivers.active || 0}
          </div>
          <p className="text-[11px] text-[#525860] mt-0.5 truncate">
            {drivers.assigned || 0} on duty · {drivers.unassigned || 0} standby
          </p>
        </div>

        <div className="p-3.5 rounded-[8px] border border-[#E5E2DA] bg-[#F5F4F0]/60 col-span-2 md:col-span-1">
          <div className="flex items-center justify-between text-xs text-[#525860] mb-1">
            <span className="font-medium text-[11px]">Telemetry Coverage</span>
            <Radio className="w-3.5 h-3.5 text-[#166534]" />
          </div>
          <div className="text-xl font-bold text-[#1C1F22] font-tabular-mono flex items-center gap-1.5">
            <span>{telemetry.coverage_percentage != null ? `${telemetry.coverage_percentage}%` : '0%'}</span>
            <span className={`w-2 h-2 rounded-full ${
              (telemetry.coverage_percentage || 0) >= 80 ? 'bg-[#166534]' : ((telemetry.coverage_percentage || 0) >= 40 ? 'bg-[#B45309]' : 'bg-[#B91C1C]')
            }`} />
          </div>
          <p className="text-[11px] text-[#525860] mt-0.5 truncate" title={`${telemetry.gps_connected || 0} GPS · ${telemetry.driver_app_tracked || 0} App · ${telemetry.untracked || 0} untracked`}>
            {telemetry.gps_connected || 0} GPS · {telemetry.driver_app_tracked || 0} App · {telemetry.untracked || 0} untracked
          </p>
        </div>
      </div>

      {/* ── Operational Alerts Ribbon (when alerts are active) ── */}
      {alerts.length > 0 && (
        <div className="mb-5 space-y-2.5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-[#1C1F22] flex items-center gap-1.5">
              <ShieldAlert className="w-3.5 h-3.5 text-[#B45309]" />
              Actionable Alerts ({alerts.length})
            </span>
            <button 
              onClick={() => setShowAlertsSection(!showAlertsSection)}
              className="text-xs text-[#2B4C7E] hover:underline font-medium"
            >
              {showAlertsSection ? 'Collapse' : 'Expand'}
            </button>
          </div>
          {showAlertsSection && (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
              {alerts.map((alert) => {
                const style = SEVERITY_STYLES[alert.severity] || SEVERITY_STYLES.info;
                return (
                  <div
                    key={alert.id}
                    className={cn(
                      "p-3 rounded-[8px] border flex items-center justify-between gap-3 transition-colors",
                      style.bg,
                      style.border
                    )}
                  >
                    <div className="space-y-0.5">
                      <div className="flex items-center gap-2">
                        <span className={cn("text-[10px] font-medium px-1.5 py-0.5 rounded-[5px]", style.badge)}>
                          {alert.severity}
                        </span>
                        <h4 className={cn("text-xs font-semibold", style.text)}>
                          {alert.title}
                        </h4>
                      </div>
                      <p className="text-[11px] text-[#525860] leading-snug">
                        {alert.message}
                      </p>
                    </div>
                    {alert.action_label && alert.action_link && (
                      <button
                        onClick={() => navigate(alert.action_link)}
                        className="px-2.5 py-1 text-xs font-medium bg-[#FFFFFF] rounded-[6px] border border-[#E2DFD7] hover:bg-[#ECEAE4] text-[#1C1F22] whitespace-nowrap inline-flex items-center gap-1"
                      >
                        {alert.action_label}
                        <ArrowUpRight className="w-3 h-3 text-[#525860]" />
                      </button>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* ── Genuine Empty State ── */}
      {isGenuineEmpty ? (
        <div className="w-full py-10 border border-dashed border-[#E5E2DA] rounded-[8px] bg-[#F5F4F0]/60 flex flex-col items-center justify-center text-center p-6">
          <div className="p-3 rounded-[8px] bg-[#ECEAE4] border border-[#E2DFD7] text-[#1C1F22] mb-3">
            <Zap className="h-6 w-6" />
          </div>
          <h3 className="text-base font-semibold text-[#1C1F22]">{t("Operations Engine is ready")}</h3>
          <p className="text-sm text-[#525860] mt-1 max-w-md">
            {t("Add trips, vehicles and financial activity to start generating operational insights.")}
          </p>
          <div className="mt-4 flex gap-3">
            <button
              onClick={() => navigate('/dashboard/vehicles')}
              className="px-3.5 py-2 text-xs font-medium text-[#1C1F22] bg-[#ECEAE4] hover:bg-[#E2DFD7] rounded-[8px] border border-[#E2DFD7] transition-colors"
            >
              Add Vehicle
            </button>
            <button
              onClick={() => navigate('/dashboard/trips')}
              className="px-3.5 py-2 text-xs font-medium text-[#F5F4F0] bg-[#1C1F22] hover:bg-[#2C3137] rounded-[8px] transition-colors"
            >
              Create Trip
            </button>
          </div>
        </div>
      ) : (
        /* ── Insight Cards Carousel ── */
        <div 
          ref={scrollContainerRef}
          onScroll={checkScroll}
          className="flex gap-4 overflow-x-auto snap-x snap-mandatory scrollbar-hide pb-2 pt-1"
          style={{ scrollbarWidth: 'none', msOverflowStyle: 'none' }}
        >
          {insights.map((insight) => {
            const Icon = INSIGHT_ICONS[insight.type] || INSIGHT_ICONS.default;
            
            const isCritical = insight.status?.toLowerCase() === 'critical';
            const isAttention = insight.status?.toLowerCase().includes('attention');
            const isHealthy = insight.status?.toLowerCase() === 'healthy';
            
            return (
              <div 
                key={insight.id} 
                className="flex-none w-[280px] md:w-[320px] p-5 rounded-[8px] border border-[#E5E2DA] bg-[#FFFFFF] hover:border-[#D2CEC2] hover:shadow-sm transition-all snap-start flex flex-col justify-between"
              >
                <div>
                  <div className="flex items-center justify-between mb-3">
                    <div className="flex items-center gap-2 text-[#525860]">
                      <div className="p-1.5 rounded-[6px] bg-[#ECEAE4] text-[#1C1F22]">
                        <Icon className="w-3.5 h-3.5" />
                      </div>
                      <span className="text-[11px] font-medium text-[#1C1F22]">{t(insight.title)}</span>
                    </div>
                    {insight.status && (
                      <span className={cn(
                        "text-[10px] font-medium px-2 py-0.5 rounded-[5px]",
                        isCritical ? "text-[#B91C1C] bg-[#B91C1C]/[0.06] border border-[#B91C1C]/25" : 
                        isAttention ? "text-[#B45309] bg-[#B45309]/[0.07] border border-[#B45309]/25" : 
                        isHealthy ? "text-[#166534] bg-[#166534]/[0.07] border border-[#166534]/25" : "text-[#2B4C7E] bg-[#2B4C7E]/[0.07] border border-[#2B4C7E]/25"
                      )}>
                        {t(insight.status)}
                      </span>
                    )}
                  </div>
                  
                  <div className="mb-2">
                    <h4 className="text-2xl font-bold text-[#1C1F22] font-tabular-mono tracking-tight">{insight.primaryValue}</h4>
                    {insight.description && (
                      <p className="text-[11px] text-[#525860] mt-1 font-medium">{t(insight.description)}</p>
                    )}
                  </div>
                  
                  {insight.secondaryValue && (
                    <p className="text-xs text-content-secondary font-normal mt-1">{t(insight.secondaryValue)}</p>
                  )}
                </div>
                
                <div className="mt-4 pt-3 border-t border-border/60 flex items-center justify-between">
                  {insight.trend ? (
                    <span className={cn(
                      "text-[11px] font-semibold px-2 py-0.5 rounded-md",
                      insight.trend.includes('-') || insight.trend.toLowerCase().includes('delayed') || insight.trend.toLowerCase().includes('theft')
                        ? "text-rose-700 bg-rose-50"
                        : "text-emerald-700 bg-emerald-50"
                    )}>
                      {insight.trend}
                    </span>
                  ) : <span></span>}
                  
                  <span className="text-[10px] text-content-secondary flex items-center gap-1">
                    <Clock className="w-3 h-3" />
                    Real-time
                  </span>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
