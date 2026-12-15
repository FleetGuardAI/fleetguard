import React, { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { MapPin, Truck, Clock, CheckCircle, Navigation, AlertTriangle } from 'lucide-react';
import { getPublicTracking } from '@/api/tripApi';
import { locationApi } from '@/api/locationApi';
import { RouteMap } from '@/components/trip/RouteMap';
import { GoogleMapsProvider } from '@/components/maps/GoogleMapsShell';
import { Card } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Loader } from '@/components/ui/Loader';

export default function PublicTripTrack() {
  const { token } = useParams();
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        const res = await getPublicTracking(token);
        if (active) setData(res);
      } catch (e) {
        if (active) setError(e?.message || 'Tracking link is invalid or expired.');
      } finally {
        if (active) setLoading(false);
      }
    };
    load();
    const timer = setInterval(load, 30000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [token]);

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-50">
        <Loader size="lg" />
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-50 p-4">
        <Card className="max-w-md w-full p-6 text-center space-y-3">
          <AlertTriangle className="h-10 w-10 text-amber-500 mx-auto" />
          <h1 className="text-lg font-bold text-slate-900">Shipment Link Unavailable</h1>
          <p className="text-sm text-slate-600">{error || 'This tracking link could not be loaded.'}</p>
        </Card>
      </div>
    );
  }

  const poly = locationApi.decodePolyline(data.route_polyline);
  const origin = data.origin_lat && data.origin_lng ? { lat: data.origin_lat, lng: data.origin_lng, address: data.origin_location } : null;
  const dest = data.destination_lat && data.destination_lng ? { lat: data.destination_lat, lng: data.destination_lng, address: data.destination_location } : null;
  const currPos = data.current_lat && data.current_lng ? { lat: data.current_lat, lng: data.current_lng, label: data.truck_plate || 'Vehicle' } : null;

  return (
    <div className="min-h-screen bg-slate-50 py-8 px-4">
      <div className="max-w-3xl mx-auto space-y-5">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div>
            <span className="text-xs font-semibold uppercase tracking-wider text-brand-600">FleetGuard Live Shipment Tracking</span>
            <h1 className="text-2xl font-bold text-slate-900 mt-0.5">{data.trip_id}</h1>
          </div>
          <Badge variant={data.status === 'COMPLETED' ? 'success' : data.status === 'IN_PROGRESS' ? 'brand' : 'warning'}>
            {data.status}
          </Badge>
        </div>

        <Card className="p-5 space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-sm">
            <div className="flex items-start gap-2.5">
              <Navigation className="h-4 w-4 text-blue-600 mt-0.5 shrink-0" />
              <div>
                <div className="text-xs text-slate-500">Origin</div>
                <div className="font-medium text-slate-900">{data.origin_location || '—'}</div>
              </div>
            </div>
            <div className="flex items-start gap-2.5">
              <MapPin className="h-4 w-4 text-red-600 mt-0.5 shrink-0" />
              <div>
                <div className="text-xs text-slate-500">Destination</div>
                <div className="font-medium text-slate-900">{data.destination_location || data.receiver_city || '—'}</div>
              </div>
            </div>
          </div>

          <div className="space-y-1.5 pt-2 border-t border-slate-100">
            <div className="flex justify-between text-xs font-medium text-slate-600">
              <span>Transit Progress ({data.progress_pct != null ? `${Math.round(data.progress_pct)}%` : '0%'})</span>
              <span>{data.distance_km != null ? `${Number(data.distance_km).toFixed(0)} km` : ''}</span>
            </div>
            <div className="w-full bg-slate-200 h-2 rounded-full overflow-hidden">
              <div
                className={`h-full transition-all ${data.status === 'COMPLETED' ? 'bg-green-600' : 'bg-brand-600'}`}
                style={{ width: `${Math.min(100, Math.max(0, data.progress_pct ?? 0))}%` }}
              />
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs pt-2">
            <div className="p-3 rounded-lg bg-slate-50 border border-slate-200 flex items-center gap-2">
              <Truck className="h-4 w-4 text-slate-500" />
              <div>
                <div className="text-slate-500">Vehicle</div>
                <div className="font-mono font-semibold text-slate-900">{data.truck_plate || 'Assigned'}</div>
              </div>
            </div>
            <div className="p-3 rounded-lg bg-slate-50 border border-slate-200 flex items-center gap-2">
              <Clock className="h-4 w-4 text-slate-500" />
              <div>
                <div className="text-slate-500">Estimated Arrival</div>
                <div className="font-semibold text-slate-900">
                  {data.estimated_arrival_time
                    ? new Date(data.estimated_arrival_time).toLocaleString()
                    : data.planned_end_time
                    ? new Date(data.planned_end_time).toLocaleDateString()
                    : 'Updating'}
                </div>
              </div>
            </div>
            <div className="p-3 rounded-lg bg-slate-50 border border-slate-200 flex items-center gap-2">
              <CheckCircle className={`h-4 w-4 ${data.pod_submitted ? 'text-green-600' : 'text-slate-400'}`} />
              <div>
                <div className="text-slate-500">Delivery Proof</div>
                <div className="font-semibold text-slate-900">{data.pod_submitted ? 'POD Uploaded' : 'Pending'}</div>
              </div>
            </div>
          </div>
        </Card>

        {origin && dest && (
          <Card className="p-3">
            <GoogleMapsProvider>
              <RouteMap
                origin={origin}
                destination={dest}
                routePolyline={poly}
                currentPosition={currPos}
                className="h-[360px]"
              />
            </GoogleMapsProvider>
          </Card>
        )}
      </div>
    </div>
  );
}
