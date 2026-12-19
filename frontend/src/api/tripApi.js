import api, { uploadAuthenticatedFormData } from './client';

/**
 * Normalize a raw backend Trip response to the UI structure.
 * No hardcoded fallbacks — uses actual backend values.
 */
function normalizeTrip(t) {
  if (!t) return t;
  const origin = t.origin_location || t.origin || t.start_point || null;
  const dest = t.destination_location || t.destination || t.end_point || null;

  let status = (t.status || 'scheduled').toLowerCase();
  if (status === 'in_progress' || status === 'in-progress') status = 'on-trip';
  if (status === 'created') status = 'scheduled';

  const distanceKm =
    t.actual_distance ?? t.route_distance_km ?? t.planned_distance ?? t.distance_km ?? null;

  const progress =
    t.progress_pct != null
      ? Math.round(t.progress_pct)
      : t.progress != null
      ? Math.round(t.progress)
      : status === 'completed'
      ? 100
      : 0;

  return {
    ...t,
    id: t.id,
    trip_id: t.trip_id || `TRIP-${t.id}`,
    route_name: t.route_name || (origin && dest ? `${origin} → ${dest}` : null),
    start_point: origin,
    end_point: dest,
    truck_id: t.vehicle_id || t.truck_id || null,
    driver_id: t.driver_id || null,
    truck_plate: t.truck_plate || (t.vehicle_id ? `Vehicle #${t.vehicle_id}` : 'Unassigned'),
    driver_name: t.driver_name || (t.driver_id ? `Driver #${t.driver_id}` : 'Unassigned'),
    start_date: t.actual_start_time || t.planned_start_time || t.created_at || null,
    expected_delivery: t.planned_end_time || null,
    end_date: t.actual_end_time || null,
    planned_distance: t.planned_distance ?? t.route_distance_km ?? null,
    actual_distance: t.actual_distance ?? null,
    distance_km: distanceKm != null ? Number(Number(distanceKm).toFixed(1)) : null,
    progress,
    status,
    raw_status: (t.status || 'CREATED').toUpperCase(),
    cargo_weight: t.cargo_weight || null,
    revenue: t.revenue || null,
    planned_cost: t.planned_cost || null,
    planned_fuel_liters: t.planned_fuel_liters || null,
    timeline: t.timeline || [
      {
        status: (t.status || status).toUpperCase(),
        time: t.actual_end_time || t.actual_start_time || t.created_at || new Date().toISOString(),
        description: `Trip status is ${status.replace('-', ' ')}`,
      },
    ],
  };
}

export async function getTrips(params = {}) {
  const listParams = { limit: params.limit || 100 };
  if (params.status && params.status !== 'all') {
    const statusMap = {
      'on-trip': 'IN_PROGRESS',
      'in_progress': 'IN_PROGRESS',
      'scheduled': 'CREATED',
      'created': 'CREATED',
      'paused': 'PAUSED',
      'completed': 'COMPLETED',
      'cancelled': 'CANCELLED',
    };
    listParams.status = statusMap[params.status.toLowerCase()] || params.status.toUpperCase();
  }
  if (params.search && params.search.trim()) {
    listParams.search = params.search.trim();
  }

  const trips = (await api.trips.list(listParams)) || [];
  return trips.map(normalizeTrip);
}

export async function getTripById(id) {
  const trip = await api.trips.get(id);
  if (!trip) {
    throw new Error('Trip not found');
  }
  return normalizeTrip(trip);
}

export async function createTrip(data) {
  const payload = {
    ...data,
    origin_location: data.origin_location || data.start_point || data.origin,
    destination_location: data.destination_location || data.end_point || data.destination,
    planned_distance: data.planned_distance ? Number(data.planned_distance) : null,
    planned_start_time: data.planned_start_time || data.start_date || null,
    planned_end_time: data.planned_end_time || data.expected_delivery || null,
    vehicle_id: data.vehicle_id || data.truck_id ? Number(data.vehicle_id || data.truck_id) : null,
    driver_id: data.driver_id ? Number(data.driver_id) : null,
  };
  const trip = await api.trips.create(payload);
  return normalizeTrip(trip);
}

export async function updateTripStatus(id, status, description) {
  const statusMap = {
    'in_progress': 'IN_PROGRESS',
    'on-trip': 'IN_PROGRESS',
    'paused': 'PAUSED',
    'completed': 'COMPLETED',
    'cancelled': 'CANCELLED',
    'scheduled': 'CREATED'
  };
  const targetStatus = statusMap[status] || status.toUpperCase();
  const payload = { status: targetStatus };
  const updated = await api.trips.update(id, payload);
  return normalizeTrip(updated);
}

/**
 * Fetch Trip Intelligence data for a specific trip.
 * Returns profitability, cost breakdown, efficiency score, insights, etc.
 *
 * @param {string|number} tripId
 * @returns {Promise<object>}
 */
export const getTripIntelligence = async (tripId) => {
  return await api.get(`/v1/trips/${tripId}/intelligence`);
};

export const evaluateTripIntelligence = async (payload) => {
  return await api.post('/v1/trips/intelligence/evaluate', payload);
};

export const getLiveTripIntelligence = async (tripId) => {
  return await api.get(`/v1/trips/${tripId}/intelligence/live`);
};

export const getTripIntelligenceSnapshot = async (tripId) => {
  return await api.get(`/v1/trips/${tripId}/intelligence/snapshot`);
};

export const getActiveTripRoute = async (tripId) => {
  return await api.get(`/v1/trips/${tripId}/routes/active`);
};

export const getTripRouteVersions = async (tripId) => {
  return await api.get(`/v1/trips/${tripId}/routes/versions`);
};

export const calculateTripRoutes = async (tripId) => {
  return await api.post(`/v1/trips/${tripId}/routes/calculate`, {});
};

export const recalculateTripRoute = async (tripId, payload = {}) => {
  return await api.post(`/v1/trips/${tripId}/routes/recalculate`, payload);
};

export const approveTripRoute = async (tripId, payload) => {
  return await api.post(`/v1/trips/${tripId}/routes/approve`, payload);
};

export const getTripDeviations = async (tripId) => {
  return await api.get(`/v1/trips/${tripId}/deviations`);
};

export const acknowledgeTripDeviation = async (tripId, eventId) => {
  return await api.post(`/v1/trips/${tripId}/deviations/${eventId}/acknowledge`, {});
};

export const resolveTripDeviation = async (tripId, eventId, payload) => {
  return await api.post(`/v1/trips/${tripId}/deviations/${eventId}/resolve`, payload);
};

export const getTripExpenses = async (tripId) => {
  return await api.get(`/v1/trips/${tripId}/expenses`);
};

export const retryTripTelemetry = async (tripId) => {
  const trip = await api.post(`/v1/trips/${tripId}/retry-telemetry`, {});
  return normalizeTrip(trip);
};

export const getTripVerification = async (tripId) => {
  return await api.get(`/v1/trips/${tripId}/verification`);
};

export const createTrackingLink = async (tripId) => {
  return await api.post(`/v1/trips/${tripId}/tracking-link`, {});
};

export const revokeTrackingLink = async (tripId) => {
  return await api.delete(`/v1/trips/${tripId}/tracking-link`);
};

export const getPublicTracking = async (token) => {
  return await api.get(`/v1/public/track/${encodeURIComponent(token)}`);
};

export const recommendTripAssets = async (payload) => {
  return await api.post('/v1/trips/intelligence/recommend-assets', payload);
};

export const getCompanyIntelligenceSettings = async () => {
  return await api.get('/v1/trips/intelligence/settings');
};

export const updateCompanyIntelligenceSettings = async (payload) => {
  return await api.put('/v1/trips/intelligence/settings', payload);
};

export const updateTripDetails = async (tripId, payload) => {
  const trip = await api.patch(`/v1/trips/${tripId}`, payload);
  return normalizeTrip(trip);
};

export const getTripBreadcrumbs = async (tripId) => {
  return await api.get(`/v1/trips/${tripId}/telemetry-breadcrumbs`);
};

export const getTripSettlement = async (tripId) => {
  return await api.get(`/v1/trips/${tripId}/settlement`);
};

export const getCorridorBenchmark = async ({ origin_lat, origin_lng, destination_lat, destination_lng, radius_km = 25 }) => {
  const q = new URLSearchParams({
    origin_lat: String(origin_lat),
    origin_lng: String(origin_lng),
    destination_lat: String(destination_lat),
    destination_lng: String(destination_lng),
    radius_km: String(radius_km),
  });
  return await api.get(`/v1/trips/intelligence/corridor-benchmark?${q.toString()}`);
};

export const getTripDocuments = async (tripId, params = {}, options = {}) => {
  const q = new URLSearchParams();
  if (params.include_superseded) q.set('include_superseded', 'true');
  if (params.group && params.group !== 'ALL') q.set('group', params.group);
  if (params.category && params.category !== 'ALL') q.set('category', params.category);
  if (params.search && params.search.trim()) q.set('search', params.search.trim());
  const qs = q.toString();
  return await api.get(`/v1/trips/${tripId}/documents${qs ? `?${qs}` : ''}`, options);
};

export const generateTripDocument = async (tripId, payload) => {
  return await api.post(`/v1/trips/${tripId}/documents/generate`, payload);
};

export const uploadTripDocument = async (tripId, file, { category = 'OTHER', name = '', document_number = '', notes = '' } = {}) => {
  const formData = new FormData();
  formData.append('file', file);
  formData.append('category', category);
  if (name && name.trim()) formData.append('name', name.trim());
  if (document_number && document_number.trim()) formData.append('document_number', document_number.trim());
  if (notes && notes.trim()) formData.append('notes', notes.trim());
  return await uploadAuthenticatedFormData(`/v1/trips/${tripId}/documents/upload`, formData, 'Trip document upload failed');
};
