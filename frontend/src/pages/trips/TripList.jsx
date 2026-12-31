import React, { useState, useEffect, useCallback, useRef, useMemo } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Plus, Eye, Route, MapPin, Calendar, Clock, CheckCircle, Navigation, Wifi,
  Download, TrendingUp, AlertTriangle, Truck, IndianRupee, Filter
} from 'lucide-react';
import { getTrips } from '@/api/tripApi';
import { useFleetWebSocket } from '@/hooks/useFleetWebSocket';
import { Table } from '@/components/ui/Table';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { SearchBox } from '@/components/shared/SearchBox';
import { Pagination } from '@/components/ui/Pagination';
import { SkeletonTable } from '@/components/ui/Skeleton';
import { ErrorState } from '@/components/shared/ErrorState';
import { EmptyState } from '@/components/shared/EmptyState';
import { useToast } from '@/components/ui/Toast';
import { usePagination } from '@/hooks/usePagination';
import { PlateBadge } from '@/components/ui/PlateBadge';
import { cn } from '@/utils/cn';

export default function TripList() {
  const navigate = useNavigate();
  const { error } = useToast();

  const [trips, setTrips] = useState([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState(null);

  // Filters
  const [search, setSearch] = useState('');
  const [activeTab, setActiveTab] = useState('all'); // all, on-trip, completed, scheduled
  const [vehicleFilter, setVehicleFilter] = useState('');
  const [driverFilter, setDriverFilter] = useState('');
  const [decisionFilter, setDecisionFilter] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');

  const [selectedTripId, setSelectedTripId] = useState(null);
  const lastWsSyncRef = useRef(0);

  const loadTrips = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    setErr(null);
    try {
      const data = await getTrips({
        search,
        status: activeTab !== 'all' ? activeTab : undefined
      });
      setTrips(data);
    } catch (e) {
      if (!silent) {
        setErr(e);
        error('Load Error', 'Failed to retrieve dispatch trips.');
      }
    } finally {
      if (!silent) setLoading(false);
    }
  }, [search, activeTab]);

  useEffect(() => {
    loadTrips(false);
  }, [loadTrips]);

  const { connected: wsConnected } = useFleetWebSocket((msg) => {
    if (['trip_created', 'trip_status_changed', 'route_deviation_updated'].includes(msg.type)) {
      loadTrips(true);
    } else if (msg.type === 'location_update') {
      const nowMs = Date.now();
      if (nowMs - lastWsSyncRef.current > 8000) {
        lastWsSyncRef.current = nowMs;
        loadTrips(true);
      }
    }
  });

  const vehicleOptions = useMemo(() => {
    const map = new Map();
    trips.forEach((t) => {
      if (t.truck_id && !map.has(String(t.truck_id))) {
        map.set(String(t.truck_id), t.truck_plate || `Vehicle #${t.truck_id}`);
      }
    });
    return Array.from(map.entries()).map(([id, label]) => ({ id, label }));
  }, [trips]);

  const driverOptions = useMemo(() => {
    const map = new Map();
    trips.forEach((t) => {
      if (t.driver_id && !map.has(String(t.driver_id))) {
        map.set(String(t.driver_id), t.driver_name || `Driver #${t.driver_id}`);
      }
    });
    return Array.from(map.entries()).map(([id, label]) => ({ id, label }));
  }, [trips]);

  const filteredTrips = useMemo(() => {
    return trips.filter((t) => {
      if (vehicleFilter && String(t.truck_id || '') !== vehicleFilter) return false;
      if (driverFilter && String(t.driver_id || '') !== driverFilter) return false;
      if (decisionFilter && (t.recommendation_decision || '') !== decisionFilter) return false;
      const refDate = t.start_date || t.planned_start_time;
      if (dateFrom && refDate) {
        if (new Date(refDate) < new Date(dateFrom)) return false;
      }
      if (dateTo && refDate) {
        const endOfTo = new Date(dateTo);
        endOfTo.setHours(23, 59, 59, 999);
        if (new Date(refDate) > endOfTo) return false;
      }
      return true;
    });
  }, [trips, vehicleFilter, driverFilter, decisionFilter, dateFrom, dateTo]);

  const kpis = useMemo(() => {
    const activeCount = filteredTrips.filter((t) => t.status === 'on-trip').length;
    const riskCount = filteredTrips.filter((t) => ['REVIEW', 'AVOID'].includes(t.recommendation_decision)).length;
    const totalRev = filteredTrips.reduce((s, t) => s + (Number(t.revenue) || 0), 0);
    const margins = filteredTrips.filter((t) => t.expected_margin != null).map((t) => Number(t.expected_margin));
    const avgMargin = margins.length > 0 ? margins.reduce((a, b) => a + b, 0) / margins.length : null;
    return { total: filteredTrips.length, activeCount, riskCount, totalRev, avgMargin };
  }, [filteredTrips]);

  const handleExportCsv = () => {
    const safeCell = (val) => {
      const s = val == null ? '' : String(val);
      const neutralized = /^[=+\-@\t\r]/.test(s) ? `'${s}` : s;
      return `"${neutralized.replace(/"/g, '""')}"`;
    };
    const headers = [
      'Trip ID', 'Route', 'Distance (km)', 'Vehicle', 'Driver',
      'Dispatch Date', 'Revenue (INR)', 'Expected Cost (INR)', 'Expected Profit (INR)',
      'Expected Margin (%)', 'Intel Decision', 'Status'
    ];
    const rows = filteredTrips.map((t) => [
      t.trip_id,
      t.route_name || `${t.start_point || ''} -> ${t.end_point || ''}`,
      t.distance_km ?? '',
      t.truck_plate || '',
      t.driver_name || '',
      t.start_date ? new Date(t.start_date).toISOString().slice(0, 10) : '',
      t.revenue ?? '',
      t.expected_cost ?? '',
      t.expected_profit ?? '',
      t.expected_margin != null ? Number(t.expected_margin).toFixed(1) : '',
      t.recommendation_decision || '',
      getStatusLabel(t.status),
    ]);
    const csv = [headers.map(safeCell).join(','), ...rows.map((r) => r.map(safeCell).join(','))].join('\n');
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `fleetguard_trips_pnl_${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  // Pagination hook
  const {
    page,
    pageSize,
    totalPages,
    startIndex,
    endIndex,
    goToPage,
    changePageSize
  } = usePagination({ totalItems: filteredTrips.length, initialPageSize: 10 });

  const paginatedTrips = filteredTrips.slice(startIndex, endIndex);

  const getStatusVariant = (status) => {
    if (status === 'on-trip') return 'brand';
    if (status === 'completed') return 'success';
    if (status === 'scheduled') return 'warning';
    if (status === 'paused') return 'warning';
    if (status === 'cancelled') return 'danger';
    return 'neutral';
  };

  const getStatusLabel = (status) => {
    if (status === 'on-trip') return 'ON TRIP';
    if (status === 'completed') return 'COMPLETED';
    if (status === 'scheduled') return 'SCHEDULED';
    if (status === 'paused') return 'PAUSED';
    if (status === 'cancelled') return 'CANCELLED';
    return (status || 'UNKNOWN').toUpperCase();
  };

  const formatShortPlace = (raw, fallback) => {
    const clean = String(raw || '').trim();
    if (!clean) return fallback;
    const first = clean.split(',')[0].trim();
    return first || clean;
  };

  const formatRouteTitle = (t) => {
    const rawName = String(t.route_name || '').trim();
    if (rawName && rawName.includes('→')) {
      const [orig, dest] = rawName.split('→').map((p) => formatShortPlace(p, ''));
      if (orig && dest) return `${orig} → ${dest}`;
    }
    if (rawName && rawName.length <= 42 && !rawName.includes(',')) {
      return rawName;
    }
    const start = formatShortPlace(t.start_point, 'Origin');
    const end = formatShortPlace(t.end_point, 'Destination');
    if (t.start_point || t.end_point) return `${start} → ${end}`;
    return t.trip_id || rawName || 'Route';
  };

  const columns = [
    {
      key: 'route_name',
      label: 'Route / Trip ID',
      className: 'min-w-[260px] max-w-[340px]',
      render: (t) => {
        const title = formatRouteTitle(t);
        const fullAddr = `${t.start_point || 'Origin'} → ${t.end_point || 'Destination'}`;
        return (
          <div className="min-w-[240px] max-w-[320px]">
            <div className="flex items-center gap-2 min-w-0">
              <span className="font-semibold text-zinc-900 truncate" title={title}>
                {title}
              </span>
              {t.trip_id && (
                <span className="text-[10px] font-tabular-mono text-zinc-500 bg-zinc-100 border border-zinc-200 rounded-[4px] px-1.5 py-0.5 shrink-0">
                  {t.trip_id}
                </span>
              )}
            </div>
            <span
              className="text-xs text-zinc-500 flex items-center gap-1 mt-0.5 truncate"
              title={fullAddr}
            >
              <MapPin className="h-3 w-3 text-zinc-400 shrink-0" />
              <span className="truncate">{fullAddr}</span>
            </span>
          </div>
        );
      }
    },
    {
      key: 'truck_plate',
      label: 'Vehicle',
      className: 'whitespace-nowrap',
      render: (t) =>
        t.truck_plate ? (
          <PlateBadge plate={t.truck_plate} size="sm" />
        ) : (
          <span className="text-xs text-[#6E747C] whitespace-nowrap">Unassigned</span>
        )
    },
    {
      key: 'driver_name',
      label: 'Driver',
      className: 'whitespace-nowrap',
      render: (t) => <span className="text-sm text-zinc-900 whitespace-nowrap">{t.driver_name || 'Unassigned'}</span>
    },
    {
      key: 'dates',
      label: 'Dispatch / Delivery',
      className: 'whitespace-nowrap',
      render: (t) => (
        <div className="text-xs text-zinc-600 space-y-0.5 whitespace-nowrap">
          <div className="flex items-center gap-1">
            <Calendar className="h-3 w-3 text-zinc-400 shrink-0" />
            {t.start_date || t.planned_start_time
              ? new Date(t.start_date || t.planned_start_time).toLocaleDateString()
              : '—'}
          </div>
          {t.end_date || t.actual_end_time ? (
            <div className="flex items-center gap-1 text-zinc-800 font-medium">
              <CheckCircle className="h-3 w-3 text-zinc-700 shrink-0" />
              {new Date(t.end_date || t.actual_end_time).toLocaleDateString()}
            </div>
          ) : (
            <div className="flex items-center gap-1">
              <Clock className="h-3 w-3 text-zinc-400 shrink-0" />
              {t.estimated_arrival_time ? (
                <span className="text-zinc-800 font-medium">ETA: {new Date(t.estimated_arrival_time).toLocaleString()}</span>
              ) : (t.expected_delivery || t.planned_end_time) ? (
                <span>Est: {new Date(t.expected_delivery || t.planned_end_time).toLocaleDateString()}</span>
              ) : (
                <span className="text-zinc-400">No ETA yet</span>
              )}
            </div>
          )}
        </div>
      )
    },
    {
      key: 'progress',
      label: 'Progress',
      className: 'whitespace-nowrap',
      render: (t) => (
        <div className="w-28 space-y-1 whitespace-nowrap">
          <div className="flex justify-between text-[10px] font-medium text-zinc-600 font-tabular-mono">
            <span>{t.progress ?? 0}%</span>
            <span>{t.distance_km != null ? `${t.distance_km} km` : '—'}</span>
          </div>
          <div className="w-full bg-zinc-200 h-1.5 rounded-full overflow-hidden">
            <div className={cn(
              "h-full transition-all duration-300",
              t.status === 'cancelled' ? 'bg-zinc-400' :
                t.status === 'paused' ? 'bg-amber-600' : 'bg-zinc-900'
            )} style={{ width: `${t.progress ?? 0}%` }} />
          </div>
        </div>
      )
    },
    {
      key: 'economics',
      label: 'Intel / Margin',
      className: 'whitespace-nowrap',
      render: (t) => (
        <div className="text-xs space-y-0.5 whitespace-nowrap">
          {t.recommendation_decision ? (
            <Badge
              variant={
                t.recommendation_decision === 'TAKE' ? 'success' :
                  t.recommendation_decision === 'REVIEW' ? 'warning' : 'danger'
              }
              size="sm"
            >
              {t.recommendation_decision}
            </Badge>
          ) : (
            <span className="text-zinc-400">—</span>
          )}
          {t.expected_margin != null && (
            <div className="text-[10px] text-zinc-600 font-tabular-mono">
              Exp: {Number(t.expected_margin).toFixed(1)}%
            </div>
          )}
        </div>
      )
    },
    {
      key: 'status',
      label: 'Status',
      className: 'whitespace-nowrap',
      render: (t) => (
        <span className="whitespace-nowrap inline-flex">
          <Badge variant={getStatusVariant(t.status)}>
            {getStatusLabel(t.status)}
          </Badge>
        </span>
      )
    },
    {
      key: 'actions',
      label: 'Actions',
      className: 'text-right',
      render: (t) => (
        <div className="flex justify-end items-center gap-1" onClick={(e) => e.stopPropagation()}>
          <Button
            variant="ghost"
            size="sm"
            title="Quick inspect trip"
            icon={<Route className="h-4 w-4 text-[#2B4C7E]" />}
            onClick={() => setSelectedTripId(t.id)}
          />
          <Button
            variant="ghost"
            size="sm"
            title="GPS Tracking & Route Playback"
            icon={<Navigation className="h-4 w-4 text-brand-600" />}
            onClick={() => navigate(`/dashboard?driver_id=${t.driver_id || ''}&trip_id=${t.trip_id || t.id}&expand=true`)}
          />
          <Button
            variant="ghost"
            size="sm"
            title="Open full trip detail"
            icon={<Eye className="h-4 w-4" />}
            onClick={() => navigate(`/dashboard/trips/${t.id}`)}
          />
        </div>
      )
    }
  ];

  if (err) {
    return (
      <ErrorState
        title="Failed to Load Trips"
        message={err.message || 'An error occurred.'}
        onRetry={loadTrips}
      />
    );
  }

  const tabs = [
    { id: 'all', label: 'All Trips' },
    { id: 'on-trip', label: 'Active' },
    { id: 'scheduled', label: 'Scheduled' },
    { id: 'paused', label: 'Paused' },
    { id: 'completed', label: 'Completed' },
    { id: 'cancelled', label: 'Cancelled' }
  ];

  return (
    <div className="space-y-6 font-v2">
      {/* Top Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-[#1C1F22] tracking-[-0.015em]">Dispatch trips</h1>
          <p className="text-sm text-[#525860] mt-0.5">Plan, dispatch, and track cargo routes across the country.</p>
        </div>
        <div className="flex items-center gap-2">
          {wsConnected && (
            <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-emerald-50 border border-emerald-200 text-emerald-700 text-xs font-medium">
              <Wifi className="h-3 w-3 animate-pulse" /> Live
            </span>
          )}
          <Button
            variant="outline"
            icon={<Download className="h-4 w-4" />}
            onClick={handleExportCsv}
            disabled={filteredTrips.length === 0}
          >
            Export P&amp;L CSV
          </Button>
          <Button
            variant="outline"
            icon={<Navigation className="h-4 w-4 text-brand-600" />}
            onClick={() => navigate('/dashboard?expand=true')}
          >
            GPS Tracking &amp; Playback
          </Button>
          <Button
            variant="primary"
            icon={<Plus className="h-4 w-4" />}
            onClick={() => navigate('/dashboard/trips/new')}
          >
            Dispatch Cargo
          </Button>
        </div>
      </div>

      {/* KPI Summary Strip */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <Card className="p-4 flex items-center justify-between">
          <div>
            <p className="text-xs text-content-secondary">Active / Filtered Trips</p>
            <p className="text-xl font-bold text-content mt-0.5">
              {kpis.activeCount} <span className="text-xs font-normal text-content-muted">/ {kpis.total}</span>
            </p>
          </div>
          <Truck className="h-5 w-5 text-brand-600 opacity-80" />
        </Card>
        <Card className="p-4 flex items-center justify-between">
          <div>
            <p className="text-xs text-content-secondary">Booked Revenue</p>
            <p className="text-xl font-bold text-content mt-0.5">₹{Math.round(kpis.totalRev).toLocaleString('en-IN')}</p>
          </div>
          <IndianRupee className="h-5 w-5 text-emerald-600 opacity-80" />
        </Card>
        <Card className="p-4 flex items-center justify-between">
          <div>
            <p className="text-xs text-content-secondary">Avg Expected Margin</p>
            <p className="text-xl font-bold text-content mt-0.5">
              {kpis.avgMargin != null ? `${kpis.avgMargin.toFixed(1)}%` : '—'}
            </p>
          </div>
          <TrendingUp className="h-5 w-5 text-indigo-600 opacity-80" />
        </Card>
        <Card className="p-4 flex items-center justify-between">
          <div>
            <p className="text-xs text-content-secondary">At-Risk / Review</p>
            <p className={cn("text-xl font-bold mt-0.5", kpis.riskCount > 0 ? "text-amber-600" : "text-content")}>
              {kpis.riskCount}
            </p>
          </div>
          <AlertTriangle className={cn("h-5 w-5 opacity-80", kpis.riskCount > 0 ? "text-amber-500" : "text-content-muted")} />
        </Card>
      </div>

      {/* Tabs Menu */}
      <div className="flex border-b border-border gap-2 overflow-x-auto pb-px">
        {tabs.map((tab) => (
          <button
            key={tab.id}
            onClick={() => setActiveTab(tab.id)}
            className={cn(
              "px-4 py-2 text-sm font-semibold border-b-2 transition-all whitespace-nowrap",
              activeTab === tab.id
                ? "border-brand-600 text-brand-600"
                : "border-transparent text-content-secondary hover:text-content"
            )}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {/* Filters Toolbar */}
      <Card className="p-4 space-y-3">
        <div className="flex flex-wrap gap-3 items-center justify-between">
          <SearchBox
            value={search}
            onChange={setSearch}
            placeholder="Search route name, truck plate, driver..."
            className="w-full md:max-w-xs"
          />
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <Filter className="h-3.5 w-3.5 text-content-muted hidden sm:block" />
            <select
              aria-label="Filter by vehicle"
              value={vehicleFilter}
              onChange={(e) => setVehicleFilter(e.target.value)}
              className="px-2.5 py-1.5 rounded-lg border border-border bg-white text-content text-xs"
            >
              <option value="">All Vehicles</option>
              {vehicleOptions.map((v) => <option key={v.id} value={v.id}>{v.label}</option>)}
            </select>
            <select
              aria-label="Filter by driver"
              value={driverFilter}
              onChange={(e) => setDriverFilter(e.target.value)}
              className="px-2.5 py-1.5 rounded-lg border border-border bg-white text-content text-xs"
            >
              <option value="">All Drivers</option>
              {driverOptions.map((d) => <option key={d.id} value={d.id}>{d.label}</option>)}
            </select>
            <select
              aria-label="Filter by decision"
              value={decisionFilter}
              onChange={(e) => setDecisionFilter(e.target.value)}
              className="px-2.5 py-1.5 rounded-lg border border-border bg-white text-content text-xs"
            >
              <option value="">All Decisions</option>
              <option value="TAKE">TAKE</option>
              <option value="REVIEW">REVIEW</option>
              <option value="AVOID">AVOID</option>
            </select>
            <input
              type="date"
              aria-label="From date"
              value={dateFrom}
              onChange={(e) => setDateFrom(e.target.value)}
              className="px-2 py-1 rounded-lg border border-border bg-white text-content text-xs"
            />
            <input
              type="date"
              aria-label="To date"
              value={dateTo}
              onChange={(e) => setDateTo(e.target.value)}
              className="px-2 py-1 rounded-lg border border-border bg-white text-content text-xs"
            />
            {(vehicleFilter || driverFilter || decisionFilter || dateFrom || dateTo) && (
              <Button
                size="sm"
                variant="ghost"
                onClick={() => {
                  setVehicleFilter('');
                  setDriverFilter('');
                  setDecisionFilter('');
                  setDateFrom('');
                  setDateTo('');
                }}
              >
                Clear
              </Button>
            )}
          </div>
        </div>
      </Card>

      {/* Main Master-Detail Table + Trip Inspector */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
        <Card padding="none" className={cn('overflow-hidden', paginatedTrips.length > 0 ? 'xl:col-span-8' : 'xl:col-span-12')}>
          {loading ? (
            <div className="p-6">
              <SkeletonTable rows={5} cols={6} />
            </div>
          ) : filteredTrips.length === 0 ? (
            <EmptyState
              title="No Trips Recorded"
              description="There are no dispatches matching the filter selections."
              actionLabel="Dispatch Cargo"
              onAction={() => navigate('/dashboard/trips/new')}
            />
          ) : (
            <>
              <Table
                columns={columns}
                data={paginatedTrips}
                keyExtractor={(t) => t.id}
                onRowClick={(t) => navigate(`/dashboard/trips/${t.id}`)}
              />
              <div className="border-t border-[#E5E2DA] px-6">
                <Pagination
                  page={page}
                  totalPages={totalPages}
                  pageSize={pageSize}
                  totalItems={filteredTrips.length}
                  onPageChange={goToPage}
                  onPageSizeChange={changePageSize}
                />
              </div>
            </>
          )}
        </Card>

        {!loading && paginatedTrips.length > 0 && (() => {
          const activeTrip =
            filteredTrips.find((t) => t.id === selectedTripId) || paginatedTrips[0];
          if (!activeTrip) return null;
          return (
            <Card className="xl:col-span-4 p-4 space-y-4">
              <div className="flex items-start justify-between gap-2 border-b border-[#E5E2DA] pb-3">
                <div className="space-y-1 min-w-0">
                  <span className="text-[11px] font-medium text-[#6E747C]">Trip inspector</span>
                  <h2 className="text-[15px] font-semibold text-[#1C1F22] truncate">
                    {activeTrip.route_name || activeTrip.trip_id}
                  </h2>
                </div>
                <Badge variant={getStatusVariant(activeTrip.status)}>
                  {getStatusLabel(activeTrip.status)}
                </Badge>
              </div>

              <div className="flex items-center justify-between gap-2">
                {activeTrip.truck_plate ? (
                  <PlateBadge plate={activeTrip.truck_plate} size="sm" commercial />
                ) : (
                  <span className="text-xs text-[#6E747C]">No truck assigned</span>
                )}
                <span className="text-xs text-[#525860] truncate">
                  {activeTrip.driver_name || 'Unassigned driver'}
                </span>
              </div>

              <div className="rounded-[8px] border border-[#E5E2DA] bg-[#F5F4F0] p-3 space-y-2 text-[12px]">
                <div className="flex items-center justify-between">
                  <span className="text-[#525860]">Route distance</span>
                  <span className="font-tabular-mono font-semibold text-[#1C1F22]">
                    {activeTrip.distance_km != null ? `${activeTrip.distance_km} km` : '—'}
                  </span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-[#525860]">Freight revenue</span>
                  <span className="font-tabular-mono font-semibold text-[#1C1F22]">
                    ₹{Math.round(Number(activeTrip.expected_revenue || activeTrip.freight_amount || 0)).toLocaleString('en-IN')}
                  </span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-[#525860]">Expected margin</span>
                  <span className="font-tabular-mono font-semibold text-[#166534]">
                    {activeTrip.expected_margin != null ? `${Number(activeTrip.expected_margin).toFixed(1)}%` : '—'}
                  </span>
                </div>
              </div>

              <div className="flex items-center gap-2">
                <Button
                  variant="secondary"
                  size="sm"
                  className="flex-1"
                  icon={<Navigation className="h-3.5 w-3.5" />}
                  onClick={() =>
                    navigate(
                      `/dashboard?driver_id=${activeTrip.driver_id || ''}&trip_id=${activeTrip.trip_id || activeTrip.id}&expand=true`
                    )
                  }
                >
                  Live GPS
                </Button>
                <Button
                  variant="primary"
                  size="sm"
                  className="flex-1"
                  onClick={() => navigate(`/dashboard/trips/${activeTrip.id}`)}
                >
                  Open trip & khata →
                </Button>
              </div>
            </Card>
          );
        })()}
      </div>
    </div>
  );
}
