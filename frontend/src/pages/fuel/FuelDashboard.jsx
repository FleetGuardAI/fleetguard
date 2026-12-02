import React, { useState, useEffect, useMemo, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Plus, Fuel, AlertTriangle, TrendingUp, Compass,
  Download, Activity, Gauge, Droplets, IndianRupee,
  Truck, BarChart3, ShieldAlert, Clock, Eye, Search
} from 'lucide-react';
import {
  getFuelDashboardKPIs,
  getFuelTransactions,
  getFuelVehicles,
  getFuelAnalytics,
  getFuelAlerts,
  getFuelTelemetry,
  acknowledgeTheftAlert,
  resolveTheftAlert,
  getFuelLogs
} from '@/api/fuelApi';
import { getVehicles } from '@/api/vehicleApi';
import { Table } from '@/components/ui/Table';
import { Button } from '@/components/ui/Button';
import { Card, CardHeader, CardTitle } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { SearchBox } from '@/components/shared/SearchBox';
import { Pagination } from '@/components/ui/Pagination';
import { SkeletonTable, Skeleton } from '@/components/ui/Skeleton';
import { Loader } from '@/components/ui/Loader';
import { ErrorState } from '@/components/shared/ErrorState';
import { EmptyState } from '@/components/shared/EmptyState';
import { useToast } from '@/components/ui/Toast';
import { usePagination } from '@/hooks/usePagination';
import FuelChart from '@/components/dashboard/FuelChart';
import AddFuelSensorModal from './components/AddFuelSensorModal';
import AddFuelEntryModal from './components/AddFuelEntryModal';
import ResolveAlertModal from './components/ResolveAlertModal';
import { cn } from '@/utils/cn';

// ─── Period Filters ────────────────────────────────────────────────
const PERIOD_OPTIONS = [
  { key: 'today', label: 'Today' },
  { key: '7d', label: '7 Days' },
  { key: '30d', label: '30 Days' },
  { key: 'this_month', label: 'This Month' },
  { key: 'last_month', label: 'Last Month' },
];

// ─── Tab Definitions ───────────────────────────────────────────────
const TABS = [
  { key: 'overview', label: 'Overview & Analytics', icon: BarChart3 },
  { key: 'vehicles', label: 'Vehicle Fuel Performance', icon: Truck },
  { key: 'transactions', label: 'Fuel Transactions', icon: Fuel },
  { key: 'alerts', label: 'Theft & Anomaly Alerts', icon: ShieldAlert },
];

// ─── Helpers ───────────────────────────────────────────────────────
const formatINR = (value) => {
  if (value == null || isNaN(value)) return '₹0';
  return `₹${Number(value).toLocaleString('en-IN', { maximumFractionDigits: 0 })}`;
};

const formatNumber = (value, decimals = 1) => {
  if (value == null || isNaN(value)) return '0';
  return Number(value).toLocaleString('en-IN', { maximumFractionDigits: decimals });
};

const originBadge = (type) => {
  const map = {
    DRIVER_EXPENSE: { label: 'Driver Expense', variant: 'info' },
    MANUAL_ENTRY: { label: 'Manual Entry', variant: 'default' },
    GPS_FUEL_SENSOR: { label: 'Sensor', variant: 'success' },
  };
  const cfg = map[type] || { label: type || 'Unknown', variant: 'default' };
  return <Badge variant={cfg.variant}>{cfg.label}</Badge>;
};

const alertStatusBadge = (status) => {
  const map = {
    NEW: { label: 'New', variant: 'danger' },
    ACKNOWLEDGED: { label: 'Acknowledged', variant: 'warning' },
    RESOLVED: { label: 'Resolved', variant: 'success' },
  };
  const cfg = map[status] || { label: status || 'New', variant: 'danger' };
  return <Badge variant={cfg.variant}>{cfg.label}</Badge>;
};

// ─── KPI Card ──────────────────────────────────────────────────────
function KPICard({ icon: Icon, label, value, subtitle, color = 'emerald', loading }) {
  const colorMap = {
    emerald: 'bg-emerald-50 text-emerald-600 border-emerald-100',
    blue: 'bg-blue-50 text-blue-600 border-blue-100',
    amber: 'bg-amber-50 text-amber-600 border-amber-100',
    rose: 'bg-rose-50 text-rose-600 border-rose-100',
    violet: 'bg-violet-50 text-violet-600 border-violet-100',
    slate: 'bg-slate-50 text-slate-600 border-slate-100',
    cyan: 'bg-cyan-50 text-cyan-600 border-cyan-100',
    orange: 'bg-orange-50 text-orange-600 border-orange-100',
  };
  const colorClasses = colorMap[color] || colorMap.emerald;

  if (loading) {
    return (
      <Card className="p-4">
        <div className="flex items-center gap-3">
          <Skeleton className="h-10 w-10 rounded-xl" />
          <div className="flex-1 space-y-2">
            <Skeleton className="h-3 w-20" />
            <Skeleton className="h-6 w-28" />
          </div>
        </div>
      </Card>
    );
  }

  return (
    <Card className="p-4 hover:shadow-md transition-shadow">
      <div className="flex items-center gap-3">
        <div className={cn('h-10 w-10 rounded-xl flex items-center justify-center border', colorClasses)}>
          <Icon className="h-5 w-5" />
        </div>
        <div className="flex-1 min-w-0">
          <p className="text-xs text-content-secondary font-medium truncate">{label}</p>
          <p className="text-lg font-bold text-content leading-tight">{value}</p>
          {subtitle && <p className="text-[10px] text-content-secondary mt-0.5">{subtitle}</p>}
        </div>
      </div>
    </Card>
  );
}

// ─── Fuel Level Bar ────────────────────────────────────────────────
function FuelLevelBar({ percent }) {
  const pct = Math.max(0, Math.min(100, Number(percent) || 0));
  const color = pct < 20 ? 'bg-rose-500' : pct < 40 ? 'bg-amber-500' : 'bg-emerald-500';
  return (
    <div className="flex items-center gap-2">
      <div className="w-20 h-2 bg-surface-secondary rounded-full overflow-hidden">
        <div className={cn('h-full rounded-full transition-all', color)} style={{ width: `${pct}%` }} />
      </div>
      <span className="text-xs font-mono text-content-secondary">{pct.toFixed(0)}%</span>
    </div>
  );
}

// ═══════════════════════════════════════════════════════════════════
// MAIN DASHBOARD
// ═══════════════════════════════════════════════════════════════════
export default function FuelDashboard() {
  const navigate = useNavigate();
  const { success, error: toastError } = useToast();

  // ── Global State ─────────────────────────────────────────────────
  const [period, setPeriod] = useState('30d');
  const [activeTab, setActiveTab] = useState('overview');

  // ── KPI State ────────────────────────────────────────────────────
  const [kpis, setKpis] = useState(null);
  const [loadingKpis, setLoadingKpis] = useState(true);

  // ── Overview / Analytics ─────────────────────────────────────────
  const [analytics, setAnalytics] = useState(null);
  const [loadingAnalytics, setLoadingAnalytics] = useState(false);

  // ── Vehicles ─────────────────────────────────────────────────────
  const [fuelVehicles, setFuelVehicles] = useState([]);
  const [allVehicles, setAllVehicles] = useState([]);
  const [loadingVehicles, setLoadingVehicles] = useState(false);
  const [vehicleSearch, setVehicleSearch] = useState('');

  // ── Transactions ─────────────────────────────────────────────────
  const [transactions, setTransactions] = useState([]);
  const [loadingTxn, setLoadingTxn] = useState(false);
  const [txnSearch, setTxnSearch] = useState('');

  // ── Alerts ───────────────────────────────────────────────────────
  const [alerts, setAlerts] = useState([]);
  const [loadingAlerts, setLoadingAlerts] = useState(false);

  // ── Telemetry (Overview tab) ─────────────────────────────────────
  const [selectedVehicleId, setSelectedVehicleId] = useState('');
  const [telemetry, setTelemetry] = useState([]);
  const [loadingTelemetry, setLoadingTelemetry] = useState(false);

  // ── Modals ───────────────────────────────────────────────────────
  const [showSensorModal, setShowSensorModal] = useState(false);
  const [showEntryModal, setShowEntryModal] = useState(false);
  const [resolveAlertTarget, setResolveAlertTarget] = useState(null);

  // ── Pagination ───────────────────────────────────────────────────
  const txnPagination = usePagination({ totalItems: transactions.length, initialPageSize: 10 });
  const vehiclePagination = usePagination({ totalItems: fuelVehicles.length, initialPageSize: 10 });
  const alertPagination = usePagination({ totalItems: alerts.length, initialPageSize: 10 });

  // ── Data Loaders ─────────────────────────────────────────────────
  const loadKPIs = useCallback(async () => {
    setLoadingKpis(true);
    try {
      const data = await getFuelDashboardKPIs(period);
      setKpis(data);
    } catch (e) {
      console.error('KPI load failed:', e);
    } finally {
      setLoadingKpis(false);
    }
  }, [period]);

  const loadAnalytics = useCallback(async () => {
    setLoadingAnalytics(true);
    try {
      const days = period === 'today' ? 1 : period === '7d' ? 7 : 30;
      const data = await getFuelAnalytics(days);
      setAnalytics(data);
    } catch (e) {
      console.error('Analytics load failed:', e);
    } finally {
      setLoadingAnalytics(false);
    }
  }, [period]);

  const loadVehicles = useCallback(async () => {
    setLoadingVehicles(true);
    try {
      const [fvData, avData] = await Promise.all([
        getFuelVehicles(),
        getVehicles()
      ]);
      setFuelVehicles(Array.isArray(fvData) ? fvData : []);
      setAllVehicles(Array.isArray(avData) ? avData : []);
      if (avData?.length > 0 && !selectedVehicleId) {
        setSelectedVehicleId(String(avData[0].id));
      }
    } catch (e) {
      console.error('Vehicles load failed:', e);
    } finally {
      setLoadingVehicles(false);
    }
  }, []);

  const loadTransactions = useCallback(async () => {
    setLoadingTxn(true);
    try {
      const data = await getFuelTransactions(txnSearch ? { search: txnSearch } : {});
      setTransactions(Array.isArray(data) ? data : []);
    } catch (e) {
      console.error('Transactions load failed:', e);
      toastError('Load Error', 'Failed to fetch fuel transactions.');
    } finally {
      setLoadingTxn(false);
    }
  }, [txnSearch]);

  const loadAlerts = useCallback(async () => {
    setLoadingAlerts(true);
    try {
      const data = await getFuelAlerts();
      setAlerts(Array.isArray(data) ? data : []);
    } catch (e) {
      console.error('Alerts load failed:', e);
    } finally {
      setLoadingAlerts(false);
    }
  }, []);

  const loadTelemetry = useCallback(async () => {
    if (!selectedVehicleId) return;
    setLoadingTelemetry(true);
    try {
      const data = await getFuelTelemetry(selectedVehicleId);
      setTelemetry(Array.isArray(data) ? data : []);
    } catch (e) {
      console.error('Telemetry load failed:', e);
    } finally {
      setLoadingTelemetry(false);
    }
  }, [selectedVehicleId]);

  // ── Effects ──────────────────────────────────────────────────────
  useEffect(() => { loadKPIs(); }, [loadKPIs]);
  useEffect(() => { loadVehicles(); }, [loadVehicles]);

  useEffect(() => {
    if (activeTab === 'overview') { loadAnalytics(); loadTelemetry(); }
    if (activeTab === 'transactions') loadTransactions();
    if (activeTab === 'alerts') loadAlerts();
  }, [activeTab, period]);

  useEffect(() => {
    if (activeTab === 'overview' && selectedVehicleId) loadTelemetry();
  }, [selectedVehicleId]);

  useEffect(() => {
    if (activeTab === 'transactions') loadTransactions();
  }, [txnSearch]);

  // ── Vehicle lookup ───────────────────────────────────────────────
  const vehicleMap = useMemo(() => {
    const map = new Map();
    allVehicles.forEach((v) => {
      const label = v.license_plate || v.registration_number || (v.make ? `${v.make} (${v.id})` : `Vehicle #${v.id}`);
      map.set(v.id, label);
      map.set(String(v.id), label);
    });
    return map;
  }, [allVehicles]);

  const selectedVehicle = useMemo(
    () => allVehicles.find((v) => String(v.id) === String(selectedVehicleId)),
    [allVehicles, selectedVehicleId]
  );

  // ── Filtered vehicles ────────────────────────────────────────────
  const filteredVehicles = useMemo(() => {
    if (!vehicleSearch) return fuelVehicles;
    const q = vehicleSearch.toLowerCase();
    return fuelVehicles.filter(v =>
      (v.license_plate || '').toLowerCase().includes(q) ||
      (v.registration_number || '').toLowerCase().includes(q) ||
      (v.make || '').toLowerCase().includes(q)
    );
  }, [fuelVehicles, vehicleSearch]);

  // ── CSV Export ───────────────────────────────────────────────────
  const handleExportCSV = () => {
    const token =
      localStorage.getItem('fleetguard_token') ||
      sessionStorage.getItem('fleetguard_token') ||
      localStorage.getItem('auth_token') ||
      localStorage.getItem('token');
    const baseUrl = import.meta.env.VITE_API_URL || '';
    const url = `${baseUrl}/api/fuel/reports/export?period=${period}`;
    const a = document.createElement('a');
    a.href = url;
    a.download = 'fuel_report.csv';
    // For auth-protected download, fetch with token
    fetch(url, { headers: { Authorization: `Bearer ${token}` } })
      .then(res => res.blob())
      .then(blob => {
        const blobUrl = URL.createObjectURL(blob);
        a.href = blobUrl;
        a.click();
        URL.revokeObjectURL(blobUrl);
        success('Export', 'Fuel report downloaded.');
      })
      .catch(() => toastError('Export Failed', 'Could not download fuel report.'));
  };

  // ── Alert Actions ────────────────────────────────────────────────
  const handleAlertAction = (alert) => {
    setResolveAlertTarget(alert);
  };

  const onAlertResolved = async () => {
    setResolveAlertTarget(null);
    await loadAlerts();
    await loadKPIs();
    success('Alert Updated', 'Fuel alert status updated successfully.');
  };

  // ── Refresh callbacks after modal actions ────────────────────────
  const onEntryCreated = async () => {
    setShowEntryModal(false);
    await Promise.all([loadKPIs(), loadTransactions()]);
    success('Fuel Entry', 'Fuel transaction recorded successfully.');
  };

  const onSensorCreated = async () => {
    setShowSensorModal(false);
    await loadKPIs();
    success('Sensor Registered', 'Fuel sensor connected successfully.');
  };

  // ── KPI Cards Data ──────────────────────────────────────────────
  const kpiCards = [
    { icon: IndianRupee, label: 'Total Fuel Expenditure', value: formatINR(kpis?.total_expenditure), color: 'emerald' },
    { icon: Droplets, label: 'Total Liters Consumed', value: `${formatNumber(kpis?.total_liters)} L`, color: 'blue' },
    { icon: Gauge, label: 'Avg Price per Liter', value: formatINR(kpis?.avg_price_per_liter), subtitle: 'fleet average', color: 'violet' },
    { icon: TrendingUp, label: 'Avg Mileage (km/L)', value: formatNumber(kpis?.avg_km_per_liter), color: 'cyan' },
    { icon: Activity, label: 'Active Sensors', value: formatNumber(kpis?.active_sensors, 0), color: 'emerald' },
    { icon: AlertTriangle, label: 'Theft Alerts', value: formatNumber(kpis?.theft_alert_count, 0), color: 'rose' },
    { icon: Clock, label: 'Pending Expenses', value: formatNumber(kpis?.pending_fuel_expenses, 0), color: 'amber' },
    { icon: Fuel, label: 'Today Consumption', value: `${formatNumber(kpis?.today_liters)} L`, color: 'orange' },
  ];

  // ═════════════════════════════════════════════════════════════════
  // TRANSACTION COLUMNS
  // ═════════════════════════════════════════════════════════════════
  const txnColumns = [
    {
      key: 'vehicle',
      label: 'Vehicle',
      render: (item) => (
        <span className="font-mono text-xs font-semibold text-content">
          {item.vehicle_plate || vehicleMap.get(item.vehicle_id) || `Vehicle #${item.vehicle_id}`}
        </span>
      )
    },
    {
      key: 'timestamp',
      label: 'Date',
      sortable: true,
      render: (item) => (
        <span className="text-xs text-content-secondary">
          {item.timestamp ? new Date(item.timestamp).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' }) : 'N/A'}
        </span>
      )
    },
    {
      key: 'fuel_type',
      label: 'Fuel Type',
      render: (item) => <span className="text-xs font-medium">{item.fuel_type || 'Diesel'}</span>
    },
    {
      key: 'amount_liters',
      label: 'Volume (L)',
      sortable: true,
      render: (item) => <span className="font-mono text-xs">{item.amount_liters != null ? `${formatNumber(item.amount_liters)} L` : 'N/A'}</span>
    },
    {
      key: 'total_cost',
      label: 'Amount',
      sortable: true,
      render: (item) => <span className="font-mono text-xs font-semibold">{formatINR(item.total_cost)}</span>
    },
    {
      key: 'origin_type',
      label: 'Source',
      render: (item) => originBadge(item.origin_type)
    },
    {
      key: 'station',
      label: 'Station',
      render: (item) => <span className="text-xs text-content-secondary">{item.station || '—'}</span>
    },
    {
      key: 'driver',
      label: 'Driver',
      render: (item) => <span className="text-xs text-content-secondary">{item.driver_name || '—'}</span>
    },
  ];

  // ═════════════════════════════════════════════════════════════════
  // VEHICLE COLUMNS
  // ═════════════════════════════════════════════════════════════════
  const vehicleColumns = [
    {
      key: 'plate',
      label: 'Vehicle',
      render: (item) => (
        <span className="font-mono text-xs font-semibold text-content">
          {item.license_plate || item.registration_number || `Vehicle #${item.vehicle_id || item.id}`}
        </span>
      )
    },
    {
      key: 'fuel_level',
      label: 'Tank Level',
      render: (item) => <FuelLevelBar percent={item.fuel_level_percent} />
    },
    {
      key: 'sensor_status',
      label: 'Sensor Status',
      render: (item) => (
        <Badge variant={item.sensor_status === 'ONLINE' ? 'success' : item.sensor_status === 'NO_SENSOR' ? 'default' : 'warning'}>
          {item.sensor_status || 'No Sensor'}
        </Badge>
      )
    },
    {
      key: 'last_refuel',
      label: 'Last Refuel',
      render: (item) => (
        <span className="text-xs text-content-secondary">
          {item.last_refuel_at ? new Date(item.last_refuel_at).toLocaleDateString('en-IN') : '—'}
        </span>
      )
    },
    {
      key: 'avg_mileage',
      label: 'Avg km/L',
      render: (item) => <span className="font-mono text-xs">{item.avg_km_per_liter ? formatNumber(item.avg_km_per_liter) : '—'}</span>
    },
    {
      key: 'total_consumed',
      label: 'Total Consumed',
      render: (item) => <span className="font-mono text-xs">{item.total_liters ? `${formatNumber(item.total_liters)} L` : '—'}</span>
    },
  ];

  // ═════════════════════════════════════════════════════════════════
  // ALERT COLUMNS
  // ═════════════════════════════════════════════════════════════════
  const alertColumns = [
    {
      key: 'vehicle',
      label: 'Vehicle',
      render: (item) => {
        const plate = item.truck_plate || vehicleMap.get(item.truck_id) || `Vehicle #${item.truck_id}`;
        return <span className="font-mono text-xs font-semibold text-rose-600">{plate}</span>;
      }
    },
    {
      key: 'timestamp',
      label: 'Alert Time',
      render: (item) => (
        <span className="text-xs text-content-secondary">
          {item.timestamp ? new Date(item.timestamp).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' }) : 'N/A'}
        </span>
      )
    },
    {
      key: 'fuel_drop_liters',
      label: 'Theft Volume',
      render: (item) => (
        <span className="font-bold text-rose-600">
          {item.fuel_drop_liters != null ? `-${formatNumber(item.fuel_drop_liters)} L` : 'N/A'}
        </span>
      )
    },
    {
      key: 'sensor_range',
      label: 'Level Change',
      render: (item) => (
        <span className="text-xs text-content-secondary">
          {item.filtered_level_before ?? 'N/A'}L → {item.filtered_level_after ?? 'N/A'}L
        </span>
      )
    },
    {
      key: 'location',
      label: 'Location',
      render: (item) => (
        <span className="text-xs text-content-secondary flex items-center gap-1">
          <Compass className="h-3 w-3" />
          {item.latitude && item.longitude ? `${Number(item.latitude).toFixed(4)}, ${Number(item.longitude).toFixed(4)}` : '—'}
        </span>
      )
    },
    {
      key: 'alert_status',
      label: 'Status',
      render: (item) => alertStatusBadge(item.alert_status || 'NEW')
    },
    {
      key: 'actions',
      label: '',
      render: (item) => (
        <Button
          variant="ghost"
          size="sm"
          icon={<Eye className="h-3 w-3" />}
          onClick={() => handleAlertAction(item)}
        >
          Manage
        </Button>
      )
    },
  ];

  // ═════════════════════════════════════════════════════════════════
  // RENDER
  // ═════════════════════════════════════════════════════════════════
  return (
    <div className="space-y-6">
      {/* ── Header ──────────────────────────────────────────────── */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-content flex items-center gap-2">
            <Fuel className="h-6 w-6 text-emerald-600" />
            Fuel Intelligence
          </h1>
          <p className="text-sm text-content-secondary mt-0.5">
            Fleet fuel monitoring, expense tracking, sensor telemetry & theft detection.
          </p>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <Button
            variant="outline"
            size="sm"
            icon={<Download className="h-4 w-4" />}
            onClick={handleExportCSV}
          >
            Export CSV
          </Button>
          <Button
            variant="outline"
            size="sm"
            icon={<Activity className="h-4 w-4" />}
            onClick={() => setShowSensorModal(true)}
          >
            Add Sensor
          </Button>
          <Button
            variant="primary"
            size="sm"
            icon={<Plus className="h-4 w-4" />}
            onClick={() => setShowEntryModal(true)}
          >
            Add Fuel Entry
          </Button>
        </div>
      </div>

      {/* ── Period Filters ──────────────────────────────────────── */}
      <div className="flex items-center gap-1 overflow-x-auto pb-1">
        {PERIOD_OPTIONS.map((opt) => (
          <button
            key={opt.key}
            onClick={() => setPeriod(opt.key)}
            className={cn(
              'px-3 py-1.5 text-xs font-semibold rounded-lg transition-all whitespace-nowrap',
              period === opt.key
                ? 'bg-emerald-600 text-white shadow-sm'
                : 'bg-surface-secondary text-content-secondary hover:text-content hover:bg-surface-secondary/80'
            )}
          >
            {opt.label}
          </button>
        ))}
      </div>

      {/* ── KPI Cards Grid ──────────────────────────────────────── */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        {kpiCards.map((card) => (
          <KPICard key={card.label} {...card} loading={loadingKpis} />
        ))}
      </div>

      {/* ── Tab Navigation ──────────────────────────────────────── */}
      <div className="flex border-b border-border gap-1 overflow-x-auto pb-px">
        {TABS.map(({ key, label, icon: TabIcon }) => (
          <button
            key={key}
            onClick={() => setActiveTab(key)}
            className={cn(
              'flex items-center gap-1.5 px-4 py-2.5 text-sm font-semibold border-b-2 transition-all whitespace-nowrap',
              activeTab === key
                ? 'border-emerald-600 text-emerald-600'
                : 'border-transparent text-content-secondary hover:text-content'
            )}
          >
            <TabIcon className="h-4 w-4" />
            {label}
          </button>
        ))}
      </div>

      {/* ═══════════════════════════════════════════════════════════
          TAB: Overview & Analytics
         ═══════════════════════════════════════════════════════════ */}
      {activeTab === 'overview' && (
        <div className="space-y-6">
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            {/* ── Telemetry Chart ──────────────────────────── */}
            <Card className="lg:col-span-2 space-y-4">
              <CardHeader className="flex flex-col sm:flex-row justify-between items-start sm:items-center p-0 gap-4">
                <CardTitle className="text-base flex items-center gap-2">
                  <TrendingUp className="h-4 w-4 text-emerald-600" />
                  Fuel Level Telemetry (Liters)
                </CardTitle>
                <div className="w-full sm:max-w-xs">
                  <select
                    value={selectedVehicleId}
                    onChange={(e) => setSelectedVehicleId(e.target.value)}
                    aria-label="Select vehicle for fuel telemetry"
                    className="w-full h-9 px-3 border border-border bg-surface text-content text-sm rounded-lg focus:outline-none focus:ring-2 focus:ring-emerald-500/20 focus:border-emerald-500"
                  >
                    {allVehicles.length === 0 ? (
                      <option value="">No vehicles available</option>
                    ) : (
                      allVehicles.map(v => (
                        <option key={v.id} value={v.id}>
                          {v.license_plate || v.registration_number || `Vehicle #${v.id}`}{v.make ? ` — ${v.make}` : ''}
                        </option>
                      ))
                    )}
                  </select>
                </div>
              </CardHeader>
              {loadingTelemetry ? (
                <div className="h-72 bg-surface-secondary rounded-xl flex items-center justify-center">
                  <Loader size="md" />
                </div>
              ) : telemetry.length === 0 ? (
                <div className="h-72 border border-dashed rounded-xl flex items-center justify-center text-content-secondary text-sm">
                  Select a vehicle to display live sensor telemetry.
                </div>
              ) : (
                <div className="h-72">
                  <FuelChart
                    data={telemetry}
                    truckPlate={
                      selectedVehicle
                        ? (selectedVehicle.license_plate || selectedVehicle.registration_number || `Vehicle #${selectedVehicle.id}`)
                        : 'Selected Vehicle'
                    }
                  />
                </div>
              )}
            </Card>

            {/* ── Theft Detection Summary ─────────────────── */}
            <Card className="lg:col-span-1 space-y-4">
              <CardHeader className="p-0">
                <CardTitle className="text-base flex items-center gap-2 text-rose-600">
                  <AlertTriangle className="h-4 w-4" />
                  Theft Detection
                </CardTitle>
              </CardHeader>
              <div className="p-3 bg-rose-50/50 border border-rose-100 rounded-xl">
                <p className="text-xs text-rose-900 font-medium">EMA Siphon Telemetry:</p>
                <p className="text-xs text-slate-600 mt-1 leading-relaxed">
                  Sudden drops exceeding 15L at 0 km/h velocity trigger instant owner alerts.
                </p>
              </div>
              <div className="space-y-2">
                {loadingAlerts ? (
                  <div className="py-4"><Loader size="sm" /></div>
                ) : alerts.length === 0 ? (
                  <p className="text-xs text-content-secondary py-2">No active theft alerts flagged.</p>
                ) : (
                  alerts.slice(0, 4).map((item) => {
                    const plate = item.truck_plate || vehicleMap.get(item.truck_id) || `Vehicle #${item.truck_id}`;
                    const alertDate = item.timestamp ? new Date(item.timestamp).toLocaleString('en-IN') : 'N/A';
                    return (
                      <div key={item.id} className="p-3 bg-surface border border-border rounded-xl flex flex-col gap-1 hover:border-rose-300 transition-colors cursor-pointer" onClick={() => handleAlertAction(item)}>
                        <div className="flex justify-between items-center text-xs">
                          <span className="font-semibold text-content">{plate}</span>
                          <span className="font-bold text-rose-600">
                            -{item.fuel_drop_liters != null ? `${item.fuel_drop_liters} L` : '0 L'}
                          </span>
                        </div>
                        <p className="text-[10px] text-content-secondary">{alertDate}</p>
                        <div className="flex items-center justify-between">
                          <span className="text-[10px] text-rose-700 bg-rose-50 px-2 py-0.5 rounded">
                            {item.fuel_drop_liters > 25 ? 'Suspected Siphonage' : 'Anomalous Drop'}
                          </span>
                          {alertStatusBadge(item.alert_status || 'NEW')}
                        </div>
                      </div>
                    );
                  })
                )}
                {alerts.length > 4 && (
                  <button
                    onClick={() => setActiveTab('alerts')}
                    className="w-full text-center text-xs text-emerald-600 hover:text-emerald-700 font-medium py-1"
                  >
                    View all {alerts.length} alerts →
                  </button>
                )}
              </div>
            </Card>
          </div>

          {/* ── Analytics Charts ───────────────────────────── */}
          {loadingAnalytics ? (
            <Card className="p-8"><Loader size="md" text="Loading analytics..." /></Card>
          ) : analytics ? (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
              {/* Consumption Trend */}
              <Card className="space-y-3">
                <CardHeader className="p-0">
                  <CardTitle className="text-sm flex items-center gap-2">
                    <BarChart3 className="h-4 w-4 text-emerald-600" />
                    Consumption Trend
                  </CardTitle>
                </CardHeader>
                {analytics.consumption_trend?.length > 0 ? (
                  <div className="space-y-2">
                    {analytics.consumption_trend.slice(0, 7).map((entry, i) => (
                      <div key={i} className="flex items-center gap-3 text-xs">
                        <span className="w-20 text-content-secondary font-mono">{entry.date || entry.period}</span>
                        <div className="flex-1 h-2 bg-surface-secondary rounded-full overflow-hidden">
                          <div
                            className="h-full bg-emerald-500 rounded-full"
                            style={{ width: `${Math.min(100, (entry.liters / (analytics.consumption_trend.reduce((max, e) => Math.max(max, e.liters || 0), 1) || 1)) * 100)}%` }}
                          />
                        </div>
                        <span className="w-16 text-right font-mono font-medium">{formatNumber(entry.liters)} L</span>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="text-xs text-content-secondary">No consumption data available.</p>
                )}
              </Card>

              {/* Vehicle Efficiency Ranking */}
              <Card className="space-y-3">
                <CardHeader className="p-0">
                  <CardTitle className="text-sm flex items-center gap-2">
                    <Gauge className="h-4 w-4 text-emerald-600" />
                    Vehicle Efficiency Ranking
                  </CardTitle>
                </CardHeader>
                {analytics.vehicle_rankings?.length > 0 ? (
                  <div className="space-y-2">
                    {analytics.vehicle_rankings.slice(0, 8).map((v, i) => (
                      <div key={i} className="flex items-center justify-between gap-3 text-xs p-2 rounded-lg hover:bg-surface-secondary/50">
                        <div className="flex items-center gap-2">
                          <span className="w-5 h-5 rounded-full bg-emerald-100 text-emerald-700 flex items-center justify-center text-[10px] font-bold">
                            {i + 1}
                          </span>
                          <span className="font-mono font-semibold">{v.license_plate || v.plate || `Vehicle #${v.vehicle_id}`}</span>
                        </div>
                        <span className="font-mono font-medium text-emerald-600">{formatNumber(v.km_per_liter)} km/L</span>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="text-xs text-content-secondary">No ranking data available yet.</p>
                )}
              </Card>
            </div>
          ) : null}
        </div>
      )}

      {/* ═══════════════════════════════════════════════════════════
          TAB: Vehicle Fuel Performance
         ═══════════════════════════════════════════════════════════ */}
      {activeTab === 'vehicles' && (
        <div className="space-y-4">
          <Card className="p-4 flex items-center justify-between">
            <SearchBox
              value={vehicleSearch}
              onChange={setVehicleSearch}
              placeholder="Search vehicles..."
              className="w-full md:max-w-xs"
            />
          </Card>

          <Card padding="none" className="overflow-hidden">
            {loadingVehicles ? (
              <div className="p-6"><SkeletonTable rows={5} cols={6} /></div>
            ) : filteredVehicles.length === 0 ? (
              <EmptyState
                title="No Vehicle Fuel Data"
                description="Vehicle fuel status will appear once fuel transactions or sensors are registered."
              />
            ) : (
              <>
                <Table
                  columns={vehicleColumns}
                  data={filteredVehicles.slice(vehiclePagination.startIndex, vehiclePagination.endIndex)}
                  keyExtractor={(item) => item.vehicle_id || item.id}
                />
                {filteredVehicles.length > vehiclePagination.pageSize && (
                  <div className="border-t border-border px-6">
                    <Pagination
                      page={vehiclePagination.page}
                      totalPages={vehiclePagination.totalPages}
                      pageSize={vehiclePagination.pageSize}
                      totalItems={filteredVehicles.length}
                      onPageChange={vehiclePagination.goToPage}
                      onPageSizeChange={vehiclePagination.changePageSize}
                    />
                  </div>
                )}
              </>
            )}
          </Card>
        </div>
      )}

      {/* ═══════════════════════════════════════════════════════════
          TAB: Fuel Transactions History
         ═══════════════════════════════════════════════════════════ */}
      {activeTab === 'transactions' && (
        <div className="space-y-4">
          <Card className="p-4 flex items-center justify-between">
            <SearchBox
              value={txnSearch}
              onChange={setTxnSearch}
              placeholder="Search station, vehicle plate, driver..."
              className="w-full md:max-w-xs"
            />
          </Card>

          <Card padding="none" className="overflow-hidden">
            {loadingTxn ? (
              <div className="p-6"><SkeletonTable rows={5} cols={8} /></div>
            ) : transactions.length === 0 ? (
              <EmptyState
                title="No Fuel Transactions"
                description="Record your first fuel transaction to start tracking fleet fuel consumption."
                actionLabel="Add Fuel Entry"
                onAction={() => setShowEntryModal(true)}
              />
            ) : (
              <>
                <Table
                  columns={txnColumns}
                  data={transactions.slice(txnPagination.startIndex, txnPagination.endIndex)}
                  keyExtractor={(item) => item.id}
                />
                <div className="border-t border-border px-6">
                  <Pagination
                    page={txnPagination.page}
                    totalPages={txnPagination.totalPages}
                    pageSize={txnPagination.pageSize}
                    totalItems={transactions.length}
                    onPageChange={txnPagination.goToPage}
                    onPageSizeChange={txnPagination.changePageSize}
                  />
                </div>
              </>
            )}
          </Card>
        </div>
      )}

      {/* ═══════════════════════════════════════════════════════════
          TAB: Theft & Anomaly Alerts
         ═══════════════════════════════════════════════════════════ */}
      {activeTab === 'alerts' && (
        <div className="space-y-4">
          <Card padding="none" className="overflow-hidden">
            <CardHeader className="p-6 pb-3">
              <CardTitle className="text-base flex items-center gap-2">
                <ShieldAlert className="h-4 w-4 text-rose-600" />
                Fuel Theft & Anomaly Alerts
                {alerts.length > 0 && (
                  <Badge variant="danger" className="ml-2">{alerts.length}</Badge>
                )}
              </CardTitle>
            </CardHeader>
            {loadingAlerts ? (
              <div className="p-6"><SkeletonTable rows={4} cols={7} /></div>
            ) : alerts.length === 0 ? (
              <EmptyState
                title="No Fuel Alerts"
                description="Fuel theft and anomaly alerts will appear when sensors detect suspicious drops."
              />
            ) : (
              <>
                <Table
                  columns={alertColumns}
                  data={alerts.slice(alertPagination.startIndex, alertPagination.endIndex)}
                  keyExtractor={(item) => item.id}
                />
                <div className="border-t border-border px-6">
                  <Pagination
                    page={alertPagination.page}
                    totalPages={alertPagination.totalPages}
                    pageSize={alertPagination.pageSize}
                    totalItems={alerts.length}
                    onPageChange={alertPagination.goToPage}
                    onPageSizeChange={alertPagination.changePageSize}
                  />
                </div>
              </>
            )}
          </Card>
        </div>
      )}

      {/* ═══════════════════════════════════════════════════════════
          MODALS
         ═══════════════════════════════════════════════════════════ */}
      <AddFuelSensorModal
        isOpen={showSensorModal}
        onClose={() => setShowSensorModal(false)}
        vehicles={allVehicles}
        onSensorCreated={onSensorCreated}
      />

      <AddFuelEntryModal
        isOpen={showEntryModal}
        onClose={() => setShowEntryModal(false)}
        vehicles={allVehicles}
        onEntryCreated={onEntryCreated}
      />

      {resolveAlertTarget && (
        <ResolveAlertModal
          isOpen={!!resolveAlertTarget}
          onClose={() => setResolveAlertTarget(null)}
          alert={resolveAlertTarget}
          onResolved={onAlertResolved}
        />
      )}
    </div>
  );
}
