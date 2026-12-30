import React, { useState, useEffect, useMemo, useRef, useCallback } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { Plus, Edit2, Eye, Trash2, ShieldAlert, PhoneCall, ArrowRight } from 'lucide-react';
import { getVehicles, deleteVehicle } from '@/api/vehicleApi';
import { getLiveTracking } from '@/api/telematicsApi';
import { usePersistentMap } from '@/context/PersistentMapContext';
import { useFleetWebSocket } from '@/hooks/useFleetWebSocket';
import { classifyGpsFreshness, isValidCoord } from '@/utils/coords';
import { FleetSubNav } from '@/components/shared/WorkspaceSubNav';
import { PlateBadge } from '@/components/ui/PlateBadge';
import { StatusTag } from '@/components/ui/StatusTag';
import { MatteButton } from '@/components/ui/MatteButton';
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
import { Modal } from '@/components/ui/Modal';
import { useSubscription } from '@/context/SubscriptionContext';
import { cn } from '@/utils/cn';

function LiveFleetMapSlot({ trucks, onRefresh, isRefreshing }) {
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

  return <div ref={slotRef} data-testid="fleet-live-map-slot" className="w-full h-full min-h-[540px]" />;
}

function formatOfflineAgo(ts) {
  if (!ts) return 'Offline';
  const diffMs = Date.now() - Date.parse(ts);
  if (!Number.isFinite(diffMs) || diffMs < 0) return 'Offline';
  const hrs = Math.floor(diffMs / 3600000);
  if (hrs >= 24) return `Offline ${Math.floor(hrs / 24)}d`;
  if (hrs >= 1) return `Offline ${hrs}h`;
  return `Offline ${Math.max(1, Math.floor(diffMs / 60000))}m`;
}

export default function VehicleList() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const isLiveView = searchParams.get('view') === 'live';

  const { success, error } = useToast();
  const { subscription, vehicleUsage, refreshSubscription, hasFeature } = useSubscription();
  const canGps = hasFeature('gps_tracking');

  const [vehicles, setVehicles] = useState([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState(null);

  // Live GPS Tracking state
  const [liveTrucks, setLiveTrucks] = useState([]);
  const [liveFilter, setLiveFilter] = useState('all'); // 'all' | 'moving' | 'offline'
  const [selectedLiveId, setSelectedLiveId] = useState(null);
  const [mapRefreshing, setMapRefreshing] = useState(false);

  // Filter states
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');

  // Delete modal state
  const [deleteModalOpen, setDeleteModalOpen] = useState(false);
  const [vehicleToDelete, setVehicleToDelete] = useState(null);
  const [deleting, setDeleting] = useState(false);

  const loadVehicles = async () => {
    setLoading(true);
    setErr(null);
    try {
      const data = await getVehicles({ search, status: statusFilter !== 'all' ? statusFilter : undefined });
      setVehicles(data);
    } catch (e) {
      setErr(e);
      error('Load Error', 'Failed to retrieve vehicles list.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadVehicles();
  }, [search, statusFilter]);

  const refreshLive = useCallback(async () => {
    if (!canGps) return;
    setMapRefreshing(true);
    try {
      const tracking = await getLiveTracking();
      setLiveTrucks(Array.isArray(tracking) ? tracking : []);
    } catch {
      // keep existing live trucks
    } finally {
      setMapRefreshing(false);
    }
  }, [canGps]);

  useEffect(() => {
    if (isLiveView && canGps) {
      refreshLive();
    }
  }, [isLiveView, canGps, refreshLive]);

  useFleetWebSocket(
    useCallback((message) => {
      if (
        message?.type !== 'location_update' ||
        message.driver_id == null ||
        !isValidCoord(message.latitude, message.longitude)
      ) {
        return;
      }
      const ts = message.last_updated || message.received_at;
      const speedKmh =
        message.speed_kmh != null
          ? Number(message.speed_kmh)
          : message.speed != null
            ? Math.round(Number(message.speed) * 36) / 10
            : null;
      setLiveTrucks((prev) =>
        prev.map((tr) =>
          String(tr.id) === String(message.driver_id)
            ? {
                ...tr,
                lat: Number(message.latitude),
                lng: Number(message.longitude),
                speed_kmh: speedKmh,
                lastUpdate: ts,
                freshness_status: message.freshness_status || classifyGpsFreshness(ts),
              }
            : tr
        )
      );
    }, []),
    { enabled: isLiveView && canGps }
  );

  // Merge live GPS telemetry with vehicle records for Live GPS view
  const mergedLiveVehicles = useMemo(() => {
    if (liveTrucks.length > 0) {
      return liveTrucks.map((tr) => {
        const matchedVehicle = vehicles.find(
          (v) => String(v.id) === String(tr.vehicle_id) || v.license_plate === tr.vehicle_registration
        );
        const freshness = tr.freshness_status || classifyGpsFreshness(tr.lastUpdate);
        const isOffline = freshness === 'OFFLINE';
        const speedKmh = tr.speed_kmh != null ? Math.round(tr.speed_kmh) : 0;
        return {
          ...tr,
          plate: tr.vehicle_registration || matchedVehicle?.license_plate || `TRK-${tr.vehicle_id || tr.id}`,
          makeModel: matchedVehicle ? `${matchedVehicle.make} ${matchedVehicle.model}` : 'Commercial truck',
          odometer: matchedVehicle?.odometer ? `${Number(matchedVehicle.odometer).toLocaleString('en-IN')} km` : '—',
          avgKmpl: matchedVehicle?.avg_km_per_liter ? `${Number(matchedVehicle.avg_km_per_liter).toFixed(1)} km/L` : '—',
          isOffline,
          speedKmh,
        };
      });
    }
    return vehicles.map((v) => ({
      id: v.id,
      vehicle_id: v.id,
      plate: v.license_plate,
      driver_name: v.driver_name || 'Unassigned',
      makeModel: `${v.make} ${v.model}`,
      odometer: v.odometer ? `${Number(v.odometer).toLocaleString('en-IN')} km` : '—',
      avgKmpl: v.avg_km_per_liter ? `${Number(v.avg_km_per_liter).toFixed(1)} km/L` : '—',
      isOffline: v.telemetry_status !== 'CONNECTED',
      speedKmh: 0,
      lastUpdate: v.last_telemetry_at,
    }));
  }, [liveTrucks, vehicles]);

  const liveCounts = useMemo(() => {
    const moving = mergedLiveVehicles.filter((v) => !v.isOffline).length;
    const offline = mergedLiveVehicles.filter((v) => v.isOffline).length;
    return { all: mergedLiveVehicles.length, moving, offline };
  }, [mergedLiveVehicles]);

  const filteredLiveVehicles = useMemo(() => {
    if (liveFilter === 'moving') return mergedLiveVehicles.filter((v) => !v.isOffline);
    if (liveFilter === 'offline') return mergedLiveVehicles.filter((v) => v.isOffline);
    return mergedLiveVehicles;
  }, [mergedLiveVehicles, liveFilter]);

  const selectedLiveVehicle = useMemo(() => {
    if (filteredLiveVehicles.length === 0) return null;
    return (
      filteredLiveVehicles.find((v) => String(v.id) === String(selectedLiveId)) ||
      filteredLiveVehicles[0]
    );
  }, [filteredLiveVehicles, selectedLiveId]);

  const {
    page,
    pageSize,
    totalPages,
    startIndex,
    endIndex,
    goToPage,
    changePageSize,
  } = usePagination({ totalItems: vehicles.length, initialPageSize: 10 });

  const paginatedVehicles = vehicles.slice(startIndex, endIndex);

  const handleDeleteClick = (e, vehicle) => {
    e.stopPropagation();
    setVehicleToDelete(vehicle);
    setDeleteModalOpen(true);
  };

  const handleConfirmDelete = async () => {
    if (!vehicleToDelete) return;
    setDeleting(true);
    try {
      await deleteVehicle(vehicleToDelete.id);
      setVehicles((prev) => prev.filter((v) => v.id !== vehicleToDelete.id));
      refreshSubscription?.();
      success('Vehicle Deleted', `Successfully removed vehicle ${vehicleToDelete.license_plate}.`);
      setDeleteModalOpen(false);
    } catch {
      error('Delete Error', 'Failed to delete vehicle.');
    } finally {
      setDeleting(false);
      setVehicleToDelete(null);
    }
  };

  const columns = [
    {
      key: 'license_plate',
      label: 'License Plate',
      sortable: true,
      render: (v) => <PlateBadge plate={v.license_plate} size="sm" />,
    },
    {
      key: 'make_model',
      label: 'Make & Model',
      render: (v) => (
        <span>
          {v.make} {v.model}
        </span>
      ),
    },
    {
      key: 'year',
      label: 'Year',
      sortable: true,
      render: (v) => <span className="font-tabular-mono text-[13px]">{v.year}</span>,
    },
    {
      key: 'tank_capacity',
      label: 'Capacity (L)',
      render: (v) => <span className="font-tabular-mono text-[13px]">{v.tank_capacity} L</span>,
    },
    {
      key: 'telemetry',
      label: 'Telemetry',
      render: (v) => {
        const isTracked = v.telemetry_status === 'CONNECTED';
        const isStale = v.telemetry_status === 'STALE';
        const sourceLabel =
          {
            DIRECT_HARDWARE: 'Hardware GPS',
            TRACCAR: 'Traccar Feed',
            GPS_PROVIDER: 'GPS Provider',
            DRIVER_APP: 'Driver App',
            MANUAL: 'Manual Entry',
            NONE: 'No Device',
          }[v.telemetry_source] ||
          v.telemetry_source ||
          'No Device';

        return (
          <div className="flex flex-col gap-0.5 max-w-[170px]">
            <div className="flex items-center gap-1.5">
              <span
                className={`inline-block w-2 h-2 rounded-full shrink-0 ${
                  isTracked ? 'bg-[#166534] animate-pulse' : isStale ? 'bg-[#B45309]' : 'bg-[#C5C1B7]'
                }`}
              />
              <span className="text-xs font-medium text-[#1C1F22]">{sourceLabel}</span>
            </div>
            <span className="text-[11px] text-[#6E747C] truncate" title={v.telemetry_message}>
              {v.telemetry_message || (isTracked ? 'Live Active' : 'Location unavailable')}
            </span>
          </div>
        );
      },
    },
    {
      key: 'is_active',
      label: 'Status',
      render: (v) => (
        <Badge variant={v.is_active ? 'success' : 'neutral'} dot>
          {v.is_active ? 'Active' : 'Inactive'}
        </Badge>
      ),
    },
    {
      key: 'actions',
      label: 'Actions',
      className: 'text-right',
      render: (v) => (
        <div className="flex justify-end gap-1.5" onClick={(e) => e.stopPropagation()}>
          <Button
            variant="ghost"
            size="sm"
            icon={<Eye className="h-4 w-4" />}
            onClick={() => navigate(`/dashboard/vehicles/${v.id}`)}
            title="View Details"
          />
          <Button
            variant="ghost"
            size="sm"
            icon={<Edit2 className="h-4 w-4" />}
            onClick={() => navigate(`/dashboard/vehicles/${v.id}/edit`)}
            title="Edit"
          />
          <Button
            variant="ghost"
            size="sm"
            className="text-[#B91C1C] hover:text-[#991B1B] hover:bg-[#B91C1C]/[0.06]"
            icon={<Trash2 className="h-4 w-4" />}
            onClick={(e) => handleDeleteClick(e, v)}
            title="Delete"
          />
        </div>
      ),
    },
  ];

  if (err) {
    return (
      <ErrorState
        title="Failed to Load Vehicles"
        message={err.message || 'An error occurred.'}
        onRetry={loadVehicles}
      />
    );
  }

  return (
    <div className="space-y-5 font-v2">
      <FleetSubNav />

      {isLiveView ? (
        /* Live Fleet Tracking 32% / 68% Split View */
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-stretch">
          {/* Left 32% -> 4 cols: Vehicle List Card */}
          <div className="lg:col-span-4 rounded-[8px] border border-[#E5E2DA] bg-[#FFFFFF] shadow-v2-card flex flex-col overflow-hidden">
            <div className="px-4 py-3.5 border-b border-[#ECEAE4]">
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-[15px] font-semibold text-[#1C1F22]">Live vehicles</h2>
                <span className="text-[12px] text-[#6E747C] font-tabular-mono">
                  {liveCounts.all} vehicles
                </span>
              </div>

              <div className="mt-3 inline-flex rounded-[6px] border border-[#E2DFD7] bg-[#ECEAE4] p-0.5">
                {[
                  { id: 'all', label: 'All', count: liveCounts.all },
                  { id: 'moving', label: 'Moving', count: liveCounts.moving },
                  { id: 'offline', label: 'Offline', count: liveCounts.offline },
                ].map((tab) => (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => setLiveFilter(tab.id)}
                    className={cn(
                      'px-2.5 py-1 text-[12px] font-medium rounded-[5px] transition-colors flex items-center gap-1.5',
                      liveFilter === tab.id
                        ? 'bg-[#FFFFFF] text-[#1C1F22] shadow-sm'
                        : 'text-[#525860] hover:text-[#1C1F22]'
                    )}
                  >
                    <span>{tab.label}</span>
                    <span className="font-tabular-mono text-[11px] text-[#6E747C]">{tab.count}</span>
                  </button>
                ))}
              </div>
            </div>

            <div className="flex-1 divide-y divide-[#ECEAE4] overflow-y-auto max-h-[480px]">
              {filteredLiveVehicles.map((item) => {
                const isSelected = String(selectedLiveVehicle?.id) === String(item.id);
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => setSelectedLiveId(item.id)}
                    className={cn(
                      'w-full text-left px-4 py-3.5 transition-colors flex items-start justify-between gap-3 border-l-[3px]',
                      isSelected
                        ? 'bg-[#F5F4F0] border-l-[#2B4C7E]'
                        : 'bg-[#FFFFFF] border-l-transparent hover:bg-[#F5F4F0]/60'
                    )}
                  >
                    <div className="min-w-0 space-y-1">
                      <PlateBadge plate={item.plate} size="sm" />
                      <div className="text-[13px] font-medium text-[#1C1F22] truncate">
                        {item.driver_name || 'Unassigned'}
                      </div>
                      <div className="text-[11px] text-[#6E747C] truncate">{item.makeModel}</div>
                    </div>

                    <div className="shrink-0 text-right pt-1">
                      <span
                        className={cn(
                          'inline-flex items-center gap-1 font-tabular-mono text-[12px] font-medium',
                          item.isOffline ? 'text-[#B45309]' : 'text-[#166534]'
                        )}
                      >
                        <span
                          className={cn(
                            'h-1.5 w-1.5 rounded-full',
                            item.isOffline ? 'bg-[#B45309]' : 'bg-[#166534]'
                          )}
                        />
                        <span>
                          {item.isOffline
                            ? formatOfflineAgo(item.lastUpdate)
                            : `${item.speedKmh} km/h`}
                        </span>
                      </span>
                    </div>
                  </button>
                );
              })}

              {filteredLiveVehicles.length === 0 && (
                <div className="p-8 text-center text-[13px] text-[#6E747C]">
                  No vehicles match this live status filter.
                </div>
              )}
            </div>
          </div>

          {/* Right 68% -> 8 cols: Persistent Live Map + Frosted-Glass Bottom Vehicle Bar */}
          <div className="lg:col-span-8 relative rounded-[8px] border border-[#E5E2DA] bg-[#FFFFFF] shadow-v2-card overflow-hidden min-h-[540px]">
            <LiveFleetMapSlot
              trucks={liveTrucks}
              onRefresh={refreshLive}
              isRefreshing={mapRefreshing}
            />

            {selectedLiveVehicle && (
              <div className="pointer-events-auto absolute bottom-4 left-4 right-4 z-20 rounded-[8px] border border-[#E5E2DA] bg-white/90 backdrop-blur-md p-4 shadow-v2-card">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex items-center gap-3 flex-wrap">
                    <PlateBadge plate={selectedLiveVehicle.plate} size="md" />
                    <div>
                      <div className="text-[14px] font-semibold text-[#1C1F22]">
                        {selectedLiveVehicle.driver_name || 'Unassigned'} · {selectedLiveVehicle.makeModel}
                      </div>
                      <div className="mt-0.5 flex items-center gap-2 text-[12px] text-[#525860]">
                        <span
                          className={cn(
                            'inline-flex items-center gap-1 font-medium',
                            selectedLiveVehicle.isOffline ? 'text-[#B45309]' : 'text-[#166534]'
                          )}
                        >
                          <span
                            className={cn(
                              'h-1.5 w-1.5 rounded-full',
                              selectedLiveVehicle.isOffline ? 'bg-[#B45309]' : 'bg-[#166534]'
                            )}
                          />
                          {selectedLiveVehicle.isOffline ? 'Offline' : 'Moving'}
                        </span>
                        <span className="font-tabular-mono">
                          · {selectedLiveVehicle.speedKmh} km/h
                        </span>
                      </div>
                    </div>
                  </div>
                </div>

                <div className="mt-3 pt-3 border-t border-[#E5E2DA] flex flex-wrap items-center justify-between gap-3">
                  <div className="flex items-center gap-5 text-[12px] text-[#525860]">
                    <div>
                      <span>Odometer </span>
                      <span className="font-tabular-mono font-semibold text-[#1C1F22]">
                        {selectedLiveVehicle.odometer}
                      </span>
                    </div>
                    <div>
                      <span>Avg </span>
                      <span className="font-tabular-mono font-semibold text-[#1C1F22]">
                        {selectedLiveVehicle.avgKmpl}
                      </span>
                    </div>
                  </div>

                  <div className="flex items-center gap-2">
                    <MatteButton
                      variant="secondary-stone"
                      size="sm"
                      icon={<PhoneCall className="h-3.5 w-3.5" />}
                      onClick={() => navigate('/dashboard/drivers')}
                    >
                      Call driver
                    </MatteButton>
                    <MatteButton
                      variant="primary-dark"
                      size="sm"
                      iconRight={<ArrowRight className="h-3.5 w-3.5" />}
                      onClick={() =>
                        navigate(
                          selectedLiveVehicle.trip_id
                            ? `/dashboard/trips/${selectedLiveVehicle.trip_id}`
                            : '/dashboard/trips'
                        )
                      }
                    >
                      Open trip khata
                    </MatteButton>
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>
      ) : (
        /* Standard Vehicles Management Table View */
        <>
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div>
              <h1 className="text-2xl font-semibold text-[#1C1F22]">Vehicles Management</h1>
              <p className="text-sm text-[#525860] mt-0.5">
                Maintain, monitor, and configure fleet trucks.
              </p>
              {subscription && (
                <div className="mt-2 inline-flex items-center gap-2 rounded-[5px] border border-[#E2DFD7] bg-[#FFFFFF] px-3 py-1 text-xs font-medium text-[#1C1F22]">
                  <span>
                    Plan Usage:{' '}
                    <strong className="font-tabular-mono">
                      {vehicleUsage.active}/{vehicleUsage.limit}
                    </strong>{' '}
                    active vehicles ({subscription.plan_name})
                  </span>
                </div>
              )}
            </div>
            <Button
              variant="primary"
              icon={<Plus className="h-4 w-4" />}
              disabled={Boolean(subscription && vehicleUsage.active >= vehicleUsage.limit)}
              onClick={() => navigate('/dashboard/vehicles/new')}
            >
              Add Vehicle
            </Button>
          </div>

          {subscription && vehicleUsage.active >= vehicleUsage.limit && (
            <div
              data-testid="vehicle-limit-banner"
              className="flex flex-wrap items-center justify-between gap-3 rounded-[8px] border border-[#B45309]/30 bg-[#FFFBEB] px-4 py-3 text-xs text-[#B45309]"
            >
              <div className="flex items-center gap-2">
                <ShieldAlert className="h-4 w-4 text-[#B45309] shrink-0" />
                <span>
                  <strong>
                    Vehicle Limit Reached ({vehicleUsage.active}/{vehicleUsage.limit}):
                  </strong>{' '}
                  Your {subscription.plan_name} plan allows up to {vehicleUsage.limit} active vehicles. Contact Super Admin to upgrade your plan limit before adding more trucks.
                </span>
              </div>
              <Button variant="outline" size="sm" onClick={() => navigate('/dashboard/support')}>
                Contact Super Admin
              </Button>
            </div>
          )}

          {/* Filters Toolbar */}
          <Card className="p-4 flex flex-col md:flex-row gap-4 items-center justify-between">
            <SearchBox
              value={search}
              onChange={setSearch}
              placeholder="Search plate, manufacturer, model..."
              className="w-full md:max-w-xs"
            />

            <div className="flex gap-2 w-full md:w-auto">
              <select
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                className="h-10 px-3 border border-[#E2DFD7] bg-[#FFFFFF] text-[#1C1F22] text-sm rounded-[8px] focus:outline-none focus:ring-2 focus:ring-[#2B4C7E]/25 focus:border-[#2B4C7E]"
              >
                <option value="all">All Statuses</option>
                <option value="active">Active Only</option>
                <option value="inactive">Inactive Only</option>
              </select>
            </div>
          </Card>

          {/* Main List Table */}
          <Card padding="none" className="overflow-hidden">
            {loading ? (
              <div className="p-6">
                <SkeletonTable rows={5} cols={5} />
              </div>
            ) : vehicles.length === 0 ? (
              <EmptyState
                title="No Vehicles Found"
                description="Try modifying your search or add a new vehicle profile to get started."
                actionLabel="Add Vehicle"
                onAction={() => navigate('/dashboard/vehicles/new')}
              />
            ) : (
              <>
                <Table
                  columns={columns}
                  data={paginatedVehicles}
                  keyExtractor={(v) => v.id}
                  onRowClick={(v) => navigate(`/dashboard/vehicles/${v.id}`)}
                />
                <div className="border-t border-[#E5E2DA] px-6">
                  <Pagination
                    page={page}
                    totalPages={totalPages}
                    pageSize={pageSize}
                    totalItems={vehicles.length}
                    onPageChange={goToPage}
                    onPageSizeChange={changePageSize}
                  />
                </div>
              </>
            )}
          </Card>
        </>
      )}

      {/* Delete Confirmation Modal */}
      <Modal
        open={deleteModalOpen}
        onClose={() => setDeleteModalOpen(false)}
        title="Delete Vehicle Profile"
        description="Are you sure you want to remove this vehicle? This action cannot be undone."
        closable={!deleting}
        footer={
          <>
            <Button variant="outline" onClick={() => setDeleteModalOpen(false)} disabled={deleting}>
              Cancel
            </Button>
            <Button variant="danger" onClick={handleConfirmDelete} loading={deleting}>
              Delete
            </Button>
          </>
        }
      >
        {vehicleToDelete && (
          <div className="flex items-center gap-3 p-4 bg-[#B91C1C]/[0.06] border border-[#B91C1C]/20 rounded-[8px]">
            <ShieldAlert className="h-5 w-5 text-[#B91C1C] flex-shrink-0" />
            <div>
              <p className="text-sm font-semibold text-[#1C1F22]">
                Removing {vehicleToDelete.license_plate}
              </p>
              <p className="text-xs text-[#525860]">
                {vehicleToDelete.make} {vehicleToDelete.model} ({vehicleToDelete.year})
              </p>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
