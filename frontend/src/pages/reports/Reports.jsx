import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import {
  Activity,
  AlertTriangle,
  Archive,
  ArrowDownRight,
  ArrowUpRight,
  BarChart3,
  Calendar,
  CalendarClock,
  CheckCircle2,
  ChevronDown,
  Download,
  FileSpreadsheet,
  FileText,
  Filter,
  Fuel,
  Gauge,
  IndianRupee,
  Info,
  MapPin,
  Minus,
  Navigation,
  RefreshCw,
  Route,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  TrendingUp,
  Truck,
  Users,
  Wrench,
  X,
} from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { Lock } from 'lucide-react';
import analyticsApi from '@/api/analyticsApi';
import { useAuth } from '@/context/AuthContext';
import { useSubscription } from '@/context/SubscriptionContext';
import { LockedFeatureScreen } from '@/components/shared/LockedFeatureScreen';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Loader } from '@/components/ui/Loader';
import { Modal } from '@/components/ui/Modal';
import { useToast } from '@/components/ui/Toast';
import { cn } from '@/utils/cn';
import {
  AnalyticsChartCard,
  CashFlowTrendChart,
  DriverLeaderboardChart,
  ExpenseDistributionChart,
  FleetUtilizationChart,
  FuelMileageTrendChart,
  MaintenanceCostTrendChart,
  MonthlyProfitLossChart,
  RevenueVsExpenditureChart,
  RouteProfitabilityChart,
  TripCompletionTrendChart,
  VehicleComparisonChart,
  formatINR,
} from './ReportsCharts';
import {
  ReportArchivePanel,
  ReportBuilderPanel,
  ScheduledReportsPanel,
} from './ReportBuilderArchive';

const CORE_TABS = [
  { id: 'overview', label: 'Executive Overview', icon: BarChart3, feature: 'basic_reports' },
  { id: 'financial', label: 'Financial Intelligence', icon: IndianRupee, feature: 'advanced_reports' },
  { id: 'fleet', label: 'Fleet & Drivers', icon: Truck, feature: 'basic_reports' },
  { id: 'fuel', label: 'Fuel, Routes & GPS', icon: Route, feature: 'fuel_analytics' },
  { id: 'maintenance', label: 'Maintenance & Compliance', icon: Wrench, feature: 'maintenance_management' },
];

const HUB_TABS = [
  { id: 'builder', label: 'Report Builder', icon: SlidersHorizontal, feature: 'custom_reports' },
  { id: 'archive', label: 'Historical Archive', icon: Archive, feature: 'advanced_reports' },
  { id: 'schedules', label: 'Scheduled Reports', icon: CalendarClock, feature: 'custom_reports' },
];

const TABS = [...CORE_TABS, ...HUB_TABS];

function autoGroupingForPeriod(periodVal, sDate, eDate) {
  if (periodVal === 'custom') {
    if (sDate && eDate) {
      const diffDays = Math.abs(new Date(eDate) - new Date(sDate)) / 86400000;
      if (!Number.isNaN(diffDays)) {
        if (diffDays <= 30) return 'day';
        if (diffDays <= 90) return 'week';
        return 'month';
      }
    }
    return 'day';
  }
  if (periodVal === 'today' || periodVal === '7d' || periodVal === '30d' || periodVal === 'mtd') {
    return 'day';
  }
  if (periodVal === '90d') return 'week';
  return 'month';
}

function formatDeltaDisplay(kpi) {
  if (!kpi || !kpi.available) return null;
  if (kpi.display_mode === 'absolute' || (kpi.delta_pct === null && kpi.delta_abs !== null && kpi.delta_abs !== undefined)) {
    const d = Number(kpi.delta_abs);
    if (Number.isNaN(d)) return null;
    const sign = d > 0 ? '+' : '';
    if (kpi.format === 'currency') {
      const absStr = formatINR(Math.abs(d));
      return `${d < 0 ? '-' : sign}${absStr} vs prev`;
    }
    if (kpi.format === 'percent') return `${sign}${d.toFixed(1)}pp vs prev`;
    if (kpi.format === 'integer') return `${sign}${Math.round(d)} vs prev`;
    return `${sign}${d}${kpi.unit ? ` ${kpi.unit}` : ''} vs prev`;
  }
  if (kpi.delta_pct !== null && kpi.delta_pct !== undefined) {
    return kpi.delta_pct > 0 ? `+${kpi.delta_pct}%` : `${kpi.delta_pct}%`;
  }
  return null;
}

const PERIOD_OPTIONS = [
  { value: 'today', label: 'Today' },
  { value: '7d', label: 'Last 7 Days' },
  { value: '30d', label: 'Last 30 Days' },
  { value: '90d', label: 'Last 90 Days' },
  { value: 'mtd', label: 'Month to Date' },
  { value: 'ytd', label: 'Year to Date' },
  { value: 'all', label: 'All Time' },
  { value: 'custom', label: 'Custom Date Range' },
];

const GROUPING_OPTIONS = [
  { value: 'day', label: 'Daily' },
  { value: 'week', label: 'Weekly' },
  { value: 'month', label: 'Monthly' },
];

function triggerBlobDownload(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

function formatKpiValue(kpi) {
  if (!kpi || !kpi.available || kpi.value === null || kpi.value === undefined) {
    return 'Unavailable';
  }
  const v = Number(kpi.value);
  if (kpi.format === 'currency') {
    const formatted = formatINR(v);
    return kpi.unit === 'INR/km' ? `${formatted}/km` : formatted;
  }
  if (kpi.format === 'percent') {
    return `${v.toFixed(1)}%`;
  }
  if (kpi.format === 'integer') {
    return v.toLocaleString('en-IN');
  }
  return `${v.toLocaleString('en-IN', { maximumFractionDigits: 2 })}${kpi.unit ? ` ${kpi.unit}` : ''}`;
}

function formatPrevValue(kpi) {
  if (!kpi || kpi.previous_value === null || kpi.previous_value === undefined) return null;
  const v = Number(kpi.previous_value);
  if (kpi.format === 'currency') return formatINR(v);
  if (kpi.format === 'percent') return `${v.toFixed(1)}%`;
  if (kpi.format === 'integer') return v.toLocaleString('en-IN');
  return `${v}${kpi.unit ? ` ${kpi.unit}` : ''}`;
}

function DomainSectionError({ title, error, onRetry }) {
  return (
    <div className="bg-white rounded-2xl border border-amber-200 p-8 text-center shadow-sm">
      <AlertTriangle className="w-8 h-8 text-amber-500 mx-auto mb-2" />
      <h3 className="text-sm font-bold text-slate-900">{title}</h3>
      <p className="text-xs text-slate-600 mt-1 max-w-md mx-auto">
        {error?.message || 'Unable to load analytics data from the server.'}
      </p>
      {onRetry && (
        <Button variant="outline" size="sm" onClick={onRetry} className="mt-4 gap-1.5">
          <RefreshCw className="w-3.5 h-3.5" /> Retry Section
        </Button>
      )}
    </div>
  );
}

export default function Reports() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const { can, canAny } = useAuth();
  const { hasFeature } = useSubscription();
  const { success, error: showError } = useToast();

  const toastRef = useRef({ success, error: showError });
  toastRef.current = { success, error: showError };

  const initialTab = TABS.some((t) => t.id === searchParams.get('tab'))
    ? searchParams.get('tab')
    : 'overview';

  const initialPeriod = searchParams.get('period') || '30d';
  const initialStart = searchParams.get('start_date') || '';
  const initialEnd = searchParams.get('end_date') || '';
  const initialGroupingParam = searchParams.get('grouping');

  const [activeTab, setActiveTab] = useState(initialTab);
  const [period, setPeriod] = useState(initialPeriod);
  const [startDate, setStartDate] = useState(initialStart);
  const [endDate, setEndDate] = useState(initialEnd);
  const [vehicleId, setVehicleId] = useState(searchParams.get('vehicle_id') || 'all');
  const [driverId, setDriverId] = useState(searchParams.get('driver_id') || 'all');
  const [tripStatus, setTripStatus] = useState(searchParams.get('trip_status') || 'all');
  const [grouping, setGrouping] = useState(
    initialGroupingParam || autoGroupingForPeriod(initialPeriod, initialStart, initialEnd)
  );
  const [groupingOverridden, setGroupingOverridden] = useState(Boolean(initialGroupingParam));
  const [comparePrevious, setComparePrevious] = useState(searchParams.get('compare_previous') !== 'false');

  const [exportMenuOpen, setExportMenuOpen] = useState(false);
  const [hubMenuOpen, setHubMenuOpen] = useState(false);
  const exportMenuRef = useRef(null);
  const hubMenuRef = useRef(null);

  // Configurable driver weights
  const [weights, setWeights] = useState({ otd: 35, completion: 25, fuel: 20, safety: 20 });

  // Domain states
  const [overview, setOverview] = useState(null);
  const [overviewLoading, setOverviewLoading] = useState(true);
  const [overviewErr, setOverviewErr] = useState(null);

  const [financial, setFinancial] = useState(null);
  const [financialLoading, setFinancialLoading] = useState(false);
  const [financialErr, setFinancialErr] = useState(null);

  const [fleetData, setFleetData] = useState(null);
  const [driversData, setDriversData] = useState(null);
  const [fleetLoading, setFleetLoading] = useState(false);
  const [fleetErr, setFleetErr] = useState(null);

  const [fuelData, setFuelData] = useState(null);
  const [routesData, setRoutesData] = useState(null);
  const [fuelRoutesLoading, setFuelRoutesLoading] = useState(false);
  const [fuelRoutesErr, setFuelRoutesErr] = useState(null);

  const [maintData, setMaintData] = useState(null);
  const [complianceData, setComplianceData] = useState(null);
  const [maintCompLoading, setMaintCompLoading] = useState(false);
  const [maintCompErr, setMaintCompErr] = useState(null);

  const [exportingFmt, setExportingFmt] = useState(null);
  const [archiveRefreshCounter, setArchiveRefreshCounter] = useState(0);
  const [activeTooltipKpi, setActiveTooltipKpi] = useState(null);

  // Single-vehicle drilldown modal state
  const [drillVehicle, setDrillVehicle] = useState(null);
  const [drillLoading, setDrillLoading] = useState(false);
  const [drillDetail, setDrillDetail] = useState(null);

  const canGenerate = can('reports.generate') && hasFeature('advanced_reports');
  const canExport = can('reports.export') && hasFeature('advanced_reports');
  const canSchedule = can('reports.schedule') && hasFeature('custom_reports');
  const canManage = can('reports.manage');
  const canFinancial = canAny(['payments.view', 'expenses.view']) && hasFeature('advanced_reports');

  // Close dropdown menus on click-outside or Escape
  useEffect(() => {
    const onDocClick = (e) => {
      if (exportMenuRef.current && !exportMenuRef.current.contains(e.target)) setExportMenuOpen(false);
      if (hubMenuRef.current && !hubMenuRef.current.contains(e.target)) setHubMenuOpen(false);
    };
    const onKeyDown = (e) => {
      if (e.key === 'Escape') {
        setExportMenuOpen(false);
        setHubMenuOpen(false);
      }
    };
    document.addEventListener('mousedown', onDocClick);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onDocClick);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, []);

  // Keep URL query params cleanly synchronized without loops
  useEffect(() => {
    const next = new URLSearchParams();
    if (activeTab !== 'overview') next.set('tab', activeTab);
    if (period && period !== '30d') next.set('period', period);
    if (startDate) next.set('start_date', startDate);
    if (endDate) next.set('end_date', endDate);
    if (vehicleId && vehicleId !== 'all') next.set('vehicle_id', String(vehicleId));
    if (driverId && driverId !== 'all') next.set('driver_id', String(driverId));
    if (tripStatus && tripStatus !== 'all') next.set('trip_status', tripStatus);
    if (groupingOverridden && grouping) next.set('grouping', grouping);
    if (!comparePrevious) next.set('compare_previous', 'false');

    const currentQs = searchParams.toString();
    const nextQs = next.toString();
    if (currentQs !== nextQs) {
      setSearchParams(next, { replace: true });
    }
  }, [activeTab, period, startDate, endDate, vehicleId, driverId, tripStatus, grouping, groupingOverridden, comparePrevious, searchParams, setSearchParams]);

  const activeParams = useMemo(() => {
    const p = {
      period: (startDate || endDate) ? 'custom' : period,
      grouping,
      compare_previous: comparePrevious,
    };
    if (startDate) p.start_date = startDate;
    if (endDate) p.end_date = endDate;
    if (vehicleId && vehicleId !== 'all') p.vehicle_id = Number(vehicleId);
    if (driverId && driverId !== 'all') p.driver_id = Number(driverId);
    if (tripStatus && tripStatus !== 'all') p.trip_status = tripStatus;
    return p;
  }, [period, startDate, endDate, vehicleId, driverId, tripStatus, grouping, comparePrevious]);

  const fetchOverview = useCallback(async (signal) => {
    setOverviewLoading(true);
    setOverviewErr(null);
    try {
      const data = await analyticsApi.getOverview(activeParams, { signal });
      if (!signal?.aborted) setOverview(data);
    } catch (e) {
      if (e?.name === 'AbortError' || signal?.aborted) return;
      setOverviewErr(e);
      toastRef.current.error?.('Overview Failed', e?.message || 'Could not load executive KPIs.');
    } finally {
      if (!signal?.aborted) setOverviewLoading(false);
    }
  }, [activeParams]);

  const fetchFinancial = useCallback(async (signal) => {
    if (!canFinancial) return;
    setFinancialLoading(true);
    setFinancialErr(null);
    try {
      const data = await analyticsApi.getFinancial(activeParams, { signal });
      if (!signal?.aborted) setFinancial(data);
    } catch (e) {
      if (e?.name === 'AbortError' || signal?.aborted) return;
      setFinancialErr(e);
    } finally {
      if (!signal?.aborted) setFinancialLoading(false);
    }
  }, [activeParams, canFinancial]);

  const fetchFleetAndDrivers = useCallback(async (signal) => {
    setFleetLoading(true);
    setFleetErr(null);
    try {
      const wSum = Math.max(1, weights.otd + weights.completion + weights.fuel + weights.safety);
      const [fl, dr] = await Promise.all([
        analyticsApi.getFleetVehicles(activeParams, { signal }),
        analyticsApi.getDrivers(
          {
            ...activeParams,
            w_otd: Number((weights.otd / wSum).toFixed(3)),
            w_completion: Number((weights.completion / wSum).toFixed(3)),
            w_fuel: Number((weights.fuel / wSum).toFixed(3)),
            w_safety: Number((weights.safety / wSum).toFixed(3)),
          },
          { signal }
        ),
      ]);
      if (!signal?.aborted) {
        setFleetData(fl);
        setDriversData(dr);
      }
    } catch (e) {
      if (e?.name === 'AbortError' || signal?.aborted) return;
      setFleetErr(e);
    } finally {
      if (!signal?.aborted) setFleetLoading(false);
    }
  }, [activeParams, weights]);

  const fetchFuelAndRoutes = useCallback(async (signal) => {
    if (!hasFeature('fuel_analytics')) return;
    setFuelRoutesLoading(true);
    setFuelRoutesErr(null);
    try {
      const [fu, rt] = await Promise.all([
        analyticsApi.getFuel(activeParams, { signal }),
        analyticsApi.getRoutes(activeParams, { signal }),
      ]);
      if (!signal?.aborted) {
        setFuelData(fu);
        setRoutesData(rt);
      }
    } catch (e) {
      if (e?.name === 'AbortError' || signal?.aborted) return;
      setFuelRoutesErr(e);
    } finally {
      if (!signal?.aborted) setFuelRoutesLoading(false);
    }
  }, [activeParams]);

  const fetchMaintenanceAndCompliance = useCallback(async (signal) => {
    if (!hasFeature('maintenance_management')) return;
    setMaintCompLoading(true);
    setMaintCompErr(null);
    try {
      const [mn, cp] = await Promise.all([
        analyticsApi.getMaintenance(activeParams, { signal }),
        analyticsApi.getCompliance(
          {
            vehicle_id: activeParams.vehicle_id,
            driver_id: activeParams.driver_id,
          },
          { signal }
        ),
      ]);
      if (!signal?.aborted) {
        setMaintData(mn);
        setComplianceData(cp);
      }
    } catch (e) {
      if (e?.name === 'AbortError' || signal?.aborted) return;
      setMaintCompErr(e);
    } finally {
      if (!signal?.aborted) setMaintCompLoading(false);
    }
  }, [activeParams]);

  // Always load Overview for filter options + executive KPIs
  useEffect(() => {
    const controller = new AbortController();
    fetchOverview(controller.signal);
    return () => controller.abort();
  }, [fetchOverview]);

  // Lazy-load the active domain tab with AbortController
  useEffect(() => {
    const controller = new AbortController();
    if (activeTab === 'financial') fetchFinancial(controller.signal);
    else if (activeTab === 'fleet') fetchFleetAndDrivers(controller.signal);
    else if (activeTab === 'fuel') fetchFuelAndRoutes(controller.signal);
    else if (activeTab === 'maintenance') fetchMaintenanceAndCompliance(controller.signal);
    return () => controller.abort();
  }, [activeTab, fetchFinancial, fetchFleetAndDrivers, fetchFuelAndRoutes, fetchMaintenanceAndCompliance]);

  const handleRefreshAll = () => {
    fetchOverview();
    if (activeTab === 'financial') fetchFinancial();
    if (activeTab === 'fleet') fetchFleetAndDrivers();
    if (activeTab === 'fuel') fetchFuelAndRoutes();
    if (activeTab === 'maintenance') fetchMaintenanceAndCompliance();
    if (activeTab === 'archive') setArchiveRefreshCounter((c) => c + 1);
  };

  const handleClearFilters = () => {
    setPeriod('30d');
    setStartDate('');
    setEndDate('');
    setVehicleId('all');
    setDriverId('all');
    setTripStatus('all');
    setGrouping('day');
    setGroupingOverridden(false);
    setComparePrevious(true);
  };

  const hasNonDefaultFilters =
    period !== '30d' ||
    Boolean(startDate) ||
    Boolean(endDate) ||
    vehicleId !== 'all' ||
    driverId !== 'all' ||
    tripStatus !== 'all' ||
    groupingOverridden ||
    !comparePrevious;

  const handleInstantExport = async (fmt) => {
    setExportMenuOpen(false);
    if (!canExport) {
      toastRef.current.error?.('Permission Denied', 'You do not have permission to export analytics reports.');
      return;
    }
    setExportingFmt(fmt);
    try {
      const { blob, filename } = await analyticsApi.downloadInstantExport(fmt, activeParams);
      triggerBlobDownload(blob, filename);
      toastRef.current.success?.('Export Ready', `Downloaded ${filename}`);
    } catch (e) {
      toastRef.current.error?.('Export Failed', e?.message || `Could not export ${fmt} report.`);
    } finally {
      setExportingFmt(null);
    }
  };

  const openVehicleDrilldown = async (vehRow) => {
    setDrillVehicle(vehRow);
    setDrillDetail(vehRow);
    setDrillLoading(true);
    try {
      const res = await analyticsApi.getFleetVehicles({ ...activeParams, vehicle_id: vehRow.vehicle_id });
      const first = res?.vehicles?.[0];
      if (first) setDrillDetail(first);
    } catch {
      // Keep row snapshot if drilldown reload fails
    } finally {
      setDrillLoading(false);
    }
  };

  const overviewCashflowTrend = useMemo(
    () => (overview?.trends || []).map((t) => ({ period: t.period, received: t.cash_in, paid: t.cash_out })),
    [overview]
  );

  const financialPnlChartData = useMemo(
    () =>
      (financial?.profitability_analytics?.monthly_profitability || []).map((r) => ({
        period: r.period,
        revenue: r.revenue,
        expenditure: r.expenses,
        profit: r.profit,
      })),
    [financial]
  );

  const filterOptions = overview?.filter_options || { vehicles: [], drivers: [], customers: [], routes: [] };
  const periodLabel = overview?.period_label || 'Selected Period';
  const kpiMap = useMemo(() => {
    const m = {};
    for (const k of overview?.kpis || []) {
      m[k.code] = k;
    }
    return m;
  }, [overview]);
  const activeHubTab = HUB_TABS.find((t) => t.id === activeTab);

  return (
    <div className="space-y-6 pb-10 min-w-0 max-w-full font-v2">
      {/* Header & Instant Export Dropdown */}
      <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5 flex-wrap">
            <h1 className="text-2xl font-semibold text-[#1C1F22] tracking-tight">
              Fleet Intelligence &amp; Analytics
            </h1>
            <span className="px-2.5 py-0.5 rounded-[5px] bg-[#ECEAE4] text-[#1C1F22] border border-[#E2DFD7] text-xs font-medium">
              {periodLabel}
            </span>
          </div>
          <p className="text-sm text-[#525860] mt-1">
            Unified operational, financial, telematics, maintenance &amp; compliance reporting backed directly by verified fleet records.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button variant="outline" size="sm" onClick={handleRefreshAll} className="gap-1.5">
            <RefreshCw className={cn('w-3.5 h-3.5', overviewLoading && 'animate-spin')} />
            Refresh
          </Button>
          {canExport && (
            <div className="relative" ref={exportMenuRef}>
              <Button
                variant="outline"
                size="sm"
                loading={Boolean(exportingFmt)}
                onClick={() => setExportMenuOpen((v) => !v)}
                aria-expanded={exportMenuOpen}
                aria-haspopup="menu"
                className="gap-1.5"
              >
                <Download className="w-3.5 h-3.5" />
                Export
                <ChevronDown className="w-3.5 h-3.5 opacity-70" />
              </Button>
              {exportMenuOpen && (
                <div
                  role="menu"
                  className="absolute right-0 mt-1.5 w-44 rounded-xl bg-white border border-slate-200 shadow-lg py-1 z-30"
                >
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => handleInstantExport('PDF')}
                    className="w-full px-3 py-2 text-left text-xs font-semibold text-slate-700 hover:bg-red-50 hover:text-red-700 flex items-center gap-2"
                  >
                    <FileText className="w-3.5 h-3.5 text-red-600" /> Export PDF
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => handleInstantExport('EXCEL')}
                    className="w-full px-3 py-2 text-left text-xs font-semibold text-slate-700 hover:bg-emerald-50 hover:text-[#087540] flex items-center gap-2"
                  >
                    <FileSpreadsheet className="w-3.5 h-3.5 text-[#0F9D58]" /> Export Excel
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => handleInstantExport('CSV')}
                    className="w-full px-3 py-2 text-left text-xs font-semibold text-slate-700 hover:bg-slate-50 flex items-center gap-2"
                  >
                    <Download className="w-3.5 h-3.5 text-slate-600" /> Export CSV
                  </button>
                </div>
              )}
            </div>
          )}
          {canSchedule && (
            <Button
              size="sm"
              onClick={() => setActiveTab('schedules')}
              className="gap-1.5 rounded-[8px] bg-[#1C1F22] hover:bg-[#2C3137] text-[#F5F4F0]"
            >
              <CalendarClock className="w-3.5 h-3.5" /> Schedule Report
            </Button>
          )}
        </div>
      </div>

      {/* Real Filter Toolbar (hidden on Historical Archive & Scheduled Reports) */}
      {activeTab !== 'archive' && activeTab !== 'schedules' && (
      <div className="bg-[#FFFFFF] rounded-[8px] border border-[#E5E2DA] p-4 shadow-v2-card space-y-3 min-w-0">
        <div className="flex items-center justify-between gap-2 flex-wrap">
          <div className="flex items-center gap-2 text-xs font-semibold text-[#525860]">
            <Filter className="w-3.5 h-3.5 text-[#2B4C7E]" /> Global Analytics Filters
          </div>
          <div className="flex items-center gap-3">
            <label className="flex items-center gap-2 text-xs font-medium text-slate-700 cursor-pointer select-none">
              <input
                type="checkbox"
                checked={comparePrevious}
                onChange={(e) => setComparePrevious(e.target.checked)}
                className="rounded border-slate-300 text-[#0F9D58] focus:ring-[#0F9D58]"
              />
              Compare with previous period
            </label>
            {hasNonDefaultFilters && (
              <button
                type="button"
                onClick={handleClearFilters}
                className="text-xs font-semibold text-red-600 hover:text-red-700 flex items-center gap-1"
              >
                <X className="w-3.5 h-3.5" /> Clear Filters
              </button>
            )}
          </div>
        </div>

        <div className={cn('grid grid-cols-1 sm:grid-cols-2 gap-3', period === 'custom' ? 'lg:grid-cols-7' : 'lg:grid-cols-5')}>
          <div>
            <label className="block text-[11px] font-semibold text-slate-500 mb-1">Date Window</label>
            <select
              aria-label="Date Window"
              value={period}
              onChange={(e) => {
                const val = e.target.value;
                setPeriod(val);
                if (val !== 'custom') {
                  setStartDate('');
                  setEndDate('');
                }
                if (!groupingOverridden) {
                  setGrouping(autoGroupingForPeriod(val, val === 'custom' ? startDate : '', val === 'custom' ? endDate : ''));
                }
              }}
              className="w-full h-9 rounded-xl border border-slate-200 px-2.5 text-xs bg-white text-slate-800 font-medium"
            >
              {PERIOD_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>{opt.label}</option>
              ))}
            </select>
          </div>

          {period === 'custom' && (
            <>
              <div>
                <label className="block text-[11px] font-semibold text-slate-500 mb-1">From Date</label>
                <input
                  type="date"
                  aria-label="From Date"
                  value={startDate}
                  onChange={(e) => {
                    const nextStart = e.target.value;
                    setStartDate(nextStart);
                    if (nextStart) setPeriod('custom');
                    if (!groupingOverridden) {
                      setGrouping(autoGroupingForPeriod('custom', nextStart, endDate));
                    }
                  }}
                  className="w-full h-9 rounded-xl border border-slate-200 px-2.5 text-xs bg-white text-slate-800"
                />
              </div>

              <div>
                <label className="block text-[11px] font-semibold text-slate-500 mb-1">To Date</label>
                <input
                  type="date"
                  aria-label="To Date"
                  value={endDate}
                  onChange={(e) => {
                    const nextEnd = e.target.value;
                    setEndDate(nextEnd);
                    if (nextEnd) setPeriod('custom');
                    if (!groupingOverridden) {
                      setGrouping(autoGroupingForPeriod('custom', startDate, nextEnd));
                    }
                  }}
                  className="w-full h-9 rounded-xl border border-slate-200 px-2.5 text-xs bg-white text-slate-800"
                />
              </div>
            </>
          )}

          <div>
            <label className="block text-[11px] font-semibold text-slate-500 mb-1">Vehicle</label>
            <select
              aria-label="Vehicle Filter"
              value={vehicleId}
              onChange={(e) => setVehicleId(e.target.value)}
              className="w-full h-9 rounded-xl border border-slate-200 px-2.5 text-xs bg-white text-slate-800"
            >
              <option value="all">All Vehicles</option>
              {filterOptions.vehicles.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.registration_number} {v.make ? `(${v.make})` : ''}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-[11px] font-semibold text-slate-500 mb-1">Driver</label>
            <select
              aria-label="Driver Filter"
              value={driverId}
              onChange={(e) => setDriverId(e.target.value)}
              className="w-full h-9 rounded-xl border border-slate-200 px-2.5 text-xs bg-white text-slate-800"
            >
              <option value="all">All Drivers</option>
              {filterOptions.drivers.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-[11px] font-semibold text-slate-500 mb-1">Trip Status</label>
            <select
              aria-label="Trip Status Filter"
              value={tripStatus}
              onChange={(e) => setTripStatus(e.target.value)}
              className="w-full h-9 rounded-xl border border-slate-200 px-2.5 text-xs bg-white text-slate-800"
            >
              <option value="all">All Statuses</option>
              <option value="COMPLETED">Completed</option>
              <option value="IN_PROGRESS">In Progress</option>
              <option value="DELAYED">Delayed</option>
              <option value="ASSIGNED">Assigned</option>
              <option value="CANCELLED">Cancelled</option>
            </select>
          </div>

          <div>
            <label className="block text-[11px] font-semibold text-slate-500 mb-1">
              Trend Grouping {!groupingOverridden && <span className="text-[10px] text-[#087540]">(Auto)</span>}
            </label>
            <select
              aria-label="Trend Grouping"
              value={grouping}
              onChange={(e) => {
                setGrouping(e.target.value);
                setGroupingOverridden(true);
              }}
              className="w-full h-9 rounded-xl border border-slate-200 px-2.5 text-xs bg-white text-slate-800"
            >
              {GROUPING_OPTIONS.map((g) => (
                <option key={g.value} value={g.value}>{g.label}</option>
              ))}
            </select>
          </div>
        </div>
      </div>
      )}

      {/* Tab Navigation: 5 Core Tabs + Reports Hub Dropdown */}
      <div className="flex flex-wrap items-center justify-between gap-2 pb-1 border-b border-[#E5E2DA]">
        <div className="flex flex-wrap items-center gap-1.5">
          {CORE_TABS.map((tab) => {
            const Icon = tab.icon;
            const active = activeTab === tab.id;
            const locked = tab.feature && !hasFeature(tab.feature);
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveTab(tab.id)}
                className={cn(
                  'flex items-center gap-2 px-3.5 py-2.5 text-xs font-medium rounded-t-[8px] border-b-2 transition-all whitespace-nowrap',
                  active
                    ? 'border-[#2B4C7E] text-[#1C1F22] bg-[#FFFFFF] font-semibold'
                    : 'border-transparent text-[#525860] hover:text-[#1C1F22] hover:bg-[#ECEAE4]/60',
                  locked && 'opacity-70'
                )}
              >
                <Icon className="w-4 h-4 shrink-0" />
                {tab.label}
                {locked && <Lock className="w-3 h-3 text-[#6E747C]" />}
              </button>
            );
          })}
        </div>

        <div className="relative" ref={hubMenuRef}>
          <button
            type="button"
            onClick={() => setHubMenuOpen((v) => !v)}
            aria-expanded={hubMenuOpen}
            aria-haspopup="menu"
            className={cn(
              'flex items-center gap-2 px-3.5 py-2 text-xs font-medium rounded-[8px] border transition-all whitespace-nowrap',
              activeHubTab
                ? 'border-[#1C1F22] bg-[#1C1F22] text-[#F5F4F0]'
                : 'border-[#E2DFD7] bg-[#FFFFFF] text-[#1C1F22] hover:bg-[#ECEAE4]'
            )}
          >
            <SlidersHorizontal className="w-3.5 h-3.5" />
            {activeHubTab ? `Reports Hub: ${activeHubTab.label}` : 'Reports Hub'}
            <ChevronDown className="w-3.5 h-3.5 opacity-70" />
          </button>
          {hubMenuOpen && (
            <div
              role="menu"
              className="absolute right-0 mt-1.5 w-56 rounded-[8px] bg-[#FFFFFF] border border-[#E5E2DA] shadow-v2-frame py-1 z-30"
            >
              {HUB_TABS.map((ht) => {
                const Icon = ht.icon;
                const isActive = activeTab === ht.id;
                const locked = ht.feature && !hasFeature(ht.feature);
                return (
                  <button
                    key={ht.id}
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setActiveTab(ht.id);
                      setHubMenuOpen(false);
                    }}
                    className={cn(
                      'w-full px-3 py-2 text-left text-xs font-medium flex items-center justify-between gap-2',
                      isActive ? 'bg-[#ECEAE4] text-[#1C1F22] font-semibold' : 'text-[#525860] hover:bg-[#F5F4F0] hover:text-[#1C1F22]',
                      locked && 'opacity-70'
                    )}
                  >
                    <span className="flex items-center gap-2">
                      <Icon className="w-3.5 h-3.5" />
                      {ht.label}
                    </span>
                    {locked && <Lock className="w-3 h-3 text-[#6E747C]" />}
                  </button>
                );
              })}
            </div>
          )}
        </div>
      </div>

      {(() => {
        const activeTabMeta = TABS.find((t) => t.id === activeTab);
        if (activeTabMeta?.feature && !hasFeature(activeTabMeta.feature)) {
          return <LockedFeatureScreen featureCode={activeTabMeta.feature} />;
        }
        return null;
      })()}

      {/* TAB 1: EXECUTIVE OVERVIEW */}
      {activeTab === 'overview' && (
        <div className="space-y-6">
          {overviewErr ? (
            <DomainSectionError
              title="Failed to load Executive Overview"
              error={overviewErr}
              onRetry={() => fetchOverview()}
            />
          ) : overviewLoading && !overview ? (
            <div className="bg-white rounded-2xl border border-slate-200 py-20 flex justify-center">
              <Loader size="lg" text="Computing 18 live fleet KPIs & period comparisons..." />
            </div>
          ) : (
            <>
              {/* 6 Hero Executive KPI Cards */}
              {(() => {
                const revKpi = kpiMap.total_revenue;
                const expKpi = kpiMap.total_expenditure;
                const profKpi = kpiMap.net_operating_profit;
                const marginKpi = kpiMap.profit_margin;
                const revKmKpi = kpiMap.avg_revenue_per_km;
                const costKmKpi = kpiMap.avg_cost_per_km;
                const utilKpi = kpiMap.fleet_utilization;
                const totalFleetKpi = kpiMap.total_fleet_size;
                const activeVehKpi = kpiMap.active_vehicles;
                const maintVehKpi = kpiMap.vehicles_under_maintenance;
                const compTripsKpi = kpiMap.completed_trips;
                const totalTripsKpi = kpiMap.total_trips;
                const pendExpKpi = kpiMap.pending_expense_approvals;
                const outPayKpi = kpiMap.outstanding_payments;

                const cashInTotal = overview?.cashflow_summary?.money_received ?? overviewCashflowTrend.reduce((s, r) => s + Number(r.received || 0), 0);
                const cashOutTotal = overview?.cashflow_summary?.payments_made ?? overviewCashflowTrend.reduce((s, r) => s + Number(r.paid || 0), 0);
                const netCashTotal = overview?.cashflow_summary?.net_cashflow ?? (cashInTotal - cashOutTotal);
                const outstandingLiab = overview?.cashflow_summary?.outstanding_liabilities ?? (outPayKpi?.value ?? 0);

                const renderDelta = (k) => {
                  const txt = formatDeltaDisplay(k);
                  if (!txt) return <span className="text-slate-400 font-medium">{k?.period_label || periodLabel}</span>;
                  const isUp = k?.trend === 'UP';
                  const isDown = k?.trend === 'DOWN';
                  return (
                    <span className={cn('inline-flex items-center gap-0.5 font-bold tabular-nums', isUp ? 'text-[#087540]' : isDown ? 'text-red-600' : 'text-slate-500')}>
                      {isUp ? <ArrowUpRight className="w-3 h-3" /> : isDown ? <ArrowDownRight className="w-3 h-3" /> : <Minus className="w-3 h-3" />}
                      {txt}
                    </span>
                  );
                };

                const renderFormulaBtn = (k, fallbackTitle) => {
                  if (!k) return null;
                  const formulaTxt = k.code === 'fleet_utilization' && overview?.utilization_definition ? overview.utilization_definition : k.formula;
                  return (
                    <button
                      type="button"
                      aria-label={`${k.label} formula`}
                      title={formulaTxt || fallbackTitle}
                      onClick={(e) => {
                        e.stopPropagation();
                        setActiveTooltipKpi(activeTooltipKpi === k.code ? null : k.code);
                      }}
                      className="text-slate-400 hover:text-[#087540] shrink-0"
                    >
                      <Info className="w-3.5 h-3.5" />
                    </button>
                  );
                };

                const heroCards = [
                  {
                    key: 'total_revenue',
                    label: 'Total Revenue',
                    kpi: revKpi,
                    value: formatKpiValue(revKpi),
                    sub: `${compTripsKpi?.value ?? 0}/${totalTripsKpi?.value ?? 0} trips completed`,
                    route: '/dashboard/trips?status=COMPLETED',
                  },
                  {
                    key: 'total_expenditure',
                    label: 'Operating Cost',
                    kpi: expKpi,
                    value: formatKpiValue(expKpi),
                    sub: `${pendExpKpi?.value ?? 0} pending approvals`,
                    route: '/dashboard/expenses',
                  },
                  {
                    key: 'net_operating_profit',
                    label: 'Net Profit & Margin',
                    kpi: profKpi,
                    value: formatKpiValue(profKpi),
                    badge: marginKpi?.available ? `${Number(marginKpi.value).toFixed(1)}% margin` : 'No rev margin',
                    badgeTone: marginKpi?.available && Number(marginKpi.value) >= 0 ? 'bg-emerald-50 text-[#087540] border-emerald-200' : 'bg-slate-100 text-slate-600 border-slate-200',
                    sub: `Prev: ${formatPrevValue(profKpi) || '—'}`,
                    route: '/dashboard/reports?tab=financial',
                  },
                  {
                    key: 'rev_vs_cost_km',
                    label: 'Rev/km vs Cost/km',
                    kpi: revKmKpi,
                    value: revKmKpi?.available || costKmKpi?.available ? `${formatKpiValue(revKmKpi)} vs ${formatKpiValue(costKmKpi)}` : 'Unavailable',
                    sub: revKmKpi?.available && costKmKpi?.available
                      ? `Spread: ${formatINR(Number(revKmKpi.value) - Number(costKmKpi.value))}/km`
                      : (revKmKpi?.unavailable_reason || 'Needs completed trip distance'),
                    route: '/dashboard/reports?tab=routes',
                    compactValue: true,
                  },
                  {
                    key: 'fleet_utilization',
                    label: 'Fleet Utilization',
                    kpi: utilKpi,
                    value: formatKpiValue(utilKpi),
                    sub: `${activeVehKpi?.value ?? 0}/${totalFleetKpi?.value ?? 0} active · ${maintVehKpi?.value ?? 0} maint`,
                    route: '/dashboard/reports?tab=fleet',
                  },
                  {
                    key: 'net_cashflow',
                    label: 'Net Cash Flow',
                    kpi: null,
                    value: formatINR(netCashTotal),
                    badge: outstandingLiab > 0 ? `Liabilities: ${formatINR(outstandingLiab)}` : 'Settled',
                    badgeTone: outstandingLiab > 0 ? 'bg-amber-50 text-amber-800 border-amber-200' : 'bg-emerald-50 text-[#087540] border-emerald-200',
                    sub: `In ${formatINR(cashInTotal)} · Out ${formatINR(cashOutTotal)}`,
                    route: '/dashboard/payments',
                  },
                ];

                return (
                  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
                    {heroCards.map((card) => (
                      <div
                        key={card.key}
                        onClick={() => card.route && navigate(card.route)}
                        role="button"
                        tabIndex={0}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter' && card.route) navigate(card.route);
                        }}
                        className="bg-white rounded-2xl border border-slate-200 hover:border-[#0F9D58]/60 hover:shadow-md p-4 shadow-sm transition-all cursor-pointer flex flex-col justify-between"
                      >
                        <div className="flex items-start justify-between gap-2">
                          <span className="text-[11px] font-bold uppercase tracking-wide text-slate-500">
                            {card.label}
                          </span>
                          <div className="flex items-center gap-1.5">
                            {card.badge && (
                              <span className={cn('px-2 py-0.5 rounded-full text-[10px] font-bold border whitespace-nowrap', card.badgeTone)}>
                                {card.badge}
                              </span>
                            )}
                            {renderFormulaBtn(card.kpi)}
                          </div>
                        </div>

                        {card.kpi && activeTooltipKpi === card.kpi.code && (
                          <div
                            onClick={(e) => e.stopPropagation()}
                            className="mt-2 p-2.5 rounded-lg bg-slate-900 text-white text-[11px] leading-relaxed shadow-lg"
                          >
                            {card.kpi.code === 'fleet_utilization' && overview?.utilization_definition
                              ? overview.utilization_definition
                              : card.kpi.formula}
                          </div>
                        )}

                        <div className="my-2.5">
                          <div className={cn('font-extrabold text-slate-900 tabular-nums tracking-tight', card.compactValue ? 'text-lg' : 'text-2xl')}>
                            {card.value}
                          </div>
                        </div>

                        <div className="flex items-center justify-between gap-2 pt-2.5 border-t border-slate-100 text-[11px]">
                          {card.kpi ? renderDelta(card.kpi) : <span className="text-slate-400 font-medium">{periodLabel}</span>}
                          <span className="text-slate-500 truncate font-medium">{card.sub}</span>
                        </div>
                      </div>
                    ))}
                  </div>
                );
              })()}

              {/* Needs Attention Diagnostic Strip */}
              {(() => {
                const diag = overview?.diagnostics || {};
                const alerts = [];
                if ((diag.idle_vehicles_count || 0) > 0) {
                  alerts.push({
                    id: 'idle-veh',
                    tone: 'amber',
                    label: `${diag.idle_vehicles_count} idle vehicle${diag.idle_vehicles_count > 1 ? 's' : ''} (0 km)`,
                    actionLabel: 'Inspect Fleet',
                    onClick: () => setActiveTab('fleet'),
                  });
                }
                if ((diag.cancelled_trips_count || 0) > 0) {
                  alerts.push({
                    id: 'cancelled-trips',
                    tone: 'red',
                    label: `${diag.cancelled_trips_count} cancelled trip${diag.cancelled_trips_count > 1 ? 's' : ''}`,
                    actionLabel: 'View Trips',
                    onClick: () => navigate('/dashboard/trips?status=CANCELLED'),
                  });
                }
                if ((diag.expired_documents_count || 0) > 0 || (diag.missing_documents_count || 0) > 0) {
                  alerts.push({
                    id: 'docs',
                    tone: 'red',
                    label: `${diag.expired_documents_count || 0} expired · ${diag.missing_documents_count || 0} missing docs`,
                    actionLabel: 'Compliance',
                    onClick: () => setActiveTab('maintenance'),
                  });
                }
                if ((diag.unreconciled_payments_count || 0) > 0) {
                  alerts.push({
                    id: 'unreconciled',
                    tone: 'amber',
                    label: `${diag.unreconciled_payments_count} unreconciled payment${diag.unreconciled_payments_count > 1 ? 's' : ''} (${formatINR(diag.unreconciled_payments_amount)})`,
                    actionLabel: 'Reconcile',
                    onClick: () => navigate('/dashboard/payments'),
                  });
                }
                if ((diag.pending_approvals_count || 0) > 0) {
                  alerts.push({
                    id: 'pending-exp',
                    tone: 'amber',
                    label: `${diag.pending_approvals_count} pending expense approval${diag.pending_approvals_count > 1 ? 's' : ''}`,
                    actionLabel: 'Review',
                    onClick: () => navigate('/dashboard/expenses?status=PENDING'),
                  });
                }
                if ((diag.unallocated_overhead || 0) > 0) {
                  alerts.push({
                    id: 'unalloc',
                    tone: 'slate',
                    label: `${formatINR(diag.unallocated_overhead)} unallocated overhead`,
                    actionLabel: 'Financials',
                    onClick: () => setActiveTab('financial'),
                  });
                }
                if (
                  (diag.telemetry_coverage_pct !== null && diag.telemetry_coverage_pct !== undefined && diag.telemetry_coverage_pct < 70) ||
                  (diag.gps_vs_trip_gap_pct !== null && diag.gps_vs_trip_gap_pct !== undefined && diag.gps_vs_trip_gap_pct > 15)
                ) {
                  alerts.push({
                    id: 'gps-cov',
                    tone: 'amber',
                    label: `GPS coverage ${diag.telemetry_coverage_pct ?? 0}%${diag.gps_vs_trip_gap_pct != null ? ` (${diag.gps_vs_trip_gap_pct}% GPS vs Trip gap)` : ''}`,
                    actionLabel: 'Telematics',
                    onClick: () => setActiveTab('fuel'),
                  });
                }

                return (
                  <div className="bg-white rounded-2xl border border-slate-200 px-4 py-3.5 shadow-sm flex flex-wrap items-center justify-between gap-3">
                    <div className="flex items-center gap-2 text-xs font-bold text-slate-800 shrink-0">
                      <AlertTriangle className={cn('w-4 h-4', alerts.length > 0 ? 'text-amber-500' : 'text-[#0F9D58]')} />
                      Needs Attention
                    </div>
                    {alerts.length === 0 ? (
                      <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-emerald-50 border border-emerald-200 text-xs font-semibold text-[#087540]">
                        <CheckCircle2 className="w-3.5 h-3.5" /> No critical operational, cash, or compliance exceptions in this window.
                      </span>
                    ) : (
                      <div className="flex flex-wrap items-center gap-2 flex-1">
                        {alerts.map((al) => (
                          <button
                            key={al.id}
                            type="button"
                            onClick={al.onClick}
                            className={cn(
                              'inline-flex items-center gap-2 px-3 py-1.5 rounded-xl border text-xs font-semibold transition-all hover:shadow-sm',
                              al.tone === 'red'
                                ? 'bg-red-50 border-red-200 text-red-800 hover:bg-red-100/70'
                                : al.tone === 'amber'
                                ? 'bg-amber-50 border-amber-200 text-amber-900 hover:bg-amber-100/70'
                                : 'bg-slate-50 border-slate-200 text-slate-700 hover:bg-slate-100'
                            )}
                          >
                            <span>{al.label}</span>
                            <span className="underline opacity-80">{al.actionLabel} →</span>
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })()}

              {/* Operational Efficiency & Actionable Empty States */}
              {(() => {
                const otdKpi = kpiMap.on_time_delivery_rate;
                const fuelKpi = kpiMap.fuel_efficiency;
                const ongoingKpi = kpiMap.ongoing_trips;
                const compKpi = kpiMap.completed_trips;
                const cancKpi = kpiMap.cancelled_trips;

                return (
                  <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                    {/* On-Time Delivery Rate */}
                    <div className={cn('rounded-2xl border p-4 shadow-sm flex flex-col justify-between', otdKpi?.available ? 'bg-white border-slate-200' : 'bg-amber-50/40 border-amber-200')}>
                      <div className="flex items-center justify-between">
                        <span className="text-[11px] font-bold uppercase tracking-wide text-slate-500">
                          {otdKpi?.label || 'On-Time Delivery Rate'}
                        </span>
                        <Gauge className="w-4 h-4 text-slate-400" />
                      </div>
                      {otdKpi?.available ? (
                        <div className="mt-2 flex items-baseline justify-between">
                          <span className="text-xl font-extrabold text-slate-900 tabular-nums">{formatKpiValue(otdKpi)}</span>
                          <span className="text-xs text-slate-500">{formatDeltaDisplay(otdKpi) || periodLabel}</span>
                        </div>
                      ) : (
                        <div className="mt-2 flex items-center justify-between gap-3">
                          <div className="space-y-0.5">
                            <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-bold bg-amber-100 text-amber-800 border border-amber-200">
                              Unavailable
                            </span>
                            <p className="text-[11px] text-amber-900 leading-snug">
                              {otdKpi?.unavailable_reason || 'No completed trips have both planned & actual end timestamps'}
                            </p>
                          </div>
                          <Button variant="outline" size="sm" onClick={() => navigate('/dashboard/trips')} className="shrink-0 text-xs">
                            Configure Trip ETAs
                          </Button>
                        </div>
                      )}
                    </div>

                    {/* Fuel Efficiency */}
                    <div className={cn('rounded-2xl border p-4 shadow-sm flex flex-col justify-between', fuelKpi?.available ? 'bg-white border-slate-200' : 'bg-amber-50/40 border-amber-200')}>
                      <div className="flex items-center justify-between">
                        <span className="text-[11px] font-bold uppercase tracking-wide text-slate-500">
                          {fuelKpi?.label || 'Fuel Efficiency'}
                        </span>
                        <Fuel className="w-4 h-4 text-slate-400" />
                      </div>
                      {fuelKpi?.available ? (
                        <div className="mt-2 flex items-baseline justify-between">
                          <span className="text-xl font-extrabold text-slate-900 tabular-nums">{formatKpiValue(fuelKpi)}</span>
                          <span className="text-xs text-slate-500">{formatDeltaDisplay(fuelKpi) || periodLabel}</span>
                        </div>
                      ) : (
                        <div className="mt-2 flex items-center justify-between gap-3">
                          <div className="space-y-0.5">
                            <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-bold bg-amber-100 text-amber-800 border border-amber-200">
                              Unavailable
                            </span>
                            <p className="text-[11px] text-amber-900 leading-snug">
                              {fuelKpi?.unavailable_reason || 'Log fuel fills & completed trip distances to compute km/L.'}
                            </p>
                          </div>
                          <Button variant="outline" size="sm" onClick={() => navigate('/dashboard/fuel')} className="shrink-0 text-xs">
                            Log Fuel Fill
                          </Button>
                        </div>
                      )}
                    </div>

                    {/* Trip Execution Breakdown */}
                    <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-sm flex flex-col justify-between">
                      <div className="flex items-center justify-between">
                        <span className="text-[11px] font-bold uppercase tracking-wide text-slate-500">Trip Execution Mix</span>
                        <Activity className="w-4 h-4 text-slate-400" />
                      </div>
                      <div className="mt-2 flex items-center justify-between gap-2 text-xs">
                        <div>
                          <div className="text-[11px] text-slate-500">Completed</div>
                          <div className="text-base font-extrabold text-[#087540] tabular-nums">{compKpi?.value ?? 0}</div>
                        </div>
                        <div>
                          <div className="text-[11px] text-slate-500">Ongoing</div>
                          <div className="text-base font-extrabold text-blue-600 tabular-nums">{ongoingKpi?.value ?? 0}</div>
                        </div>
                        <div>
                          <div className="text-[11px] text-slate-500">Cancelled</div>
                          <div className="text-base font-extrabold text-red-600 tabular-nums">{cancKpi?.value ?? 0}</div>
                        </div>
                        <Button variant="outline" size="sm" onClick={() => navigate('/dashboard/trips')} className="text-xs">
                          Trips
                        </Button>
                      </div>
                    </div>
                  </div>
                );
              })()}

              {/* Core BI Charts */}
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
                <RevenueVsExpenditureChart
                  data={overview?.trends || []}
                  periodLabel={periodLabel}
                  loading={overviewLoading}
                  error={overviewErr}
                  onRetry={() => fetchOverview()}
                />
                <MonthlyProfitLossChart
                  data={overview?.trends || []}
                  periodLabel={periodLabel}
                  loading={overviewLoading}
                  error={overviewErr}
                  onRetry={() => fetchOverview()}
                />
                <FleetUtilizationChart
                  data={overview?.trends || []}
                  periodLabel={periodLabel}
                  loading={overviewLoading}
                  error={overviewErr}
                  onRetry={() => fetchOverview()}
                  definition={overview?.utilization_definition}
                />
                <FuelMileageTrendChart
                  data={overview?.trends || []}
                  periodLabel={periodLabel}
                  loading={overviewLoading}
                  error={overviewErr}
                  onRetry={() => fetchOverview()}
                />
                <TripCompletionTrendChart
                  data={overview?.trends || []}
                  periodLabel={periodLabel}
                  loading={overviewLoading}
                  error={overviewErr}
                  onRetry={() => fetchOverview()}
                />
                <CashFlowTrendChart
                  data={overviewCashflowTrend}
                  periodLabel={periodLabel}
                  loading={overviewLoading}
                  error={overviewErr}
                  onRetry={() => fetchOverview()}
                />
              </div>

              {/* Live Compliance Snapshot */}
              {overview?.compliance_summary && (
                <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm flex flex-col md:flex-row md:items-center md:justify-between gap-4">
                  <div className="flex items-start gap-3">
                    <div className="w-10 h-10 rounded-xl bg-emerald-50 border border-emerald-200 flex items-center justify-center shrink-0">
                      <ShieldCheck className="w-5 h-5 text-[#087540]" />
                    </div>
                    <div>
                      <h3 className="text-sm font-bold text-slate-900">Document & Fleet Compliance Posture</h3>
                      <p className="text-xs text-slate-500 mt-0.5">
                        {overview.compliance_summary.valid_documents} valid vault uploads,{' '}
                        <span className="font-semibold text-red-600">{overview.compliance_summary.expired_documents} expired</span>,{' '}
                        <span className="font-semibold text-amber-600">{overview.compliance_summary.expiring_in_30_days} expiring in 30d</span>, and{' '}
                        <span className="font-semibold text-slate-800">{overview.compliance_summary.missing_documents} missing mandatory vehicle/driver fields</span>
                        {overview.compliance_summary.vehicle_compliance_pct != null && (
                          <> (Fleet {overview.compliance_summary.vehicle_compliance_pct}% compliant)</>
                        )}.
                      </p>
                    </div>
                  </div>
                  <Button variant="outline" size="sm" onClick={() => setActiveTab('maintenance')}>
                    Inspect Compliance Matrix
                  </Button>
                </div>
              )}
            </>
          )}
        </div>
      )}

      {/* TAB 2: FINANCIAL INTELLIGENCE */}
      {activeTab === 'financial' && hasFeature('advanced_reports') && (
        <div className="space-y-6">
          {!canFinancial ? (
            <div className="bg-white rounded-2xl border border-slate-200 p-10 text-center">
              <ShieldAlert className="w-10 h-10 text-amber-500 mx-auto mb-2" />
              <h3 className="text-base font-bold text-slate-900">Financial Intelligence Restricted</h3>
              <p className="text-sm text-slate-600 mt-1">
                Your RBAC role does not include <code>payments.view</code> or <code>expenses.view</code> permissions.
              </p>
            </div>
          ) : financialErr ? (
            <DomainSectionError
              title="Financial Analytics Unavailable"
              error={financialErr}
              onRetry={() => fetchFinancial()}
            />
          ) : financialLoading && !financial ? (
            <div className="bg-white rounded-2xl border border-slate-200 py-20 flex justify-center">
              <Loader size="lg" text="Reconciling completed trip revenue, deduplicated expenses & settled cashflow..." />
            </div>
          ) : financial ? (
            <>
              {/* Financial KPI Strip */}
              <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-6 gap-3.5">
                {[
                  { label: 'Gross Revenue', val: formatINR(financial.revenue_analytics?.total_revenue), sub: `Rev/Km: ${financial.revenue_analytics?.revenue_per_km != null ? formatINR(financial.revenue_analytics.revenue_per_km) : 'N/A'}` },
                  { label: 'Operating Expenses', val: formatINR(financial.expense_analytics?.total_expenditure), sub: `Cost/Km: ${financial.expense_analytics?.expense_per_km != null ? formatINR(financial.expense_analytics.expense_per_km) : 'N/A'}` },
                  { label: 'Net Operating Profit', val: formatINR(financial.profitability_analytics?.net_operating_profit), sub: `Margin: ${financial.profitability_analytics?.profit_margin_pct != null ? `${financial.profitability_analytics.profit_margin_pct}%` : 'N/A'}` },
                  { label: 'Money Received', val: formatINR(financial.cashflow_analytics?.money_received), sub: 'Completed receipts' },
                  { label: 'Payments Made', val: formatINR(financial.cashflow_analytics?.payments_made), sub: `Net: ${formatINR(financial.cashflow_analytics?.net_cashflow)}` },
                  { label: 'Outstanding Liabilities', val: formatINR(financial.cashflow_analytics?.outstanding_liabilities), sub: `Advances Out: ${formatINR(financial.cashflow_analytics?.driver_advances_outstanding)}` },
                ].map((c) => (
                  <div key={c.label} className="bg-white rounded-2xl border border-slate-200 p-4 shadow-sm">
                    <div className="text-[11px] font-bold uppercase text-slate-500">{c.label}</div>
                    <div className="text-lg font-extrabold text-slate-900 mt-1 tabular-nums">{c.val}</div>
                    <div className="text-[11px] text-slate-500 mt-1">{c.sub}</div>
                  </div>
                ))}
              </div>

              {(financial.expense_analytics?.unallocated_overhead > 0 || financial.profitability_analytics?.unallocated_route_expenses > 0) && (
                <div className="rounded-xl bg-amber-50 border border-amber-200 px-4 py-3 flex flex-wrap items-center justify-between gap-2 text-xs text-amber-900">
                  <div className="flex items-center gap-2">
                    <Info className="w-4 h-4 text-amber-600 shrink-0" />
                    <span>
                      <strong>Overhead Reconciliation:</strong>{' '}
                      {financial.expense_analytics?.unallocated_overhead > 0 && (
                        <>
                          <strong>{formatINR(financial.expense_analytics.unallocated_overhead)}</strong> in approved expenses has no vehicle or trip link (<em>Unallocated Overhead</em>).{' '}
                        </>
                      )}
                      {financial.profitability_analytics?.unallocated_route_expenses > 0 && (
                        <>
                          Total non-route operating expenses (unallocated + vehicle-level maintenance/fuel): <strong>{formatINR(financial.profitability_analytics.unallocated_route_expenses)}</strong>.
                        </>
                      )}
                    </span>
                  </div>
                </div>
              )}

              <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
                <MonthlyProfitLossChart
                  data={financialPnlChartData}
                  periodLabel={financial.period_label}
                  loading={financialLoading}
                />
                <ExpenseDistributionChart
                  data={financial.expense_analytics?.by_group || []}
                  periodLabel={financial.period_label}
                  loading={financialLoading}
                />
                <CashFlowTrendChart
                  data={financial.cashflow_analytics?.trends || []}
                  periodLabel={financial.period_label}
                  loading={financialLoading}
                />
              </div>

              {/* Revenue by Customer & Expense Approval Status */}
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
                <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm">
                  <h3 className="text-sm font-bold text-slate-900 mb-3">Revenue by Customer / Consignor</h3>
                  {(financial.revenue_analytics?.by_customer || []).length === 0 ? (
                    <p className="text-xs text-slate-500 py-6 text-center">No completed customer trips in selected period.</p>
                  ) : (
                    <div className="overflow-x-auto">
                      <table className="w-full text-xs text-left">
                        <thead>
                          <tr className="border-b border-slate-200 text-slate-500">
                            <th className="px-4 py-3 font-semibold whitespace-nowrap">Customer</th>
                            <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Trips</th>
                            <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Revenue</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {financial.revenue_analytics.by_customer.slice(0, 10).map((r) => (
                            <tr key={r.customer}>
                              <td className="px-4 py-3 font-medium text-slate-900 whitespace-nowrap">{r.customer}</td>
                              <td className="px-4 py-3 text-right tabular-nums text-slate-600 whitespace-nowrap">{r.trips}</td>
                              <td className="px-4 py-3 text-right font-bold text-[#087540] tabular-nums whitespace-nowrap">{formatINR(r.revenue)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>

                <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-4">
                  <div>
                    <h3 className="text-sm font-bold text-slate-900 mb-2">Expense Approval Audit Breakdown</h3>
                    <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                      {(financial.expense_analytics?.approval_status || []).map((st) => (
                        <div key={st.status} className="rounded-xl border border-slate-200 p-2.5 bg-slate-50/70">
                          <div className="text-[10px] font-bold uppercase text-slate-500">{st.status}</div>
                          <div className="text-sm font-bold text-slate-900 tabular-nums mt-0.5">{formatINR(st.amount)}</div>
                          <div className="text-[11px] text-slate-500">{st.count} claims</div>
                        </div>
                      ))}
                    </div>
                  </div>
                  <div>
                    <h3 className="text-sm font-bold text-slate-900 mb-2">Payment Methods & Reconciliation</h3>
                    <div className="flex flex-wrap gap-2">
                      {(financial.cashflow_analytics?.by_method || []).map((m) => (
                        <span key={m.method} className="px-2.5 py-1 rounded-lg bg-slate-100 text-xs font-semibold text-slate-700">
                          {m.method}: {formatINR(m.amount)}
                        </span>
                      ))}
                      {(financial.cashflow_analytics?.reconciliation || []).map((rc) => {
                        const isMatched = rc.status === 'MATCHED' || rc.status === 'MANUALLY_RECONCILED';
                        const isDiscrepancy = rc.status === 'DISCREPANCY';
                        return (
                          <span
                            key={rc.status}
                            className={cn(
                              'px-2.5 py-1 rounded-lg border text-xs font-semibold',
                              isMatched
                                ? 'bg-emerald-50 border-emerald-200 text-[#087540]'
                                : isDiscrepancy
                                ? 'bg-red-50 border-red-200 text-red-700'
                                : 'bg-amber-50 border-amber-200 text-amber-800'
                            )}
                          >
                            {rc.status}: {rc.count} ({formatINR(rc.amount)})
                          </span>
                        );
                      })}
                    </div>
                  </div>
                </div>
              </div>

              {/* Loss-Making Trips */}
              <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm">
                <div className="flex items-center justify-between mb-3">
                  <div>
                    <h3 className="text-sm font-bold text-slate-900">Loss-Making Trips Watchlist</h3>
                    <p className="text-xs text-slate-500">Completed trips where direct expenses exceed trip revenue</p>
                  </div>
                  <Badge variant={(financial.profitability_analytics?.loss_making_trips || []).length > 0 ? 'warning' : 'success'}>
                    {(financial.profitability_analytics?.loss_making_trips || []).length} Flagged
                  </Badge>
                </div>
                {(financial.profitability_analytics?.loss_making_trips || []).length === 0 ? (
                  <p className="text-xs text-slate-500 py-4">Zero loss-making completed trips in the selected window.</p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-xs text-left">
                      <thead>
                        <tr className="border-b border-slate-200 text-slate-500">
                          <th className="px-4 py-3 font-semibold whitespace-nowrap">Trip</th>
                          <th className="px-4 py-3 font-semibold whitespace-nowrap">Route</th>
                          <th className="px-4 py-3 font-semibold whitespace-nowrap">Vehicle</th>
                          <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Revenue</th>
                          <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Expenses</th>
                          <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Net Loss</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {financial.profitability_analytics.loss_making_trips.map((t) => (
                          <tr key={t.trip_id}>
                            <td className="px-4 py-3 font-bold text-slate-900 whitespace-nowrap">{t.trip_code}</td>
                            <td className="px-4 py-3 text-slate-600 whitespace-nowrap">{t.route}</td>
                            <td className="px-4 py-3 text-slate-700 whitespace-nowrap">{t.vehicle || '—'}</td>
                            <td className="px-4 py-3 text-right tabular-nums whitespace-nowrap">{formatINR(t.revenue)}</td>
                            <td className="px-4 py-3 text-right tabular-nums text-amber-700 whitespace-nowrap">{formatINR(t.expense)}</td>
                            <td className="px-4 py-3 text-right font-bold text-red-600 tabular-nums whitespace-nowrap">{formatINR(t.profit)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </>
          ) : null}
        </div>
      )}

      {/* TAB 3: FLEET & DRIVERS */}
      {activeTab === 'fleet' && (
        <div className="space-y-6">
          {fleetErr ? (
            <DomainSectionError
              title="Fleet & Driver Analytics Failed"
              error={fleetErr}
              onRetry={() => fetchFleetAndDrivers()}
            />
          ) : fleetLoading && !fleetData ? (
            <div className="bg-white rounded-2xl border border-slate-200 py-20 flex justify-center">
              <Loader size="lg" text="Aggregating vehicle utilization & driver performance leaderboard..." />
            </div>
          ) : (
            <>
              {/* Vehicle Section */}
              <VehicleComparisonChart
                data={fleetData?.vehicles || []}
                periodLabel={fleetData?.period_label || periodLabel}
                loading={fleetLoading}
              />

              <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-3">
                <div className="flex items-center justify-between gap-3 flex-wrap">
                  <div>
                    <h3 className="text-sm font-bold text-slate-900">Vehicle Performance Matrix</h3>
                    <p className="text-xs text-slate-500">
                      Click any vehicle row to open its full single-vehicle analytics drilldown.
                      {fleetData?.utilization_definition ? ` Util %: ${fleetData.utilization_definition}` : ''}
                    </p>
                  </div>
                  <Badge variant="neutral">{fleetData?.fleet_size || 0} Vehicles</Badge>
                </div>
                {fleetData?.unallocated_overhead > 0 && (
                  <div className="rounded-xl bg-amber-50 border border-amber-200 px-3 py-2 text-xs text-amber-900 flex items-center gap-2">
                    <Info className="w-4 h-4 text-amber-600 shrink-0" />
                    <span>
                      <strong>Unallocated Overhead:</strong> {formatINR(fleetData.unallocated_overhead)} in approved expenses had no vehicle or trip link and is excluded from individual vehicle rows.
                    </span>
                  </div>
                )}
                <div className="overflow-x-auto">
                  <table className="w-full text-xs text-left">
                    <thead>
                      <tr className="border-b border-slate-200 text-slate-500">
                        <th className="px-4 py-3 font-semibold whitespace-nowrap">Vehicle</th>
                        <th className="px-4 py-3 font-semibold whitespace-nowrap">Status</th>
                        <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Util %</th>
                        <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Distance</th>
                        <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Mileage</th>
                        <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Maint. Cost</th>
                        <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Downtime</th>
                        <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Revenue</th>
                        <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Expense</th>
                        <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Net Profit</th>
                        <th className="px-4 py-3 font-semibold whitespace-nowrap">Compliance</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {(fleetData?.vehicles || []).map((v) => (
                        <tr
                          key={v.vehicle_id}
                          onClick={() => openVehicleDrilldown(v)}
                          className="hover:bg-emerald-50/40 cursor-pointer transition-colors"
                        >
                          <td className="px-4 py-3 font-bold text-[#087540] whitespace-nowrap">{v.registration_number}</td>
                          <td className="px-4 py-3 whitespace-nowrap">
                            <span className={cn(
                              'inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-bold border',
                              v.status === 'ACTIVE'
                                ? 'bg-emerald-50 text-[#087540] border-emerald-200'
                                : v.status === 'MAINTENANCE'
                                ? 'bg-amber-50 text-amber-800 border-amber-200'
                                : 'bg-slate-100 text-slate-600 border-slate-200'
                            )}>
                              {v.status}
                            </span>
                          </td>
                          <td className="px-4 py-3 text-right tabular-nums whitespace-nowrap">{v.utilization_pct != null ? `${v.utilization_pct}%` : '—'}</td>
                          <td className="px-4 py-3 text-right tabular-nums whitespace-nowrap">{v.total_distance_km} km</td>
                          <td className="px-4 py-3 text-right tabular-nums whitespace-nowrap">{v.avg_mileage_kmpl != null ? `${v.avg_mileage_kmpl} km/L` : '—'}</td>
                          <td className="px-4 py-3 text-right tabular-nums whitespace-nowrap">{formatINR(v.maintenance_cost)}</td>
                          <td className="px-4 py-3 text-right tabular-nums whitespace-nowrap">{v.downtime_hours} h</td>
                          <td className="px-4 py-3 text-right tabular-nums whitespace-nowrap">{formatINR(v.revenue)}</td>
                          <td className="px-4 py-3 text-right tabular-nums text-amber-700 whitespace-nowrap">{formatINR(v.total_expense)}</td>
                          <td className={cn('px-4 py-3 text-right font-bold tabular-nums whitespace-nowrap', v.profit >= 0 ? 'text-[#087540]' : 'text-red-600')}>
                            {formatINR(v.profit)}
                          </td>
                          <td className="px-4 py-3 whitespace-nowrap">
                            <span className={cn(
                              'inline-flex items-center px-2.5 py-0.5 rounded-full text-[10px] font-bold',
                              v.compliance_status === 'ACTIVE'
                                ? 'bg-emerald-100 text-[#087540]'
                                : v.compliance_status === 'EXPIRED'
                                ? 'bg-red-100 text-red-700'
                                : 'bg-amber-100 text-amber-800'
                            )}>
                              {v.compliance_status}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              {/* Driver Section */}
              <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-4">
                <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
                  <div>
                    <h3 className="text-sm font-bold text-slate-900">Driver Leaderboard & Configurable Scoring Weights</h3>
                    <p className="text-xs text-slate-500">
                      Scores are dynamically weighted using verified trips, on-time deliveries, fuel mileage, and telemetry.
                    </p>
                  </div>
                  <div className="grid grid-cols-4 gap-2 max-w-md">
                    {[
                      { key: 'otd', label: 'OTD %' },
                      { key: 'completion', label: 'Comp %' },
                      { key: 'fuel', label: 'Fuel %' },
                      { key: 'safety', label: 'Safety %' },
                    ].map((w) => (
                      <div key={w.key}>
                        <label className="block text-[10px] font-semibold text-slate-500">{w.label}</label>
                        <input
                          type="number"
                          min="0"
                          max="100"
                          value={weights[w.key]}
                          onChange={(e) => setWeights((prev) => ({ ...prev, [w.key]: Math.max(0, Number(e.target.value) || 0) }))}
                          className="w-full h-8 rounded-lg border border-slate-200 px-2 text-xs text-slate-800 font-semibold"
                        />
                      </div>
                    ))}
                  </div>
                </div>

                {driversData && !driversData.telemetry_available && (
                  <div className="rounded-xl bg-amber-50 border border-amber-200 p-3 flex items-start gap-2.5 text-xs text-amber-900">
                    <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
                    <span>
                      <strong>Telematics Unavailable:</strong> No GPS or speed alert events recorded in this period. Overspeeding and safety incident counts are marked <em>Unavailable</em> rather than fabricated, and weights automatically rebalance over available operational metrics.
                    </span>
                  </div>
                )}

                <DriverLeaderboardChart
                  data={driversData?.drivers || []}
                  periodLabel={driversData?.period_label || periodLabel}
                  loading={fleetLoading}
                />

                <div className="overflow-x-auto">
                  <table className="w-full text-xs text-left">
                    <thead>
                      <tr className="border-b border-slate-200 text-slate-500">
                        <th className="px-4 py-3 font-semibold whitespace-nowrap">Driver</th>
                        <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Trips</th>
                        <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Completion</th>
                        <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">OTD %</th>
                        <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Distance</th>
                        <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Mileage</th>
                        <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Overspeed</th>
                        <th className="px-4 py-3 font-semibold whitespace-nowrap">Compliance</th>
                        <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Score</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {(driversData?.drivers || []).map((d) => {
                        const isRanked = d.status !== 'unranked' && d.score_available && d.performance_score != null;
                        return (
                          <tr key={d.driver_id} className="hover:bg-slate-50">
                            <td className="px-4 py-3 font-semibold text-slate-900 whitespace-nowrap">{d.name}</td>
                            <td className="px-4 py-3 text-right tabular-nums whitespace-nowrap">{d.completed_trips}/{d.total_trips}</td>
                            <td className="px-4 py-3 text-right tabular-nums whitespace-nowrap">{d.completion_rate_pct != null ? `${d.completion_rate_pct}%` : '—'}</td>
                            <td className="px-4 py-3 text-right tabular-nums whitespace-nowrap">{d.on_time_delivery_pct != null ? `${d.on_time_delivery_pct}%` : '—'}</td>
                            <td className="px-4 py-3 text-right tabular-nums whitespace-nowrap">{d.distance_km} km</td>
                            <td className="px-4 py-3 text-right tabular-nums whitespace-nowrap">{d.fuel_efficiency_kmpl != null ? `${d.fuel_efficiency_kmpl} km/L` : '—'}</td>
                            <td className="px-4 py-3 text-right tabular-nums text-slate-500 whitespace-nowrap">
                              {d.overspeeding_events != null ? d.overspeeding_events : 'Unavailable'}
                            </td>
                            <td className="px-4 py-3 whitespace-nowrap">
                              <span className={cn(
                                'inline-flex items-center px-2.5 py-0.5 rounded-full text-[10px] font-bold',
                                d.compliance_status === 'COMPLIANT'
                                  ? 'bg-emerald-100 text-[#087540]'
                                  : d.compliance_status === 'EXPIRED'
                                  ? 'bg-red-100 text-red-700'
                                  : 'bg-amber-100 text-amber-800'
                              )}>
                                {d.compliance_status}
                              </span>
                            </td>
                            <td className="px-4 py-3 text-right tabular-nums whitespace-nowrap">
                              {isRanked ? (
                                <span className="font-extrabold text-[#087540]">{d.performance_score}</span>
                              ) : (
                                <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-semibold bg-slate-100 text-slate-600">
                                  Insufficient data
                                </span>
                              )}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          )}
        </div>
      )}

      {/* TAB 4: FUEL, ROUTES & GPS */}
      {activeTab === 'fuel' && hasFeature('fuel_analytics') && (
        <div className="space-y-6">
          {fuelRoutesErr ? (
            <DomainSectionError
              title="Fuel & Route Intelligence Failed"
              error={fuelRoutesErr}
              onRetry={() => fetchFuelAndRoutes()}
            />
          ) : fuelRoutesLoading && !fuelData ? (
            <div className="bg-white rounded-2xl border border-slate-200 py-20 flex justify-center">
              <Loader size="lg" text="Computing Haversine GPS tracks, fuel variance & route margins..." />
            </div>
          ) : (
            <>
              {/* Fuel & GPS KPI Strip */}
              <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-6 gap-3.5">
                {[
                  { label: 'Purchased Fuel', val: `${fuelData?.summary?.total_purchased_liters ?? 0} L`, sub: formatINR(fuelData?.summary?.total_fuel_cost), cta: (fuelData?.summary?.total_purchased_liters ?? 0) === 0 ? { label: 'Log Fuel Fill', to: '/dashboard/fuel' } : null },
                  { label: 'Verified Avg Mileage', val: fuelData?.summary?.avg_mileage_kmpl != null ? `${fuelData.summary.avg_mileage_kmpl} km/L` : 'Unavailable', sub: fuelData?.summary?.avg_mileage_kmpl != null ? 'Trip distance / liters' : 'Needs fuel fills + distance', cta: fuelData?.summary?.avg_mileage_kmpl == null ? { label: 'Log Fuel Fill', to: '/dashboard/fuel' } : null },
                  { label: 'GPS Tracked Distance', val: fuelData?.summary?.gps_available ? `${fuelData.summary.gps_distance_km} km` : 'No GPS pings', sub: `Trip Dist: ${fuelData?.summary?.trip_distance_km ?? 0} km` },
                  { label: 'GPS Quality', val: fuelData?.summary?.gps_data_quality || 'UNAVAILABLE', sub: `Coverage: ${fuelData?.summary?.telemetry_coverage_pct ?? 0}%` },
                  { label: 'Fuel Anomalies', val: fuelData?.summary?.fuel_anomaly_count ?? 0, sub: `Variance: ${fuelData?.summary?.total_variance_liters ?? 0} L` },
                  { label: 'Financial Exposure', val: formatINR(fuelData?.summary?.estimated_financial_exposure), sub: `${fuelData?.summary?.fuel_discrepancy_count ?? 0} discrepancies` },
                ].map((c) => (
                  <div key={c.label} className="bg-white rounded-2xl border border-slate-200 p-4 shadow-sm flex flex-col justify-between">
                    <div>
                      <div className="text-[11px] font-bold uppercase text-slate-500">{c.label}</div>
                      <div className="text-lg font-extrabold text-slate-900 mt-1 tabular-nums">{c.val}</div>
                      <div className="text-[11px] text-slate-500 mt-1">{c.sub}</div>
                    </div>
                    {c.cta && (
                      <Button variant="outline" size="sm" onClick={() => navigate(c.cta.to)} className="mt-2 text-[11px] h-7 w-fit">
                        {c.cta.label}
                      </Button>
                    )}
                  </div>
                ))}
              </div>

              {(fuelData?.summary?.unallocated_fuel_cost > 0 || routesData?.summary?.unallocated_overhead > 0) && (
                <div className="rounded-xl bg-amber-50 border border-amber-200 px-4 py-3 text-xs text-amber-900 flex items-center gap-2">
                  <Info className="w-4 h-4 text-amber-600 shrink-0" />
                  <span>
                    {fuelData?.summary?.unallocated_fuel_cost > 0 && (
                      <>
                        <strong>Unallocated Fuel Expenses:</strong> {formatINR(fuelData.summary.unallocated_fuel_cost)} ({fuelData.summary.unallocated_fuel_liters} L) has no linked vehicle or trip.{' '}
                      </>
                    )}
                    {routesData?.summary?.unallocated_overhead > 0 && (
                      <>
                        <strong>Unallocated Overhead:</strong> {formatINR(routesData.summary.unallocated_overhead)} has no vehicle/trip link and is excluded from individual corridor profits.
                      </>
                    )}
                  </span>
                </div>
              )}

              <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
                <FuelMileageTrendChart
                  data={overview?.trends || []}
                  periodLabel={fuelData?.period_label || periodLabel}
                />
                <RouteProfitabilityChart
                  data={routesData?.most_profitable_routes || []}
                  periodLabel={routesData?.period_label || periodLabel}
                />
              </div>

              {/* Fuel vs GPS per Vehicle */}
              <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm">
                <h3 className="text-sm font-bold text-slate-900 mb-3">Fuel Consumption vs GPS Odometer Reconciliation</h3>
                {(fuelData?.by_vehicle || []).length === 0 ? (
                  <p className="text-xs text-slate-500 py-6 text-center">No fuel or vehicle distance activity in selected window.</p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-xs text-left">
                      <thead>
                        <tr className="border-b border-slate-200 text-slate-500">
                          <th className="px-4 py-3 font-semibold whitespace-nowrap">Vehicle</th>
                          <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Fuel (L)</th>
                          <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Fuel Cost</th>
                          <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Trip Dist</th>
                          <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">GPS Dist</th>
                          <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Actual km/L</th>
                          <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">GPS km/L</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {fuelData.by_vehicle.map((row) => (
                          <tr key={row.vehicle_id}>
                            <td className="px-4 py-3 font-bold text-slate-900 whitespace-nowrap">{row.registration_number}</td>
                            <td className="px-4 py-3 text-right tabular-nums whitespace-nowrap">{row.purchased_liters}</td>
                            <td className="px-4 py-3 text-right tabular-nums whitespace-nowrap">{formatINR(row.fuel_cost)}</td>
                            <td className="px-4 py-3 text-right tabular-nums whitespace-nowrap">{row.trip_distance_km} km</td>
                            <td className="px-4 py-3 text-right tabular-nums whitespace-nowrap">{row.gps_distance_km != null ? `${row.gps_distance_km} km` : '—'}</td>
                            <td className="px-4 py-3 text-right font-semibold text-[#087540] tabular-nums whitespace-nowrap">
                              {row.actual_mileage_kmpl != null ? row.actual_mileage_kmpl : '—'}
                            </td>
                            <td className="px-4 py-3 text-right tabular-nums whitespace-nowrap">
                              {row.gps_derived_mileage_kmpl != null ? row.gps_derived_mileage_kmpl : '—'}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              {/* Route Corridors & Geo Readiness */}
              <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm">
                <div className="flex items-center justify-between mb-3">
                  <div>
                    <h3 className="text-sm font-bold text-slate-900">Route Corridor Intelligence & Geo Coordinates</h3>
                    <p className="text-xs text-slate-500">Corridor completion rate, on-time reliability, deviations, and profitability (hover corridor for raw addresses)</p>
                  </div>
                  <Badge variant="neutral">{routesData?.summary?.total_routes ?? 0} Corridors</Badge>
                </div>
                {(routesData?.routes || []).length === 0 ? (
                  <p className="text-xs text-slate-500 py-6 text-center">No trip routes recorded in selected period.</p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-xs text-left">
                      <thead>
                        <tr className="border-b border-slate-200 text-slate-500">
                          <th className="px-4 py-3 font-semibold whitespace-nowrap">Route Corridor</th>
                          <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Trips</th>
                          <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">OTD %</th>
                          <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Avg Dist</th>
                          <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Deviations</th>
                          <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Expense</th>
                          <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Profit</th>
                          <th className="px-4 py-3 font-semibold whitespace-nowrap">Geo Ready</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {routesData.routes.map((rt) => (
                          <tr key={rt.route} className="hover:bg-slate-50">
                            <td
                              className="px-4 py-3 font-semibold text-slate-900 whitespace-nowrap"
                              title={(rt.raw_routes || []).join('\n') || rt.route}
                            >
                              {rt.route}
                            </td>
                            <td className="px-4 py-3 text-right tabular-nums whitespace-nowrap">{rt.completed_trips}/{rt.total_trips}</td>
                            <td className="px-4 py-3 text-right tabular-nums whitespace-nowrap">{rt.on_time_rate_pct != null ? `${rt.on_time_rate_pct}%` : '—'}</td>
                            <td className="px-4 py-3 text-right tabular-nums whitespace-nowrap">{rt.avg_distance_km} km</td>
                            <td className="px-4 py-3 text-right tabular-nums whitespace-nowrap">{rt.deviations}</td>
                            <td className="px-4 py-3 text-right tabular-nums text-amber-700 whitespace-nowrap">{formatINR(rt.expense ?? 0)}</td>
                            <td className={cn('px-4 py-3 text-right font-bold tabular-nums whitespace-nowrap', rt.profit >= 0 ? 'text-[#087540]' : 'text-red-600')}>
                              {formatINR(rt.profit)}
                            </td>
                            <td className="px-4 py-3 whitespace-nowrap">
                              {rt.has_coordinates ? (
                                <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-emerald-50 border border-emerald-200 text-[#087540] text-[11px] font-semibold">
                                  <MapPin className="w-3 h-3" /> Mapped
                                </span>
                              ) : (
                                <span className="inline-flex items-center px-2.5 py-0.5 rounded-full bg-slate-100 text-slate-500 text-[11px] font-medium">
                                  Text-only
                                </span>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      )}

      {/* TAB 5: MAINTENANCE & COMPLIANCE */}
      {activeTab === 'maintenance' && hasFeature('maintenance_management') && (
        <div className="space-y-6 min-w-0">
          {maintCompErr ? (
            <DomainSectionError
              title="Maintenance & Compliance Failed"
              error={maintCompErr}
              onRetry={() => fetchMaintenanceAndCompliance()}
            />
          ) : maintCompLoading && !maintData ? (
            <div className="bg-white rounded-2xl border border-slate-200 py-20 flex justify-center">
              <Loader size="lg" text="Loading maintenance expenditure, spare parts alerts & document compliance..." />
            </div>
          ) : (
            <>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3.5 min-w-0">
                {[
                  { label: 'Maintenance Cost', val: formatINR(maintData?.summary?.total_maintenance_cost), sub: `Parts: ${formatINR(maintData?.summary?.parts_expenditure)}` },
                  { label: 'Total Downtime', val: `${maintData?.summary?.total_downtime_hours ?? 0} hrs`, sub: `${maintData?.summary?.unscheduled_breakdown_count ?? 0} breakdowns` },
                  { label: 'Overdue Services', val: maintData?.summary?.overdue_maintenance_count ?? 0, sub: `${maintData?.summary?.upcoming_maintenance_count ?? 0} upcoming` },
                  { label: 'Low-Stock Spares', val: maintData?.summary?.low_stock_parts_count ?? 0, sub: 'Below minimum level' },
                  { label: 'Expired Documents', val: complianceData?.summary?.expired_documents ?? 0, sub: `Missing: ${complianceData?.summary?.missing_documents ?? 0} · Exp 30d: ${complianceData?.summary?.expiring_in_30_days ?? 0}` },
                ].map((c) => (
                  <div key={c.label} className="bg-white rounded-2xl border border-slate-200 p-4 shadow-sm min-w-0">
                    <div className="text-[11px] font-bold uppercase text-slate-500">{c.label}</div>
                    <div className="text-lg font-extrabold text-slate-900 mt-1 tabular-nums">{c.val}</div>
                    <div className="text-[11px] text-slate-500 mt-1">{c.sub}</div>
                  </div>
                ))}
              </div>

              <div className="grid grid-cols-1 lg:grid-cols-2 gap-5 min-w-0">
                <MaintenanceCostTrendChart
                  data={maintData?.trends || []}
                  periodLabel={maintData?.period_label || periodLabel}
                  emptyAction={
                    <Button variant="outline" size="sm" onClick={() => navigate('/dashboard/maintenance')} className="text-xs">
                      Log Service Record
                    </Button>
                  }
                />

                <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-3 min-w-0 flex flex-col justify-between">
                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <h3 className="text-sm font-bold text-slate-900">Actionable Maintenance & Compliance Alerts</h3>
                    <div className="flex items-center gap-1.5">
                      <Button variant="outline" size="sm" onClick={() => navigate('/dashboard/maintenance')} className="h-7 text-[11px]">
                        Add Preventive Schedule
                      </Button>
                    </div>
                  </div>

                  {(() => {
                    const overdue = maintData?.overdue_schedules || [];
                    const lowStock = maintData?.low_stock_parts || [];
                    const missingDocs = complianceData?.summary?.missing_documents ?? 0;
                    const expiredDocs = complianceData?.summary?.expired_documents ?? 0;
                    const hasAnyAlert = overdue.length > 0 || lowStock.length > 0 || missingDocs > 0 || expiredDocs > 0;

                    if (!hasAnyAlert) {
                      return (
                        <div className="py-5 text-center space-y-2.5">
                          <p className="text-xs text-slate-500">
                            No overdue service schedules, low-stock spares, or compliance alerts.
                          </p>
                          <div className="flex items-center justify-center gap-2 flex-wrap">
                            <Button variant="outline" size="sm" onClick={() => navigate('/dashboard/maintenance')} className="text-xs">
                              Log Service Record
                            </Button>
                            <Button variant="outline" size="sm" onClick={() => navigate('/dashboard/maintenance')} className="text-xs">
                              Add Preventive Schedule
                            </Button>
                          </div>
                        </div>
                      );
                    }

                    return (
                      <div className="space-y-2.5">
                        {missingDocs > 0 && (
                          <div className="p-2.5 rounded-xl bg-amber-50 border border-amber-200 text-xs flex items-center justify-between gap-2">
                            <span className="font-bold text-amber-900">
                              {missingDocs} missing mandatory compliance doc{missingDocs > 1 ? 's' : ''} (vehicle/driver expiry fields)
                            </span>
                            <Button variant="outline" size="sm" onClick={() => navigate('/dashboard/documents')} className="h-7 text-[11px] shrink-0">
                              Upload Docs
                            </Button>
                          </div>
                        )}
                        {expiredDocs > 0 && (
                          <div className="p-2.5 rounded-xl bg-red-50 border border-red-200 text-xs flex items-center justify-between gap-2">
                            <span className="font-bold text-red-900">
                              {expiredDocs} expired compliance document{expiredDocs > 1 ? 's' : ''}
                            </span>
                            <Button variant="outline" size="sm" onClick={() => navigate('/dashboard/documents')} className="h-7 text-[11px] shrink-0">
                              Renew Now
                            </Button>
                          </div>
                        )}
                        {overdue.slice(0, 4).map((s) => (
                          <div key={s.id} className="p-2.5 rounded-xl bg-red-50 border border-red-200 text-xs flex justify-between gap-2">
                            <span className="font-bold text-red-900">{s.vehicle_reg || s.vehicle} — {s.title}</span>
                            <span className="text-red-700 font-semibold shrink-0">Overdue ({s.due_date || 'Km due'})</span>
                          </div>
                        ))}
                        {lowStock.slice(0, 4).map((p) => (
                          <div key={p.id} className="p-2.5 rounded-xl bg-amber-50 border border-amber-200 text-xs flex justify-between gap-2">
                            <span className="font-bold text-amber-900">{p.name} ({p.sku || 'Spare'})</span>
                            <span className="text-amber-800 font-semibold shrink-0">Qty {p.quantity ?? p.current_stock} / Min {p.min_stock_level ?? p.reorder_level}</span>
                          </div>
                        ))}
                      </div>
                    );
                  })()}
                </div>
              </div>

              {/* Compliance Tables */}
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-5 min-w-0">
                <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm min-w-0">
                  <div className="flex items-center justify-between gap-2 mb-3 flex-wrap">
                    <h3 className="text-sm font-bold text-slate-900">Vehicle Document Compliance</h3>
                    {(() => {
                      const vPct = complianceData?.summary?.vehicle_compliance_pct;
                      const badgeTone =
                        vPct === 100
                          ? 'bg-emerald-100 text-[#087540] border-emerald-200'
                          : vPct != null && vPct >= 50
                          ? 'bg-amber-100 text-amber-800 border-amber-200'
                          : 'bg-red-100 text-red-700 border-red-200';
                      return (
                        <span className={cn('px-2.5 py-0.5 rounded-full border text-xs font-bold whitespace-nowrap', vPct == null ? 'bg-slate-100 text-slate-600 border-slate-200' : badgeTone)}>
                          {vPct != null ? `${vPct}% Compliant` : 'N/A'}
                        </span>
                      );
                    })()}
                  </div>
                  <div className="overflow-x-auto max-h-72">
                    <table className="w-full text-xs text-left">
                      <thead>
                        <tr className="border-b border-slate-200 text-slate-500">
                          <th className="px-4 py-3 font-semibold whitespace-nowrap">Vehicle</th>
                          <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Expired</th>
                          <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Missing</th>
                          <th className="px-4 py-3 font-semibold whitespace-nowrap">Status</th>
                          <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Action</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {(complianceData?.vehicle_compliance || []).map((vc) => (
                          <tr key={vc.vehicle_id}>
                            <td className="px-4 py-3 font-bold text-slate-900 whitespace-nowrap">{vc.registration_number}</td>
                            <td className="px-4 py-3 text-right font-semibold text-red-600 tabular-nums whitespace-nowrap">{vc.expired_count}</td>
                            <td className="px-4 py-3 text-right font-semibold text-amber-600 tabular-nums whitespace-nowrap">{vc.missing_count}</td>
                            <td className="px-4 py-3 whitespace-nowrap" title={vc.status_reason || ''}>
                              <span className={cn(
                                'inline-flex items-center px-2.5 py-0.5 rounded-full text-[10px] font-bold',
                                vc.status === 'COMPLIANT' ? 'bg-emerald-100 text-[#087540]' : vc.status === 'EXPIRED' ? 'bg-red-100 text-red-700' : 'bg-amber-100 text-amber-800'
                              )}>
                                {vc.status}
                              </span>
                            </td>
                            <td className="px-4 py-3 text-right whitespace-nowrap">
                              {vc.status !== 'COMPLIANT' ? (
                                <button
                                  type="button"
                                  onClick={() => navigate(`/dashboard/documents?target_type=VEHICLE&target_id=${vc.vehicle_id}`)}
                                  className="text-[11px] font-semibold text-[#087540] hover:underline"
                                >
                                  Upload / Fix
                                </button>
                              ) : (
                                <span className="text-[11px] text-slate-400">—</span>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>

                <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm min-w-0">
                  <div className="flex items-center justify-between gap-2 mb-3 flex-wrap">
                    <h3 className="text-sm font-bold text-slate-900">Driver License &amp; KYC Compliance</h3>
                    {(() => {
                      const dPct = complianceData?.summary?.driver_compliance_pct;
                      const badgeTone =
                        dPct === 100
                          ? 'bg-emerald-100 text-[#087540] border-emerald-200'
                          : dPct != null && dPct >= 50
                          ? 'bg-amber-100 text-amber-800 border-amber-200'
                          : 'bg-red-100 text-red-700 border-red-200';
                      return (
                        <span className={cn('px-2.5 py-0.5 rounded-full border text-xs font-bold whitespace-nowrap', dPct == null ? 'bg-slate-100 text-slate-600 border-slate-200' : badgeTone)}>
                          {dPct != null ? `${dPct}% Compliant` : 'N/A'}
                        </span>
                      );
                    })()}
                  </div>
                  <div className="overflow-x-auto max-h-72">
                    <table className="w-full text-xs text-left">
                      <thead>
                        <tr className="border-b border-slate-200 text-slate-500">
                          <th className="px-4 py-3 font-semibold whitespace-nowrap">Driver</th>
                          <th className="px-4 py-3 font-semibold whitespace-nowrap">KYC</th>
                          <th className="px-4 py-3 font-semibold whitespace-nowrap">License Expiry</th>
                          <th className="px-4 py-3 font-semibold whitespace-nowrap">Status</th>
                          <th className="px-4 py-3 font-semibold text-right whitespace-nowrap">Action</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {(complianceData?.driver_compliance || []).map((dc) => (
                          <tr key={dc.driver_id}>
                            <td className="px-4 py-3 font-bold text-slate-900 whitespace-nowrap">{dc.name}</td>
                            <td className="px-4 py-3 whitespace-nowrap">
                              <span className={cn(
                                'inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-semibold',
                                dc.verification_status === 'APPROVED' ? 'bg-emerald-50 text-[#087540]' : 'bg-slate-100 text-slate-700'
                              )}>
                                {dc.verification_status}
                              </span>
                            </td>
                            <td className="px-4 py-3 tabular-nums whitespace-nowrap">
                              {dc.license_valid_until ? dc.license_valid_until : <span className="text-amber-700 font-semibold">Missing</span>}
                            </td>
                            <td className="px-4 py-3 whitespace-nowrap" title={dc.status_reason || ''}>
                              <span className={cn(
                                'inline-flex items-center px-2.5 py-0.5 rounded-full text-[10px] font-bold',
                                dc.status === 'COMPLIANT' ? 'bg-emerald-100 text-[#087540]' : dc.status === 'EXPIRED' ? 'bg-red-100 text-red-700' : 'bg-amber-100 text-amber-800'
                              )}>
                                {dc.status}
                              </span>
                            </td>
                            <td className="px-4 py-3 text-right whitespace-nowrap">
                              {dc.status !== 'COMPLIANT' ? (
                                <button
                                  type="button"
                                  onClick={() => navigate(`/dashboard/drivers`)}
                                  className="text-[11px] font-semibold text-[#087540] hover:underline"
                                >
                                  Upload / Fix
                                </button>
                              ) : (
                                <span className="text-[11px] text-slate-400">—</span>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              </div>
            </>
          )}
        </div>
      )}

      {/* TAB 6: REPORT BUILDER */}
      {activeTab === 'builder' && hasFeature('custom_reports') && (
        <ReportBuilderPanel
          globalFilters={activeParams}
          filterOptions={filterOptions}
          canGenerate={canGenerate}
          canExport={canExport}
          onReportCreated={() => {
            setArchiveRefreshCounter((c) => c + 1);
          }}
        />
      )}

      {/* TAB 7: HISTORICAL ARCHIVE */}
      {activeTab === 'archive' && hasFeature('advanced_reports') && (
        <ReportArchivePanel
          canExport={canExport}
          canGenerate={canGenerate}
          canManage={canManage}
          refreshTrigger={archiveRefreshCounter}
          onGoToBuilder={() => setActiveTab('builder')}
        />
      )}

      {/* TAB 8: SCHEDULED REPORTS */}
      {activeTab === 'schedules' && hasFeature('custom_reports') && (
        <ScheduledReportsPanel canSchedule={canSchedule} />
      )}

      {/* Single-Vehicle Analytics Drilldown Modal */}
      <Modal
        isOpen={Boolean(drillVehicle)}
        onClose={() => {
          setDrillVehicle(null);
          setDrillDetail(null);
        }}
        title={drillDetail ? `Vehicle Intelligence: ${drillDetail.registration_number}` : 'Vehicle Intelligence'}
        description={drillDetail ? `${drillDetail.make || ''} ${drillDetail.model || ''} — ${periodLabel}` : ''}
        size="lg"
      >
        {drillLoading && !drillDetail ? (
          <div className="py-12 flex justify-center">
            <Loader size="md" />
          </div>
        ) : drillDetail ? (
          <div className="space-y-4">
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              {[
                { label: 'Utilization', val: drillDetail.utilization_pct != null ? `${drillDetail.utilization_pct}%` : 'N/A' },
                { label: 'Availability', val: drillDetail.availability_pct != null ? `${drillDetail.availability_pct}%` : 'N/A' },
                { label: 'Distance', val: `${drillDetail.total_distance_km} km` },
                { label: 'Net Profit', val: formatINR(drillDetail.profit) },
                { label: 'Fuel Cost/Km', val: drillDetail.fuel_cost_per_km != null ? formatINR(drillDetail.fuel_cost_per_km) : 'N/A' },
                { label: 'Maintenance', val: formatINR(drillDetail.maintenance_cost) },
                { label: 'Breakdowns', val: drillDetail.breakdown_frequency ?? 0 },
                { label: 'Idle Hours', val: drillDetail.idle_hours != null ? `${drillDetail.idle_hours} h` : 'No GPS' },
              ].map((m) => (
                <div key={m.label} className="rounded-xl border border-slate-200 p-3 bg-slate-50">
                  <div className="text-[10px] font-bold uppercase text-slate-500">{m.label}</div>
                  <div className="text-sm font-extrabold text-slate-900 mt-0.5 tabular-nums">{m.val}</div>
                </div>
              ))}
            </div>

            <AnalyticsChartCard
              title="Monthly Distance Travelled (km)"
              subtitle="Completed trips distance distribution for this asset"
              empty={(drillDetail.monthly_distance || []).length === 0}
              height={220}
            >
              <BarChart data={drillDetail.monthly_distance || []}>
                <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                <XAxis dataKey="month" tick={{ fontSize: 11, fill: '#64748B' }} />
                <YAxis tick={{ fontSize: 11, fill: '#64748B' }} unit=" km" />
                <Tooltip cursor={{ fill: 'rgba(15, 23, 42, 0.04)' }} />
                <Bar dataKey="distance_km" name="Distance (km)" fill="#0F9D58" radius={[4, 4, 0, 0]} maxBarSize={44} />
              </BarChart>
            </AnalyticsChartCard>
          </div>
        ) : null}
      </Modal>
    </div>
  );
}
