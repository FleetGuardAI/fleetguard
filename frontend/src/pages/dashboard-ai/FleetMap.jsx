import React, { useMemo, useState, useEffect, useRef, useCallback } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Map as GoogleMap, AdvancedMarker, InfoWindow } from '@vis.gl/react-google-maps';
import {
  Navigation,
  Maximize2,
  Minimize2,
  RefreshCw,
  BarChart3,
  ChevronLeft,
  ChevronRight,
  LocateFixed,
  Layers,
  Play,
  Square,
  Coffee,
  AlertTriangle,
  ExternalLink,
  Copy,
  Check,
  Truck,
  Users,
  AlertCircle,
} from 'lucide-react';
import { cn } from '@/utils/cn';
import { classifyGpsFreshness, isValidCoord } from '@/utils/coords';
import { DEFAULT_INDIA_CENTER } from '@/config/maps';
import {
  GoogleBoundsFitter,
  GoogleMapPanFollower,
  GooglePolyline,
  MapQuotaFallbackView,
  SafeGoogleMapGuard,
  useMapsRuntime,
} from '@/components/maps/GoogleMapsShell';

// Telematics and Date Utilities
import {
  getTrackingDrivers,
  getDriverTrips,
  getDriverLocations,
  getDriverAnalytics,
  getTripRoute,
} from '@/api/telematicsApi';
import { getTimeFilterRange, formatDateTime, formatDurationMinutes } from '@/utils/dateTime';

// Tracking Subcomponents
import { DriverSidebar } from '../tracking/DriverSidebar';
import { DriverTripsList } from '../tracking/DriverTripsList';
import { TimeFilterBar } from '../tracking/TimeFilterBar';
import { PlaybackControls } from '../tracking/PlaybackControls';
import { TripAnalyticsDrawer } from '../tracking/TripAnalyticsDrawer';

function LiveTruckPin({ truck, isSelected }) {
  const freshness = truck.freshness_status || classifyGpsFreshness(truck.lastUpdate);
  const speedKmh = truck.speed_kmh ?? (truck.speed != null ? Math.round(truck.speed * 3.6 * 10) / 10 : null);
  const isMoving = truck.status === 'active' || (speedKmh != null && speedKmh > 0);
  const bg =
    freshness === 'OFFLINE'
      ? '#64748B'
      : freshness === 'STALE'
      ? '#D97706'
      : isMoving
      ? '#059669'
      : '#0284C7';
  const badgeText = freshness === 'LIVE' ? (truck.status === 'idle' && !isMoving ? 'IDLE' : 'LIVE') : freshness;
  const heading = Number.isFinite(truck.heading) ? truck.heading : 0;
  const regLabel = truck.vehicle_registration || truck.driver_name || truck.id;

  return (
    <div
      style={{
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        cursor: 'pointer',
      }}
      title={`${regLabel} • ${badgeText}${speedKmh > 0 ? ` • ${speedKmh} km/h` : ''}`}
    >
      <div
        style={{
          background: bg,
          color: '#ffffff',
          borderRadius: '8px',
          padding: '3px 7px',
          fontSize: '10px',
          fontWeight: 700,
          whiteSpace: 'nowrap',
          border: `2px solid ${isSelected ? '#3B82F6' : '#ffffff'}`,
          boxShadow: '0 2px 6px rgba(0,0,0,0.25)',
          display: 'flex',
          alignItems: 'center',
          gap: '4px',
        }}
      >
        <span
          style={{
            display: 'inline-block',
            transform: `rotate(${heading}deg)`,
            fontSize: '10px',
            lineHeight: 1,
          }}
        >
          ▲
        </span>
        <span>{regLabel}</span>
        <span style={{ opacity: 0.9, fontSize: '9px' }}>• {badgeText}</span>
      </div>
      <div
        style={{
          width: 0,
          height: 0,
          borderLeft: '5px solid transparent',
          borderRight: '5px solid transparent',
          borderTop: `6px solid ${bg}`,
          marginTop: '-1px',
        }}
      />
    </div>
  );
}

export function FleetMap({
  trucks = [],
  onRefresh = null,
  isRefreshing = false,
  onExpandedChange = null,
}) {
  const [searchParams, setSearchParams] = useSearchParams();
  const { mapId, mapError } = useMapsRuntime();

  // ── Expand/Collapse State ──────────────────────────────────────────────────
  const [isExpanded, setIsExpanded] = useState(() => searchParams.get('expand') === 'true');
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [analyticsDrawerOpen, setAnalyticsDrawerOpen] = useState(false);
  const [showAllPointDots, setShowAllPointDots] = useState(false);
  const [hoveredTruckId, setHoveredTruckId] = useState(null);
  const [activeInfoPopup, setActiveInfoPopup] = useState(null);

  useEffect(() => {
    if (onExpandedChange) {
      onExpandedChange(isExpanded);
    }
  }, [isExpanded, onExpandedChange]);

  const validLiveTrucks = useMemo(
    () =>
      (trucks || []).filter((truck) => isValidCoord(truck.lat, truck.lng)),
    [trucks]
  );

  // ── Historical Tracking State ──────────────────────────────────────────────
  const [drivers, setDrivers] = useState([]);
  const [selectedDriver, setSelectedDriver] = useState(null);
  const [driverTrips, setDriverTrips] = useState([]);
  const [selectedTrip, setSelectedTrip] = useState(null);

  // Time filters
  const [timePreset, setTimePreset] = useState('7d');
  const [activeDateRange, setActiveDateRange] = useState(() => getTimeFilterRange('7d'));

  // Telemetry data
  const [locations, setLocations] = useState([]);
  const [gaps, setGaps] = useState([]);
  const [stops, setStops] = useState([]);
  const [analytics, setAnalytics] = useState(null);
  const [selectedPoint, setSelectedPoint] = useState(null);
  const [fitTrigger, setFitTrigger] = useState(0);

  // Loading and error states
  const [isLoadingDrivers, setIsLoadingDrivers] = useState(false);
  const [isLoadingTrips, setIsLoadingTrips] = useState(false);
  const [isLoadingLocations, setIsLoadingLocations] = useState(false);
  const [errorMessage, setErrorMessage] = useState(null);
  const [driversError, setDriversError] = useState(null);
  const [tripsError, setTripsError] = useState(null);
  const [telemetryError, setTelemetryError] = useState(null);

  useEffect(() => {
    const liveByDriver = new Map((trucks || []).map((truck) => [String(truck.id), truck]));
    const mergeLocation = (driver) => {
      const live = liveByDriver.get(String(driver.id));
      const liveTime = Date.parse(live?.lastUpdate || '');
      const driverTime = Date.parse(driver.last_location_at || '');
      if (
        !live ||
        !Number.isFinite(liveTime) ||
        (Number.isFinite(driverTime) && driverTime >= liveTime)
      ) {
        return driver;
      }
      return {
        ...driver,
        last_location_at: live.lastUpdate,
        last_known_lat: live.lat,
        last_known_lng: live.lng,
        vehicle_id: live.vehicle_id ?? driver.vehicle_id,
        vehicle_registration: live.vehicle_registration ?? driver.vehicle_registration,
      };
    };

    setDrivers((current) => {
      let changed = false;
      const updated = current.map((driver) => {
        const merged = mergeLocation(driver);
        if (merged !== driver) changed = true;
        return merged;
      });
      return changed ? updated : current;
    });
    setSelectedDriver((current) => (current ? mergeLocation(current) : current));
  }, [trucks]);

  // Driver Sidebar filter controls
  const [driverSearchTerm, setDriverSearchTerm] = useState('');
  const [driverDutyStatus, setDriverDutyStatus] = useState('all');
  const [driverSortBy, setDriverSortBy] = useState('latest_activity');
  const [driverHasTripsFilter, setDriverHasTripsFilter] = useState(false);

  // ── Playback State & Request Cancellation Refs ─────────────────────────────
  const [playbackIndex, setPlaybackIndex] = useState(0);
  const [isPlaying, setIsPlaying] = useState(false);
  const [speedMultiplier, setSpeedMultiplier] = useState(1);
  const playbackTimerRef = useRef(null);
  const tripsAbortRef = useRef(null);
  const telemetryAbortRef = useRef(null);
  const tripsRequestIdRef = useRef(0);
  const telemetryRequestIdRef = useRef(0);

  // Coordinates copy feedback
  const [copiedCoords, setCopiedCoords] = useState(false);

  // Default center (India centroid or first reported truck coordinates)
  const defaultCenter = useMemo(() => {
    if (validLiveTrucks.length > 0) {
      return { lat: validLiveTrucks[0].lat, lng: validLiveTrucks[0].lng };
    }
    return DEFAULT_INDIA_CENTER;
  }, [validLiveTrucks]);

  // Clean up timers and in-flight requests on component unmount
  useEffect(() => {
    return () => {
      if (tripsAbortRef.current) tripsAbortRef.current.abort();
      if (telemetryAbortRef.current) telemetryAbortRef.current.abort();
      if (playbackTimerRef.current) clearTimeout(playbackTimerRef.current);
    };
  }, []);

  // ── Escape Key Handler to exit expanded mode ──────────────────────────────
  useEffect(() => {
    const handleKeyDown = (e) => {
      if (e.key === 'Escape' && isExpanded) {
        setIsExpanded(false);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isExpanded]);

  const toggleExpanded = () => {
    setIsExpanded((prev) => {
      const next = !prev;
      if (next) {
        setSearchParams((params) => {
          params.set('expand', 'true');
          return params;
        });
      } else {
        setSearchParams((params) => {
          params.delete('expand');
          return params;
        });
      }
      return next;
    });
  };

  // ── Fetch Drivers when expanded or URL specifies ───────────────────────────
  const loadDriversList = useCallback(async () => {
    setIsLoadingDrivers(true);
    setDriversError(null);
    setErrorMessage(null);
    try {
      const data = await getTrackingDrivers();
      setDrivers(data || []);

      const driverIdParam = searchParams.get('driver_id');
      if (driverIdParam) {
        const found = (data || []).find((d) => String(d.id) === String(driverIdParam));
        if (found) {
          setSelectedDriver(found);
          return;
        }
        setSelectedDriver({
          id: Number(driverIdParam) || driverIdParam,
          name: `Driver #${driverIdParam}`,
        });
        return;
      }

      if (!selectedDriver && data && data.length > 0) {
        setSelectedDriver(data[0]);
      }
    } catch (err) {
      if (err.name !== 'AbortError') {
        const msg = err.message || 'Failed to load fleet drivers.';
        setDriversError(msg);
        setErrorMessage(msg);
      }
    } finally {
      setIsLoadingDrivers(false);
    }
  }, [searchParams, selectedDriver]);

  useEffect(() => {
    if (isExpanded) {
      loadDriversList();
    }
  }, [isExpanded]);

  // ── Load Driver Trips Independently ────────────────────────────────────────
  const loadDriverTripsData = useCallback(
    async (driverId, targetTripId = null) => {
      if (!driverId) return;

      if (tripsAbortRef.current) {
        tripsAbortRef.current.abort();
      }
      const controller = new AbortController();
      tripsAbortRef.current = controller;
      const signal = controller.signal;
      const currentReqId = ++tripsRequestIdRef.current;

      setIsLoadingTrips(true);
      setTripsError(null);

      try {
        const tripsData = await getDriverTrips(driverId, {}, signal);
        if (signal.aborted || currentReqId !== tripsRequestIdRef.current) return;

        const safeTrips = Array.isArray(tripsData) ? tripsData : [];
        setDriverTrips(safeTrips);

        const tripIdToFind = targetTripId || searchParams.get('trip_id');
        if (tripIdToFind) {
          const found = safeTrips.find(
            (t) =>
              String(t.id) === String(tripIdToFind) ||
              String(t.trip_id) === String(tripIdToFind)
          );
          if (found) {
            setSelectedTrip(found);
            loadDriverTelemetryData(driverId, found, null);
          } else {
            const fallbackTrip = { id: tripIdToFind, trip_id: tripIdToFind };
            setSelectedTrip(fallbackTrip);
            loadDriverTelemetryData(driverId, fallbackTrip, null);
          }
        }
      } catch (err) {
        if (err.name === 'AbortError' || signal.aborted) return;
        console.error('Error loading driver trips:', err);
        if (currentReqId === tripsRequestIdRef.current) {
          setTripsError(err.message || 'Failed to retrieve trip history.');
        }
      } finally {
        if (!signal.aborted && currentReqId === tripsRequestIdRef.current) {
          setIsLoadingTrips(false);
        }
      }
    },
    [searchParams]
  );

  // ── Load Driver GPS Telemetry Independently ────────────────────────────────
  const loadDriverTelemetryData = useCallback(async (driverId, trip = null, dateRange = null) => {
    if (!driverId) return;

    if (telemetryAbortRef.current) {
      telemetryAbortRef.current.abort();
    }
    const controller = new AbortController();
    telemetryAbortRef.current = controller;
    const signal = controller.signal;
    const currentReqId = ++telemetryRequestIdRef.current;

    setIsLoadingLocations(true);
    setTelemetryError(null);
    setIsPlaying(false);

    try {
      let locData = null;
      let anData = null;

      if (trip) {
        const tripPoints = await getTripRoute(trip.id || trip.trip_id, signal);
        if (signal.aborted || currentReqId !== telemetryRequestIdRef.current) return;
        locData = {
          points: tripPoints || [],
          gaps: [],
          stops: [],
          total_points: (tripPoints || []).length,
        };
        try {
          anData = await getDriverAnalytics(
            driverId,
            { trip_id: trip.trip_id || trip.id },
            signal
          );
        } catch (e) {
          if (e.name === 'AbortError') return;
          console.warn('Trip analytics unavailable:', e.message);
        }
      } else {
        const params = {
          start_time: dateRange?.startTime ? dateRange.startTime.toISOString() : undefined,
          end_time: dateRange?.endTime ? dateRange.endTime.toISOString() : undefined,
          downsample_max: 600,
        };
        const [locRes, anRes] = await Promise.all([
          getDriverLocations(driverId, params, signal).catch((e) => {
            if (e.name === 'AbortError') throw e;
            console.warn('Historical locations request failed:', e.message);
            return { points: [], gaps: [], stops: [], total_points: 0 };
          }),
          getDriverAnalytics(driverId, params, signal).catch((e) => {
            if (e.name === 'AbortError') throw e;
            console.warn('Driver analytics request failed:', e.message);
            return null;
          }),
        ]);
        if (signal.aborted || currentReqId !== telemetryRequestIdRef.current) return;
        locData = locRes;
        anData = anRes;
      }

      if (signal.aborted || currentReqId !== telemetryRequestIdRef.current) return;

      const points = (locData?.points || []).filter((p) =>
        isValidCoord(p?.latitude, p?.longitude)
      );
      setLocations(points);
      setGaps(locData?.gaps || []);
      setStops(locData?.stops || []);
      setAnalytics(anData);

      setPlaybackIndex(0);
      setSelectedPoint(points[0] || null);
      setFitTrigger((prev) => prev + 1);
    } catch (err) {
      if (err.name === 'AbortError' || signal.aborted) return;
      console.error('Error loading driver telemetry:', err);
      if (currentReqId === telemetryRequestIdRef.current) {
        setTelemetryError(err.message || 'Failed to retrieve GPS telemetry.');
      }
    } finally {
      if (!signal.aborted && currentReqId === telemetryRequestIdRef.current) {
        setIsLoadingLocations(false);
      }
    }
  }, []);

  const loadHistoricalTelemetry = useCallback(() => {
    if (selectedDriver?.id) {
      loadDriverTripsData(selectedDriver.id, selectedTrip?.trip_id || selectedTrip?.id);
      loadDriverTelemetryData(selectedDriver.id, selectedTrip, activeDateRange);
    } else {
      loadDriversList();
    }
  }, [
    selectedDriver?.id,
    selectedTrip,
    activeDateRange,
    loadDriverTripsData,
    loadDriverTelemetryData,
    loadDriversList,
  ]);

  useEffect(() => {
    if (isExpanded && selectedDriver?.id) {
      loadDriverTripsData(selectedDriver.id);
      loadDriverTelemetryData(selectedDriver.id, selectedTrip, activeDateRange);
    }
  }, [isExpanded, selectedDriver?.id]);

  useEffect(() => {
    if (isExpanded && selectedDriver?.id && !selectedTrip) {
      loadDriverTelemetryData(selectedDriver.id, null, activeDateRange);
    }
  }, [activeDateRange]);

  const handleSelectDriver = (driver) => {
    if (selectedDriver?.id === driver.id) return;
    setIsPlaying(false);
    setSelectedTrip(null);
    setSelectedPoint(null);
    setLocations([]);
    setGaps([]);
    setStops([]);
    setAnalytics(null);
    setActiveInfoPopup(null);
    setSelectedDriver(driver);
    setSearchParams((params) => {
      params.set('driver_id', driver.id);
      params.delete('trip_id');
      return params;
    });
    loadDriverTripsData(driver.id);
    loadDriverTelemetryData(driver.id, null, activeDateRange);
  };

  const handleSelectTrip = (trip) => {
    setSelectedTrip(trip);
    setSearchParams((params) => {
      params.set('trip_id', trip.trip_id || trip.id);
      return params;
    });
    if (selectedDriver) {
      loadDriverTelemetryData(selectedDriver.id, trip, null);
    }
  };

  const handleClearTrip = () => {
    setSelectedTrip(null);
    setSearchParams((params) => {
      params.delete('trip_id');
      return params;
    });
    if (selectedDriver) {
      loadDriverTelemetryData(selectedDriver.id, null, activeDateRange);
    }
  };

  const segments = useMemo(() => {
    if (!locations || locations.length === 0) return [];
    if (!gaps || gaps.length === 0) return [locations.map((p) => [p.latitude, p.longitude])];

    const result = [];
    let currentSegment = [];

    for (let i = 0; i < locations.length; i++) {
      const pt = locations[i];
      if (currentSegment.length > 0) {
        const prevPt = locations[i - 1];
        const prevTime = new Date(prevPt.timestamp).getTime();
        const currTime = new Date(pt.timestamp).getTime();
        if (Math.abs(currTime - prevTime) / 1000 > 900) {
          if (currentSegment.length > 1) result.push(currentSegment);
          currentSegment = [];
        }
      }
      currentSegment.push([pt.latitude, pt.longitude]);
    }
    if (currentSegment.length > 1) result.push(currentSegment);
    return result.length > 0 ? result : [locations.map((p) => [p.latitude, p.longitude])];
  }, [locations, gaps]);

  const boundsPoints = useMemo(() => {
    if (isExpanded && locations.length > 0) {
      return locations
        .filter((p) => isValidCoord(p?.latitude, p?.longitude))
        .map((p) => ({ lat: p.latitude, lng: p.longitude }));
    }
    return validLiveTrucks.map((t) => ({ lat: t.lat, lng: t.lng }));
  }, [isExpanded, locations, validLiveTrucks]);

  const startPoint = locations && locations.length > 0 ? locations[0] : null;
  const endPoint = locations && locations.length > 1 ? locations[locations.length - 1] : null;

  useEffect(() => {
    if (!isPlaying || locations.length <= 1) {
      if (playbackTimerRef.current) clearTimeout(playbackTimerRef.current);
      return;
    }
    if (playbackIndex >= locations.length - 1) {
      setIsPlaying(false);
      return;
    }

    const currentPt = locations[playbackIndex];
    const nextPt = locations[playbackIndex + 1];
    let deltaMs = 500;
    if (currentPt?.timestamp && nextPt?.timestamp) {
      const t1 = new Date(currentPt.timestamp).getTime();
      const t2 = new Date(nextPt.timestamp).getTime();
      const diff = Math.abs(t2 - t1);
      deltaMs = Math.min(1200, Math.max(150, Math.round(diff / (speedMultiplier * 50))));
    }

    playbackTimerRef.current = setTimeout(() => {
      setPlaybackIndex((prev) => {
        const next = prev + 1;
        if (locations[next]) setSelectedPoint(locations[next]);
        return next;
      });
    }, deltaMs);

    return () => {
      if (playbackTimerRef.current) clearTimeout(playbackTimerRef.current);
    };
  }, [isPlaying, playbackIndex, locations, speedMultiplier]);

  const currentPlaybackPoint = locations[playbackIndex] || null;

  const handleCopyCoords = (lat, lng) => {
    navigator.clipboard?.writeText(`${lat.toFixed(6)}, ${lng.toFixed(6)}`);
    setCopiedCoords(true);
    setTimeout(() => setCopiedCoords(false), 2000);
  };

  const fallbackRows = useMemo(
    () =>
      validLiveTrucks.map((t) => {
        const freshness = t.freshness_status || classifyGpsFreshness(t.lastUpdate);
        const spdKmh = t.speed_kmh ?? (t.speed != null ? Math.round(t.speed * 3.6 * 10) / 10 : null);
        return {
          id: t.id,
          label: t.vehicle_registration || t.driver_name || `Truck #${t.id}`,
          lat: t.lat,
          lng: t.lng,
          status: `${freshness}${spdKmh > 0 ? ` • ${Math.round(spdKmh)} km/h` : t.status === 'idle' ? ' • Idle' : ''}`,
        };
      }),
    [validLiveTrucks]
  );

  const hoveredTruck = useMemo(
    () => validLiveTrucks.find((t) => String(t.id) === String(hoveredTruckId)) || null,
    [validLiveTrucks, hoveredTruckId]
  );

  return (
    <div
      className={cn(
        'transition-all duration-300 select-none bg-white',
        isExpanded
          ? 'fixed inset-0 z-50 flex flex-col w-screen h-screen overflow-hidden'
          : 'w-full h-full min-h-[400px] rounded-2xl overflow-hidden border border-border shadow-card relative z-0 flex flex-col'
      )}
    >
      {/* ── EXPANDED MODE: Top Toolbar ─────────────────────────────────────── */}
      {isExpanded && (
        <header className="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5 bg-white border-b border-slate-200 z-20 shrink-0">
          <div className="flex items-center gap-3">
            <div className="flex items-center gap-2">
              <div className="p-1.5 rounded-lg bg-brand-50 text-brand-600 border border-brand-200">
                <Navigation className="w-5 h-5" />
              </div>
              <div>
                <h1 className="text-sm font-bold text-slate-800 leading-tight">
                  Fleet GPS Tracking & Trip History
                </h1>
                <p className="text-[11px] text-slate-500">
                  The Vahan Geospatial Fleet Intelligence
                </p>
              </div>
            </div>

            {selectedDriver && (
              <div className="hidden sm:flex items-center gap-2 pl-3 border-l border-slate-200">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-800 bg-slate-50 px-2.5 py-1 rounded-lg border border-slate-200">
                  <Users className="w-3.5 h-3.5 text-slate-400" />
                  <span>{selectedDriver.name}</span>
                </div>
                {(selectedDriver.vehicle_registration || selectedDriver.vehicle_plate) && (
                  <div className="flex items-center gap-1.5 text-xs font-mono font-semibold text-slate-700 bg-slate-50 px-2.5 py-1 rounded-lg border border-slate-200">
                    <Truck className="w-3.5 h-3.5 text-slate-400" />
                    <span>{selectedDriver.vehicle_registration || selectedDriver.vehicle_plate}</span>
                  </div>
                )}
              </div>
            )}
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={loadHistoricalTelemetry}
              title="Refresh Telemetry"
              className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold text-slate-700 bg-white border border-slate-200 rounded-lg hover:bg-slate-50 hover:text-brand-600 transition-colors shadow-xs"
            >
              <RefreshCw
                className={cn(
                  'w-3.5 h-3.5',
                  (isLoadingLocations || isLoadingTrips) && 'animate-spin'
                )}
              />
              <span className="hidden md:inline">Refresh</span>
            </button>

            <button
              type="button"
              onClick={() => setAnalyticsDrawerOpen((prev) => !prev)}
              title="Trip Analytics Drawer"
              className={cn(
                'flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg border transition-colors shadow-xs',
                analyticsDrawerOpen
                  ? 'bg-brand-50 border-brand-300 text-brand-700'
                  : 'bg-white border-slate-200 text-slate-700 hover:bg-slate-50'
              )}
            >
              <BarChart3 className="w-3.5 h-3.5 text-brand-600" />
              <span className="hidden md:inline">Analytics</span>
            </button>

            <button
              type="button"
              onClick={toggleExpanded}
              title="Collapse to Dashboard (Esc)"
              className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold text-slate-700 bg-slate-100 border border-slate-200 rounded-lg hover:bg-slate-200 hover:text-slate-900 transition-colors shadow-xs ml-1"
            >
              <Minimize2 className="w-4 h-4 text-slate-600" />
              <span>Collapse</span>
            </button>
          </div>
        </header>
      )}

      {/* ── EXPANDED MODE: Time Filter Bar ─────────────────────────────────── */}
      {isExpanded && (
        <div className="shrink-0 bg-white border-b border-slate-200">
          <TimeFilterBar
            activePreset={timePreset}
            startTime={activeDateRange?.startTime}
            endTime={activeDateRange?.endTime}
            onApplyRange={(range) => {
              setTimePreset(range.preset || 'custom');
              setActiveDateRange({
                startTime: range.startTime ? new Date(range.startTime) : null,
                endTime: range.endTime ? new Date(range.endTime) : null,
              });
            }}
            onReset={() => {
              setTimePreset('7d');
              setActiveDateRange(getTimeFilterRange('7d'));
            }}
            selectedTrip={selectedTrip}
            onClearTrip={selectedTrip ? handleClearTrip : null}
          />
        </div>
      )}

      {/* ── EXPANDED MODE: Error Banner ────────────────────────────────────── */}
      {isExpanded && (errorMessage || telemetryError) && (
        <div className="px-4 py-2 bg-rose-50 border-b border-rose-200 text-rose-700 text-xs flex items-center justify-between shrink-0">
          <div className="flex items-center gap-2">
            <AlertCircle className="w-4 h-4 text-rose-600 shrink-0" />
            <span>{errorMessage || telemetryError}</span>
          </div>
          <button
            onClick={() => {
              setErrorMessage(null);
              setTelemetryError(null);
            }}
            className="text-rose-500 hover:text-rose-800 font-semibold"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* ── Body Container ─────────────────────────────────────────────────── */}
      <div className="flex-1 flex overflow-hidden relative w-full h-full">
        {isExpanded && (
          <aside
            className={cn(
              'h-full bg-white border-r border-slate-200 flex flex-col transition-all duration-200 z-10 shrink-0',
              sidebarCollapsed ? 'w-0 overflow-hidden border-none' : 'w-80 sm:w-96'
            )}
          >
            <div className="h-[55%] flex flex-col min-h-0 border-b border-slate-200">
              <DriverSidebar
                drivers={drivers}
                selectedDriver={selectedDriver}
                onSelectDriver={handleSelectDriver}
                loading={isLoadingDrivers}
                error={driversError}
                onRetry={loadDriversList}
                searchTerm={driverSearchTerm}
                onSearchChange={setDriverSearchTerm}
                dutyStatusFilter={driverDutyStatus}
                onDutyStatusChange={setDriverDutyStatus}
                sortBy={driverSortBy}
                onSortByChange={setDriverSortBy}
                hasTripsFilter={driverHasTripsFilter}
                onHasTripsFilterToggle={setDriverHasTripsFilter}
              />
            </div>

            <div className="h-[45%] flex flex-col min-h-0">
              <DriverTripsList
                trips={driverTrips}
                selectedTrip={selectedTrip}
                onSelectTrip={handleSelectTrip}
                onClearTrip={handleClearTrip}
                isLoading={isLoadingTrips}
                error={tripsError}
                onRetry={loadHistoricalTelemetry}
                driverName={selectedDriver?.name}
              />
            </div>
          </aside>
        )}

        {isExpanded && (
          <button
            type="button"
            onClick={() => setSidebarCollapsed((prev) => !prev)}
            title={sidebarCollapsed ? 'Expand Driver Panel' : 'Collapse Driver Panel'}
            className="absolute left-0 top-1/2 -translate-y-1/2 z-20 bg-white border border-slate-300 text-slate-600 p-1 rounded-r-lg shadow-md hover:text-brand-600 transition-colors"
            style={{ left: sidebarCollapsed ? '0px' : undefined }}
          >
            {sidebarCollapsed ? (
              <ChevronRight className="w-4 h-4" />
            ) : (
              <ChevronLeft className="w-4 h-4" />
            )}
          </button>
        )}

        {/* ── Main Map Area (Persistent single Google Map instance) ─────────── */}
        <main className="flex-1 h-full relative overflow-hidden flex flex-col">
          <SafeGoogleMapGuard
            fallback={
              <MapQuotaFallbackView
                title="Live Fleet Map Unavailable"
                reason={mapError}
                rows={fallbackRows}
              />
            }
          >
            <GoogleMap
              defaultCenter={defaultCenter}
              defaultZoom={11}
              mapId={mapId}
              gestureHandling="greedy"
              disableDefaultUI={true}
              zoomControl={true}
              style={{ width: '100%', height: '100%' }}
              onClick={() => setActiveInfoPopup(null)}
            >
              <GoogleBoundsFitter
                points={boundsPoints}
                trigger={fitTrigger}
                maxZoom={isExpanded ? 16 : 14}
              />

              {isExpanded && currentPlaybackPoint && (
                <GoogleMapPanFollower
                  center={{
                    lat: currentPlaybackPoint.latitude,
                    lng: currentPlaybackPoint.longitude,
                  }}
                  enabled={isPlaying}
                />
              )}

              {/* NORMAL MODE: Live Fleet Markers */}
              {!isExpanded &&
                validLiveTrucks.map((truck) => (
                  <AdvancedMarker
                    key={truck.id}
                    position={{ lat: truck.lat, lng: truck.lng }}
                    onClick={() => {
                      const matchDriver = drivers.find(
                        (d) => String(d.id) === String(truck.id)
                      );
                      if (matchDriver) setSelectedDriver(matchDriver);
                      setHoveredTruckId(truck.id);
                    }}
                  >
                    <LiveTruckPin
                      truck={truck}
                      isSelected={selectedDriver?.id === truck.id}
                    />
                  </AdvancedMarker>
                ))}

              {!isExpanded && hoveredTruck && (
                <InfoWindow
                  position={{ lat: hoveredTruck.lat, lng: hoveredTruck.lng }}
                  onCloseClick={() => setHoveredTruckId(null)}
                >
                  <div className="text-center px-1 py-0.5">
                    <p className="text-xs font-semibold text-slate-800 m-0">
                      {hoveredTruck.vehicle_registration || hoveredTruck.driver_name || hoveredTruck.id}
                    </p>
                    <p className="text-[10px] text-slate-500 m-0">
                      {hoveredTruck.freshness_status || classifyGpsFreshness(hoveredTruck.lastUpdate)}
                      {(hoveredTruck.speed_kmh ?? hoveredTruck.speed) > 0
                        ? ` • ${hoveredTruck.speed_kmh ?? hoveredTruck.speed} km/h`
                        : ''}
                    </p>
                    <p className="text-[10px] text-brand-600 font-medium m-0 mt-0.5">
                      Click Expand for GPS History
                    </p>
                  </div>
                </InfoWindow>
              )}

              {/* EXPANDED MODE: Multi-segment Polylines */}
              {isExpanded &&
                segments.map((seg, idx) => (
                  <GooglePolyline
                    key={`route-seg-${idx}`}
                    path={seg}
                    strokeColor="#2563EB"
                    strokeWeight={5}
                    strokeOpacity={0.85}
                    zIndex={2}
                  />
                ))}

              {/* EXPANDED MODE: Gap dashed lines */}
              {isExpanded &&
                gaps.map((gap, idx) => {
                  if (gap.start_point?.latitude && gap.end_point?.latitude) {
                    return (
                      <GooglePolyline
                        key={`gap-line-${idx}`}
                        path={[
                          [gap.start_point.latitude, gap.start_point.longitude],
                          [gap.end_point.latitude, gap.end_point.longitude],
                        ]}
                        strokeColor="#EF4444"
                        strokeWeight={2}
                        dashed
                        zIndex={3}
                      />
                    );
                  }
                  return null;
                })}

              {/* EXPANDED MODE: Start Marker */}
              {isExpanded && startPoint && (
                <AdvancedMarker
                  position={{ lat: startPoint.latitude, lng: startPoint.longitude }}
                  onClick={() => {
                    setSelectedPoint(startPoint);
                    setActiveInfoPopup({
                      type: 'start',
                      lat: startPoint.latitude,
                      lng: startPoint.longitude,
                      data: startPoint,
                    });
                  }}
                >
                  <div className="w-7 h-7 rounded-full bg-emerald-600 border-2 border-white shadow-md flex items-center justify-center text-white text-[10px] font-bold">
                    S
                  </div>
                </AdvancedMarker>
              )}

              {/* EXPANDED MODE: End Marker */}
              {isExpanded && endPoint && (
                <AdvancedMarker
                  position={{ lat: endPoint.latitude, lng: endPoint.longitude }}
                  onClick={() => {
                    setSelectedPoint(endPoint);
                    setActiveInfoPopup({
                      type: 'end',
                      lat: endPoint.latitude,
                      lng: endPoint.longitude,
                      data: endPoint,
                    });
                  }}
                >
                  <div className="w-7 h-7 rounded-full bg-rose-600 border-2 border-white shadow-md flex items-center justify-center text-white text-[10px] font-bold">
                    E
                  </div>
                </AdvancedMarker>
              )}

              {/* EXPANDED MODE: Stops Markers */}
              {isExpanded &&
                stops.map((stop, idx) => (
                  <AdvancedMarker
                    key={`stop-${idx}`}
                    position={{ lat: stop.latitude, lng: stop.longitude }}
                    onClick={() => {
                      setSelectedPoint(stop);
                      setActiveInfoPopup({
                        type: 'stop',
                        lat: stop.latitude,
                        lng: stop.longitude,
                        data: stop,
                      });
                    }}
                  >
                    <div className="w-6 h-6 rounded-full bg-amber-500 border-2 border-white shadow-md flex items-center justify-center text-white text-[10px] font-bold">
                      P
                    </div>
                  </AdvancedMarker>
                ))}

              {/* EXPANDED MODE: Gap Markers */}
              {isExpanded &&
                gaps.map((gap, idx) =>
                  gap.start_point?.latitude ? (
                    <AdvancedMarker
                      key={`gap-m-${idx}`}
                      position={{
                        lat: gap.start_point.latitude,
                        lng: gap.start_point.longitude,
                      }}
                      onClick={() =>
                        setActiveInfoPopup({
                          type: 'gap',
                          lat: gap.start_point.latitude,
                          lng: gap.start_point.longitude,
                          data: gap,
                        })
                      }
                    >
                      <div className="w-6 h-6 rounded-full bg-rose-500 border-2 border-white shadow-md flex items-center justify-center text-white text-[10px] font-bold">
                        !
                      </div>
                    </AdvancedMarker>
                  ) : null
                )}

              {/* EXPANDED MODE: Raw Point Dots */}
              {isExpanded &&
                showAllPointDots &&
                locations.map((pt, i) => (
                  <AdvancedMarker
                    key={`dot-${i}`}
                    position={{ lat: pt.latitude, lng: pt.longitude }}
                    onClick={() => setSelectedPoint(pt)}
                  >
                    <div className="w-2.5 h-2.5 rounded-full bg-white border-2 border-blue-500 shadow-xs" />
                  </AdvancedMarker>
                ))}

              {/* EXPANDED MODE: Playback Marker */}
              {isExpanded &&
                isValidCoord(currentPlaybackPoint?.latitude, currentPlaybackPoint?.longitude) && (
                  <AdvancedMarker
                    position={{
                      lat: currentPlaybackPoint.latitude,
                      lng: currentPlaybackPoint.longitude,
                    }}
                    zIndex={1000}
                  >
                    <div
                      style={{
                        transform: `rotate(${currentPlaybackPoint.heading || 0}deg)`,
                      }}
                      className="w-9 h-9 rounded-full bg-blue-600 border-2 border-white shadow-lg flex items-center justify-center text-white text-xs font-bold"
                    >
                      ▲
                    </div>
                  </AdvancedMarker>
                )}

              {isExpanded && activeInfoPopup && (
                <InfoWindow
                  position={{ lat: activeInfoPopup.lat, lng: activeInfoPopup.lng }}
                  onCloseClick={() => setActiveInfoPopup(null)}
                >
                  <div className="p-1 space-y-1 text-xs">
                    {activeInfoPopup.type === 'start' && (
                      <>
                        <div className="flex items-center gap-1.5 text-emerald-700 font-bold">
                          <Play className="w-3.5 h-3.5 fill-emerald-600" />
                          <span>Trip Origin / First Ping</span>
                        </div>
                        <p className="text-[11px] text-slate-500">
                          {formatDateTime(activeInfoPopup.data.timestamp, 'dd MMM yyyy, HH:mm:ss')}
                        </p>
                      </>
                    )}
                    {activeInfoPopup.type === 'end' && (
                      <>
                        <div className="flex items-center gap-1.5 text-rose-700 font-bold">
                          <Square className="w-3 h-3 fill-rose-600" />
                          <span>Trip Destination / Latest Ping</span>
                        </div>
                        <p className="text-[11px] text-slate-500">
                          {formatDateTime(activeInfoPopup.data.timestamp, 'dd MMM yyyy, HH:mm:ss')}
                        </p>
                      </>
                    )}
                    {activeInfoPopup.type === 'stop' && (
                      <>
                        <div className="flex items-center gap-1.5 text-amber-700 font-bold">
                          <Coffee className="w-3.5 h-3.5" />
                          <span>
                            Stationary Stop (
                            {formatDurationMinutes(activeInfoPopup.data.duration_minutes)})
                          </span>
                        </div>
                        <p className="text-[11px] text-slate-500">
                          {formatDateTime(activeInfoPopup.data.start_time, 'HH:mm')} –{' '}
                          {formatDateTime(activeInfoPopup.data.end_time, 'HH:mm')}
                        </p>
                      </>
                    )}
                    {activeInfoPopup.type === 'gap' && (
                      <>
                        <div className="flex items-center gap-1.5 text-rose-600 font-bold">
                          <AlertTriangle className="w-3.5 h-3.5" />
                          <span>
                            GPS Signal Lost (
                            {formatDurationMinutes(activeInfoPopup.data.duration_minutes)})
                          </span>
                        </div>
                        <p className="text-[11px] text-slate-500">
                          Telemetry unavailable between points.
                        </p>
                      </>
                    )}
                  </div>
                </InfoWindow>
              )}
            </GoogleMap>
          </SafeGoogleMapGuard>

          {/* ── Top-Right Map Controls ───────────────────────────────────────── */}
          <div className="absolute top-3 right-3 z-10 flex items-center gap-2">
            <button
              onClick={isExpanded ? loadHistoricalTelemetry : onRefresh}
              disabled={isRefreshing || (isExpanded && (isLoadingLocations || isLoadingTrips))}
              className="p-2 bg-[#FFFFFF]/95 backdrop-blur-xs border border-[#E5E2DA] rounded-[8px] shadow-v2-card text-[#525860] hover:text-[#1C1F22] hover:bg-[#ECEAE4] transition-all focus:outline-none disabled:opacity-50"
              title="Refresh Telemetry"
            >
              <RefreshCw
                className={cn(
                  'w-4 h-4',
                  (isRefreshing || (isExpanded && isLoadingLocations)) && 'animate-spin'
                )}
              />
            </button>

            <button
              onClick={toggleExpanded}
              className={cn(
                'flex items-center gap-1.5 py-2 px-3 bg-[#FFFFFF]/95 backdrop-blur-xs border rounded-[8px] shadow-v2-card transition-all focus:outline-none text-[12px] font-medium',
                isExpanded
                  ? 'border-[#E5E2DA] text-[#1C1F22] hover:bg-[#ECEAE4]'
                  : 'border-[#E5E2DA] text-[#1C1F22] hover:border-[#2B4C7E] hover:bg-[#F5F4F0]'
              )}
              title={
                isExpanded ? 'Collapse to Dashboard (Esc)' : 'Expand GPS Trip History Workspace'
              }
            >
              {isExpanded ? (
                <>
                  <Minimize2 className="w-3.5 h-3.5 text-[#525860]" />
                  <span className="hidden sm:inline">Collapse</span>
                </>
              ) : (
                <>
                  <Maximize2 className="w-3.5 h-3.5 text-[#2B4C7E]" />
                  <span>Expand history</span>
                </>
              )}
            </button>

            {isExpanded && (
              <>
                <button
                  type="button"
                  onClick={() => setFitTrigger((prev) => prev + 1)}
                  title="Fit Route to Screen"
                  className="p-2.5 bg-white/95 backdrop-blur-xs border border-slate-200 rounded-xl shadow-md text-slate-600 hover:text-brand-600 transition-colors"
                >
                  <LocateFixed className="w-4 h-4" />
                </button>
                <button
                  type="button"
                  onClick={() => setShowAllPointDots((prev) => !prev)}
                  title={showAllPointDots ? 'Hide Individual GPS Points' : 'Show All GPS Points'}
                  className={cn(
                    'p-2.5 rounded-xl shadow-md transition-colors border',
                    showAllPointDots
                      ? 'bg-brand-50 border-brand-300 text-brand-700'
                      : 'bg-white/95 backdrop-blur-xs border-slate-200 text-slate-600 hover:text-brand-600'
                  )}
                >
                  <Layers className="w-4 h-4" />
                </button>
              </>
            )}
          </div>

          {/* ── EXPANDED MODE: Legend Bottom-Left ───────────────────────────── */}
          {isExpanded && (
            <div className="absolute bottom-4 left-4 z-10 bg-white/95 backdrop-blur-xs px-3 py-2 rounded-xl border border-slate-200 shadow-md text-[11px] text-slate-600 flex flex-wrap items-center gap-3">
              <div className="flex items-center gap-1.5">
                <span className="w-2.5 h-2.5 rounded-full bg-emerald-600 inline-block" />
                <span className="font-medium">Origin</span>
              </div>
              <div className="flex items-center gap-1.5">
                <span className="w-2.5 h-2.5 rounded-full bg-rose-600 inline-block" />
                <span className="font-medium">Destination</span>
              </div>
              <div className="flex items-center gap-1.5">
                <span className="w-2.5 h-2.5 rounded-full bg-amber-500 inline-block" />
                <span className="font-medium">Stop (&ge;5m)</span>
              </div>
              <div className="flex items-center gap-1.5">
                <span className="w-3 h-0.5 border-t-2 border-dashed border-rose-500 inline-block" />
                <span className="font-medium">GPS Gap</span>
              </div>
              <div className="flex items-center gap-1.5">
                <span className="w-3 h-1 bg-blue-600 rounded-sm inline-block" />
                <span className="font-medium">Route</span>
              </div>
            </div>
          )}

          {/* ── EXPANDED MODE: Inspected Point Popover ──────────────────────── */}
          {isExpanded && selectedPoint && (
            <div className="absolute top-4 left-4 z-10 max-w-sm bg-white/95 backdrop-blur-xs p-3 rounded-xl border border-slate-200 shadow-xl text-xs space-y-2 animate-fade-in">
              <div className="flex items-center justify-between gap-3 border-b border-slate-100 pb-1.5">
                <div className="flex items-center gap-1.5 font-bold text-slate-800">
                  <Navigation className="w-3.5 h-3.5 text-brand-600" />
                  <span>GPS Telemetry Point</span>
                </div>
                <span className="text-[10px] font-mono text-slate-400">
                  {formatDateTime(selectedPoint.timestamp, 'HH:mm:ss')}
                </span>
              </div>

              <div className="grid grid-cols-2 gap-x-3 gap-y-1.5 text-[11px]">
                <div>
                  <span className="text-slate-400 block text-[9px] uppercase font-semibold">
                    Speed
                  </span>
                  <span className="font-bold text-slate-800">
                    {typeof selectedPoint.speed_kmh === 'number'
                      ? `${selectedPoint.speed_kmh.toFixed(1)} km/h`
                      : typeof selectedPoint.speed === 'number'
                      ? `${(selectedPoint.speed * 3.6).toFixed(1)} km/h`
                      : 'N/A'}
                  </span>
                </div>
                <div>
                  <span className="text-slate-400 block text-[9px] uppercase font-semibold">
                    Heading
                  </span>
                  <span className="font-bold text-slate-800">
                    {typeof selectedPoint.heading === 'number'
                      ? `${Math.round(selectedPoint.heading)}°`
                      : 'N/A'}
                  </span>
                </div>
                <div>
                  <span className="text-slate-400 block text-[9px] uppercase font-semibold">
                    Accuracy
                  </span>
                  <span className="font-bold text-slate-800">
                    {typeof selectedPoint.accuracy === 'number'
                      ? `±${selectedPoint.accuracy.toFixed(1)}m`
                      : 'N/A'}
                  </span>
                </div>
                <div>
                  <span className="text-slate-400 block text-[9px] uppercase font-semibold">
                    Recorded
                  </span>
                  <span className="font-medium text-slate-700">
                    {formatDateTime(selectedPoint.timestamp, 'dd MMM, HH:mm')}
                  </span>
                </div>
              </div>

              <div className="flex items-center justify-between pt-1.5 border-t border-slate-100 gap-2">
                <span className="font-mono text-[10px] text-slate-500 truncate">
                  {selectedPoint.latitude.toFixed(5)}, {selectedPoint.longitude.toFixed(5)}
                </span>
                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    onClick={() => handleCopyCoords(selectedPoint.latitude, selectedPoint.longitude)}
                    className="inline-flex items-center gap-1 text-[10px] font-medium text-slate-600 hover:text-brand-600 px-1.5 py-0.5 rounded bg-slate-100 hover:bg-slate-200 transition-colors"
                  >
                    {copiedCoords ? (
                      <Check className="w-2.5 h-2.5 text-emerald-600" />
                    ) : (
                      <Copy className="w-2.5 h-2.5" />
                    )}
                    <span>{copiedCoords ? 'Copied' : 'Copy'}</span>
                  </button>
                  <a
                    href={`https://www.google.com/maps?q=${selectedPoint.latitude},${selectedPoint.longitude}`}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 text-[10px] font-medium text-slate-600 hover:text-brand-600 px-1.5 py-0.5 rounded bg-slate-100 hover:bg-slate-200 transition-colors"
                  >
                    <ExternalLink className="w-2.5 h-2.5" />
                    <span>Maps</span>
                  </a>
                </div>
              </div>
            </div>
          )}

          {/* ── EXPANDED MODE: GPS Telemetry Unavailable Notice ────────────── */}
          {isExpanded &&
            locations.length === 0 &&
            !isLoadingLocations &&
            selectedDriver &&
            !driversError && (
              <div className="absolute top-6 left-1/2 -translate-x-1/2 z-20 max-w-md bg-white/95 backdrop-blur-md px-4 py-3 rounded-xl border border-slate-200 shadow-xl text-center space-y-1.5 animate-fade-in pointer-events-auto">
                <div className="flex items-center justify-center gap-1.5 text-xs font-bold text-slate-800">
                  <Navigation className="w-4 h-4 text-slate-400" />
                  <span>GPS Telemetry Unavailable</span>
                </div>
                <p className="text-[11px] text-slate-500">
                  No historical GPS breadcrumbs recorded for {selectedDriver.name || 'this driver'}{' '}
                  during the selected window.
                </p>
                <div className="flex items-center justify-center gap-2 pt-1">
                  <button
                    type="button"
                    onClick={() => {
                      setTimePreset('30d');
                      setActiveDateRange(getTimeFilterRange('30d'));
                    }}
                    className="text-[11px] font-semibold text-brand-600 hover:text-brand-800 underline"
                  >
                    Expand to Last 30 Days
                  </button>
                  {selectedTrip && (
                    <>
                      <span className="text-slate-300">•</span>
                      <button
                        type="button"
                        onClick={handleClearTrip}
                        className="text-[11px] font-semibold text-brand-600 hover:text-brand-800 underline"
                      >
                        Clear Trip Filter
                      </button>
                    </>
                  )}
                </div>
              </div>
            )}

          {/* ── EXPANDED MODE: Floating Playback Dock ──────────────────────── */}
          {isExpanded && locations.length > 0 && (
            <div className="absolute bottom-5 left-1/2 -translate-x-1/2 z-20 w-[95%] max-w-2xl pointer-events-auto">
              <PlaybackControls
                points={locations}
                currentIndex={playbackIndex}
                isPlaying={isPlaying}
                speedMultiplier={speedMultiplier}
                onPlayPause={() => {
                  if (playbackIndex >= locations.length - 1) setPlaybackIndex(0);
                  setIsPlaying((prev) => !prev);
                }}
                onSeek={(idx) => {
                  setPlaybackIndex(idx);
                  if (locations[idx]) setSelectedPoint(locations[idx]);
                }}
                onRestart={() => {
                  setPlaybackIndex(0);
                  if (locations[0]) setSelectedPoint(locations[0]);
                }}
                onSpeedChange={setSpeedMultiplier}
                onStepBack={() => {
                  setPlaybackIndex((prev) => {
                    const next = Math.max(0, prev - 1);
                    if (locations[next]) setSelectedPoint(locations[next]);
                    return next;
                  });
                }}
                onStepForward={() => {
                  setPlaybackIndex((prev) => {
                    const next = Math.min(locations.length - 1, prev + 1);
                    if (locations[next]) setSelectedPoint(locations[next]);
                    return next;
                  });
                }}
                onJumpStart={() => {
                  setPlaybackIndex(0);
                  if (locations[0]) setSelectedPoint(locations[0]);
                }}
                onJumpEnd={() => {
                  const last = locations.length - 1;
                  setPlaybackIndex(last);
                  if (locations[last]) setSelectedPoint(locations[last]);
                }}
              />
            </div>
          )}
        </main>

        {/* ── EXPANDED MODE: Right Analytics Drawer ─────────────────────────── */}
        {isExpanded && (
          <TripAnalyticsDrawer
            isOpen={analyticsDrawerOpen}
            onClose={() => setAnalyticsDrawerOpen(false)}
            analytics={analytics}
            locations={locations}
            selectedPoint={selectedPoint}
            onSelectPoint={(pt) => {
              setSelectedPoint(pt);
              const idx = locations.findIndex((p) => p.id === pt.id);
              if (idx >= 0) setPlaybackIndex(idx);
            }}
            driverName={selectedDriver?.name}
            vehiclePlate={selectedDriver?.vehicle_registration || selectedDriver?.vehicle_plate}
            activeTrip={selectedTrip}
          />
        )}
      </div>
    </div>
  );
}
