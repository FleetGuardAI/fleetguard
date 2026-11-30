import api from './client';

/**
 * Normalize a raw backend Vehicle response to the UI structure.
 * No hardcoded fallbacks — uses actual backend values.
 */
function normalizeVehicle(v) {
  if (!v) return v;
  const plate = v.registration_number || v.license_plate || null;
  return {
    ...v,
    id: v.id,
    registration_number: plate,
    license_plate: plate,
    truck_plate: plate,
    vin: v.vin || null,
    engine_number: v.engine_number || null,
    make: v.make || null,
    model: v.model || null,
    year: v.year || null,
    type: v.type || null,
    tank_capacity: v.tank_capacity ?? null,
    current_fuel_level: v.current_fuel_level ?? null,
    status: (v.status || 'unknown').toLowerCase(),
    ownership_info: v.ownership_info || null,
    assigned_driver: v.assigned_driver || null,
    location: v.location || null,
    telemetry_source: v.telemetry_source || 'NONE',
    telemetry_status: v.telemetry_status || 'NO_DEVICE',
    last_known_lat: v.last_known_lat ?? null,
    last_known_lng: v.last_known_lng ?? null,
    last_known_speed: v.last_known_speed ?? null,
    last_known_ignition: v.last_known_ignition ?? null,
    last_telemetry_at: v.last_telemetry_at ?? null,
    telemetry_message: v.telemetry_message || null,
    manual_location_notes: v.manual_location_notes || null,
  };
}

export async function getVehicles(params = {}) {
  const listParams = {};
  if (params.status && params.status !== 'all') {
    listParams.is_active = params.status === 'active';
  }

  let vehicles;
  try {
    vehicles = await api.vehicles.list(listParams) || [];
  } catch {
    vehicles = await api.trucks.list(listParams) || [];
  }

  let normalized = vehicles.map(normalizeVehicle);

  if (params.search) {
    const q = params.search.toLowerCase();
    normalized = normalized.filter(v =>
      (v.license_plate && v.license_plate.toLowerCase().includes(q)) ||
      (v.make && v.make.toLowerCase().includes(q)) ||
      (v.model && v.model.toLowerCase().includes(q))
    );
  }

  return normalized;
}

export async function getVehicleById(id) {
  let vehicle;
  try {
    vehicle = await api.vehicles.get(id);
  } catch {
    vehicle = await api.trucks.get(id);
  }

  if (!vehicle) {
    throw new Error('Vehicle not found');
  }

  let activeTrip = null;
  try {
    const trips = await api.trips.byVehicle(id, { status: 'IN_PROGRESS', limit: 1 });
    if (trips && trips.length > 0) {
      activeTrip = trips[0];
    }
  } catch {
    // Ignore
  }

  return { ...normalizeVehicle(vehicle), activeTrip };
}

export async function createVehicle(data) {
  const payload = {
    license_plate: data.license_plate || data.registration_number,
    make: data.make,
    model: data.model || null,
    year: data.year ? Number(data.year) : null,
    tank_capacity: data.tank_capacity ? Number(data.tank_capacity) : 400.0,
  };
  const created = await api.trucks.create(payload);
  return normalizeVehicle(created);
}

export async function updateVehicle(id, data) {
  const payload = {};
  if (data.license_plate !== undefined || data.registration_number !== undefined) {
    payload.license_plate = data.license_plate || data.registration_number;
  }
  if (data.make !== undefined) payload.make = data.make;
  if (data.model !== undefined) payload.model = data.model;
  if (data.year !== undefined) payload.year = data.year ? Number(data.year) : null;
  if (data.tank_capacity !== undefined) payload.tank_capacity = data.tank_capacity ? Number(data.tank_capacity) : null;
  if (data.is_active !== undefined) payload.is_active = data.is_active;

  const updated = await api.trucks.update(id, payload);
  return normalizeVehicle(updated);
}

export async function deleteVehicle(id) {
  try {
    return await api.vehicles.delete(id);
  } catch {
    return await api.trucks.delete(id);
  }
}

export async function updateManualLocation(vehicleId, payload) {
  return await api.post(`/v1/vehicles/${vehicleId}/manual-location`, payload);
}

export async function getVehicleHistory(id, hours = 24) {
  try {
    const fuelLogs = await api.fuel.getLogs(id, hours);
    return (fuelLogs || []).map((log, idx) => ({
      id: log.id || idx + 1,
      date: log.timestamp,
      status: log.speed > 0 ? 'moving' : (log.speed === 0 ? 'stopped' : 'unknown'),
      speed: log.speed !== null && log.speed !== undefined ? log.speed : null,
      location: log.latitude && log.longitude
        ? `${log.latitude.toFixed(4)}, ${log.longitude.toFixed(4)}`
        : 'Location unavailable',
      fuelLevel: log.filtered_level || log.raw_level || 0,
    }));
  } catch {
    return [];
  }
}

/**
 * Extract fields from a vehicle RC via OCR (before vehicle creation).
 * 
 * @param {File} file - The document file to upload
 * @returns {Promise<object>} - Upload result with extracted fields
 */
export async function extractRCOCR(file) {
  const formData = new FormData();
  formData.append('file', file);

  const API_BASE = import.meta.env.VITE_API_URL || '/api';
  const localToken = localStorage.getItem('fleetguard_token');
  const sessionToken = sessionStorage.getItem('fleetguard_token');
  const token = localToken || sessionToken;
  const tokenType = localToken
    ? localStorage.getItem('fleetguard_token_type') || 'bearer'
    : sessionStorage.getItem('fleetguard_token_type') || 'bearer';

  const headers = {};
  if (token) {
    headers['Authorization'] = `${tokenType} ${token}`;
  }

  const response = await fetch(`${API_BASE}/v1/documents/ocr/rc`, {
    method: 'POST',
    headers,
    body: formData,
  });

  if (!response.ok) {
    let errMsg = 'OCR processing failed.';
    try {
      const errorData = await response.json();
      errMsg = errorData.detail || errorData.message || errMsg;
    } catch {
      // Ignored
    }
    throw new Error(errMsg);
  }

  const data = await response.json();
  return data.data; // The actual extracted fields are inside data.data
}

/**
 * Upload a vehicle document (RC, Insurance, PUC, Fitness Certificate, Permit).
 * Uses the backend unified document pipeline for upload, OCR, and storage.
 * 
 * @param {number|string} vehicleId - The vehicle ID
 * @param {string} documentType - One of: rc, insurance, puc, fitness_certificate, permit
 * @param {File} file - The document file to upload
 * @returns {Promise<object>} - Upload result with URL and extracted fields
 */
export async function uploadVehicleDocument(vehicleId, documentType, file) {
  const formData = new FormData();
  formData.append('file', file);
  formData.append('document_type', documentType);

  const API_BASE = import.meta.env.VITE_API_URL || '/api';
  const localToken = localStorage.getItem('fleetguard_token');
  const sessionToken = sessionStorage.getItem('fleetguard_token');
  const token = localToken || sessionToken;
  const tokenType = localToken
    ? localStorage.getItem('fleetguard_token_type') || 'bearer'
    : sessionStorage.getItem('fleetguard_token_type') || 'bearer';

  const headers = {};
  if (token) {
    headers['Authorization'] = `${tokenType} ${token}`;
  }

  const response = await fetch(`${API_BASE}/v1/vehicles/${vehicleId}/upload-document`, {
    method: 'POST',
    headers,
    body: formData,
  });

  if (!response.ok) {
    const error = await response.json().catch(() => ({ detail: response.statusText }));
    throw new Error(error.detail || `Upload failed: HTTP ${response.status}`);
  }

  return response.json();
}

