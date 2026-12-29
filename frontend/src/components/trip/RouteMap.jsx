import React, { useMemo, useState } from 'react';
import { Map as GoogleMap, AdvancedMarker, InfoWindow } from '@vis.gl/react-google-maps';
import { MapPin, Navigation, Truck, AlertTriangle } from 'lucide-react';
import { cn } from '@/utils/cn';
import { isValidCoord } from '@/utils/coords';
import { DEFAULT_INDIA_CENTER } from '@/config/maps';
import {
  GoogleBoundsFitter,
  GooglePolyline,
  MapQuotaFallbackView,
  SafeGoogleMapGuard,
  useMapsRuntime,
} from '@/components/maps/GoogleMapsShell';

function PinBadge({ type }) {
  const isOrigin = type === 'origin';
  const isVehicle = type === 'vehicle';
  const isDeviation = type === 'deviation';
  const isWaypoint = type === 'waypoint';
  const isStop = type === 'stop';

  const bgBadge = isOrigin
    ? 'bg-blue-600 border-blue-400'
    : isVehicle
    ? 'bg-emerald-600 border-emerald-300'
    : isDeviation
    ? 'bg-amber-600 border-amber-300'
    : isWaypoint
    ? 'bg-indigo-600 border-indigo-300'
    : isStop
    ? 'bg-orange-600 border-orange-300'
    : 'bg-red-600 border-red-400';

  return (
    <div className="relative flex items-center justify-center w-8 h-8">
      <div
        className={cn(
          'relative flex items-center justify-center w-full h-full rounded-full shadow-lg border-2 text-white',
          bgBadge
        )}
      >
        {isOrigin ? (
          <Navigation className="w-4 h-4" />
        ) : isVehicle ? (
          <Truck className="w-4 h-4" />
        ) : isDeviation ? (
          <AlertTriangle className="w-4 h-4" />
        ) : (
          <MapPin className="w-4 h-4" />
        )}
      </div>
    </div>
  );
}

export function RouteMap({
  origin,
  destination,
  routePolyline, // Array of [lat, lng]
  alternativePolylines = [], // [{ id, coords, color, isSelected, label }]
  currentPosition = null, // { lat, lng, label }
  deviationMarkers = [], // [{ event_id, last_latitude, last_longitude, status, distance_from_route_meters }]
  waypoints = [], // [{ name, lat, lng, stop_type, notes }]
  breadcrumbsPolyline = [], // Array of [lat, lng] actual GPS trace
  stopMarkers = [], // [{ lat, lng, duration_minutes, started_at, ended_at }]
  className,
}) {
  const { mapId, mapError } = useMapsRuntime();
  const [selectedPopup, setSelectedPopup] = useState(null);

  const boundsPoints = useMemo(() => {
    const b = [];
    if (isValidCoord(origin?.lat, origin?.lng)) b.push({ lat: Number(origin.lat), lng: Number(origin.lng) });
    if (isValidCoord(destination?.lat, destination?.lng)) b.push({ lat: Number(destination.lat), lng: Number(destination.lng) });
    if (isValidCoord(currentPosition?.lat, currentPosition?.lng)) {
      b.push({ lat: Number(currentPosition.lat), lng: Number(currentPosition.lng) });
    }
    if (waypoints?.length) {
      waypoints.forEach((w) => {
        if (isValidCoord(w?.lat, w?.lng)) b.push({ lat: Number(w.lat), lng: Number(w.lng) });
      });
    }
    if (breadcrumbsPolyline?.length) {
      b.push(breadcrumbsPolyline[0]);
      b.push(breadcrumbsPolyline[breadcrumbsPolyline.length - 1]);
    }
    if (routePolyline?.length) {
      b.push(routePolyline[0]);
      b.push(routePolyline[Math.floor(routePolyline.length / 2)]);
      b.push(routePolyline[routePolyline.length - 1]);
    }
    if (deviationMarkers?.length) {
      deviationMarkers.forEach((d) => {
        if (isValidCoord(d.last_latitude, d.last_longitude)) {
          b.push({ lat: Number(d.last_latitude), lng: Number(d.last_longitude) });
        }
      });
    }
    return b;
  }, [
    origin,
    destination,
    routePolyline,
    currentPosition,
    deviationMarkers,
    waypoints,
    breadcrumbsPolyline,
  ]);

  const fallbackRows = useMemo(() => {
    const rows = [];
    if (isValidCoord(currentPosition?.lat, currentPosition?.lng)) {
      rows.push({
        id: 'current-pos',
        label: currentPosition.label || 'Live Vehicle Position',
        lat: currentPosition.lat,
        lng: currentPosition.lng,
        status: 'En Route',
      });
    }
    (waypoints || []).forEach((w, idx) => {
      if (isValidCoord(w?.lat, w?.lng)) {
        rows.push({
          id: `wp-${idx}`,
          label: w.name || `Stop #${idx + 1}`,
          lat: w.lat,
          lng: w.lng,
          status: w.stop_type || 'STOP',
        });
      }
    });
    return rows;
  }, [currentPosition, waypoints]);

  return (
    <div
      className={cn(
        'w-full h-[300px] rounded-xl overflow-hidden border border-border shadow-inner relative z-0',
        className
      )}
    >
      <SafeGoogleMapGuard
        fallback={
          <MapQuotaFallbackView
            title="Route Map Unavailable"
            reason={mapError}
            origin={origin}
            destination={destination}
            rows={fallbackRows}
          />
        }
      >
        <GoogleMap
          defaultCenter={DEFAULT_INDIA_CENTER}
          defaultZoom={5}
          mapId={mapId}
          gestureHandling="greedy"
          disableDefaultUI={true}
          zoomControl={true}
          style={{ width: '100%', height: '100%' }}
          onClick={() => setSelectedPopup(null)}
        >
          <GoogleBoundsFitter points={boundsPoints} maxZoom={15} />

          {/* Alternative Routes */}
          {alternativePolylines.map((alt, i) =>
            alt.coords && alt.coords.length > 1 && !alt.isSelected ? (
              <GooglePolyline
                key={alt.id || `alt-${i}`}
                path={alt.coords}
                strokeColor="#94a3b8"
                strokeWeight={4}
                strokeOpacity={0.65}
                dashed
                zIndex={1}
              />
            ) : null
          )}

          {/* Selected / Primary Planned Route */}
          {routePolyline && routePolyline.length > 1 && (
            <GooglePolyline
              path={routePolyline}
              strokeColor="#2563eb"
              strokeWeight={5}
              strokeOpacity={0.85}
              zIndex={2}
            />
          )}

          {/* Actual GPS Breadcrumb Trace */}
          {breadcrumbsPolyline && breadcrumbsPolyline.length > 1 && (
            <GooglePolyline
              path={breadcrumbsPolyline}
              strokeColor="#0d9488"
              strokeWeight={4}
              strokeOpacity={0.9}
              zIndex={3}
            />
          )}

          {isValidCoord(origin?.lat, origin?.lng) && (
            <AdvancedMarker
              position={{ lat: Number(origin.lat), lng: Number(origin.lng) }}
              onClick={() =>
                setSelectedPopup({
                  lat: Number(origin.lat),
                  lng: Number(origin.lng),
                  title: 'Origin',
                  subtitle: origin.label || 'Trip Origin',
                })
              }
            >
              <PinBadge type="origin" />
            </AdvancedMarker>
          )}

          {isValidCoord(destination?.lat, destination?.lng) && (
            <AdvancedMarker
              position={{ lat: Number(destination.lat), lng: Number(destination.lng) }}
              onClick={() =>
                setSelectedPopup({
                  lat: Number(destination.lat),
                  lng: Number(destination.lng),
                  title: 'Destination',
                  subtitle: destination.label || 'Trip Destination',
                })
              }
            >
              <PinBadge type="destination" />
            </AdvancedMarker>
          )}

          {waypoints.map((wp, idx) =>
            isValidCoord(wp?.lat, wp?.lng) ? (
              <AdvancedMarker
                key={`wp-${idx}`}
                position={{ lat: Number(wp.lat), lng: Number(wp.lng) }}
                onClick={() =>
                  setSelectedPopup({
                    lat: Number(wp.lat),
                    lng: Number(wp.lng),
                    title: wp.name || `Stop #${idx + 1}`,
                    subtitle: `${wp.stop_type || 'STOP'}${wp.notes ? ` • ${wp.notes}` : ''}`,
                  })
                }
              >
                <PinBadge type="waypoint" />
              </AdvancedMarker>
            ) : null
          )}

          {stopMarkers.map((s, idx) =>
            isValidCoord(s?.lat, s?.lng) ? (
              <AdvancedMarker
                key={`dwell-${idx}`}
                position={{ lat: Number(s.lat), lng: Number(s.lng) }}
                onClick={() =>
                  setSelectedPopup({
                    lat: Number(s.lat),
                    lng: Number(s.lng),
                    title: 'Dwell Stop',
                    subtitle: s.duration_minutes ? `Duration: ${s.duration_minutes} min` : 'Stopped',
                  })
                }
              >
                <PinBadge type="stop" />
              </AdvancedMarker>
            ) : null
          )}

          {isValidCoord(currentPosition?.lat, currentPosition?.lng) && (
            <AdvancedMarker
              position={{ lat: Number(currentPosition.lat), lng: Number(currentPosition.lng) }}
              onClick={() =>
                setSelectedPopup({
                  lat: Number(currentPosition.lat),
                  lng: Number(currentPosition.lng),
                  title: 'Current Position',
                  subtitle: currentPosition.label || 'Live Vehicle Position',
                })
              }
            >
              <PinBadge type="vehicle" />
            </AdvancedMarker>
          )}

          {deviationMarkers.map((dev, idx) =>
            isValidCoord(dev.last_latitude, dev.last_longitude) ? (
              <AdvancedMarker
                key={dev.event_id || idx}
                position={{ lat: dev.last_latitude, lng: dev.last_longitude }}
                onClick={() =>
                  setSelectedPopup({
                    lat: dev.last_latitude,
                    lng: dev.last_longitude,
                    title: 'Route Deviation Detected',
                    subtitle: `${Math.round(dev.distance_from_route_meters || 0)}m off corridor (${dev.status})`,
                  })
                }
              >
                <PinBadge type="deviation" />
              </AdvancedMarker>
            ) : null
          )}

          {selectedPopup && (
            <InfoWindow
              position={{ lat: selectedPopup.lat, lng: selectedPopup.lng }}
              onCloseClick={() => setSelectedPopup(null)}
            >
              <div className="text-xs px-1 py-0.5">
                <p className="font-semibold text-slate-900">{selectedPopup.title}</p>
                {selectedPopup.subtitle && (
                  <p className="text-[11px] text-slate-600 mt-0.5">{selectedPopup.subtitle}</p>
                )}
              </div>
            </InfoWindow>
          )}
        </GoogleMap>
      </SafeGoogleMapGuard>
    </div>
  );
}
