import React, { useMemo, useEffect } from 'react';
import { MapContainer, TileLayer, Marker, Popup, Polyline, useMap } from 'react-leaflet';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import { renderToStaticMarkup } from 'react-dom/server';
import { MapPin, Navigation, Truck, AlertTriangle } from 'lucide-react';
import { cn } from '@/utils/cn';

// Auto-adjust map bounds to fit markers and route
function MapBounds({ bounds }) {
  const map = useMap();
  useEffect(() => {
    if (bounds && bounds.length > 0) {
      map.fitBounds(bounds, { padding: [50, 50] });
    }
  }, [map, bounds]);
  return null;
}

const createCustomIcon = (type) => {
  const isOrigin = type === 'origin';
  const isVehicle = type === 'vehicle';
  const isDeviation = type === 'deviation';
  const isWaypoint = type === 'waypoint';
  const isStop = type === 'stop';

  const bgRing = isOrigin
    ? 'bg-blue-500'
    : isVehicle
    ? 'bg-emerald-500'
    : isDeviation
    ? 'bg-amber-500'
    : isWaypoint
    ? 'bg-indigo-500'
    : isStop
    ? 'bg-orange-500'
    : 'bg-red-500';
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

  const iconHtml = renderToStaticMarkup(
    <div className="group relative" style={{ width: '32px', height: '32px' }}>
      <div className={cn("absolute -inset-2 rounded-full blur-md opacity-30", bgRing)} />
      <div className={cn("relative flex items-center justify-center w-full h-full rounded-full shadow-lg border-2 text-white", bgBadge)}>
        {isOrigin ? <Navigation className="w-4 h-4" /> :
         isVehicle ? <Truck className="w-4 h-4" /> :
         isDeviation ? <AlertTriangle className="w-4 h-4" /> :
         <MapPin className="w-4 h-4" />}
      </div>
    </div>
  );

  return L.divIcon({
    html: iconHtml,
    className: 'custom-leaflet-icon',
    iconSize: [32, 32],
    iconAnchor: [16, 16],
    popupAnchor: [0, -16],
  });
};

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
  className 
}) {
  const defaultCenter = useMemo(() => [20.5937, 78.9629], []); // India center

  const bounds = useMemo(() => {
    const b = [];
    if (origin?.lat && origin?.lng) b.push([origin.lat, origin.lng]);
    if (destination?.lat && destination?.lng) b.push([destination.lat, destination.lng]);
    if (currentPosition?.lat && currentPosition?.lng) b.push([currentPosition.lat, currentPosition.lng]);
    if (waypoints && waypoints.length > 0) {
      waypoints.forEach((w) => {
        if (w?.lat && w?.lng) b.push([w.lat, w.lng]);
      });
    }
    if (breadcrumbsPolyline && breadcrumbsPolyline.length > 0) {
      b.push(breadcrumbsPolyline[0]);
      b.push(breadcrumbsPolyline[breadcrumbsPolyline.length - 1]);
    }
    if (routePolyline && routePolyline.length > 0) {
      b.push(routePolyline[0]);
      b.push(routePolyline[Math.floor(routePolyline.length / 2)]);
      b.push(routePolyline[routePolyline.length - 1]);
    }
    if (deviationMarkers && deviationMarkers.length > 0) {
      deviationMarkers.forEach((d) => {
        if (d.last_latitude && d.last_longitude) b.push([d.last_latitude, d.last_longitude]);
      });
    }
    return b.length > 1 ? b : null;
  }, [origin, destination, routePolyline, currentPosition, deviationMarkers, waypoints, breadcrumbsPolyline]);

  return (
    <div className={cn("w-full h-[300px] rounded-xl overflow-hidden border border-border shadow-inner relative z-0", className)}>
      <MapContainer 
        center={defaultCenter} 
        zoom={5} 
        style={{ height: '100%', width: '100%', zIndex: 0 }}
        zoomControl={false}
      >
        <TileLayer
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
        />
        
        {bounds && <MapBounds bounds={bounds} />}

        {origin?.lat && origin?.lng && (
          <Marker position={[origin.lat, origin.lng]} icon={createCustomIcon('origin')}>
            <Popup className="custom-leaflet-popup">
              <p className="font-semibold text-sm m-0">Pickup</p>
              <p className="text-xs text-content-muted m-0">{origin.address || origin.description}</p>
            </Popup>
          </Marker>
        )}

        {destination?.lat && destination?.lng && (
          <Marker position={[destination.lat, destination.lng]} icon={createCustomIcon('destination')}>
            <Popup className="custom-leaflet-popup">
              <p className="font-semibold text-sm m-0">Dropoff</p>
              <p className="text-xs text-content-muted m-0">{destination.address || destination.description}</p>
            </Popup>
          </Marker>
        )}

        {alternativePolylines.map((alt) => (
          alt.coords && alt.coords.length > 0 && !alt.isSelected ? (
            <Polyline
              key={alt.id}
              positions={alt.coords}
              color={alt.color || '#94A3B8'}
              weight={3}
              opacity={0.55}
              dashArray="6, 6"
              lineJoin="round"
            />
          ) : null
        ))}

        {routePolyline && routePolyline.length > 0 && (
          <Polyline 
            positions={routePolyline} 
            color="#2563EB" // blue-600
            weight={4}
            opacity={0.85}
            lineJoin="round"
          />
        )}

        {breadcrumbsPolyline && breadcrumbsPolyline.length > 1 && (
          <Polyline
            positions={breadcrumbsPolyline}
            color="#0D9488" // teal-600 actual GPS trace
            weight={4}
            opacity={0.9}
            lineJoin="round"
          />
        )}

        {(waypoints || []).map((wp, idx) => (
          wp?.lat && wp?.lng ? (
            <Marker key={`wp-${idx}`} position={[wp.lat, wp.lng]} icon={createCustomIcon('waypoint')}>
              <Popup className="custom-leaflet-popup">
                <p className="font-semibold text-sm m-0">Stop #{idx + 1}: {wp.stop_type || 'STOP'}</p>
                <p className="text-xs text-content-muted m-0">{wp.name}</p>
                {wp.notes && <p className="text-xs text-content-muted m-0 mt-0.5">{wp.notes}</p>}
              </Popup>
            </Marker>
          ) : null
        ))}

        {(stopMarkers || []).map((st, idx) => (
          st?.lat && st?.lng ? (
            <Marker key={`stop-${idx}`} position={[st.lat, st.lng]} icon={createCustomIcon('stop')}>
              <Popup className="custom-leaflet-popup">
                <p className="font-semibold text-sm m-0">Dwell Stop ({st.duration_minutes} min)</p>
                {st.started_at && (
                  <p className="text-xs text-content-muted m-0">
                    {new Date(st.started_at).toLocaleTimeString()} – {st.ended_at ? new Date(st.ended_at).toLocaleTimeString() : ''}
                  </p>
                )}
              </Popup>
            </Marker>
          ) : null
        ))}

        {currentPosition?.lat && currentPosition?.lng && (
          <Marker position={[currentPosition.lat, currentPosition.lng]} icon={createCustomIcon('vehicle')}>
            <Popup className="custom-leaflet-popup">
              <p className="font-semibold text-sm m-0">{currentPosition.label || 'Live Position'}</p>
              <p className="text-xs text-content-muted m-0">
                {currentPosition.lat.toFixed(5)}, {currentPosition.lng.toFixed(5)}
              </p>
            </Popup>
          </Marker>
        )}

        {deviationMarkers.map((dev) => (
          dev.last_latitude && dev.last_longitude ? (
            <Marker
              key={dev.event_id || dev.id}
              position={[dev.last_latitude, dev.last_longitude]}
              icon={createCustomIcon('deviation')}
            >
              <Popup className="custom-leaflet-popup">
                <p className="font-semibold text-sm m-0">Deviation ({dev.status})</p>
                <p className="text-xs text-content-muted m-0">
                  {Math.round(dev.distance_from_route_meters || 0)}m from planned route
                </p>
              </Popup>
            </Marker>
          ) : null
        ))}
      </MapContainer>
      <style>{`
        .custom-leaflet-icon {
          background: transparent;
          border: none;
        }
        .custom-leaflet-popup .leaflet-popup-content-wrapper {
          border-radius: 8px;
          box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.1);
        }
        .custom-leaflet-popup .leaflet-popup-content {
          margin: 12px 16px;
        }
      `}</style>
    </div>
  );
}
