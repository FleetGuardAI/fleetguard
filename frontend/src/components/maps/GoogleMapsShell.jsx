import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import { APIProvider, useMap } from '@vis.gl/react-google-maps';
import { AlertTriangle, MapPin, Navigation } from 'lucide-react';
import {
  GOOGLE_MAPS_API_KEY,
  GOOGLE_MAPS_MAP_ID,
  MAP_PROVIDER,
} from '@/config/maps';
import { cn } from '@/utils/cn';

const MapsRuntimeContext = createContext({
  hasApiKey: false,
  isGoogleEnabled: false,
  mapId: GOOGLE_MAPS_MAP_ID,
  mapError: null,
  isApiLoaded: false,
  reportMapError: () => {},
});

export function useMapsRuntime() {
  return useContext(MapsRuntimeContext);
}

/**
 * React ErrorBoundary ensuring any Google Maps JS failure degrades gracefully
 * instead of crashing the dispatcher UI.
 */
class MapRenderErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, message: null };
  }

  static getDerivedStateFromError(error) {
    return {
      hasError: true,
      message: error?.message || 'Google Maps failed to render.',
    };
  }

  componentDidCatch(error) {
    if (this.props.onError) {
      this.props.onError(error?.message || 'Google Maps failed to render.');
    }
  }

  render() {
    if (this.state.hasError) {
      return this.props.fallback || null;
    }
    return this.props.children;
  }
}

/**
 * Single <APIProvider> wrapper loading the Google Maps JS script once.
 * Catches auth/quota failures via window.gm_authFailure and APIProvider.onError.
 */
export function GoogleMapsProvider({ children }) {
  const isGoogleEnabled = MAP_PROVIDER === 'google';
  const hasApiKey = Boolean(GOOGLE_MAPS_API_KEY);
  const [mapError, setMapError] = useState(() => {
    if (!isGoogleEnabled) {
      return 'Map provider disabled by configuration.';
    }
    if (!hasApiKey) {
      return 'Google Maps API key is not configured (VITE_GOOGLE_MAPS_API_KEY).';
    }
    return null;
  });
  const [isApiLoaded, setIsApiLoaded] = useState(false);

  const reportMapError = useCallback((err) => {
    const message =
      typeof err === 'string'
        ? err
        : err?.message || 'Google Maps failed to load (network or quota limit).';
    setMapError(message);
  }, []);

  useEffect(() => {
    if (!isGoogleEnabled || !hasApiKey || typeof window === 'undefined') {
      return undefined;
    }
    const prevHandler = window.gm_authFailure;
    window.gm_authFailure = () => {
      reportMapError(
        'Google Maps authentication or daily quota check failed. Showing live coordinate table fallback.'
      );
      if (typeof prevHandler === 'function') {
        try {
          prevHandler();
        } catch {
          // ignore upstream handler errors
        }
      }
    };
    return () => {
      window.gm_authFailure = prevHandler;
    };
  }, [hasApiKey, isGoogleEnabled, reportMapError]);

  const ctxValue = useMemo(
    () => ({
      hasApiKey,
      isGoogleEnabled,
      mapId: GOOGLE_MAPS_MAP_ID,
      mapError,
      isApiLoaded,
      reportMapError,
    }),
    [hasApiKey, isGoogleEnabled, isApiLoaded, mapError, reportMapError]
  );

  if (!isGoogleEnabled || !hasApiKey) {
    return (
      <MapsRuntimeContext.Provider value={ctxValue}>
        {children}
      </MapsRuntimeContext.Provider>
    );
  }

  return (
    <MapsRuntimeContext.Provider value={ctxValue}>
      <APIProvider
        apiKey={GOOGLE_MAPS_API_KEY}
        onLoad={() => setIsApiLoaded(true)}
        onError={(err) => reportMapError(err)}
      >
        {children}
      </APIProvider>
    </MapsRuntimeContext.Provider>
  );
}

/**
 * Non-crashing dispatcher fallback shown when Maps JS fails to load or quota is exceeded.
 */
export function MapQuotaFallbackView({
  title = 'Interactive Map Unavailable',
  reason,
  rows = [],
  origin = null,
  destination = null,
  className = '',
}) {
  return (
    <div
      data-testid="map-quota-fallback"
      className={cn(
        'flex flex-col h-full w-full bg-slate-50 border border-slate-200 rounded-xl overflow-hidden',
        className
      )}
    >
      <div
        role="status"
        className="flex items-start gap-2.5 px-4 py-3 bg-amber-50 border-b border-amber-200 text-amber-900 text-xs"
      >
        <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
        <div className="min-w-0">
          <p className="font-semibold">{title}</p>
          <p className="text-[11px] text-amber-800 mt-0.5">
            {reason ||
              'Google Maps could not be loaded (quota limit or network restriction). Displaying live vehicle coordinates and status.'}
          </p>
        </div>
      </div>

      {(origin || destination) && (
        <div className="px-4 py-2.5 bg-white border-b border-slate-200 flex flex-wrap gap-4 text-xs">
          {origin?.lat != null && origin?.lng != null && (
            <div className="flex items-center gap-1.5 text-slate-700">
              <Navigation className="w-3.5 h-3.5 text-blue-600" />
              <span className="font-medium">Origin:</span>
              <span className="font-mono text-[11px]">
                {Number(origin.lat).toFixed(4)}, {Number(origin.lng).toFixed(4)}
              </span>
            </div>
          )}
          {destination?.lat != null && destination?.lng != null && (
            <div className="flex items-center gap-1.5 text-slate-700">
              <MapPin className="w-3.5 h-3.5 text-rose-600" />
              <span className="font-medium">Destination:</span>
              <span className="font-mono text-[11px]">
                {Number(destination.lat).toFixed(4)}, {Number(destination.lng).toFixed(4)}
              </span>
            </div>
          )}
        </div>
      )}

      <div className="flex-1 overflow-auto p-3">
        {rows.length === 0 ? (
          <div className="h-full flex flex-col items-center justify-center text-slate-500 text-xs py-8">
            <MapPin className="w-6 h-6 text-slate-400 mb-1.5" />
            <span>No active vehicle coordinates to display.</span>
          </div>
        ) : (
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b border-slate-200 text-[10px] uppercase text-slate-500">
                <th className="py-1.5 px-2 font-semibold">Entity</th>
                <th className="py-1.5 px-2 font-semibold">Coordinates</th>
                <th className="py-1.5 px-2 font-semibold">Speed / Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {rows.map((row, idx) => (
                <tr key={row.id || idx} className="hover:bg-white">
                  <td className="py-2 px-2 font-medium text-slate-800">
                    {row.label || `Unit #${idx + 1}`}
                  </td>
                  <td className="py-2 px-2 font-mono text-[11px] text-slate-600">
                    {Number.isFinite(row.lat) && Number.isFinite(row.lng)
                      ? `${row.lat.toFixed(5)}, ${row.lng.toFixed(5)}`
                      : 'N/A'}
                  </td>
                  <td className="py-2 px-2 text-slate-700">{row.status || 'Active'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}

/**
 * Guard wrapper that renders `fallback` if Google Maps failed to initialize
 * or threw during rendering.
 */
export function SafeGoogleMapGuard({ fallback, children }) {
  const { mapError, isGoogleEnabled, hasApiKey, reportMapError } = useMapsRuntime();

  if (!isGoogleEnabled || !hasApiKey || mapError) {
    return fallback || <MapQuotaFallbackView reason={mapError} />;
  }

  return (
    <MapRenderErrorBoundary fallback={fallback} onError={reportMapError}>
      {children}
    </MapRenderErrorBoundary>
  );
}

/**
 * Native google.maps.Polyline rendered directly on the active Google Map instance.
 * Updates path/style props without ever re-initializing the parent <Map>.
 */
export function GooglePolyline({
  path = [],
  strokeColor = '#2563EB',
  strokeWeight = 4,
  strokeOpacity = 0.85,
  dashed = false,
  zIndex = 1,
}) {
  const map = useMap();
  const polyRef = useRef(null);

  useEffect(() => {
    if (!map || typeof window === 'undefined' || !window.google?.maps?.Polyline) {
      return undefined;
    }

    const normalizedPath = (path || [])
      .map((pt) =>
        Array.isArray(pt)
          ? { lat: Number(pt[0]), lng: Number(pt[1]) }
          : { lat: Number(pt?.lat), lng: Number(pt?.lng) }
      )
      .filter((pt) => Number.isFinite(pt.lat) && Number.isFinite(pt.lng));

    if (normalizedPath.length < 2) {
      if (polyRef.current) {
        polyRef.current.setMap(null);
        polyRef.current = null;
      }
      return undefined;
    }

    const icons = dashed
      ? [
          {
            icon: {
              path: 'M 0,-1 0,1',
              strokeOpacity: 1,
              scale: Math.max(2, strokeWeight),
            },
            offset: '0',
            repeat: '12px',
          },
        ]
      : undefined;

    if (!polyRef.current) {
      polyRef.current = new window.google.maps.Polyline({
        path: normalizedPath,
        geodesic: true,
        strokeColor,
        strokeOpacity: dashed ? 0 : strokeOpacity,
        strokeWeight,
        icons,
        zIndex,
        map,
      });
    } else {
      polyRef.current.setOptions({
        path: normalizedPath,
        strokeColor,
        strokeOpacity: dashed ? 0 : strokeOpacity,
        strokeWeight,
        icons,
        zIndex,
        map,
      });
    }

    return undefined;
  }, [map, path, strokeColor, strokeWeight, strokeOpacity, dashed, zIndex]);

  useEffect(() => {
    return () => {
      if (polyRef.current) {
        polyRef.current.setMap(null);
        polyRef.current = null;
      }
    };
  }, []);

  return null;
}

/**
 * Adjusts map viewport bounds cleanly whenever points/trigger change.
 */
export function GoogleBoundsFitter({ points = [], trigger = 0, maxZoom = 15 }) {
  const map = useMap();

  useEffect(() => {
    if (!map || typeof window === 'undefined' || !window.google?.maps?.LatLngBounds) {
      return;
    }
    const valid = (points || [])
      .map((pt) =>
        Array.isArray(pt)
          ? { lat: Number(pt[0]), lng: Number(pt[1]) }
          : { lat: Number(pt?.lat), lng: Number(pt?.lng) }
      )
      .filter(
        (pt) =>
          Number.isFinite(pt.lat) &&
          Number.isFinite(pt.lng) &&
          pt.lat >= -90 &&
          pt.lat <= 90 &&
          pt.lng >= -180 &&
          pt.lng <= 180
      );

    if (valid.length === 0) return;
    if (valid.length === 1) {
      map.setCenter(valid[0]);
      map.setZoom(Math.min(13, maxZoom));
      return;
    }

    const bounds = new window.google.maps.LatLngBounds();
    valid.forEach((pt) => bounds.extend(pt));
    map.fitBounds(bounds, 56);
    const listener = window.google.maps.event.addListenerOnce(map, 'idle', () => {
      if (map.getZoom() > maxZoom) {
        map.setZoom(maxZoom);
      }
    });
    return () => {
      if (listener && window.google?.maps?.event?.removeListener) {
        window.google.maps.event.removeListener(listener);
      }
    };
  }, [map, points, trigger, maxZoom]);

  return null;
}

/**
 * Smoothly centers/pans the map onto a moving coordinate without re-creating the map.
 */
export function GoogleMapPanFollower({ center, zoom = null, enabled = true }) {
  const map = useMap();

  useEffect(() => {
    if (!enabled || !map || !center) return;
    const lat = Array.isArray(center) ? Number(center[0]) : Number(center.lat);
    const lng = Array.isArray(center) ? Number(center[1]) : Number(center.lng);
    if (!Number.isFinite(lat) || !Number.isFinite(lng)) return;

    map.panTo({ lat, lng });
    if (zoom != null) {
      map.setZoom(zoom);
    }
  }, [map, center, zoom, enabled]);

  return null;
}
