import api from './client';

/**
 * Normalize a raw backend Driver response to the UI structure.
 * No hardcoded fallbacks — uses actual backend values.
 */
function normalizeDriver(d) {
  if (!d) return d;
  return {
    ...d,
    id: d.id,
    name: d.name || null,
    driver_name: d.name || null,
    phone_number: d.phone_number || null,
    employee_id: d.employee_id || null,
    license_number: d.license_number || null,
    license_valid_until: d.license_valid_until || null,
    status: d.status || null,
    employment_status: d.employment_status || null,
    avatar_url: d.avatar_url || null,
    age: d.age || null,
    verification_status: d.verification_status || null,
    license_front_url: d.license_front_url || null,
    license_back_url: d.license_back_url || null,
    aadhaar_front_url: d.aadhaar_front_url || null,
    aadhaar_back_url: d.aadhaar_back_url || null,
    selfie_url: d.selfie_url || null,
    // These fields don't exist in the Driver Domain schema — only pass through if present
    rating: d.rating ?? null,
    risk_score: d.risk_score ?? null,
    assigned_truck: d.assigned_vehicle || d.assigned_truck || null,
    experience_years: d.experience_years || null,
  };
}

export async function getDrivers(params = {}) {
  const listParams = {};
  if (params.status && params.status !== 'all') {
    listParams.is_active = params.status === 'active';
  }

  let drivers;
  try {
    drivers = await api.driversDomain.list(listParams) || [];
  } catch {
    drivers = await api.drivers.list(listParams) || [];
  }

  let normalized = drivers.map(normalizeDriver);

  if (params.search) {
    const q = params.search.toLowerCase();
    normalized = normalized.filter(d =>
      (d.name && d.name.toLowerCase().includes(q)) ||
      (d.phone_number && d.phone_number.includes(q)) ||
      (d.employee_id && d.employee_id.toLowerCase().includes(q))
    );
  }

  return normalized;
}

export async function getDriverById(id) {
  let driver;
  try {
    driver = await api.driversDomain.get(id);
  } catch {
    driver = await api.drivers.get(id);
  }

  if (!driver) {
    throw new Error('Driver not found');
  }

  return { ...normalizeDriver(driver), assignedTruck: null };
}

export async function createDriver(data) {
  const payload = {
    name: data.name,
    phone_number: data.phone_number,
    avatar_url: data.avatar_url || null,
  };
  const created = await api.drivers.create(payload);
  return normalizeDriver(created);
}

export async function updateDriver(id, data) {
  const payload = {};
  if (data.name !== undefined) payload.name = data.name;
  if (data.phone_number !== undefined) payload.phone_number = data.phone_number;
  if (data.avatar_url !== undefined) payload.avatar_url = data.avatar_url;
  if (data.risk_score !== undefined) payload.risk_score = Number(data.risk_score);
  if (data.rating !== undefined) payload.rating = Number(data.rating);
  if (data.is_active !== undefined) payload.is_active = data.is_active;

  const updated = await api.drivers.update(id, payload);
  return normalizeDriver(updated);
}

export async function deleteDriver(id) {
  return await api.drivers.delete(id);
}

export async function assignVehicle(driverId, vehicleId) {
  await api.trucks.update(vehicleId, { driver_id: driverId });
  return { success: true, message: `Vehicle ID ${vehicleId} assigned to driver ID ${driverId}.` };
}

export async function getDriverDocuments(driverId) {
  return await api.get(`/v1/documents/driver/${driverId}`);
}

export async function verifyDriverDocument(documentId, status, rejectionReason = null) {
  const payload = { status };
  if (rejectionReason) {
    payload.rejection_reason = rejectionReason;
  }
  return await api.post(`/v1/documents/${documentId}/verify`, payload);
}

/**
 * Approve or reject a driver's account.
 *
 * @param {number} driverId
 * @param {'APPROVED' | 'REJECTED'} action
 * @param {string|null} reason - Required when action is 'REJECTED'
 * @returns {Promise<object>} Updated driver object
 */
export async function approveDriver(driverId, action, reason = null) {
  const payload = { action };
  if (reason) {
    payload.reason = reason;
  }
  return await api.post(`/v1/drivers/${driverId}/approve`, payload);
}

export async function updateDriverStatus(driverId, status, reason = null) {
  const payload = { status };
  if (reason) {
    payload.reason = reason;
  }
  return await api.post(`/v1/drivers/${driverId}/status`, payload);
}

export async function listFleetTransfers() {
  return await api.get('/v1/drivers/fleet-transfers');
}

export async function decideFleetTransfer(transferId, approve) {
  return await api.post(`/v1/drivers/fleet-transfers/${transferId}/${approve ? 'approve' : 'reject'}`, {});
}
