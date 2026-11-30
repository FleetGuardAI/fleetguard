import api from './client';

/**
 * Fetch aggregated KPIs for the Fuel Intelligence Dashboard.
 *
 * @param {string} [period='30d'] - today, 7d, 30d, this_month, last_month, custom
 * @param {string} [startDate]
 * @param {string} [endDate]
 * @returns {Promise<object>}
 */
export async function getFuelDashboardKPIs(period = '30d', startDate = null, endDate = null) {
  const params = { period };
  if (startDate) params.start_date = startDate;
  if (endDate) params.end_date = endDate;
  return await api.fuel.getDashboard(params);
}

/**
 * Fetch time-series analytics and vehicle efficiency rankings.
 *
 * @param {number} [days=30]
 * @returns {Promise<object>}
 */
export async function getFuelAnalytics(days = 30) {
  return await api.fuel.getAnalytics({ days });
}

/**
 * Fetch fleet vehicles live fuel levels, tank capacity %, and sensor statuses.
 *
 * @returns {Promise<Array>}
 */
export async function getFuelVehicles() {
  return await api.fuel.getVehicles() || [];
}

/**
 * Fetch single vehicle live fuel telemetry status.
 *
 * @param {number|string} vehicleId
 * @returns {Promise<object>}
 */
export async function getVehicleFuelDetail(vehicleId) {
  return await api.fuel.getVehicleDetail(vehicleId);
}

/**
 * Fetch detailed fuel transactions ledger.
 *
 * @param {object} [params]
 * @returns {Promise<Array>}
 */
export async function getFuelTransactions(params = {}) {
  return await api.fuel.getTransactions(params) || [];
}

/**
 * Fetch manual fuel transactions (backward compatibility).
 *
 * @param {object} params
 * @returns {Promise<Array>}
 */
export async function getFuelLogs(params = {}) {
  let records = [];
  try {
    const queryParams = {};
    if (params.truck_id) {
      queryParams.vehicle_id = params.truck_id;
    }
    if (params.search) {
      queryParams.search = params.search;
    }
    
    const transactions = await api.fuel.getTransactions(queryParams) || [];
    
    records = transactions.map(t => ({
      id: t.id,
      truck_id: t.vehicle_id,
      truck_plate: t.vehicle_plate || `Vehicle #${t.vehicle_id}`,
      driver_name: t.driver_name || 'Fleet Driver',
      date: t.timestamp,
      quantity_liters: t.amount_liters || 0,
      price_per_liter: t.price_per_liter || 0,
      total_amount: t.total_cost || 0,
      station: t.station || '-',
      odometer: t.odometer,
      status: 'APPROVED',
      origin_type: t.origin_type || 'MANUAL_ENTRY',
      receipt_url: t.receipt_url,
    }));
  } catch (error) {
    console.error("Failed to fetch fuel transactions:", error);
    throw error;
  }
  return records;
}

/**
 * Create a manual fuel transaction entry.
 *
 * @param {object} data
 * @returns {Promise<object>}
 */
export async function createFuelEntry(data) {
  return await api.fuel.createTransaction({
    vehicle_id: Number(data.truck_id || data.vehicle_id),
    driver_id: data.driver_id ? Number(data.driver_id) : null,
    trip_id: data.trip_id ? Number(data.trip_id) : null,
    fuel_type: data.fuel_type || "DIESEL",
    quantity_liters: Number(data.quantity_liters || data.amount_liters || 0),
    price_per_liter: Number(data.price_per_liter || 0),
    odometer: data.odometer ? Number(data.odometer) : null,
    station: data.station || null,
    receipt_url: data.receipt_url || null,
    occurred_at: data.timestamp || new Date().toISOString(),
    description: data.description || null
  });
}

/**
 * Fetch registered physical fuel sensors.
 *
 * @returns {Promise<Array>}
 */
export async function getFuelSensors() {
  return await api.fuel.getSensors() || [];
}

/**
 * Register a new physical fuel sensor.
 *
 * @param {object} data
 * @returns {Promise<object>}
 */
export async function registerFuelSensor(data) {
  return await api.fuel.registerSensor(data);
}

/**
 * Calibrate a physical fuel sensor.
 *
 * @param {number|string} sensorId
 * @param {object} data
 * @returns {Promise<object>}
 */
export async function calibrateFuelSensor(sensorId, data) {
  return await api.fuel.calibrateSensor(sensorId, data);
}

/**
 * Test fuel sensor connection.
 *
 * @param {number|string} sensorId
 * @returns {Promise<object>}
 */
export async function testFuelSensor(sensorId) {
  return await api.fuel.testSensor(sensorId);
}

/**
 * Fetch fuel telemetry chart data for a specific vehicle.
 *
 * @param {string|number} truckId
 * @param {number} [hours=24]
 * @returns {Promise<Array>}
 */
export async function getFuelTelemetry(truckId, hours = 24) {
  return await api.fuel.getChartData(truckId, hours) || [];
}

/**
 * Fetch fuel theft anomaly alerts from the backend.
 *
 * @param {object} [params]
 * @returns {Promise<Array>}
 */
export async function getFuelAlerts(params = {}) {
  return await api.fuel.getAlerts(params) || [];
}

/**
 * Acknowledge a fuel theft alert.
 *
 * @param {number|string} alertId
 * @returns {Promise<object>}
 */
export async function acknowledgeTheftAlert(alertId) {
  return await api.fuel.acknowledgeAlert(alertId);
}

/**
 * Resolve a fuel theft alert with notes.
 *
 * @param {number|string} alertId
 * @param {string} [notes]
 * @returns {Promise<object>}
 */
export async function resolveTheftAlert(alertId, notes = '') {
  return await api.fuel.resolveAlert(alertId, { notes });
}
