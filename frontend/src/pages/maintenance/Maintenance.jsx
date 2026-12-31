import React, { useState, useEffect } from 'react';
import {
  Wrench, Plus, Eye, CheckCircle, Calendar, FileText, Settings,
  ShieldAlert, Package, RefreshCw, Download, AlertTriangle, Activity, ArrowUpDown, History
} from 'lucide-react';
import {
  ResponsiveContainer, BarChart, Bar, XAxis, YAxis, Tooltip, CartesianGrid, Legend, PieChart, Pie, Cell
} from 'recharts';
import {
  getMaintenanceLogs, scheduleMaintenance, getMaintenanceAnalytics, getServiceTypes,
  getMaintenanceSchedules, createMaintenanceSchedule, deleteMaintenanceSchedule, evaluateMaintenanceDue,
  getSparePartsInventory, createSparePart, updateSparePart, adjustSparePartStock, getSparePartMovements,
  getBreakdownTickets, createBreakdownTicket, updateBreakdownTicket, completeMaintenance
} from '@/api/maintenanceApi';
import { getVehicles } from '@/api/vehicleApi';
import { Table } from '@/components/ui/Table';
import { Button } from '@/components/ui/Button';
import { Card, CardHeader, CardTitle } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { SearchBox } from '@/components/shared/SearchBox';
import { Pagination } from '@/components/ui/Pagination';
import { SkeletonTable } from '@/components/ui/Skeleton';
import { ErrorState } from '@/components/shared/ErrorState';
import { EmptyState } from '@/components/shared/EmptyState';
import { useToast } from '@/components/ui/Toast';
import { usePagination } from '@/hooks/usePagination';
import { Modal } from '@/components/ui/Modal';
import { MaintenanceDetailsModal } from './MaintenanceDetailsModal';
import { Input, Select } from '@/components/ui/Input';
import { useOwnerWebSocket } from '@/hooks/useOwnerWebSocket';
import { FleetSubNav } from '@/components/shared/WorkspaceSubNav';
import { PageTabs } from '@/components/ui/PageTabs';
import { cn } from '@/utils/cn';

const PIE_COLORS = ['#18181b', '#52525b', '#71717a', '#a1a1aa', '#27272a', '#d4d4d8'];

function toSafeIsoDate(raw, endOfDay = false) {
  if (!raw || typeof raw !== 'string') return null;
  const trimmed = raw.trim();
  if (!/^\d{4}-\d{2}-\d{2}$/.test(trimmed)) return null;
  const d = new Date(endOfDay ? `${trimmed}T23:59:59.999Z` : `${trimmed}T00:00:00.000Z`);
  if (Number.isNaN(d.getTime())) return null;
  return d.toISOString();
}

const FALLBACK_SERVICE_TYPES = [
  { code: 'PREVENTIVE_SERVICE', label: 'Preventive Service (PM)', category: 'PREVENTIVE' },
  { code: 'OIL_AND_FILTER_CHANGE', label: 'Oil & Filter Change', category: 'PREVENTIVE' },
  { code: 'BRAKE_SERVICE', label: 'Brake System Service', category: 'CORRECTIVE' },
  { code: 'TYRE_SERVICE', label: 'Tyre Replacement / Alignment', category: 'CORRECTIVE' },
  { code: 'ENGINE_REPAIR', label: 'Engine Overhaul / Repair', category: 'CORRECTIVE' },
  { code: 'ELECTRICAL_REPAIR', label: 'Electrical & Battery', category: 'CORRECTIVE' },
  { code: 'TRANSMISSION_SERVICE', label: 'Clutch & Transmission', category: 'CORRECTIVE' },
  { code: 'SUSPENSION_AND_AXLE', label: 'Suspension, Steering & Axle', category: 'CORRECTIVE' },
  { code: 'BODY_AND_CHASSIS', label: 'Body, Cabin & Chassis', category: 'CORRECTIVE' },
  { code: 'STATUTORY_INSPECTION', label: 'RTO / Fitness Inspection', category: 'INSPECTION' },
  { code: 'EMERGENCY_BREAKDOWN', label: 'Roadside Breakdown Recovery', category: 'EMERGENCY' },
];

export default function Maintenance() {
  const { success, error } = useToast();

  const [activeTab, setActiveTab] = useState('dashboard'); // dashboard, logs, preventive, breakdowns, inventory
  const [analytics, setAnalytics] = useState(null);
  const [analyticsFilters, setAnalyticsFilters] = useState({ start: '', end: '', vehicle_id: '', category: '' });
  const [logs, setLogs] = useState([]);
  const [vehicles, setVehicles] = useState([]);
  const [serviceTypes, setServiceTypes] = useState(FALLBACK_SERVICE_TYPES);
  const [schedules, setSchedules] = useState([]);
  const [breakdowns, setBreakdowns] = useState([]);
  const [inventoryParts, setInventoryParts] = useState([]);
  const [movements, setMovements] = useState([]);
  const [lowStockOnly, setLowStockOnly] = useState(false);

  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState(null);

  // Filters
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('ALL');

  // Modals
  const [scheduleModalOpen, setScheduleModalOpen] = useState(false);
  const [detailsModalOpen, setDetailsModalOpen] = useState(false);
  const [selectedRecordId, setSelectedRecordId] = useState(null);

  // PM Rule Modal
  const [pmModalOpen, setPmModalOpen] = useState(false);
  const [pmForm, setPmForm] = useState({
    vehicle_id: '', title: '', service_type: 'PREVENTIVE_SERVICE', interval_km: '10000', interval_days: '90', reminder_km_before: '500', reminder_days_before: '7'
  });

  // Breakdown Modal
  const [brkModalOpen, setBrkModalOpen] = useState(false);
  const [brkForm, setBrkForm] = useState({
    vehicle_id: '', title: '', description: '', severity: 'HIGH', location_text: '', odometer: ''
  });
  const [brkAssignModal, setBrkAssignModal] = useState(null);
  const [brkMechanic, setBrkMechanic] = useState('');
  const [brkEstCost, setBrkEstCost] = useState('');

  // Inventory Modals
  const [skuModalOpen, setSkuModalOpen] = useState(false);
  const [skuForm, setSkuForm] = useState({
    sku: '', name: '', category: 'GENERAL', unit: 'PCS', current_stock: '0', reorder_level: '5', min_stock: '2', unit_cost: '0', supplier_name: '', warehouse_location: ''
  });
  const [stockOpModal, setStockOpModal] = useState(null);
  const [stockOpForm, setStockOpForm] = useState({ operation: 'PURCHASE', direction: 'ADD', quantity: '1', unit_cost: '', notes: '' });
  const [movementsOpen, setMovementsOpen] = useState(false);

  // Schedule Service Form
  const [vehicleId, setVehicleId] = useState('');
  const [serviceType, setServiceType] = useState('PREVENTIVE_SERVICE');
  const [priority, setPriority] = useState('MEDIUM');
  const [statusVal, setStatusVal] = useState('SCHEDULED');
  const [odometer, setOdometer] = useState('');
  const [cost, setCost] = useState('');
  const [otherCost, setOtherCost] = useState('0');
  const [workshop, setWorkshop] = useState('');
  const [description, setDescription] = useState('');
  const [scheduleDate, setScheduleDate] = useState(() => new Date().toISOString().split('T')[0]);
  const [submitting, setSubmitting] = useState(false);

  const loadMaintenanceData = async () => {
    setLoading(true);
    setErr(null);
    try {
      const aParams = {};
      const startIso = toSafeIsoDate(analyticsFilters.start, false);
      const endIso = toSafeIsoDate(analyticsFilters.end, true);
      if (startIso) aParams.start_date = startIso;
      if (endIso) aParams.end_date = endIso;
      if (analyticsFilters.vehicle_id) aParams.vehicle_id = Number(analyticsFilters.vehicle_id);
      if (analyticsFilters.category) aParams.category = analyticsFilters.category;

      const [lData, vData, analData, invData, schedData, brkData, stData] = await Promise.all([
        getMaintenanceLogs({ search, status: statusFilter }),
        getVehicles().catch(() => []),
        getMaintenanceAnalytics(aParams).catch(() => null),
        getSparePartsInventory({ low_stock_only: lowStockOnly, search }).catch(() => []),
        getMaintenanceSchedules().catch(() => []),
        getBreakdownTickets().catch(() => []),
        getServiceTypes().catch(() => FALLBACK_SERVICE_TYPES),
      ]);
      setLogs(lData);
      setVehicles(vData);
      setAnalytics(analData);
      setInventoryParts(invData);
      setSchedules(schedData);
      setBreakdowns(brkData);
      if (stData?.length) setServiceTypes(stData);
    } catch (e) {
      setErr(e);
      error('Load Error', 'Failed to retrieve maintenance records.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadMaintenanceData();
  }, [search, statusFilter, lowStockOnly, analyticsFilters]);

  useOwnerWebSocket((msg) => {
    if (msg?.type && (msg.type.includes('maintenance') || msg.type.includes('breakdown') || msg.type.includes('spare_part'))) {
      loadMaintenanceData();
    }
  });

  const {
    page, pageSize, totalPages, startIndex, currentData: paginatedLogs, goToPage, setPageSize,
  } = usePagination(logs, 10);

  const handleScheduleSubmit = async (e) => {
    e.preventDefault();
    if (!vehicleId || !workshop.trim() || !description.trim()) {
      error('Validation', 'Vehicle, workshop, and description are required.');
      return;
    }
    setSubmitting(true);
    try {
      const stMeta = serviceTypes.find(s => s.code === serviceType);
      await scheduleMaintenance({
        vehicle_id: Number(vehicleId),
        service_type: serviceType,
        category: stMeta?.category || 'PREVENTIVE',
        priority,
        status: statusVal,
        odometer: odometer ? Number(odometer) : null,
        cost: cost ? Number(cost) : null,
        other_cost: otherCost ? Number(otherCost) : 0,
        workshop: workshop.trim(),
        description: description.trim(),
        scheduled_date: scheduleDate ? new Date(scheduleDate).toISOString() : new Date().toISOString(),
        completed_date: statusVal === 'COMPLETED' ? new Date().toISOString() : null,
      });
      success('Service Scheduled', 'Work order created in database.');
      setScheduleModalOpen(false);
      setVehicleId(''); setOdometer(''); setCost(''); setOtherCost('0'); setWorkshop(''); setDescription('');
      await loadMaintenanceData();
    } catch (e) {
      error('Error', e.message || 'Failed to create work order.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleQuickComplete = async (record) => {
    try {
      await completeMaintenance(record.id, { odometer: record.odometer });
      success('Completed', `${record.business_id} completed & expense synced.`);
      await loadMaintenanceData();
    } catch (e) {
      error('Error', e.message || 'Could not complete work order.');
    }
  };

  const handleEvaluateDue = async () => {
    try {
      const res = await evaluateMaintenanceDue();
      success('Preventive Scan Complete', `Evaluated ${res.evaluated} vehicles (${res.overdue} overdue, ${res.due_soon} due soon).`);
      await loadMaintenanceData();
    } catch (e) {
      error('Error', 'Preventive evaluation failed.');
    }
  };

  const handleCreatePmRule = async (e) => {
    e.preventDefault();
    if (!pmForm.vehicle_id || !pmForm.title.trim()) return;
    try {
      await createMaintenanceSchedule({
        vehicle_id: Number(pmForm.vehicle_id),
        title: pmForm.title.trim(),
        service_type: pmForm.service_type,
        interval_km: pmForm.interval_km ? Number(pmForm.interval_km) : null,
        interval_days: pmForm.interval_days ? Number(pmForm.interval_days) : null,
        reminder_km_before: Number(pmForm.reminder_km_before || 500),
        reminder_days_before: Number(pmForm.reminder_days_before || 7),
      });
      setPmModalOpen(false);
      success('Rule Created', 'Preventive schedule rule saved.');
      await loadMaintenanceData();
    } catch (e) {
      error('Error', e.message || 'Failed to save PM rule.');
    }
  };

  const handleCreateBreakdown = async (e) => {
    e.preventDefault();
    if (!brkForm.vehicle_id || !brkForm.title.trim() || !brkForm.description.trim()) return;
    try {
      await createBreakdownTicket({
        vehicle_id: Number(brkForm.vehicle_id),
        title: brkForm.title.trim(),
        description: brkForm.description.trim(),
        severity: brkForm.severity,
        location_text: brkForm.location_text || null,
        odometer: brkForm.odometer ? Number(brkForm.odometer) : null,
      });
      setBrkModalOpen(false);
      setBrkForm({ vehicle_id: '', title: '', description: '', severity: 'HIGH', location_text: '', odometer: '' });
      success('Ticket Logged', 'Breakdown ticket recorded and alerts sent.');
      await loadMaintenanceData();
    } catch (e) {
      error('Error', e.message || 'Failed to log breakdown.');
    }
  };

  const handleAssignBreakdown = async () => {
    if (!brkAssignModal) return;
    try {
      await updateBreakdownTicket(brkAssignModal.id, {
        status: 'ASSIGNED',
        assigned_mechanic: brkMechanic || 'Fleet Recovery Workshop',
        estimated_cost: brkEstCost ? Number(brkEstCost) : null,
        create_maintenance_record: true,
      });
      setBrkAssignModal(null);
      setBrkMechanic(''); setBrkEstCost('');
      success('Job Created', 'Breakdown assigned & Maintenance Work Order spawned.');
      await loadMaintenanceData();
    } catch (e) {
      error('Error', e.message || 'Failed to convert breakdown.');
    }
  };

  const handleCreateSku = async (e) => {
    e.preventDefault();
    if (!skuForm.sku.trim() || !skuForm.name.trim()) return;
    try {
      await createSparePart({
        ...skuForm,
        current_stock: Number(skuForm.current_stock || 0),
        reorder_level: Number(skuForm.reorder_level || 5),
        min_stock: Number(skuForm.min_stock || 2),
        unit_cost: Number(skuForm.unit_cost || 0),
      });
      setSkuModalOpen(false);
      setSkuForm({ sku: '', name: '', category: 'GENERAL', unit: 'PCS', current_stock: '0', reorder_level: '5', min_stock: '2', unit_cost: '0', supplier_name: '', warehouse_location: '' });
      success('SKU Added', 'Spare part created in inventory.');
      await loadMaintenanceData();
    } catch (e) {
      error('Error', e.message || 'Failed to create SKU.');
    }
  };

  const handleStockOperation = async (e) => {
    e.preventDefault();
    if (!stockOpModal) return;
    try {
      await adjustSparePartStock(stockOpModal.id, {
        operation: stockOpForm.operation,
        direction: stockOpForm.direction,
        quantity: Number(stockOpForm.quantity),
        unit_cost: stockOpForm.unit_cost ? Number(stockOpForm.unit_cost) : null,
        notes: stockOpForm.notes || null,
      });
      setStockOpModal(null);
      setStockOpForm({ operation: 'PURCHASE', direction: 'ADD', quantity: '1', unit_cost: '', notes: '' });
      success('Stock Updated', 'Inventory balance and audit ledger updated.');
      await loadMaintenanceData();
    } catch (e) {
      error('Stock Error', e.message || 'Operation failed.');
    }
  };

  const handleOpenMovements = async (partId = null) => {
    try {
      const rows = await getSparePartMovements(partId ? { spare_part_id: partId } : {});
      setMovements(rows);
      setMovementsOpen(true);
    } catch {
      error('Error', 'Could not load stock movement ledger.');
    }
  };

  const handleExportInventoryCsv = () => {
    const rawBase = (import.meta.env.VITE_API_URL || '/api').trim().replace(/\/+$/, '');
    const apiBase = rawBase && !rawBase.endsWith('/api') ? `${rawBase}/api` : (rawBase || '/api');
    fetch(`${apiBase}/v1/maintenance/inventory/export`, {
      credentials: 'include',
    })
      .then(r => r.blob())
      .then(blob => {
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = 'vahan_spare_parts_inventory.csv';
        a.click();
        URL.revokeObjectURL(url);
        success('Exported', 'Spare parts inventory CSV downloaded.');
      })
      .catch(() => error('Export Failed', 'Could not download inventory CSV.'));
  };

  const getStatusBadge = (st) => {
    const s = (st || '').toUpperCase();
    if (s === 'COMPLETED' || s === 'RESOLVED' || s === 'CLOSED' || s === 'HEALTHY') return <Badge variant="success">{s}</Badge>;
    if (s === 'SCHEDULED' || s === 'CONFIRMED' || s === 'IN_PROGRESS' || s === 'STARTED' || s === 'ASSIGNED') return <Badge variant="info">{s}</Badge>;
    if (s === 'DUE_SOON' || s === 'LOW_STOCK' || s === 'ON_HOLD' || s === 'ACKNOWLEDGED') return <Badge variant="warning">{s}</Badge>;
    if (s === 'CANCELLED' || s === 'OVERDUE' || s === 'OUT_OF_STOCK' || s === 'CRITICAL' || s === 'REPORTED') return <Badge variant="danger">{s}</Badge>;
    return <Badge variant="neutral">{s}</Badge>;
  };

  const logsColumns = [
    {
      header: 'Ticket ID',
      accessor: 'business_id',
      cell: (row) => <span className="font-semibold text-content">{row.business_id}</span>,
    },
    {
      header: 'Vehicle',
      accessor: 'truck_plate',
      cell: (row) => <span className="font-medium text-content">{row.truck_plate}</span>,
    },
    {
      header: 'Service Type',
      accessor: 'service_type',
      cell: (row) => (
        <div>
          <span className="text-xs font-semibold text-content">{(row.service_type || row.category || '').replace(/_/g, ' ')}</span>
          <span className="block text-[11px] text-content-secondary">{row.priority || 'MEDIUM'} Priority</span>
        </div>
      ),
    },
    { header: 'Workshop', accessor: 'workshop', cell: (row) => <span className="text-sm text-content-secondary">{row.workshop || '—'}</span> },
    { header: 'Odometer', accessor: 'odometer', cell: (row) => <span className="text-sm">{row.odometer ? `${Number(row.odometer).toLocaleString()} km` : '—'}</span> },
    {
      header: 'Total Cost',
      accessor: 'cost',
      cell: (row) => <span className="font-semibold text-content">₹{Number(row.cost || 0).toLocaleString('en-IN')}</span>,
    },
    { header: 'Status', accessor: 'status', cell: (row) => getStatusBadge(row.status) },
    {
      header: 'Actions',
      accessor: 'actions',
      cell: (row) => (
        <div className="flex items-center gap-1" onClick={(e) => e.stopPropagation()}>
          <Button variant="ghost" size="sm" icon={<Eye className="h-4 w-4 text-brand-600" />} onClick={() => { setSelectedRecordId(row.id); setDetailsModalOpen(true); }} title="Manage Job" />
          {row.status !== 'COMPLETED' && row.status !== 'CANCELLED' && (
            <Button variant="ghost" size="sm" icon={<CheckCircle className="h-4 w-4 text-emerald-600" />} onClick={() => handleQuickComplete(row)} title="Quick Complete" />
          )}
        </div>
      ),
    },
  ];

  const vehicleOptions = vehicles.map(v => ({
    value: v.id,
    label: `${v.license_plate || v.registration_number} (${v.make || ''} ${v.model || ''})`,
  }));

  return (
    <div className="space-y-6 pb-12 font-v2">
      <FleetSubNav />
      {/* Page Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-[#1C1F22]">Fleet Maintenance &amp; Workshop Operations</h1>
          <p className="text-sm text-content-secondary mt-0.5">
            Live preventive schedules, work orders, breakdown recovery, spare parts inventory & expense sync.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" icon={<RefreshCw className="h-4 w-4" />} onClick={loadMaintenanceData}>Refresh</Button>
          <Button variant="primary" icon={<Plus className="h-4 w-4" />} onClick={() => setScheduleModalOpen(true)}>
            Schedule Maintenance
          </Button>
        </div>
      </div>

      {/* Navigation Tabs (Unified PageTabs) */}
      <PageTabs
        ariaLabel="Maintenance tabs"
        items={[
          { key: 'dashboard', label: 'Analytics Dashboard', icon: Activity },
          { key: 'logs', label: `Service Logs (${logs.length})`, icon: FileText },
          { key: 'preventive', label: `Preventive Engine (${schedules.length})`, icon: Calendar },
          { key: 'breakdowns', label: `Breakdown Tickets (${breakdowns.filter(b => b.status !== 'CLOSED' && b.status !== 'RESOLVED').length})`, icon: ShieldAlert },
          { key: 'inventory', label: `Spare Parts (${inventoryParts.length} SKUs)`, icon: Package },
        ]}
        activeKey={activeTab}
        onChange={setActiveTab}
      />

      {err && !loading && <ErrorState onRetry={loadMaintenanceData} />}

      {/* TAB 1: DASHBOARD */}
      {activeTab === 'dashboard' && (
        <div className="space-y-6">
          <Card className="p-4">
            <div className="grid grid-cols-1 md:grid-cols-4 gap-3 items-end">
              <Input label="From Date" type="date" value={analyticsFilters.start} onChange={e => setAnalyticsFilters(f => ({ ...f, start: e.target.value }))} />
              <Input label="To Date" type="date" value={analyticsFilters.end} onChange={e => setAnalyticsFilters(f => ({ ...f, end: e.target.value }))} />
              <Select
                label="Filter Vehicle"
                value={analyticsFilters.vehicle_id}
                onChange={e => setAnalyticsFilters(f => ({ ...f, vehicle_id: e.target.value }))}
                options={[{ value: '', label: 'All Vehicles' }, ...vehicleOptions]}
              />
              <Select
                label="Category"
                value={analyticsFilters.category}
                onChange={e => setAnalyticsFilters(f => ({ ...f, category: e.target.value }))}
                options={[
                  { value: '', label: 'All Categories' },
                  { value: 'PREVENTIVE', label: 'Preventive' },
                  { value: 'CORRECTIVE', label: 'Corrective' },
                  { value: 'EMERGENCY', label: 'Emergency' },
                  { value: 'INSPECTION', label: 'Inspection' },
                ]}
              />
            </div>
          </Card>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <Card className="p-5">
              <p className="text-xs font-semibold text-content-secondary uppercase">Total Completed Spend</p>
              <p className="text-2xl font-bold text-content mt-2">₹{Number(analytics?.total_spend || 0).toLocaleString('en-IN')}</p>
              <p className="text-xs text-content-secondary mt-1">{analytics?.completed_count || 0} completed • Avg ₹{Number(analytics?.avg_cost_per_service || 0).toLocaleString('en-IN')}</p>
            </Card>
            <Card className="p-5">
              <p className="text-xs font-medium text-zinc-500">Preventive vs Corrective</p>
              <p className="text-xl font-bold text-zinc-900 font-tabular-mono mt-2">PM: ₹{Number(analytics?.preventive_spend || 0).toLocaleString('en-IN')}</p>
              <p className="text-xs text-amber-700 font-medium font-tabular-mono mt-1">Corrective: ₹{Number(analytics?.corrective_spend || 0).toLocaleString('en-IN')}</p>
            </Card>
            <Card className="p-5">
              <p className="text-xs font-semibold text-content-secondary uppercase">PM Alerts & Breakdowns</p>
              <p className="text-2xl font-bold text-red-600 mt-2">{(analytics?.overdue_count || 0) + (analytics?.open_breakdowns_count || 0)}</p>
              <p className="text-xs text-content-secondary mt-1">{analytics?.overdue_count || 0} Overdue PM • {analytics?.open_breakdowns_count || 0} Open Breakdowns</p>
            </Card>
            <Card className="p-5">
              <p className="text-xs font-semibold text-content-secondary uppercase">Spare Parts Inventory</p>
              <p className="text-2xl font-bold text-content mt-2">₹{Number(analytics?.inventory_valuation || 0).toLocaleString('en-IN')}</p>
              <p className="text-xs text-amber-700 font-medium mt-1">{analytics?.total_skus_count || 0} SKUs • {analytics?.low_stock_parts_count || 0} Low Stock</p>
            </Card>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            <Card className="p-5 lg:col-span-2">
              <CardHeader className="pb-2">
                <CardTitle>Monthly Maintenance Cost Trend</CardTitle>
              </CardHeader>
              <div className="h-72">
                {analytics?.monthly_trend?.length > 0 ? (
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={analytics.monthly_trend}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="month" fontSize={12} />
                      <YAxis fontSize={12} />
                      <Tooltip formatter={(val) => `₹${Number(val).toLocaleString('en-IN')}`} />
                      <Legend />
                      <Bar dataKey="preventive_spend" name="Preventive" fill="#18181b" radius={[4, 4, 0, 0]} />
                      <Bar dataKey="corrective_spend" name="Corrective / Emergency" fill="#a1a1aa" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                ) : (
                  <div className="h-full flex items-center justify-center text-sm text-content-secondary">
                    No completed service records in the selected date range yet.
                  </div>
                )}
              </div>
            </Card>

            <Card className="p-5">
              <CardHeader className="pb-2">
                <CardTitle>Spend by Category</CardTitle>
              </CardHeader>
              <div className="h-72">
                {analytics?.category_breakdown?.length > 0 ? (
                  <ResponsiveContainer width="100%" height="100%">
                    <PieChart>
                      <Pie data={analytics.category_breakdown} dataKey="total_spend" nameKey="category" cx="50%" cy="50%" outerRadius={80} label>
                        {analytics.category_breakdown.map((_, idx) => (
                          <Cell key={idx} fill={PIE_COLORS[idx % PIE_COLORS.length]} />
                        ))}
                      </Pie>
                      <Tooltip formatter={(val) => `₹${Number(val).toLocaleString('en-IN')}`} />
                      <Legend />
                    </PieChart>
                  </ResponsiveContainer>
                ) : (
                  <div className="h-full flex items-center justify-center text-sm text-content-secondary">No category spend data yet.</div>
                )}
              </div>
            </Card>
          </div>
        </div>
      )}

      {/* TAB 2: SERVICE LOGS */}
      {activeTab === 'logs' && (
        <Card padding={false}>
          <div className="p-4 border-b border-border flex flex-wrap gap-3 items-center justify-between">
            <SearchBox value={search} onChange={setSearch} placeholder="Search ticket ID, workshop, invoice..." className="max-w-sm" />
            <div className="flex flex-wrap gap-2">
              {['ALL', 'DRAFT', 'SCHEDULED', 'IN_PROGRESS', 'ON_HOLD', 'COMPLETED', 'CANCELLED'].map(st => (
                <button
                  key={st}
                  onClick={() => setStatusFilter(st)}
                  className={cn(
                    'px-3 py-1 rounded-[6px] text-xs font-medium border transition-colors',
                    statusFilter === st ? 'bg-zinc-900 text-white border-zinc-900' : 'bg-white text-zinc-600 border-zinc-200 hover:bg-zinc-100'
                  )}
                >
                  {st.replace('_', ' ')}
                </button>
              ))}
            </div>
          </div>

          {loading ? (
            <div className="p-6"><SkeletonTable rows={5} cols={7} /></div>
          ) : logs.length === 0 ? (
            <EmptyState
              icon={<Wrench className="h-8 w-8" />}
              title="No maintenance logs found"
              description="Schedule a service order or switch filters to see work orders."
              action={<Button onClick={() => setScheduleModalOpen(true)}>Schedule Maintenance</Button>}
            />
          ) : (
            <>
              <Table columns={logsColumns} data={paginatedLogs} onRowClick={(row) => { setSelectedRecordId(row.id); setDetailsModalOpen(true); }} />
              <div className="p-4 border-t border-border">
                <Pagination page={page} totalPages={totalPages} total={logs.length} startIndex={startIndex} pageSize={pageSize} onPageChange={goToPage} onPageSizeChange={setPageSize} />
              </div>
            </>
          )}
        </Card>
      )}

      {/* TAB 3: PREVENTIVE MAINTENANCE */}
      {activeTab === 'preventive' && (
        <div className="space-y-4">
          <div className="flex justify-between items-center">
            <p className="text-sm text-content-secondary">Configure recurring kilometer or calendar service intervals per vehicle.</p>
            <div className="flex gap-2">
              <Button variant="outline" size="sm" icon={<RefreshCw className="h-4 w-4" />} onClick={handleEvaluateDue}>Evaluate Fleet Due Status</Button>
              <Button variant="primary" size="sm" icon={<Plus className="h-4 w-4" />} onClick={() => setPmModalOpen(true)}>Add PM Schedule</Button>
            </div>
          </div>

          <Card padding={false}>
            {schedules.length === 0 ? (
              <EmptyState icon={<Calendar className="h-8 w-8" />} title="No Preventive Rules Configured" description="Add kilometer or day-based maintenance schedules for vehicles." />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm text-left">
                  <thead className="bg-background border-b border-border text-xs uppercase text-content-secondary">
                    <tr>
                      <th className="px-4 py-3">Vehicle</th>
                      <th className="px-4 py-3">Rule / Title</th>
                      <th className="px-4 py-3">Interval</th>
                      <th className="px-4 py-3">Next Due</th>
                      <th className="px-4 py-3">Status</th>
                      <th className="px-4 py-3 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {schedules.map(s => (
                      <tr key={s.id}>
                        <td className="px-4 py-3 font-semibold">{s.vehicle_plate || `Vehicle #${s.vehicle_id}`}</td>
                        <td className="px-4 py-3">{s.title} <span className="block text-xs text-content-secondary">{s.service_type}</span></td>
                        <td className="px-4 py-3 text-xs">{s.interval_km ? `${s.interval_km} km` : ''} {s.interval_days ? `/ ${s.interval_days} days` : ''}</td>
                        <td className="px-4 py-3 text-xs">
                          {s.next_due_odometer ? `${Number(s.next_due_odometer).toLocaleString()} km` : '—'}
                          <span className="block text-content-secondary">{s.next_due_date ? new Date(s.next_due_date).toLocaleDateString() : ''}</span>
                        </td>
                        <td className="px-4 py-3">{getStatusBadge(s.due_status)}</td>
                        <td className="px-4 py-3 text-right">
                          <Button variant="ghost" size="sm" onClick={async () => { await deleteMaintenanceSchedule(s.id); loadMaintenanceData(); }}>Remove</Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>
      )}

      {/* TAB 4: BREAKDOWN TICKETS */}
      {activeTab === 'breakdowns' && (
        <div className="space-y-4">
          <div className="flex justify-between items-center">
            <p className="text-sm text-content-secondary">Roadside breakdown incidents reported by Drivers or Operations team.</p>
            <Button variant="primary" size="sm" icon={<Plus className="h-4 w-4" />} onClick={() => setBrkModalOpen(true)}>Report Breakdown</Button>
          </div>
          <Card padding={false}>
            {breakdowns.length === 0 ? (
              <EmptyState icon={<ShieldAlert className="h-8 w-8" />} title="No Breakdown Tickets" description="All vehicles operating normally." />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm text-left">
                  <thead className="bg-background border-b border-border text-xs uppercase text-content-secondary">
                    <tr>
                      <th className="px-4 py-3">Ticket</th>
                      <th className="px-4 py-3">Vehicle & Driver</th>
                      <th className="px-4 py-3">Issue</th>
                      <th className="px-4 py-3">Severity</th>
                      <th className="px-4 py-3">Status</th>
                      <th className="px-4 py-3 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {breakdowns.map(b => (
                      <tr key={b.id}>
                        <td className="px-4 py-3 font-semibold">{b.business_id}</td>
                        <td className="px-4 py-3">{b.vehicle_plate || `Vehicle #${b.vehicle_id}`}<span className="block text-xs text-content-secondary">{b.driver_name || 'Operations'}</span></td>
                        <td className="px-4 py-3">{b.title}<span className="block text-xs text-content-secondary">{b.location_text || b.description}</span></td>
                        <td className="px-4 py-3">{getStatusBadge(b.severity)}</td>
                        <td className="px-4 py-3">{getStatusBadge(b.status)}</td>
                        <td className="px-4 py-3 text-right flex gap-1 justify-end">
                          {!b.maintenance_record_id && b.status !== 'CLOSED' && (
                            <Button size="sm" variant="outline" onClick={() => setBrkAssignModal(b)}>Assign & Create Job</Button>
                          )}
                          {b.status !== 'RESOLVED' && b.status !== 'CLOSED' && (
                            <Button size="sm" variant="success" onClick={async () => { await updateBreakdownTicket(b.id, { status: 'RESOLVED' }); loadMaintenanceData(); }}>Resolve</Button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>
      )}

      {/* TAB 5: SPARE PARTS INVENTORY */}
      {activeTab === 'inventory' && (
        <div className="space-y-4">
          <div className="flex flex-wrap justify-between items-center gap-3">
            <div className="flex items-center gap-3">
              <SearchBox value={search} onChange={setSearch} placeholder="Search SKU, part name, supplier..." className="w-64" />
              <label className="flex items-center gap-1.5 text-sm text-content font-medium">
                <input type="checkbox" checked={lowStockOnly} onChange={e => setLowStockOnly(e.target.checked)} className="h-4 w-4 accent-brand-600" />
                Low Stock Only
              </label>
            </div>
            <div className="flex flex-wrap gap-2">
              <Button variant="outline" size="sm" icon={<History className="h-4 w-4" />} onClick={() => handleOpenMovements(null)}>Stock Ledger</Button>
              <Button variant="outline" size="sm" icon={<Download className="h-4 w-4" />} onClick={handleExportInventoryCsv}>Export CSV</Button>
              <Button variant="primary" size="sm" icon={<Plus className="h-4 w-4" />} onClick={() => setSkuModalOpen(true)}>Add Spare Part SKU</Button>
            </div>
          </div>

          <Card padding={false}>
            {inventoryParts.length === 0 ? (
              <EmptyState icon={<Package className="h-8 w-8" />} title="No Spare Parts SKUs" description="Add spare parts or consumables to track workshop inventory and costs." />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm text-left">
                  <thead className="bg-background border-b border-border text-xs uppercase text-content-secondary">
                    <tr>
                      <th className="px-4 py-3">SKU</th>
                      <th className="px-4 py-3">Part Name</th>
                      <th className="px-4 py-3">Category</th>
                      <th className="px-4 py-3">In Stock</th>
                      <th className="px-4 py-3">Reorder Level</th>
                      <th className="px-4 py-3">Unit Cost</th>
                      <th className="px-4 py-3">Status</th>
                      <th className="px-4 py-3 text-right">Stock Ops</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {inventoryParts.map(p => (
                      <tr key={p.id}>
                        <td className="px-4 py-3 font-mono font-semibold text-xs">{p.sku}</td>
                        <td className="px-4 py-3 font-medium">{p.name}<span className="block text-xs text-content-secondary">{p.supplier_name || p.warehouse_location || ''}</span></td>
                        <td className="px-4 py-3 text-xs">{p.category}</td>
                        <td className="px-4 py-3 font-bold">{p.current_stock} {p.unit}</td>
                        <td className="px-4 py-3 text-content-secondary">{p.reorder_level} {p.unit}</td>
                        <td className="px-4 py-3">₹{Number(p.unit_cost || 0).toLocaleString('en-IN')}</td>
                        <td className="px-4 py-3">{getStatusBadge(p.stock_status)}</td>
                        <td className="px-4 py-3 text-right flex gap-1 justify-end">
                          <Button size="sm" variant="outline" icon={<ArrowUpDown className="h-3.5 w-3.5" />} onClick={() => { setStockOpModal(p); setStockOpForm({ operation: 'PURCHASE', direction: 'ADD', quantity: '1', unit_cost: String(p.unit_cost || ''), notes: '' }); }}>Adjust / Issue</Button>
                          <Button size="sm" variant="ghost" icon={<History className="h-3.5 w-3.5" />} onClick={() => handleOpenMovements(p.id)} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>
      )}

      {/* SCHEDULE MAINTENANCE MODAL */}
      <Modal open={scheduleModalOpen} onClose={() => setScheduleModalOpen(false)} title="Schedule Maintenance Work Order" size="lg">
        <form onSubmit={handleScheduleSubmit} className="space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <Select label="Vehicle *" value={vehicleId} onChange={e => setVehicleId(e.target.value)} options={[{ value: '', label: 'Select Vehicle' }, ...vehicleOptions]} />
            <Select label="Service Type *" value={serviceType} onChange={e => setServiceType(e.target.value)} options={serviceTypes.map(s => ({ value: s.code, label: s.label }))} />
            <Select label="Priority" value={priority} onChange={e => setPriority(e.target.value)} options={[{ value: 'LOW', label: 'Low' }, { value: 'MEDIUM', label: 'Medium' }, { value: 'HIGH', label: 'High' }, { value: 'CRITICAL', label: 'Critical' }]} />
            <Select label="Initial Status" value={statusVal} onChange={e => setStatusVal(e.target.value)} options={[{ value: 'DRAFT', label: 'Draft' }, { value: 'SCHEDULED', label: 'Scheduled' }, { value: 'CONFIRMED', label: 'Confirmed' }, { value: 'IN_PROGRESS', label: 'In Progress' }, { value: 'COMPLETED', label: 'Completed' }]} />
            <Input label="Workshop / Vendor Name *" value={workshop} onChange={e => setWorkshop(e.target.value)} placeholder="e.g., Ashok Leyland Service Hub" />
            <Input label="Scheduled Date *" type="date" value={scheduleDate} onChange={e => setScheduleDate(e.target.value)} />
            <Input label="Odometer Reading (km)" type="number" value={odometer} onChange={e => setOdometer(e.target.value)} />
            <Input label="Estimated / Other Cost (₹)" type="number" value={cost} onChange={e => setCost(e.target.value)} />
          </div>
          <Input label="Work Description *" value={description} onChange={e => setDescription(e.target.value)} placeholder="Describe repairs, parts needed, inspection notes..." />
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={() => setScheduleModalOpen(false)}>Cancel</Button>
            <Button type="submit" variant="primary" loading={submitting}>Create Work Order</Button>
          </div>
        </form>
      </Modal>

      {/* PREVENTIVE SCHEDULE MODAL */}
      <Modal open={pmModalOpen} onClose={() => setPmModalOpen(false)} title="Create Preventive Maintenance Schedule" size="md">
        <form onSubmit={handleCreatePmRule} className="space-y-4">
          <Select label="Vehicle *" value={pmForm.vehicle_id} onChange={e => setPmForm(f => ({ ...f, vehicle_id: e.target.value }))} options={[{ value: '', label: 'Select Vehicle' }, ...vehicleOptions]} />
          <Input label="Schedule Title *" value={pmForm.title} onChange={e => setPmForm(f => ({ ...f, title: e.target.value }))} placeholder="e.g., 10,000 KM Engine Oil & Filter PM" />
          <Select label="Service Type" value={pmForm.service_type} onChange={e => setPmForm(f => ({ ...f, service_type: e.target.value }))} options={serviceTypes.map(s => ({ value: s.code, label: s.label }))} />
          <div className="grid grid-cols-2 gap-3">
            <Input label="Interval (km)" type="number" value={pmForm.interval_km} onChange={e => setPmForm(f => ({ ...f, interval_km: e.target.value }))} />
            <Input label="Interval (days)" type="number" value={pmForm.interval_days} onChange={e => setPmForm(f => ({ ...f, interval_days: e.target.value }))} />
            <Input label="Alert Before (km)" type="number" value={pmForm.reminder_km_before} onChange={e => setPmForm(f => ({ ...f, reminder_km_before: e.target.value }))} />
            <Input label="Alert Before (days)" type="number" value={pmForm.reminder_days_before} onChange={e => setPmForm(f => ({ ...f, reminder_days_before: e.target.value }))} />
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setPmModalOpen(false)}>Cancel</Button>
            <Button type="submit" variant="primary">Save Schedule</Button>
          </div>
        </form>
      </Modal>

      {/* REPORT BREAKDOWN MODAL */}
      <Modal open={brkModalOpen} onClose={() => setBrkModalOpen(false)} title="Report Vehicle Breakdown Ticket" size="md">
        <form onSubmit={handleCreateBreakdown} className="space-y-4">
          <Select label="Vehicle *" value={brkForm.vehicle_id} onChange={e => setBrkForm(f => ({ ...f, vehicle_id: e.target.value }))} options={[{ value: '', label: 'Select Vehicle' }, ...vehicleOptions]} />
          <Input label="Incident Title *" value={brkForm.title} onChange={e => setBrkForm(f => ({ ...f, title: e.target.value }))} placeholder="e.g., Clutch plate failure on NH-48" />
          <Select label="Severity" value={brkForm.severity} onChange={e => setBrkForm(f => ({ ...f, severity: e.target.value }))} options={[{ value: 'CRITICAL', label: 'Critical' }, { value: 'HIGH', label: 'High' }, { value: 'MEDIUM', label: 'Medium' }, { value: 'LOW', label: 'Low' }]} />
          <Input label="Location" value={brkForm.location_text} onChange={e => setBrkForm(f => ({ ...f, location_text: e.target.value }))} placeholder="Highway KM / City landmark" />
          <Input label="Odometer (km)" type="number" value={brkForm.odometer} onChange={e => setBrkForm(f => ({ ...f, odometer: e.target.value }))} />
          <Input label="Detailed Description *" value={brkForm.description} onChange={e => setBrkForm(f => ({ ...f, description: e.target.value }))} />
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setBrkModalOpen(false)}>Cancel</Button>
            <Button type="submit" variant="primary">Submit Ticket</Button>
          </div>
        </form>
      </Modal>

      {/* ASSIGN BREAKDOWN TO JOB */}
      <Modal open={Boolean(brkAssignModal)} onClose={() => setBrkAssignModal(null)} title="Assign Mechanic & Spawn Work Order" size="sm">
        <div className="space-y-4">
          <Input label="Assigned Mechanic / Recovery Workshop" value={brkMechanic} onChange={e => setBrkMechanic(e.target.value)} placeholder="e.g., Mobile Van Team #2" />
          <Input label="Estimated Recovery Cost (₹)" type="number" value={brkEstCost} onChange={e => setBrkEstCost(e.target.value)} />
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setBrkAssignModal(null)}>Cancel</Button>
            <Button variant="primary" onClick={handleAssignBreakdown}>Assign & Create Work Order</Button>
          </div>
        </div>
      </Modal>

      {/* ADD SPARE PART SKU MODAL */}
      <Modal open={skuModalOpen} onClose={() => setSkuModalOpen(false)} title="Add Spare Part SKU" size="md">
        <form onSubmit={handleCreateSku} className="space-y-3">
          <div className="grid grid-cols-2 gap-3">
            <Input label="SKU Code *" value={skuForm.sku} onChange={e => setSkuForm(f => ({ ...f, sku: e.target.value }))} placeholder="e.g., BRK-PAD-01" />
            <Input label="Part Name *" value={skuForm.name} onChange={e => setSkuForm(f => ({ ...f, name: e.target.value }))} placeholder="Front Brake Pad Set" />
            <Select label="Category" value={skuForm.category} onChange={e => setSkuForm(f => ({ ...f, category: e.target.value }))} options={['GENERAL', 'ENGINE', 'BRAKES', 'TYRES', 'ELECTRICAL', 'FILTERS', 'LUBRICANTS', 'SUSPENSION', 'BODY'].map(c => ({ value: c, label: c }))} />
            <Select label="Unit" value={skuForm.unit} onChange={e => setSkuForm(f => ({ ...f, unit: e.target.value }))} options={['PCS', 'SETS', 'LITERS', 'KG', 'BOXES'].map(u => ({ value: u, label: u }))} />
            <Input label="Opening Stock" type="number" value={skuForm.current_stock} onChange={e => setSkuForm(f => ({ ...f, current_stock: e.target.value }))} />
            <Input label="Reorder Threshold" type="number" value={skuForm.reorder_level} onChange={e => setSkuForm(f => ({ ...f, reorder_level: e.target.value }))} />
            <Input label="Unit Cost (₹)" type="number" value={skuForm.unit_cost} onChange={e => setSkuForm(f => ({ ...f, unit_cost: e.target.value }))} />
            <Input label="Supplier / Vendor" value={skuForm.supplier_name} onChange={e => setSkuForm(f => ({ ...f, supplier_name: e.target.value }))} />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={() => setSkuModalOpen(false)}>Cancel</Button>
            <Button type="submit" variant="primary">Create SKU</Button>
          </div>
        </form>
      </Modal>

      {/* STOCK ADJUST / ISSUE / PURCHASE MODAL */}
      <Modal open={Boolean(stockOpModal)} onClose={() => setStockOpModal(null)} title={stockOpModal ? `Stock Adjustment: ${stockOpModal.name}` : ''} size="sm">
        <form onSubmit={handleStockOperation} className="space-y-3">
          <Select
            label="Operation"
            value={stockOpForm.operation}
            onChange={e => setStockOpForm(f => ({ ...f, operation: e.target.value }))}
            options={[
              { value: 'PURCHASE', label: 'Purchase / Stock In (+)' },
              { value: 'RECEIVE', label: 'Receive Shipment (+)' },
              { value: 'ISSUE', label: 'Issue to Workshop (-)' },
              { value: 'RETURN', label: 'Return Unused Part (+)' },
              { value: 'TRANSFER', label: 'Transfer Out (-)' },
              { value: 'ADJUSTMENT', label: 'Manual Audit Adjustment' },
            ]}
          />
          {stockOpForm.operation === 'ADJUSTMENT' && (
            <Select label="Direction" value={stockOpForm.direction} onChange={e => setStockOpForm(f => ({ ...f, direction: e.target.value }))} options={[{ value: 'ADD', label: 'Add (+)' }, { value: 'DEDUCT', label: 'Deduct (-)' }]} />
          )}
          <Input label="Quantity *" type="number" min="0.01" step="0.01" value={stockOpForm.quantity} onChange={e => setStockOpForm(f => ({ ...f, quantity: e.target.value }))} />
          <Input label="Unit Cost (₹)" type="number" value={stockOpForm.unit_cost} onChange={e => setStockOpForm(f => ({ ...f, unit_cost: e.target.value }))} />
          <Input label="Notes / Reference" value={stockOpForm.notes} onChange={e => setStockOpForm(f => ({ ...f, notes: e.target.value }))} />
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={() => setStockOpModal(null)}>Cancel</Button>
            <Button type="submit" variant="primary">Apply Stock Change</Button>
          </div>
        </form>
      </Modal>

      {/* INVENTORY MOVEMENT AUDIT MODAL */}
      <Modal open={movementsOpen} onClose={() => setMovementsOpen(false)} title="Spare Parts Stock Movement Audit" size="lg">
        <div className="max-h-96 overflow-y-auto">
          {movements.length === 0 ? (
            <p className="text-sm text-content-secondary py-6 text-center">No stock movements logged yet.</p>
          ) : (
            <table className="w-full text-xs text-left">
              <thead className="border-b border-border text-content-secondary">
                <tr>
                  <th className="py-2">Date</th>
                  <th className="py-2">SKU / Part</th>
                  <th className="py-2">Type</th>
                  <th className="py-2">Delta</th>
                  <th className="py-2">Balance</th>
                  <th className="py-2">Notes</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {movements.map(m => (
                  <tr key={m.id}>
                    <td className="py-2">{new Date(m.created_at).toLocaleString()}</td>
                    <td className="py-2 font-medium">{m.sku} - {m.spare_part_name}</td>
                    <td className="py-2">{m.movement_type}</td>
                    <td className={cn('py-2 font-bold', m.quantity_delta >= 0 ? 'text-emerald-600' : 'text-red-600')}>
                      {m.quantity_delta >= 0 ? `+${m.quantity_delta}` : m.quantity_delta}
                    </td>
                    <td className="py-2">{m.previous_stock} → {m.new_stock}</td>
                    <td className="py-2 text-content-secondary">{m.notes || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </Modal>

      {/* MAINTENANCE DETAILS MODAL */}
      <MaintenanceDetailsModal
        open={detailsModalOpen}
        onClose={() => setDetailsModalOpen(false)}
        recordId={selectedRecordId}
        inventoryParts={inventoryParts}
        onUpdated={loadMaintenanceData}
      />
    </div>
  );
}
