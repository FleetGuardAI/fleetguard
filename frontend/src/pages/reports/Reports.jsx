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

const TABS = [
  { id: 'overview', label: 'Executive Overview', icon: BarChart3, feature: 'basic_reports' },
  { id: 'financial', label: 'Financial Intelligence', icon: IndianRupee, feature: 'advanced_reports' },
  { id: 'fleet', label: 'Fleet & Drivers', icon: Truck, feature: 'basic_reports' },
  { id: 'fuel', label: 'Fuel, Routes & GPS', icon: Route, feature: 'fuel_analytics' },
  { id: 'maintenance', label: 'Maintenance & Compliance', icon: Wrench, feature: 'maintenance_management' },
  { id: 'builder', label: 'Report Builder', icon: SlidersHorizontal, feature: 'custom_reports' },
  { id: 'archive', label: 'Historical Archive', icon: Archive, feature: 'advanced_reports' },
  { id: 'schedules', label: 'Scheduled Reports', icon: CalendarClock, feature: 'custom_reports' },
];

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

  const [activeTab, setActiveTab] = useState(initialTab);
  const [period, setPeriod] = useState(searchParams.get('period') || '30d');
  const [startDate, setStartDate] = useState(searchParams.get('start_date') || '');
  const [endDate, setEndDate] = useState(searchParams.get('end_date') || '');
  const [vehicleId, setVehicleId] = useState(searchParams.get('vehicle_id') || 'all');
  const [driverId, setDriverId] = useState(searchParams.get('driver_id') || 'all');
  const [tripStatus, setTripStatus] = useState(searchParams.get('trip_status') || 'all');
  const [grouping, setGrouping] = useState(searchParams.get('grouping') || 'month');
  const [comparePrevious, setComparePrevious] = useState(searchParams.get('compare_previous') !== 'false');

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
    if (grouping && grouping !== 'month') next.set('grouping', grouping);
    if (!comparePrevious) next.set('compare_previous', 'false');

    const currentQs = searchParams.toString();
    const nextQs = next.toString();
    if (currentQs !== nextQs) {
      setSearchParams(next, { replace: true });
    }
  }, [activeTab, period, startDate, endDate, vehicleId, driverId, tripStatus, grouping, comparePrevious, searchParams, setSearchParams]);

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
    setGrouping('month');
    setComparePrevious(true);
  };

  const hasNonDefaultFilters =
    period !== '30d' ||
    Boolean(startDate) ||
    Boolean(endDate) ||
    vehicleId !== 'all' ||
    driverId !== 'all' ||
    tripStatus !== 'all' ||
    grouping !== 'month' ||
    !comparePrevious;

  const handleInstantExport = async (fmt) => {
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

  return (
    <div className="space-y-6 pb-10">
      {/* Header & Instant Export Bar */}
      <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5 flex-wrap">
            <h1 className="text-2xl font-extrabold text-slate-900 tracking-tight">
              Fleet Intelligence & Analytics
            </h1>
            <span className="px-2.5 py-0.5 rounded-full bg-emerald-50 text-[#087540] border border-emerald-200 text-xs font-semibold">
              {periodLabel}
            </span>
          </div>
          <p className="text-sm text-slate-500 mt-1">
            Unified operational, financial, telematics, maintenance & compliance reporting backed directly by verified fleet records.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button variant="outline" size="sm" onClick={handleRefreshAll} className="gap-1.5">
            <RefreshCw className={cn('w-3.5 h-3.5', overviewLoading && 'animate-spin')} />
            Refresh
          </Button>
          {canExport && (
            <>
              <Button
                variant="outline"
                size="sm"
                loading={exportingFmt === 'PDF'}
                onClick={() => handleInstantExport('PDF')}
                className="gap-1.5 text-red-700 border-red-200 hover:bg-red-50"
              >
                <FileText className="w-3.5 h-3.5" /> Export PDF
              </Button>
              <Button
                variant="outline"
                size="sm"
                loading={exportingFmt === 'EXCEL'}
                onClick={() => handleInstantExport('EXCEL')}
                className="gap-1.5 text-[#087540] border-emerald-200 hover:bg-emerald-50"
              >
                <FileSpreadsheet className="w-3.5 h-3.5" /> Export Excel
              </Button>
              <Button
                variant="outline"
                size="sm"
                loading={exportingFmt === 'CSV'}
                onClick={() => handleInstantExport('CSV')}
                className="gap-1.5"
              >
                <Download className="w-3.5 h-3.5" /> Export CSV
              </Button>
            </>
          )}
          {canSchedule && (
            <Button
              size="sm"
              onClick={() => setActiveTab('schedules')}
              className="gap-1.5 bg-[#0F9D58] hover:bg-[#087540] text-white"
            >
              <CalendarClock className="w-3.5 h-3.5" /> Schedule Report
            </Button>
          )}
        </div>
      </div>

      {/* Real Filter Toolbar */}
      <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-sm space-y-3">
        <div className="flex items-center justify-between gap-2 flex-wrap">
          <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-slate-600">
            <Filter className="w-3.5 h-3.5 text-[#0F9D58]" /> Global Analytics Filters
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

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-7 gap-3">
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
              }}
              className="w-full h-9 rounded-xl border border-slate-200 px-2.5 text-xs bg-white text-slate-800 font-medium"
            >
              {PERIOD_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>{opt.label}</option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-[11px] font-semibold text-slate-500 mb-1">From Date</label>
            <input
              type="date"
              aria-label="From Date"
              value={startDate}
              onChange={(e) => {
                setStartDate(e.target.value);
                if (e.target.value) setPeriod('custom');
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
                setEndDate(e.target.value);
                if (e.target.value) setPeriod('custom');
              }}
              className="w-full h-9 rounded-xl border border-slate-200 px-2.5 text-xs bg-white text-slate-800"
            />
          </div>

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
            <label className="block text-[11px] font-semibold text-slate-500 mb-1">Trend Grouping</label>
            <select
              aria-label="Trend Grouping"
              value={grouping}
              onChange={(e) => setGrouping(e.target.value)}
              className="w-full h-9 rounded-xl border border-slate-200 px-2.5 text-xs bg-white text-slate-800"
            >
              {GROUPING_OPTIONS.map((g) => (
                <option key={g.value} value={g.value}>{g.label}</option>
              ))}
            </select>
          </div>
        </div>
      </div>

      {/* Tab Navigation */}
      <div className="flex items-center gap-1.5 overflow-x-auto pb-1 border-b border-slate-200">
        {TABS.map((tab) => {
          const Icon = tab.icon;
          const active = activeTab === tab.id;
          const locked = tab.feature && !hasFeature(tab.feature);
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={cn(
                'flex items-center gap-2 px-3.5 py-2.5 text-xs font-semibold rounded-t-xl border-b-2 transition-all whitespace-nowrap',
                active
                  ? 'border-[#0F9D58] text-[#087540] bg-emerald-50/70'
                  : 'border-transparent text-slate-600 hover:text-slate-900 hover:bg-slate-50',
                locked && 'opacity-70'
              )}
            >
              <Icon className="w-4 h-4" />
              {tab.label}
              {locked && <Lock className="w-3 h-3 text-slate-400" />}
            </button>
          );
        })}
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
              {/* 18 Executive KPI Cards */}
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6 gap-3.5">
                {(overview?.kpis || []).map((kpi) => {
                  const prevTxt = formatPrevValue(kpi);
                  const isUp = kpi.trend === 'UP';
                  const isDown = kpi.trend === 'DOWN';
                  return (
                    <div
                      key={kpi.code}
                      onClick={() => kpi.drilldown_route && navigate(kpi.drilldown_route)}
                      role="button"
                      tabIndex={0}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' && kpi.drilldown_route) navigate(kpi.drilldown_route);
                      }}
                      className={cn(
                        'bg-white rounded-2xl border p-4 shadow-sm transition-all cursor-pointer group flex flex-col justify-between relative',
                        kpi.available
                          ? 'border-slate-200 hover:border-[#0F9D58]/60 hover:shadow-md'
                          : 'border-amber-200 bg-amber-50/30 hover:border-amber-300'
                      )}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <span className="text-[11px] font-bold uppercase tracking-wide text-slate-500 leading-tight">
                          {kpi.label}
                        </span>
                        <button
                          type="button"
                          aria-label={`${kpi.label} formula`}
                          title={kpi.formula}
                          onClick={(e) => {
                            e.stopPropagation();
                            setActiveTooltipKpi(activeTooltipKpi === kpi.code ? null : kpi.code);
                          }}
                          className="text-slate-400 hover:text-[#087540] shrink-0"
                        >
                          <Info className="w-3.5 h-3.5" />
                        </button>
                      </div>

                      {activeTooltipKpi === kpi.code && (
                        <div
                          onClick={(e) => e.stopPropagation()}
                          className="mt-2 p-2 rounded-lg bg-slate-900 text-white text-[11px] leading-relaxed shadow-lg"
                        >
                          {kpi.formula}
                        </div>
                      )}

                      <div className="my-2.5">
                        {kpi.available ? (
                          <div className="text-xl font-extrabold text-slate-900 tabular-nums tracking-tight">
                            {formatKpiValue(kpi)}
                          </div>
                        ) : (
                          <div className="space-y-1">
                            <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-bold bg-amber-100 text-amber-800 border border-amber-200">
                              Unavailable
                            </span>
                            <p className="text-[11px] text-amber-800 leading-snug">
                              {kpi.unavailable_reason}
                            </p>
                          </div>
                        )}
                      </div>

                      <div className="flex items-center justify-between gap-2 pt-2 border-t border-slate-100 text-[11px]">
                        {kpi.available && kpi.delta_pct !== null ? (
                          <span
                            className={cn(
                              'inline-flex items-center gap-0.5 font-bold tabular-nums',
                              isUp ? 'text-[#087540]' : isDown ? 'text-red-600' : 'text-slate-500'
                            )}
                          >
                            {isUp ? <ArrowUpRight className="w-3 h-3" /> : isDown ? <ArrowDownRight className="w-3 h-3" /> : <Minus className="w-3 h-3" />}
                            {kpi.delta_pct > 0 ? `+${kpi.delta_pct}%` : `${kpi.delta_pct}%`}
                          </span>
                        ) : (
                          <span className="text-slate-400 font-medium">{kpi.period_label}</span>
                        )}
                        {prevTxt && (
                          <span className="text-slate-400 truncate">Prev: {prevTxt}</span>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>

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
                        {overview.compliance_summary.valid_documents} valid,{' '}
                        <span className="font-semibold text-red-600">{overview.compliance_summary.expired_documents} expired</span>,{' '}
                        <span className="font-semibold text-amber-600">{overview.compliance_summary.expiring_in_30_days} expiring in 30d</span>, and{' '}
                        {overview.compliance_summary.missing_documents} missing mandatory records.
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
                            <th className="py-2 font-semibold">Customer</th>
                            <th className="py-2 font-semibold text-right">Trips</th>
                            <th className="py-2 font-semibold text-right">Revenue</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {financial.revenue_analytics.by_customer.slice(0, 10).map((r) => (
                            <tr key={r.customer}>
                              <td className="py-2 font-medium text-slate-900">{r.customer}</td>
                              <td className="py-2 text-right tabular-nums text-slate-600">{r.trips}</td>
                              <td className="py-2 text-right font-bold text-[#087540] tabular-nums">{formatINR(r.revenue)}</td>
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
                      {(financial.cashflow_analytics?.reconciliation || []).map((rc) => (
                        <span key={rc.status} className="px-2.5 py-1 rounded-lg bg-emerald-50 border border-emerald-200 text-xs font-semibold text-[#087540]">
                          {rc.status}: {rc.count} ({formatINR(rc.amount)})
                        </span>
                      ))}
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
                          <th className="py-2 font-semibold">Trip</th>
                          <th className="py-2 font-semibold">Route</th>
                          <th className="py-2 font-semibold">Vehicle</th>
                          <th className="py-2 font-semibold text-right">Revenue</th>
                          <th className="py-2 font-semibold text-right">Expenses</th>
                          <th className="py-2 font-semibold text-right">Net Loss</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {financial.profitability_analytics.loss_making_trips.map((t) => (
                          <tr key={t.trip_id}>
                            <td className="py-2 font-bold text-slate-900">{t.trip_code}</td>
                            <td className="py-2 text-slate-600">{t.route}</td>
                            <td className="py-2 text-slate-700">{t.vehicle || '—'}</td>
                            <td className="py-2 text-right tabular-nums">{formatINR(t.revenue)}</td>
                            <td className="py-2 text-right tabular-nums text-amber-700">{formatINR(t.expense)}</td>
                            <td className="py-2 text-right font-bold text-red-600 tabular-nums">{formatINR(t.profit)}</td>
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

              <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm">
                <div className="flex items-center justify-between gap-3 mb-3 flex-wrap">
                  <div>
                    <h3 className="text-sm font-bold text-slate-900">Vehicle Performance Matrix</h3>
                    <p className="text-xs text-slate-500">Click any vehicle row to open its full single-vehicle analytics drilldown</p>
                  </div>
                  <Badge variant="neutral">{fleetData?.fleet_size || 0} Vehicles</Badge>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-xs text-left">
                    <thead>
                      <tr className="border-b border-slate-200 text-slate-500">
                        <th className="py-2.5 font-semibold">Vehicle</th>
                        <th className="py-2.5 font-semibold">Status</th>
                        <th className="py-2.5 font-semibold text-right">Util %</th>
                        <th className="py-2.5 font-semibold text-right">Distance</th>
                        <th className="py-2.5 font-semibold text-right">Mileage</th>
                        <th className="py-2.5 font-semibold text-right">Maint. Cost</th>
                        <th className="py-2.5 font-semibold text-right">Downtime</th>
                        <th className="py-2.5 font-semibold text-right">Revenue</th>
                        <th className="py-2.5 font-semibold text-right">Net Profit</th>
                        <th className="py-2.5 font-semibold">Compliance</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {(fleetData?.vehicles || []).map((v) => (
                        <tr
                          key={v.vehicle_id}
                          onClick={() => openVehicleDrilldown(v)}
                          className="hover:bg-emerald-50/40 cursor-pointer transition-colors"
                        >
                          <td className="py-2.5 font-bold text-[#087540]">{v.registration_number}</td>
                          <td className="py-2.5">{v.status}</td>
                          <td className="py-2.5 text-right tabular-nums">{v.utilization_pct != null ? `${v.utilization_pct}%` : '—'}</td>
                          <td className="py-2.5 text-right tabular-nums">{v.total_distance_km} km</td>
                          <td className="py-2.5 text-right tabular-nums">{v.avg_mileage_kmpl != null ? `${v.avg_mileage_kmpl} km/L` : '—'}</td>
                          <td className="py-2.5 text-right tabular-nums">{formatINR(v.maintenance_cost)}</td>
                          <td className="py-2.5 text-right tabular-nums">{v.downtime_hours} h</td>
                          <td className="py-2.5 text-right tabular-nums">{formatINR(v.revenue)}</td>
                          <td className={cn('py-2.5 text-right font-bold tabular-nums', v.profit >= 0 ? 'text-[#087540]' : 'text-red-600')}>
                            {formatINR(v.profit)}
                          </td>
                          <td className="py-2.5">
                            <span className={cn(
                              'px-2 py-0.5 rounded-full text-[10px] font-bold',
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
                        <th className="py-2 font-semibold">Driver</th>
                        <th className="py-2 font-semibold text-right">Trips</th>
                        <th className="py-2 font-semibold text-right">Completion</th>
                        <th className="py-2 font-semibold text-right">OTD %</th>
                        <th className="py-2 font-semibold text-right">Distance</th>
                        <th className="py-2 font-semibold text-right">Mileage</th>
                        <th className="py-2 font-semibold text-right">Overspeed</th>
                        <th className="py-2 font-semibold">Compliance</th>
                        <th className="py-2 font-semibold text-right">Score</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {(driversData?.drivers || []).map((d) => (
                        <tr key={d.driver_id} className="hover:bg-slate-50">
                          <td className="py-2 font-semibold text-slate-900">{d.name}</td>
                          <td className="py-2 text-right tabular-nums">{d.completed_trips}/{d.total_trips}</td>
                          <td className="py-2 text-right tabular-nums">{d.completion_rate_pct != null ? `${d.completion_rate_pct}%` : '—'}</td>
                          <td className="py-2 text-right tabular-nums">{d.on_time_delivery_pct != null ? `${d.on_time_delivery_pct}%` : '—'}</td>
                          <td className="py-2 text-right tabular-nums">{d.distance_km} km</td>
                          <td className="py-2 text-right tabular-nums">{d.fuel_efficiency_kmpl != null ? `${d.fuel_efficiency_kmpl} km/L` : '—'}</td>
                          <td className="py-2 text-right tabular-nums text-slate-500">
                            {d.overspeeding_events != null ? d.overspeeding_events : 'Unavailable'}
                          </td>
                          <td className="py-2">{d.compliance_status}</td>
                          <td className="py-2 text-right font-extrabold text-[#087540] tabular-nums">
                            {d.score_available ? d.performance_score : 'N/A'}
                          </td>
                        </tr>
                      ))}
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
                  { label: 'Purchased Fuel', val: `${fuelData?.summary?.total_purchased_liters ?? 0} L`, sub: formatINR(fuelData?.summary?.total_fuel_cost) },
                  { label: 'Verified Avg Mileage', val: fuelData?.summary?.avg_mileage_kmpl != null ? `${fuelData.summary.avg_mileage_kmpl} km/L` : 'Unavailable', sub: 'Trip distance / liters' },
                  { label: 'GPS Tracked Distance', val: fuelData?.summary?.gps_available ? `${fuelData.summary.gps_distance_km} km` : 'No GPS pings', sub: `Trip Dist: ${fuelData?.summary?.trip_distance_km ?? 0} km` },
                  { label: 'GPS Quality', val: fuelData?.summary?.gps_data_quality || 'UNAVAILABLE', sub: `Coverage: ${fuelData?.summary?.telemetry_coverage_pct ?? 0}%` },
                  { label: 'Fuel Anomalies', val: fuelData?.summary?.fuel_anomaly_count ?? 0, sub: `Variance: ${fuelData?.summary?.total_variance_liters ?? 0} L` },
                  { label: 'Financial Exposure', val: formatINR(fuelData?.summary?.estimated_financial_exposure), sub: `${fuelData?.summary?.fuel_discrepancy_count ?? 0} discrepancies` },
                ].map((c) => (
                  <div key={c.label} className="bg-white rounded-2xl border border-slate-200 p-4 shadow-sm">
                    <div className="text-[11px] font-bold uppercase text-slate-500">{c.label}</div>
                    <div className="text-lg font-extrabold text-slate-900 mt-1 tabular-nums">{c.val}</div>
                    <div className="text-[11px] text-slate-500 mt-1">{c.sub}</div>
                  </div>
                ))}
              </div>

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
                          <th className="py-2 font-semibold">Vehicle</th>
                          <th className="py-2 font-semibold text-right">Fuel (L)</th>
                          <th className="py-2 font-semibold text-right">Fuel Cost</th>
                          <th className="py-2 font-semibold text-right">Trip Dist</th>
                          <th className="py-2 font-semibold text-right">GPS Dist</th>
                          <th className="py-2 font-semibold text-right">Actual km/L</th>
                          <th className="py-2 font-semibold text-right">GPS km/L</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {fuelData.by_vehicle.map((row) => (
                          <tr key={row.vehicle_id}>
                            <td className="py-2 font-bold text-slate-900">{row.registration_number}</td>
                            <td className="py-2 text-right tabular-nums">{row.purchased_liters}</td>
                            <td className="py-2 text-right tabular-nums">{formatINR(row.fuel_cost)}</td>
                            <td className="py-2 text-right tabular-nums">{row.trip_distance_km} km</td>
                            <td className="py-2 text-right tabular-nums">{row.gps_distance_km != null ? `${row.gps_distance_km} km` : '—'}</td>
                            <td className="py-2 text-right font-semibold text-[#087540] tabular-nums">
                              {row.actual_mileage_kmpl != null ? row.actual_mileage_kmpl : '—'}
                            </td>
                            <td className="py-2 text-right tabular-nums">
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
                    <p className="text-xs text-slate-500">Corridor completion rate, on-time reliability, deviations, and profitability</p>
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
                          <th className="py-2 font-semibold">Route Corridor</th>
                          <th className="py-2 font-semibold text-right">Trips</th>
                          <th className="py-2 font-semibold text-right">OTD %</th>
                          <th className="py-2 font-semibold text-right">Avg Dist</th>
                          <th className="py-2 font-semibold text-right">Deviations</th>
                          <th className="py-2 font-semibold text-right">Profit</th>
                          <th className="py-2 font-semibold">Geo Ready</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {routesData.routes.map((rt) => (
                          <tr key={rt.route}>
                            <td className="py-2 font-semibold text-slate-900">{rt.route}</td>
                            <td className="py-2 text-right tabular-nums">{rt.completed_trips}/{rt.total_trips}</td>
                            <td className="py-2 text-right tabular-nums">{rt.on_time_rate_pct != null ? `${rt.on_time_rate_pct}%` : '—'}</td>
                            <td className="py-2 text-right tabular-nums">{rt.avg_distance_km} km</td>
                            <td className="py-2 text-right tabular-nums">{rt.deviations}</td>
                            <td className={cn('py-2 text-right font-bold tabular-nums', rt.profit >= 0 ? 'text-[#087540]' : 'text-red-600')}>
                              {formatINR(rt.profit)}
                            </td>
                            <td className="py-2">
                              {rt.has_coordinates ? (
                                <span className="inline-flex items-center gap-1 text-[#087540] font-semibold">
                                  <MapPin className="w-3 h-3" /> Mapped
                                </span>
                              ) : (
                                <span className="text-slate-400">Text-only</span>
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
        <div className="space-y-6">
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
              <div className="grid grid-cols-2 md:grid-cols-5 gap-3.5">
                {[
                  { label: 'Maintenance Cost', val: formatINR(maintData?.summary?.total_maintenance_cost), sub: `Parts: ${formatINR(maintData?.summary?.parts_expenditure)}` },
                  { label: 'Total Downtime', val: `${maintData?.summary?.total_downtime_hours ?? 0} hrs`, sub: `${maintData?.summary?.unscheduled_breakdown_count ?? 0} breakdowns` },
                  { label: 'Overdue Services', val: maintData?.summary?.overdue_maintenance_count ?? 0, sub: `${maintData?.summary?.upcoming_maintenance_count ?? 0} upcoming` },
                  { label: 'Low-Stock Spares', val: maintData?.summary?.low_stock_parts_count ?? 0, sub: 'Below minimum level' },
                  { label: 'Expired Documents', val: complianceData?.summary?.expired_documents ?? 0, sub: `Expiring 30d: ${complianceData?.summary?.expiring_in_30_days ?? 0}` },
                ].map((c) => (
                  <div key={c.label} className="bg-white rounded-2xl border border-slate-200 p-4 shadow-sm">
                    <div className="text-[11px] font-bold uppercase text-slate-500">{c.label}</div>
                    <div className="text-lg font-extrabold text-slate-900 mt-1 tabular-nums">{c.val}</div>
                    <div className="text-[11px] text-slate-500 mt-1">{c.sub}</div>
                  </div>
                ))}
              </div>

              <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
                <MaintenanceCostTrendChart
                  data={maintData?.trends || []}
                  periodLabel={maintData?.period_label || periodLabel}
                />

                <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-4">
                  <h3 className="text-sm font-bold text-slate-900">Actionable Maintenance & Inventory Alerts</h3>
                  {(maintData?.overdue_schedules || []).length === 0 && (maintData?.low_stock_parts || []).length === 0 ? (
                    <p className="text-xs text-slate-500 py-8 text-center">No overdue service schedules or low-stock spare part alerts.</p>
                  ) : (
                    <div className="space-y-3">
                      {(maintData?.overdue_schedules || []).slice(0, 5).map((s) => (
                        <div key={s.id} className="p-2.5 rounded-xl bg-red-50 border border-red-200 text-xs flex justify-between">
                          <span className="font-bold text-red-900">{s.vehicle_reg} — {s.title}</span>
                          <span className="text-red-700 font-semibold">Overdue ({s.due_date || 'Km due'})</span>
                        </div>
                      ))}
                      {(maintData?.low_stock_parts || []).slice(0, 5).map((p) => (
                        <div key={p.id} className="p-2.5 rounded-xl bg-amber-50 border border-amber-200 text-xs flex justify-between">
                          <span className="font-bold text-amber-900">{p.name} ({p.sku || 'Spare'})</span>
                          <span className="text-amber-800 font-semibold">Qty {p.quantity} / Min {p.min_stock_level}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>

              {/* Compliance Tables */}
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
                <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm">
                  <div className="flex items-center justify-between mb-3">
                    <h3 className="text-sm font-bold text-slate-900">Vehicle Document Compliance</h3>
                    <span className="text-xs font-bold text-[#087540]">
                      {complianceData?.summary?.vehicle_compliance_pct != null ? `${complianceData.summary.vehicle_compliance_pct}% Compliant` : 'N/A'}
                    </span>
                  </div>
                  <div className="overflow-x-auto max-h-72">
                    <table className="w-full text-xs text-left">
                      <thead>
                        <tr className="border-b border-slate-200 text-slate-500">
                          <th className="py-2 font-semibold">Vehicle</th>
                          <th className="py-2 font-semibold text-right">Expired</th>
                          <th className="py-2 font-semibold text-right">Missing</th>
                          <th className="py-2 font-semibold">Status</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {(complianceData?.vehicle_compliance || []).map((vc) => (
                          <tr key={vc.vehicle_id}>
                            <td className="py-2 font-bold text-slate-900">{vc.registration_number}</td>
                            <td className="py-2 text-right font-semibold text-red-600 tabular-nums">{vc.expired_count}</td>
                            <td className="py-2 text-right font-semibold text-amber-600 tabular-nums">{vc.missing_count}</td>
                            <td className="py-2">{vc.status}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>

                <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm">
                  <div className="flex items-center justify-between mb-3">
                    <h3 className="text-sm font-bold text-slate-900">Driver License & KYC Compliance</h3>
                    <span className="text-xs font-bold text-[#087540]">
                      {complianceData?.summary?.driver_compliance_pct != null ? `${complianceData.summary.driver_compliance_pct}% Compliant` : 'N/A'}
                    </span>
                  </div>
                  <div className="overflow-x-auto max-h-72">
                    <table className="w-full text-xs text-left">
                      <thead>
                        <tr className="border-b border-slate-200 text-slate-500">
                          <th className="py-2 font-semibold">Driver</th>
                          <th className="py-2 font-semibold">Verification</th>
                          <th className="py-2 font-semibold">License Expiry</th>
                          <th className="py-2 font-semibold">Status</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {(complianceData?.driver_compliance || []).map((dc) => (
                          <tr key={dc.driver_id}>
                            <td className="py-2 font-bold text-slate-900">{dc.name}</td>
                            <td className="py-2">{dc.verification_status}</td>
                            <td className="py-2 tabular-nums">{dc.license_valid_until || 'Missing'}</td>
                            <td className="py-2">{dc.status}</td>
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
                <Tooltip />
                <Bar dataKey="distance_km" name="Distance (km)" fill="#0F9D58" radius={[4, 4, 0, 0]} />
              </BarChart>
            </AnalyticsChartCard>
          </div>
        ) : null}
      </Modal>
    </div>
  );
}
