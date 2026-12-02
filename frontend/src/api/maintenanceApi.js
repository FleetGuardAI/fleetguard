import api from './client';

export function normalizeMaintenance(m) {
  if (!m) return m;
  return {
    ...m,
    id: m.id,
    business_id: m.business_id || null,
    truck_plate: m.vehicle_plate || m.truck_plate || (m.vehicle_id ? `Vehicle #${m.vehicle_id}` : 'Fleet-Wide'),
    vehicle_plate: m.vehicle_plate || null,
    vehicle_id: m.vehicle_id || null,
    driver_id: m.driver_id || null,
    driver_name: m.driver_name || null,
    vendor_id: m.vendor_id || null,
    vendor_name: m.vendor_name || null,
    type: m.service_type || m.category || m.type || 'PREVENTIVE',
    category: m.category || 'PREVENTIVE',
    service_type: m.service_type || 'PREVENTIVE_SERVICE',
    priority: m.priority || 'MEDIUM',
    description: m.description || m.workshop || null,
    workshop: m.workshop || null,
    service_provider: m.service_provider || null,
    invoice_number: m.invoice_number || null,
    odometer: m.odometer ?? null,
    cost: Number(m.cost ?? 0),
    parts_cost: Number(m.parts_cost ?? 0),
    labour_cost: Number(m.labour_cost ?? 0),
    other_cost: Number(m.other_cost ?? 0),
    date: m.scheduled_date || m.completed_date || m.created_at || null,
    scheduled_date: m.scheduled_date || null,
    completed_date: m.completed_date || null,
    downtime_hours: m.downtime_hours ?? null,
    next_service_due_km: m.next_service_due_km ?? null,
    next_service_due_date: m.next_service_due_date || null,
    status: (m.status || 'SCHEDULED').toUpperCase(),
    tasks: m.tasks || [],
    parts: m.parts || [],
    labour: m.labour || [],
    documents: m.documents || [],
  };
}

export async function getMaintenanceLogs(params = {}) {
  const listParams = {};
  if (params.status && params.status !== 'all' && params.status !== 'ALL') {
    listParams.status = params.status.toUpperCase();
  }
  if (params.vehicle_id) listParams.vehicle_id = params.vehicle_id;
  if (params.category && params.category !== 'ALL') listParams.category = params.category;
  if (params.search) listParams.search = params.search;

  const records = (await api.maintenance.list(listParams)) || [];
  return records.map(normalizeMaintenance);
}

export async function getMaintenanceById(id) {
  const record = await api.maintenance.get(id);
  return normalizeMaintenance(record);
}

export async function scheduleMaintenance(data) {
  const payload = {
    vehicle_id: data.vehicle_id ? Number(data.vehicle_id) : null,
    driver_id: data.driver_id ? Number(data.driver_id) : null,
    vendor_id: data.vendor_id ? Number(data.vendor_id) : null,
    category: (data.category || 'PREVENTIVE').toUpperCase(),
    service_type: data.service_type || 'PREVENTIVE_SERVICE',
    priority: (data.priority || 'MEDIUM').toUpperCase(),
    status: (data.status || 'SCHEDULED').toUpperCase(),
    scheduled_date: data.scheduled_date || data.date || null,
    completed_date: data.completed_date || null,
    workshop: data.workshop || null,
    service_provider: data.service_provider || null,
    invoice_number: data.invoice_number || null,
    description: data.description || null,
    notes: data.notes || null,
    odometer: data.odometer !== undefined && data.odometer !== '' ? Number(data.odometer) : null,
    cost: data.cost !== undefined && data.cost !== '' ? Number(data.cost) : null,
    other_cost: data.other_cost !== undefined && data.other_cost !== '' ? Number(data.other_cost) : 0,
    tasks: data.tasks || [],
  };
  const created = await api.maintenance.create(payload);
  return normalizeMaintenance(created);
}

export async function updateMaintenance(id, data) {
  const updated = await api.maintenance.update(id, data);
  return normalizeMaintenance(updated);
}

export async function completeMaintenance(id, data = {}) {
  const completed = await api.maintenance.complete(id, data);
  return normalizeMaintenance(completed);
}

export async function getMaintenanceAnalytics(params = {}) {
  return await api.maintenance.analytics(params);
}

export async function getServiceTypes() {
  const res = await api.maintenance.serviceTypes();
  return res?.service_types || [];
}

export async function getMaintenanceByVehicle(vehicleId) {
  const records = (await api.maintenance.byVehicle(vehicleId)) || [];
  return records.map(normalizeMaintenance);
}

// Preventive Maintenance Schedules
export async function getMaintenanceSchedules(params = {}) {
  return (await api.maintenance.schedules(params)) || [];
}
export async function createMaintenanceSchedule(data) {
  return await api.maintenance.createSchedule(data);
}
export async function updateMaintenanceSchedule(id, data) {
  return await api.maintenance.updateSchedule(id, data);
}
export async function deleteMaintenanceSchedule(id) {
  return await api.maintenance.deleteSchedule(id);
}
export async function evaluateMaintenanceDue() {
  return await api.maintenance.evaluateDue();
}

// Spare Parts Inventory
export async function getSparePartsInventory(params = {}) {
  return (await api.maintenance.inventory(params)) || [];
}
export async function createSparePart(data) {
  return await api.maintenance.createInventoryPart(data);
}
export async function updateSparePart(id, data) {
  return await api.maintenance.updateInventoryPart(id, data);
}
export async function deleteSparePart(id) {
  return await api.maintenance.deleteInventoryPart(id);
}
export async function adjustSparePartStock(id, data) {
  return await api.maintenance.adjustInventoryStock(id, data);
}
export async function getSparePartMovements(params = {}) {
  return (await api.maintenance.inventoryMovements(params)) || [];
}

// Breakdown Tickets
export async function getBreakdownTickets(params = {}) {
  return (await api.maintenance.breakdowns(params)) || [];
}
export async function createBreakdownTicket(data) {
  return await api.maintenance.createBreakdown(data);
}
export async function updateBreakdownTicket(id, data) {
  return await api.maintenance.updateBreakdown(id, data);
}
