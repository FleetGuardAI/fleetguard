import api, { resolveAbortSignal } from './client';

/**
 * Normalizes options or raw AbortSignal into a valid fetch options object.
 * Guarantees that options.signal is only set if it is an actual instance of AbortSignal.
 */
function toFetchOptions(optionsOrSignal) {
  if (!optionsOrSignal) return {};
  const validSignal = resolveAbortSignal(optionsOrSignal);
  const baseOptions = (typeof optionsOrSignal === 'object' && optionsOrSignal !== null && !(optionsOrSignal instanceof AbortSignal))
    ? { ...optionsOrSignal }
    : {};

  delete baseOptions.signal;
  if (validSignal) {
    baseOptions.signal = validSignal;
  }
  return baseOptions;
}

/**
 * Fetch live telematics locations for all fleet trucks.
 * 
 * @returns {Promise<Array>}
 */
export async function getLiveTracking(optionsOrSignal = null) {
  try {
    const liveLocations = await api.telematics.getLiveFleet(toFetchOptions(optionsOrSignal));
    return (liveLocations || []).map(loc => ({
      id: loc.driver_id,
      driver_name: loc.driver_name,
      vehicle_id: loc.vehicle_id,
      vehicle_registration: loc.vehicle_registration,
      trip_id: loc.trip_id,
      lat: loc.latitude,
      lng: loc.longitude,
      speed: loc.speed !== undefined && loc.speed !== null ? loc.speed : null,
      speed_kmh: loc.speed_kmh !== undefined && loc.speed_kmh !== null
        ? loc.speed_kmh
        : (loc.speed !== undefined && loc.speed !== null ? Math.round(loc.speed * 3.6 * 10) / 10 : null),
      heading: loc.heading ?? null,
      battery: loc.battery_percent ?? null,
      status: loc.duty_status === 'ON_DUTY' ? 'active' : (loc.duty_status ? 'idle' : 'unknown'),
      duty_status: loc.duty_status,
      lastUpdate: loc.last_updated,
    }));
  } catch (err) {
    if (err.name !== 'AbortError') {
      console.error("Failed to fetch live telematics data", err);
    }
    return [];
  }
}

/**
 * Fetch drivers list enriched with assigned vehicle, trip counts, and GPS status.
 * Company-scoped.
 */
export async function getTrackingDrivers(params = {}, optionsOrSignal = null) {
  const query = new URLSearchParams();
  if (params.search) query.append('search', params.search);
  if (params.duty_status) query.append('duty_status', params.duty_status);
  if (params.has_trips !== undefined && params.has_trips !== null) query.append('has_trips', params.has_trips);
  if (params.sort_by) query.append('sort_by', params.sort_by);
  if (params.limit) query.append('limit', params.limit);
  if (params.offset) query.append('offset', params.offset);

  const qs = query.toString();
  const url = `/v1/tracking/drivers${qs ? `?${qs}` : ''}`;
  return await api.get(url, toFetchOptions(optionsOrSignal));
}

/**
 * Fetch trips for a specific driver with GPS point counts.
 */
export async function getDriverTrips(driverId, params = {}, optionsOrSignal = null) {
  const query = new URLSearchParams();
  if (params.start_time) {
    const st = params.start_time instanceof Date ? params.start_time.toISOString() : params.start_time;
    query.append('start_time', st);
  }
  if (params.end_time) {
    const et = params.end_time instanceof Date ? params.end_time.toISOString() : params.end_time;
    query.append('end_time', et);
  }
  if (params.status && params.status !== 'all') query.append('status', params.status);
  if (params.limit) query.append('limit', params.limit);
  if (params.offset) query.append('offset', params.offset);

  const qs = query.toString();
  const url = `/v1/tracking/driver/${driverId}/trips${qs ? `?${qs}` : ''}`;
  return await api.get(url, toFetchOptions(optionsOrSignal));
}

/**
 * Fetch paginated, chronological GPS points with gaps, stops, and bounding box.
 */
export async function getDriverLocations(driverId, params = {}, optionsOrSignal = null) {
  const query = new URLSearchParams();
  if (params.start_time) {
    const st = params.start_time instanceof Date ? params.start_time.toISOString() : params.start_time;
    query.append('start_time', st);
  }
  if (params.end_time) {
    const et = params.end_time instanceof Date ? params.end_time.toISOString() : params.end_time;
    query.append('end_time', et);
  }
  if (params.trip_id) query.append('trip_id', params.trip_id);
  if (params.page) query.append('page', params.page);
  if (params.page_size) query.append('page_size', params.page_size);
  if (params.downsample_max) query.append('downsample_max', params.downsample_max);

  const qs = query.toString();
  const url = `/v1/tracking/driver/${driverId}/locations${qs ? `?${qs}` : ''}`;
  return await api.get(url, toFetchOptions(optionsOrSignal));
}

/**
 * Fetch deterministic operational analytics for a driver's GPS track.
 */
export async function getDriverAnalytics(driverId, params = {}, optionsOrSignal = null) {
  const query = new URLSearchParams();
  if (params.start_time) {
    const st = params.start_time instanceof Date ? params.start_time.toISOString() : params.start_time;
    query.append('start_time', st);
  }
  if (params.end_time) {
    const et = params.end_time instanceof Date ? params.end_time.toISOString() : params.end_time;
    query.append('end_time', et);
  }
  if (params.trip_id) query.append('trip_id', params.trip_id);

  const qs = query.toString();
  const url = `/v1/tracking/driver/${driverId}/analytics${qs ? `?${qs}` : ''}`;
  return await api.get(url, toFetchOptions(optionsOrSignal));
}

/**
 * Fetch a driver's latest live known location.
 */
export async function getDriverLiveLocation(driverId, optionsOrSignal = null) {
  return await api.get(`/v1/tracking/driver/${driverId}/live`, toFetchOptions(optionsOrSignal));
}

/**
 * Fetch route history for a specific trip by ID or business identifier.
 */
export async function getTripRoute(tripId, optionsOrSignal = null) {
  return await api.get(`/v1/tracking/trip/${tripId}/route`, toFetchOptions(optionsOrSignal));
}

/**
 * Legacy driver history helper.
 */
export async function getDriverHistory(driverId, startTime = null, endTime = null, optionsOrSignal = null) {
  let url = `/v1/tracking/driver/${driverId}/history`;
  const params = new URLSearchParams();
  if (startTime) {
    const st = startTime instanceof Date ? startTime.toISOString() : startTime;
    params.append('start_time', st);
  }
  if (endTime) {
    const et = endTime instanceof Date ? endTime.toISOString() : endTime;
    params.append('end_time', et);
  }
  
  if (params.toString()) {
    url += `?${params.toString()}`;
  }
  return await api.get(url, toFetchOptions(optionsOrSignal));
}
