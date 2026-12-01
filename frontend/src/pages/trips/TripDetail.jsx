import React, { useState, useEffect, lazy, Suspense, useCallback } from 'react';
import { useNavigate, useParams, Link } from 'react-router-dom';
import {
  ArrowLeft, Edit3, MapPin, Clock, Route, CheckCircle, Navigation, Info, Brain,
  AlertTriangle, RefreshCw, IndianRupee, Check, X
} from 'lucide-react';
import {
  getTripById,
  updateTripStatus,
  getActiveTripRoute,
  getTripRouteVersions,
  getTripDeviations,
  acknowledgeTripDeviation,
  resolveTripDeviation,
  recalculateTripRoute,
  approveTripRoute,
  getTripExpenses,
  retryTripTelemetry,
} from '@/api/tripApi';
import api from '@/api/client';
import { locationApi } from '@/api/locationApi';
import { RouteMap } from '@/components/trip/RouteMap';
import { Button } from '@/components/ui/Button';
import { Card, CardHeader, CardTitle } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Loader } from '@/components/ui/Loader';
import { ErrorState } from '@/components/shared/ErrorState';
import { useToast } from '@/components/ui/Toast';
import { Modal } from '@/components/ui/Modal';
import { Input, Select } from '@/components/ui/Input';
import './TripIntelligence.css';

const TripIntelligence = lazy(() => import('./TripIntelligence'));
const LiveTripHealthCard = lazy(() => import('./LiveTripHealthCard'));

export default function TripDetail() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { success, error } = useToast();

  const [trip, setTrip] = useState(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState(null);
  const [activeTab, setActiveTab] = useState('details');

  // Status Modal states
  const [statusModalOpen, setStatusModalOpen] = useState(false);
  const [newStatus, setNewStatus] = useState('');
  const [statusDesc, setStatusDesc] = useState('');
  const [updating, setUpdating] = useState(false);

  // Route & Deviations tab state
  const [activeRoute, setActiveRoute] = useState(null);
  const [routeVersions, setRouteVersions] = useState([]);
  const [deviations, setDeviations] = useState([]);
  const [recalcOptions, setRecalcOptions] = useState([]);
  const [routeLoading, setRouteLoading] = useState(false);
  const [recalculating, setRecalculating] = useState(false);

  // Expenses tab state
  const [expenses, setExpenses] = useState([]);
  const [expensesLoading, setExpensesLoading] = useState(false);
  const [retryingTelemetry, setRetryingTelemetry] = useState(false);

  const loadTrip = useCallback(async () => {
    setLoading(true);
    setErr(null);
    try {
      const data = await getTripById(id);
      setTrip(data);
    } catch (e) {
      setErr(e);
      error('Load Error', 'Failed to retrieve trip details.');
    } finally {
      setLoading(false);
    }
  }, [id]);

  const loadRouteAndDeviations = useCallback(async () => {
    setRouteLoading(true);
    try {
      const [actRes, verRes, devRes] = await Promise.allSettled([
        getActiveTripRoute(id),
        getTripRouteVersions(id),
        getTripDeviations(id),
      ]);
      if (actRes.status === 'fulfilled') setActiveRoute(actRes.value);
      if (verRes.status === 'fulfilled') setRouteVersions(verRes.value || []);
      if (devRes.status === 'fulfilled') setDeviations(devRes.value || []);
    } finally {
      setRouteLoading(false);
    }
  }, [id]);

  const loadExpenses = useCallback(async () => {
    setExpensesLoading(true);
    try {
      const list = await getTripExpenses(id);
      setExpenses(list || []);
    } catch (e) {
      error('Expenses Error', e.message || 'Could not load trip expenses.');
    } finally {
      setExpensesLoading(false);
    }
  }, [id]);

  useEffect(() => {
    loadTrip();
  }, [loadTrip]);

  useEffect(() => {
    if (activeTab === 'route') {
      loadRouteAndDeviations();
    } else if (activeTab === 'expenses') {
      loadExpenses();
    }
  }, [activeTab, loadRouteAndDeviations, loadExpenses]);

  const handleUpdateStatus = async () => {
    if (!newStatus) return;
    setUpdating(true);
    try {
      const updatedTrip = await updateTripStatus(trip.id, newStatus, statusDesc);
      setTrip(updatedTrip);
      success('Status Updated', `Successfully transitioned trip to status: ${newStatus.toUpperCase()}`);
      setStatusModalOpen(false);
      setNewStatus('');
      setStatusDesc('');
    } catch (e) {
      error('Update Error', e.message || 'Failed to update trip status.');
    } finally {
      setUpdating(false);
    }
  };

  const handleRecalculateRoute = async () => {
    setRecalculating(true);
    try {
      const res = await recalculateTripRoute(trip.id, {
        current_lat: trip.current_lat || undefined,
        current_lng: trip.current_lng || undefined,
        reason: 'Dispatcher live route recalculation',
      });
      setRecalcOptions(res.routes || []);
      success('Route Recalculated', `${(res.routes || []).length} alternative route(s) calculated.`);
    } catch (e) {
      error('Recalculation Failed', e.message || 'Unable to recalculate route from current position.');
    } finally {
      setRecalculating(false);
    }
  };

  const handleApproveRecalcRoute = async (routeOpt) => {
    try {
      await approveTripRoute(trip.id, {
        route_option_id: routeOpt.id,
        route_data: routeOpt,
        selection_reason: 'Approved by dispatcher during live trip review',
      });
      setRecalcOptions([]);
      success('Route Approved', 'New route version persisted and pushed to driver.');
      loadRouteAndDeviations();
      loadTrip();
    } catch (e) {
      error('Approval Failed', e.message || 'Could not approve route version.');
    }
  };

  const handleAcknowledgeDeviation = async (eventId) => {
    try {
      await acknowledgeTripDeviation(trip.id, eventId);
      success('Acknowledged', 'Deviation incident acknowledged.');
      loadRouteAndDeviations();
    } catch (e) {
      error('Action Failed', e.message || 'Could not acknowledge deviation.');
    }
  };

  const handleResolveDeviation = async (eventId, resolutionStatus) => {
    try {
      await resolveTripDeviation(trip.id, eventId, {
        manager_notes: resolutionStatus === 'APPROVED_DETOUR' ? 'Approved operational detour' : 'Resolved by dispatcher',
        resolution_status: resolutionStatus,
      });
      success('Updated', `Incident marked as ${resolutionStatus.replace('_', ' ')}.`);
      loadRouteAndDeviations();
    } catch (e) {
      error('Action Failed', e.message || 'Could not resolve deviation.');
    }
  };

  const handleApproveExpense = async (expenseId) => {
    try {
      await api.expenses.approve(expenseId, {});
      success('Expense Approved', 'Expense included in trip financials.');
      loadExpenses();
    } catch (e) {
      error('Approval Failed', e.message || 'Could not approve expense.');
    }
  };

  const handleRejectExpense = async (expenseId) => {
    try {
      await api.expenses.reject(expenseId, { rejection_reason: 'Rejected during trip audit review' });
      success('Expense Rejected', 'Expense excluded from trip financials.');
      loadExpenses();
    } catch (e) {
      error('Rejection Failed', e.message || 'Could not reject expense.');
    }
  };

  const handleRetryTelemetry = async () => {
    setRetryingTelemetry(true);
    try {
      const updated = await retryTripTelemetry(trip.id);
      setTrip(updated);
      success('Telemetry Finalized', 'GPS distance and fuel consumption synchronized.');
    } catch (e) {
      error('Telemetry Error', e.message || 'Could not finalize trip telemetry.');
    } finally {
      setRetryingTelemetry(false);
    }
  };

  const getStatusVariant = (status) => {
    if (status === 'on-trip') return 'brand';
    if (status === 'completed') return 'success';
    if (status === 'scheduled' || status === 'paused') return 'warning';
    if (status === 'cancelled') return 'danger';
    return 'neutral';
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center py-24">
        <Loader size="lg" />
      </div>
    );
  }

  if (err || !trip) {
    return (
      <ErrorState
        title="Trip Not Found"
        message={err?.message || 'The requested trip record could not be loaded.'}
        onRetry={loadTrip}
      />
    );
  }

  const rawStatus = trip.raw_status || (trip.status === 'on-trip' ? 'IN_PROGRESS' : trip.status === 'scheduled' ? 'CREATED' : trip.status.toUpperCase());
  const isTerminal = rawStatus === 'COMPLETED' || rawStatus === 'CANCELLED';
  const statusOptionsByState = {
    CREATED: [
      { value: 'on-trip', label: 'Start Trip (In Progress)' },
      { value: 'cancelled', label: 'Cancel Trip' },
    ],
    IN_PROGRESS: [
      { value: 'paused', label: 'Pause Trip' },
      { value: 'completed', label: 'Complete Trip' },
      { value: 'cancelled', label: 'Cancel Trip' },
    ],
    PAUSED: [
      { value: 'on-trip', label: 'Resume Trip (In Progress)' },
      { value: 'completed', label: 'Complete Trip' },
      { value: 'cancelled', label: 'Cancel Trip' },
    ],
  };
  const statusOptions = statusOptionsByState[rawStatus] || [];

  const isTripActive = rawStatus === 'IN_PROGRESS' || trip.status === 'on-trip';
  const isTripLive = isTripActive || rawStatus === 'PAUSED' || trip.status === 'paused';
  const mapPolyline = locationApi.decodePolyline(activeRoute?.polyline || trip.route_polyline);
  const mapOrigin = trip.origin_lat && trip.origin_lng ? { lat: trip.origin_lat, lng: trip.origin_lng, address: trip.start_point } : null;
  const mapDest = trip.destination_lat && trip.destination_lng ? { lat: trip.destination_lat, lng: trip.destination_lng, address: trip.end_point } : null;
  const mapCurrentPos = trip.current_lat && trip.current_lng ? { lat: trip.current_lat, lng: trip.current_lng, label: trip.truck_plate || 'Vehicle' } : null;

  return (
    <div className="space-y-6">
      {/* Top Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <Button
            variant="outline"
            size="sm"
            icon={<ArrowLeft className="h-4 w-4" />}
            onClick={() => navigate('/dashboard/trips')}
          />
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-xl font-bold text-content">{trip.route_name || trip.trip_id}</h1>
              <Badge variant={getStatusVariant(trip.status)}>
                {trip.status.toUpperCase()}
              </Badge>
            </div>
            <p className="text-xs text-content-secondary mt-1">
              Vehicle: {trip.truck_id ? (
                <Link to={`/dashboard/vehicles/${trip.truck_id}`} className="font-mono underline text-brand-600 hover:text-brand-700">{trip.truck_plate}</Link>
              ) : (
                <span>Unassigned</span>
              )} • Driver: {trip.driver_name}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {rawStatus === 'COMPLETED' && (trip.actual_distance == null || trip.actual_fuel_liters == null) && (
            <Button
              variant="outline"
              icon={<RefreshCw className="h-4 w-4" />}
              onClick={handleRetryTelemetry}
              loading={retryingTelemetry}
            >
              Finalize Telemetry
            </Button>
          )}
          {!isTerminal && (
            <Button
              variant="outline"
              icon={<Edit3 className="h-4 w-4" />}
              onClick={() => setStatusModalOpen(true)}
            >
              Update Status
            </Button>
          )}
        </div>
      </div>

      {/* ══════ Tab Navigation ══════ */}
      <div className="ti-tab-nav">
        <button
          className={`ti-tab-btn ${activeTab === 'details' ? 'active' : ''}`}
          onClick={() => setActiveTab('details')}
        >
          Trip Details
        </button>
        <button
          className={`ti-tab-btn ${activeTab === 'route' ? 'active' : ''}`}
          onClick={() => setActiveTab('route')}
        >
          <span className="flex items-center gap-1.5">
            <Route className="h-3.5 w-3.5" />
            Route & Deviations
          </span>
        </button>
        <button
          className={`ti-tab-btn ${activeTab === 'expenses' ? 'active' : ''}`}
          onClick={() => setActiveTab('expenses')}
        >
          <span className="flex items-center gap-1.5">
            <IndianRupee className="h-3.5 w-3.5" />
            Expenses
          </span>
        </button>
        <button
          className={`ti-tab-btn ${activeTab === 'intelligence' ? 'active' : ''}`}
          onClick={() => setActiveTab('intelligence')}
        >
          <span className="flex items-center gap-1.5">
            <Brain className="h-3.5 w-3.5" />
            Trip Intelligence
          </span>
        </button>
      </div>

      {/* ══════ Tab Content ══════ */}
      {activeTab === 'details' ? (
        <>
          {/* Stats Cards Grid — existing content preserved exactly */}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            <Card className="space-y-4 lg:col-span-1">
              <CardHeader>
                <CardTitle className="text-base flex items-center gap-2">
                  <Info className="h-4 w-4 text-brand-600" />
                  Trip Manifest Specs
                </CardTitle>
              </CardHeader>
              <div className="space-y-3.5 text-sm">
                <div className="flex justify-between items-center py-1 border-b border-border">
                  <span className="text-content-secondary">Origin</span>
                  <span className="font-medium text-content text-right max-w-[60%] truncate">{trip.start_point || '—'}</span>
                </div>
                <div className="flex justify-between items-center py-1 border-b border-border">
                  <span className="text-content-secondary">Destination</span>
                  <span className="font-medium text-content text-right max-w-[60%] truncate">{trip.end_point || '—'}</span>
                </div>
                <div className="flex justify-between items-center py-1 border-b border-border">
                  <span className="text-content-secondary">Total Route Distance</span>
                  <span className="font-semibold text-content">{trip.distance_km != null ? `${trip.distance_km} km` : '—'}</span>
                </div>
                <div className="flex justify-between items-center py-1 border-b border-border">
                  <span className="text-content-secondary">Dispatch Timestamp</span>
                  <span className="font-medium text-content">
                    {trip.start_date || trip.planned_start_time
                      ? new Date(trip.start_date || trip.planned_start_time).toLocaleDateString()
                      : '—'}
                  </span>
                </div>
                {trip.estimated_arrival_time && isTripActive && (
                  <div className="flex justify-between items-center py-1 border-b border-border bg-brand-50 rounded px-1 -mx-1">
                    <span className="text-brand-700 font-medium">Live ETA (Traffic)</span>
                    <span className="font-bold text-brand-700">{new Date(trip.estimated_arrival_time).toLocaleString()}</span>
                  </div>
                )}
                <div className="flex justify-between items-center py-1">
                  <span className="text-content-secondary">Delivery Date</span>
                  <span className="font-medium text-content">
                    {trip.end_date || trip.actual_end_time
                      ? new Date(trip.end_date || trip.actual_end_time).toLocaleDateString()
                      : (trip.expected_delivery || trip.planned_end_time)
                      ? `${new Date(trip.expected_delivery || trip.planned_end_time).toLocaleDateString()} (Est.)`
                      : '—'}
                  </span>
                </div>
              </div>
            </Card>

            {/* Timeline Log Card */}
            <Card className="lg:col-span-2">
              <CardHeader>
                <CardTitle className="text-base flex items-center gap-2">
                  <Navigation className="h-4 w-4 text-brand-600 animate-pulse" />
                  Trip Timeline Track
                </CardTitle>
              </CardHeader>
              
              <div className="relative pl-6 space-y-6 before:absolute before:left-2.5 before:top-2 before:bottom-2 before:w-0.5 before:bg-border">
                {trip.timeline.map((item, idx) => {
                  const isLast = idx === trip.timeline.length - 1;
                  return (
                    <div key={idx} className="relative">
                      <div className={`absolute -left-6 top-1.5 w-3.5 h-3.5 rounded-full border-2 border-white shadow-sm ${isLast ? 'bg-brand-600 scale-110' : 'bg-content-muted'}`} />
                      <div>
                        <div className="flex items-center gap-2">
                          <span className={`text-xs font-semibold ${isLast ? 'text-brand-600' : 'text-content'}`}>
                            {item.status}
                          </span>
                          <span className="text-[10px] text-content-secondary">
                            {new Date(item.time).toLocaleString()}
                          </span>
                        </div>
                        <p className="text-xs text-content-secondary mt-1">{item.description}</p>
                      </div>
                    </div>
                  );
                })}
              </div>
            </Card>
          </div>

          {/* Live Trip Intelligence Card - IN PROGRESS / PAUSED ONLY */}
          {isTripLive && (
            <Suspense fallback={<Loader />}>
              <LiveTripHealthCard tripId={trip.id} />
            </Suspense>
          )}

          {/* GPS Tracking & Route Playback Action Card */}
          <Card className="p-6 bg-gradient-to-r from-slate-50 via-white to-brand-50/30 border border-slate-200 shadow-sm rounded-xl">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
              <div className="flex items-start gap-3.5">
                <div className="p-2.5 rounded-xl bg-brand-500/10 text-brand-600 border border-brand-200">
                  <Navigation className="w-6 h-6 animate-pulse" />
                </div>
                <div>
                  <h4 className="text-sm font-bold text-slate-800">
                    Historical GPS Route & Timeline Playback
                  </h4>
                  <p className="text-xs text-slate-500 mt-0.5 max-w-md">
                    {trip.current_lat && trip.current_lng
                      ? `Last observed telemetry ping: ${trip.current_lat.toFixed(5)}, ${trip.current_lng.toFixed(5)}.`
                      : 'Inspect recorded breadcrumbs, detect stops and GPS gaps, and replay the chronological driver route on an interactive map.'}
                  </p>
                </div>
              </div>

              <Button
                variant="primary"
                icon={<Navigation className="h-4 w-4" />}
                onClick={() =>
                  navigate(
                    `/dashboard?driver_id=${trip.driver_id || ''}&trip_id=${trip.trip_id || trip.id}&expand=true`
                  )
                }
              >
                Open GPS Tracking Workspace
              </Button>
            </div>
          </Card>
        </>
      ) : activeTab === 'route' ? (
        <div className="space-y-6">
          <Card>
            <CardHeader className="flex flex-row items-center justify-between gap-4">
              <CardTitle className="text-base flex items-center gap-2">
                <Route className="h-4 w-4 text-brand-600" />
                Approved Route & Live Corridor Map
              </CardTitle>
              {isTripLive && (
                <Button
                  size="sm"
                  variant="outline"
                  icon={<RefreshCw className="h-3.5 w-3.5" />}
                  onClick={handleRecalculateRoute}
                  loading={recalculating}
                >
                  Recalculate From Position
                </Button>
              )}
            </CardHeader>
            <div className="p-4 pt-0 space-y-4">
              {mapOrigin && mapDest ? (
                <RouteMap
                  origin={mapOrigin}
                  destination={mapDest}
                  routePolyline={mapPolyline}
                  currentPosition={mapCurrentPos}
                  deviationMarkers={deviations}
                  className="h-[380px]"
                />
              ) : (
                <div className="p-8 text-center text-sm text-content-muted border border-dashed rounded-lg">
                  Origin or destination coordinates unavailable for map rendering.
                </div>
              )}

              {recalcOptions.length > 0 && (
                <div className="p-3 rounded-lg bg-brand-50/50 border border-brand-200 space-y-2">
                  <p className="text-xs font-semibold text-brand-800">Recalculated Route Options (Approve to push to driver)</p>
                  <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
                    {recalcOptions.map((opt) => (
                      <div key={opt.id} className="p-2.5 bg-white rounded border border-border text-xs space-y-1.5">
                        <div className="font-semibold text-content">{opt.category_label}</div>
                        <div className="text-content-secondary">
                          {opt.distance_km?.toFixed(0)} km • {opt.duration_hours?.toFixed(1)} hrs
                        </div>
                        <Button size="sm" variant="primary" className="w-full" onClick={() => handleApproveRecalcRoute(opt)}>
                          Approve & Push
                        </Button>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </Card>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <Card>
              <CardHeader>
                <CardTitle className="text-base flex items-center gap-2">
                  <AlertTriangle className="h-4 w-4 text-amber-500" />
                  Corridor Deviations ({deviations.length})
                </CardTitle>
              </CardHeader>
              <div className="p-4 pt-0 space-y-3">
                {routeLoading ? (
                  <Loader size="sm" />
                ) : deviations.length === 0 ? (
                  <p className="text-sm text-content-muted">No corridor deviation events recorded for this trip.</p>
                ) : (
                  deviations.map((dev) => (
                    <div key={dev.event_id} className="p-3 rounded-lg border border-border bg-surface-secondary space-y-2 text-xs">
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <Badge variant={dev.severity === 'CRITICAL' ? 'danger' : 'warning'} size="sm">{dev.severity}</Badge>
                          <span className="font-semibold text-content">{dev.status}</span>
                        </div>
                        <span className="font-mono text-content-secondary">{Math.round(dev.distance_from_route_meters)}m offset</span>
                      </div>
                      {dev.driver_explanation_notes && (
                        <p className="text-content-secondary">Driver note ({dev.driver_explanation_category}): {dev.driver_explanation_notes}</p>
                      )}
                      {['SUSPECTED', 'CONFIRMED', 'OBSTRUCTION_REPORTED'].includes(dev.status) && (
                        <div className="flex flex-wrap gap-2 pt-1">
                          {!dev.acknowledged_at && (
                            <Button size="sm" variant="outline" onClick={() => handleAcknowledgeDeviation(dev.event_id)}>
                              Acknowledge
                            </Button>
                          )}
                          <Button size="sm" variant="outline" onClick={() => handleResolveDeviation(dev.event_id, 'APPROVED_DETOUR')}>
                            Approve Detour
                          </Button>
                          <Button size="sm" variant="primary" onClick={() => handleResolveDeviation(dev.event_id, 'RESOLVED')}>
                            Resolve
                          </Button>
                        </div>
                      )}
                    </div>
                  ))
                )}
              </div>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle className="text-base flex items-center gap-2">
                  <Clock className="h-4 w-4 text-brand-600" />
                  Route Versions ({routeVersions.length})
                </CardTitle>
              </CardHeader>
              <div className="p-4 pt-0 space-y-2.5">
                {routeLoading ? (
                  <Loader size="sm" />
                ) : routeVersions.length === 0 ? (
                  <p className="text-sm text-content-muted">Using initial trip polyline.</p>
                ) : (
                  routeVersions.map((rv) => (
                    <div key={rv.id} className="p-3 rounded-lg border border-border flex items-center justify-between text-xs">
                      <div>
                        <span className="font-semibold text-content">v{rv.version_number} — {rv.route_type}</span>
                        <span className="block text-content-muted mt-0.5">
                          {rv.distance_km?.toFixed(0)} km • {rv.duration_hours?.toFixed(1)}h • {rv.routing_provider}
                        </span>
                      </div>
                      <Badge variant={rv.status === 'APPROVED' ? 'success' : 'neutral'} size="sm">{rv.status}</Badge>
                    </div>
                  ))
                )}
              </div>
            </Card>
          </div>
        </div>
      ) : activeTab === 'expenses' ? (
        <Card>
          <CardHeader className="flex flex-row items-center justify-between gap-4">
            <CardTitle className="text-base flex items-center gap-2">
              <IndianRupee className="h-4 w-4 text-brand-600" />
              Trip Expenses & Review ({expenses.length})
            </CardTitle>
            <Button size="sm" variant="outline" onClick={loadExpenses} loading={expensesLoading}>
              Refresh
            </Button>
          </CardHeader>
          <div className="p-4 pt-0">
            {expensesLoading ? (
              <div className="flex justify-center py-8"><Loader size="md" /></div>
            ) : expenses.length === 0 ? (
              <p className="text-sm text-content-muted py-6 text-center">No expenses submitted for this trip yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-border text-xs text-content-secondary">
                      <th className="text-left py-2">Title / Category</th>
                      <th className="text-left py-2">Date</th>
                      <th className="text-right py-2">Amount</th>
                      <th className="text-center py-2">Status</th>
                      <th className="text-right py-2">Review</th>
                    </tr>
                  </thead>
                  <tbody>
                    {expenses.map((exp) => (
                      <tr key={exp.id} className="border-b border-border/50 last:border-0">
                        <td className="py-2.5">
                          <span className="font-medium text-content block">{exp.title || exp.category}</span>
                          <span className="text-xs text-content-muted">{exp.category}</span>
                        </td>
                        <td className="py-2.5 text-xs text-content-secondary">
                          {exp.expense_date ? new Date(exp.expense_date).toLocaleDateString() : '—'}
                        </td>
                        <td className="py-2.5 text-right font-semibold text-content">
                          ₹{Number(exp.amount || 0).toLocaleString('en-IN')}
                        </td>
                        <td className="py-2.5 text-center">
                          <Badge
                            variant={exp.status === 'APPROVED' ? 'success' : exp.status === 'REJECTED' ? 'danger' : 'warning'}
                            size="sm"
                          >
                            {exp.status}
                          </Badge>
                        </td>
                        <td className="py-2.5 text-right">
                          {['PENDING', 'SUBMITTED', 'NEEDS_CORRECTION'].includes(exp.status) ? (
                            <div className="inline-flex items-center gap-1">
                              <Button size="sm" variant="ghost" title="Approve" icon={<Check className="h-4 w-4 text-green-600" />} onClick={() => handleApproveExpense(exp.id)} />
                              <Button size="sm" variant="ghost" title="Reject" icon={<X className="h-4 w-4 text-red-600" />} onClick={() => handleRejectExpense(exp.id)} />
                            </div>
                          ) : (
                            <span className="text-xs text-content-muted">—</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </Card>
      ) : (
        /* ══════ Trip Intelligence Tab ══════ */
        <Suspense fallback={
          <div className="flex items-center justify-center py-24">
            <Loader size="lg" />
          </div>
        }>
          <TripIntelligence tripId={trip.id} trip={trip} />
        </Suspense>
      )}

      {/* Update Status Modal — always available regardless of tab */}
      <Modal
        open={statusModalOpen}
        onClose={() => setStatusModalOpen(false)}
        title="Update Trip Status"
        description="Select next state checkpoint and add update notes."
        closable={!updating}
        footer={
          <>
            <Button variant="outline" onClick={() => setStatusModalOpen(false)} disabled={updating}>
              Cancel
            </Button>
            <Button variant="primary" onClick={handleUpdateStatus} loading={updating} disabled={!newStatus}>
              Submit Update
            </Button>
          </>
        }
      >
        <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); handleUpdateStatus(); }}>
          <Select
            label="Target Status"
            placeholder="-- Choose Status --"
            options={statusOptions}
            value={newStatus}
            onChange={(e) => setNewStatus(e.target.value)}
            required
          />

          <Input
            label="Timeline Description Notes"
            placeholder="e.g. Checked in at Udaipur weighbridge; cargo status OK."
            value={statusDesc}
            onChange={(e) => setStatusDesc(e.target.value)}
          />
        </form>
      </Modal>
    </div>
  );
}
