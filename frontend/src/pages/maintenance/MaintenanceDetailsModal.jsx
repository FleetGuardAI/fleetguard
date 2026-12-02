import React, { useState, useEffect } from 'react';
import { Modal } from '@/components/ui/Modal';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import { Input, Select } from '@/components/ui/Input';
import {
  CheckCircle, Plus, Trash2, FileText, Download, Wrench, Package, ClipboardList, Edit3
} from 'lucide-react';
import api from '@/api/client';
import { updateMaintenance, completeMaintenance } from '@/api/maintenanceApi';
import { uploadDocument } from '@/api/documentApi';
import { useToast } from '@/components/ui/Toast';
import { cn } from '@/utils/cn';

const STATUS_OPTIONS = [
  { value: 'DRAFT', label: 'Draft' },
  { value: 'SCHEDULED', label: 'Scheduled' },
  { value: 'CONFIRMED', label: 'Confirmed' },
  { value: 'IN_PROGRESS', label: 'In Progress' },
  { value: 'ON_HOLD', label: 'On Hold' },
  { value: 'COMPLETED', label: 'Completed' },
  { value: 'CANCELLED', label: 'Cancelled' },
];

export function MaintenanceDetailsModal({ open, onClose, recordId, inventoryParts = [], onUpdated }) {
  const { success, error } = useToast();
  const [record, setRecord] = useState(null);
  const [loading, setLoading] = useState(false);
  const [activeTab, setActiveTab] = useState('overview'); // overview, tasks, parts, labour, docs, complete

  // Edit Overview State
  const [editStatus, setEditStatus] = useState('SCHEDULED');
  const [editWorkshop, setEditWorkshop] = useState('');
  const [editOdometer, setEditOdometer] = useState('');
  const [editOtherCost, setEditOtherCost] = useState('0');
  const [editInvoiceNumber, setEditInvoiceNumber] = useState('');
  const [editNotes, setEditNotes] = useState('');

  // Task State
  const [taskDesc, setTaskDesc] = useState('');
  const [taskType, setTaskType] = useState('GENERAL_INSPECTION');

  // Part State
  const [selectedSkuId, setSelectedSkuId] = useState('');
  const [partName, setPartName] = useState('');
  const [partQuantity, setPartQuantity] = useState(1);
  const [partCost, setPartCost] = useState(0);

  // Labour State
  const [labourDesc, setLabourDesc] = useState('');
  const [labourHours, setLabourHours] = useState(1);
  const [labourRate, setLabourRate] = useState(0);

  // Invoice Document State
  const [file, setFile] = useState(null);
  const [docExpiry, setDocExpiry] = useState(() => {
    const d = new Date();
    d.setFullYear(d.getFullYear() + 1);
    return d.toISOString().split('T')[0];
  });

  // Complete Service State
  const [completeOdo, setCompleteOdo] = useState('');
  const [completeDowntime, setCompleteDowntime] = useState('');
  const [nextDueKm, setNextDueKm] = useState('');
  const [nextDueDate, setNextDueDate] = useState('');
  const [completeNotes, setCompleteNotes] = useState('');
  const [deductInv, setDeductInv] = useState(true);

  useEffect(() => {
    if (open && recordId) {
      setActiveTab('overview');
      loadRecord();
    }
  }, [open, recordId]);

  const loadRecord = async () => {
    setLoading(true);
    try {
      const res = await api.maintenance.get(recordId);
      setRecord(res);
      setEditStatus(res.status || 'SCHEDULED');
      setEditWorkshop(res.workshop || '');
      setEditOdometer(res.odometer ?? '');
      setEditOtherCost(res.other_cost ?? 0);
      setEditInvoiceNumber(res.invoice_number || '');
      setEditNotes(res.notes || '');
      setCompleteOdo(res.odometer ?? '');
      setCompleteDowntime(res.downtime_hours ?? '');
    } catch (e) {
      error('Error', 'Failed to load maintenance details');
    } finally {
      setLoading(false);
    }
  };

  const isEditable =
    record &&
    record.status !== 'CANCELLED' &&
    record.status !== 'COMPLETED';

  const handleSaveOverview = async () => {
    try {
      await updateMaintenance(recordId, {
        status: editStatus,
        workshop: editWorkshop || null,
        odometer: editOdometer !== '' ? Number(editOdometer) : null,
        other_cost: editOtherCost !== '' ? Number(editOtherCost) : 0,
        invoice_number: editInvoiceNumber || null,
        notes: editNotes || null,
      });
      await loadRecord();
      onUpdated?.();
      success('Saved', 'Maintenance ticket updated');
    } catch (e) {
      error('Error', e.message || 'Failed to update ticket');
    }
  };

  const handleAddTask = async () => {
    if (!taskDesc.trim()) return;
    try {
      await api.maintenance.addTask(recordId, {
        task_type: taskType,
        description: taskDesc.trim(),
        status: 'PENDING',
      });
      setTaskDesc('');
      await loadRecord();
      onUpdated?.();
      success('Task Added', 'Inspection / repair checklist item added.');
    } catch (e) {
      error('Error', e.message || 'Failed to add task');
    }
  };

  const handleToggleTask = async (task) => {
    const nextStatus = task.status === 'COMPLETED' ? 'PENDING' : 'COMPLETED';
    try {
      await api.maintenance.updateTask(recordId, task.id, { status: nextStatus });
      await loadRecord();
      onUpdated?.();
    } catch (e) {
      error('Error', 'Failed to update task');
    }
  };

  const handleRemoveTask = async (taskId) => {
    try {
      await api.maintenance.removeTask(recordId, taskId);
      await loadRecord();
      onUpdated?.();
    } catch (e) {
      error('Error', 'Failed to remove task');
    }
  };

  const handleSelectSku = (skuId) => {
    setSelectedSkuId(skuId);
    if (!skuId) return;
    const found = inventoryParts.find(p => String(p.id) === String(skuId));
    if (found) {
      setPartName(found.name);
      setPartCost(found.unit_cost || 0);
    }
  };

  const handleAddPart = async () => {
    if ((!selectedSkuId && !partName.trim()) || Number(partQuantity) <= 0 || Number(partCost) < 0) return;
    try {
      await api.maintenance.addPart(recordId, {
        spare_part_id: selectedSkuId ? Number(selectedSkuId) : null,
        name: partName.trim() || undefined,
        quantity: Number(partQuantity),
        unit_cost: Number(partCost),
        deduct_stock: Boolean(selectedSkuId),
      });
      setSelectedSkuId('');
      setPartName('');
      setPartQuantity(1);
      setPartCost(0);
      await loadRecord();
      onUpdated?.();
      success('Part Added', 'Part linked and maintenance cost updated.');
    } catch (e) {
      error('Error', e.message || 'Failed to add part');
    }
  };

  const handleRemovePart = async (partId) => {
    try {
      await api.maintenance.removePart(recordId, partId);
      await loadRecord();
      onUpdated?.();
    } catch (e) {
      error('Error', e.message || 'Failed to remove part');
    }
  };

  const handleAddLabour = async () => {
    if (!labourDesc.trim() || Number(labourHours) <= 0 || Number(labourRate) < 0) return;
    try {
      await api.maintenance.addLabour(recordId, {
        description: labourDesc.trim(),
        hours: Number(labourHours),
        hourly_rate: Number(labourRate),
      });
      setLabourDesc('');
      setLabourHours(1);
      setLabourRate(0);
      await loadRecord();
      onUpdated?.();
      success('Labour Added', 'Labour charge added and total updated.');
    } catch (e) {
      error('Error', e.message || 'Failed to add labour');
    }
  };

  const handleRemoveLabour = async (labourId) => {
    try {
      await api.maintenance.removeLabour(recordId, labourId);
      await loadRecord();
      onUpdated?.();
    } catch (e) {
      error('Error', e.message || 'Failed to remove labour');
    }
  };

  const handleUploadDocument = async () => {
    if (!file) return;
    if (!docExpiry) {
      error('Validation', 'Please provide an invoice retention/warranty expiry date.');
      return;
    }
    try {
      const docRes = await uploadDocument(file, {
        name: `Maintenance Invoice - ${record.business_id}`,
        category: 'OTHER',
        expiry_date: docExpiry,
        target_type: 'VEHICLE',
        target_id: record.vehicle_id ? String(record.vehicle_id) : undefined,
      });
      await api.maintenance.addDocument(recordId, { document_id: docRes.id });
      setFile(null);
      await loadRecord();
      onUpdated?.();
      success('Uploaded', 'Service invoice/document attached.');
    } catch (e) {
      error('Error', e.message || 'Failed to upload document');
    }
  };

  const handleCompleteService = async () => {
    try {
      await completeMaintenance(recordId, {
        odometer: completeOdo !== '' ? Number(completeOdo) : null,
        downtime_hours: completeDowntime !== '' ? Number(completeDowntime) : null,
        next_service_due_km: nextDueKm !== '' ? Number(nextDueKm) : null,
        next_service_due_date: nextDueDate ? new Date(nextDueDate).toISOString() : null,
        notes: completeNotes || null,
        deduct_inventory: deductInv,
      });
      await loadRecord();
      onUpdated?.();
      success('Service Completed', 'Odometer, inventory, schedules, and expense ledger updated!');
      onClose();
    } catch (e) {
      error('Completion Failed', e.message || 'Could not complete maintenance');
    }
  };

  if (!open) return null;

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={record ? `Work Order: ${record.business_id}` : 'Maintenance Ticket Details'}
      closable
      size="lg"
      footer={
        record && isEditable ? (
          <div className="flex gap-2 justify-end w-full">
            <Button variant="outline" onClick={onClose}>Close</Button>
            <Button
              variant="success"
              icon={<CheckCircle className="h-4 w-4" />}
              onClick={() => setActiveTab('complete')}
            >
              Complete Service
            </Button>
          </div>
        ) : (
          <Button variant="outline" onClick={onClose}>Close</Button>
        )
      }
    >
      {loading || !record ? (
        <div className="py-12 text-center text-sm text-content-secondary">Loading maintenance work order...</div>
      ) : (
        <div className="space-y-4 max-h-[72vh] overflow-y-auto pr-1">
          {/* Header summary */}
          <div className="flex flex-wrap justify-between items-center gap-2 border-b border-border pb-3">
            <div>
              <h4 className="font-bold text-content text-base">
                {record.vehicle_plate || 'Fleet Service'} — {(record.service_type || record.category || '').replace(/_/g, ' ')}
              </h4>
              <p className="text-xs text-content-secondary">
                Priority: {record.priority} • Workshop: {record.workshop || 'Not Specified'} • Total: ₹{Number(record.cost || 0).toLocaleString('en-IN')}
              </p>
            </div>
            <Badge variant={record.status === 'COMPLETED' ? 'success' : record.status === 'CANCELLED' ? 'danger' : 'warning'}>
              {record.status}
            </Badge>
          </div>

          {/* Sub-tabs */}
          <div className="flex flex-wrap gap-1 border-b border-border pb-2">
            {[
              { id: 'overview', label: 'Overview', icon: Edit3 },
              { id: 'tasks', label: `Tasks (${record.tasks?.length || 0})`, icon: ClipboardList },
              { id: 'parts', label: `Parts (${record.parts?.length || 0})`, icon: Package },
              { id: 'labour', label: `Labour (${record.labour?.length || 0})`, icon: Wrench },
              { id: 'docs', label: `Invoices (${record.documents?.length || 0})`, icon: FileText },
              ...(isEditable ? [{ id: 'complete', label: 'Complete Job', icon: CheckCircle }] : []),
            ].map(t => (
              <button
                key={t.id}
                type="button"
                onClick={() => setActiveTab(t.id)}
                className={cn(
                  'px-3 py-1.5 rounded-lg text-xs font-semibold flex items-center gap-1.5 transition-colors',
                  activeTab === t.id ? 'bg-brand-600 text-white' : 'bg-background text-content-secondary hover:text-content'
                )}
              >
                <t.icon className="h-3.5 w-3.5" />
                {t.label}
              </button>
            ))}
          </div>

          {activeTab === 'overview' && (
            <div className="space-y-4">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <Select label="Status" value={editStatus} onChange={e => setEditStatus(e.target.value)} options={STATUS_OPTIONS} />
                <Input label="Workshop / Vendor" value={editWorkshop} onChange={e => setEditWorkshop(e.target.value)} />
                <Input label="Odometer (km)" type="number" value={editOdometer} onChange={e => setEditOdometer(e.target.value)} />
                <Input label="Other Cost (₹)" type="number" value={editOtherCost} onChange={e => setEditOtherCost(e.target.value)} />
                <Input label="Invoice Number" value={editInvoiceNumber} onChange={e => setEditInvoiceNumber(e.target.value)} />
                <Input label="Notes" value={editNotes} onChange={e => setEditNotes(e.target.value)} />
              </div>

              <div className="bg-brand-50 p-4 rounded-lg text-sm space-y-1">
                <div className="flex justify-between"><span>Parts Cost</span><span className="font-semibold">₹{Number(record.parts_cost || 0).toLocaleString('en-IN')}</span></div>
                <div className="flex justify-between"><span>Labour Cost</span><span className="font-semibold">₹{Number(record.labour_cost || 0).toLocaleString('en-IN')}</span></div>
                <div className="flex justify-between"><span>Other Cost</span><span className="font-semibold">₹{Number(record.other_cost || 0).toLocaleString('en-IN')}</span></div>
                <div className="flex justify-between font-bold text-base pt-2 border-t border-brand-200">
                  <span>Grand Total</span>
                  <span>₹{Number(record.cost || 0).toLocaleString('en-IN')}</span>
                </div>
              </div>

              {isEditable && (
                <div className="flex justify-end">
                  <Button variant="primary" size="sm" onClick={handleSaveOverview}>Save Changes</Button>
                </div>
              )}
            </div>
          )}

          {activeTab === 'tasks' && (
            <div className="space-y-3">
              <ul className="space-y-2">
                {record.tasks?.length > 0 ? record.tasks.map(t => (
                  <li key={t.id} className="flex items-center justify-between p-2.5 rounded-lg border border-border bg-surface">
                    <div className="flex items-center gap-2.5">
                      <input
                        type="checkbox"
                        checked={t.status === 'COMPLETED'}
                        onChange={() => handleToggleTask(t)}
                        className="h-4 w-4 rounded accent-brand-600"
                      />
                      <div>
                        <p className={cn('text-sm font-medium', t.status === 'COMPLETED' && 'line-through text-content-secondary')}>
                          {t.description}
                        </p>
                        <span className="text-[11px] text-content-secondary">{t.task_type}</span>
                      </div>
                    </div>
                    <Button variant="ghost" size="sm" onClick={() => handleRemoveTask(t.id)} icon={<Trash2 className="h-4 w-4 text-red-500" />} />
                  </li>
                )) : (
                  <p className="text-sm text-content-secondary">No checklist tasks yet.</p>
                )}
              </ul>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-2 pt-2 border-t border-border">
                <Select
                  label="Task Type"
                  value={taskType}
                  onChange={e => setTaskType(e.target.value)}
                  options={[
                    { value: 'GENERAL_INSPECTION', label: 'General Inspection' },
                    { value: 'OIL_CHANGE', label: 'Oil Change' },
                    { value: 'BRAKE_INSPECTION', label: 'Brake Inspection' },
                    { value: 'TYRE_ROTATION', label: 'Tyre Rotation' },
                    { value: 'ENGINE_DIAGNOSTIC', label: 'Engine Diagnostic' },
                    { value: 'FILTER_REPLACEMENT', label: 'Filter Replacement' },
                    { value: 'OTHER', label: 'Other' },
                  ]}
                />
                <Input label="Description" value={taskDesc} onChange={e => setTaskDesc(e.target.value)} placeholder="e.g., Replace fuel filter" />
                <div className="flex items-end">
                  <Button variant="outline" size="sm" onClick={handleAddTask} icon={<Plus className="h-4 w-4" />}>Add Task</Button>
                </div>
              </div>
            </div>
          )}

          {activeTab === 'parts' && (
            <div className="space-y-3">
              <table className="w-full text-sm text-left">
                <thead>
                  <tr className="border-b border-border text-content-secondary">
                    <th className="py-2">Part</th>
                    <th className="py-2">Qty</th>
                    <th className="py-2">Unit Cost</th>
                    <th className="py-2">Total</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {record.parts?.map(p => (
                    <tr key={p.id} className="border-b border-border">
                      <td className="py-2">
                        {p.name}
                        {p.stock_deducted && <Badge variant="success" className="ml-2 text-[10px]">Stock Deducted</Badge>}
                      </td>
                      <td className="py-2">{p.quantity}</td>
                      <td className="py-2">₹{Number(p.unit_cost).toLocaleString()}</td>
                      <td className="py-2 font-bold">₹{Number(p.total_cost).toLocaleString()}</td>
                      <td className="py-2 text-right">
                        {isEditable && (
                          <Button variant="ghost" size="sm" onClick={() => handleRemovePart(p.id)} icon={<Trash2 className="h-4 w-4 text-red-500" />} />
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {isEditable && (
                <div className="grid grid-cols-1 md:grid-cols-5 gap-2 pt-2 border-t border-border items-end">
                  <Select
                    label="From Inventory (Optional)"
                    value={selectedSkuId}
                    onChange={e => handleSelectSku(e.target.value)}
                    options={[
                      { value: '', label: 'Custom / Ad-hoc Part' },
                      ...inventoryParts.map(p => ({ value: p.id, label: `${p.sku} - ${p.name} (${p.current_stock} ${p.unit})` })),
                    ]}
                  />
                  <Input label="Part Name" value={partName} onChange={e => setPartName(e.target.value)} />
                  <Input label="Qty" type="number" min="1" value={partQuantity} onChange={e => setPartQuantity(e.target.value)} />
                  <Input label="Unit Cost (₹)" type="number" min="0" value={partCost} onChange={e => setPartCost(e.target.value)} />
                  <Button onClick={handleAddPart} variant="outline" size="sm" icon={<Plus className="h-4 w-4" />}>Add Part</Button>
                </div>
              )}
            </div>
          )}

          {activeTab === 'labour' && (
            <div className="space-y-3">
              <table className="w-full text-sm text-left">
                <thead>
                  <tr className="border-b border-border text-content-secondary">
                    <th className="py-2">Description</th>
                    <th className="py-2">Hours</th>
                    <th className="py-2">Rate/hr</th>
                    <th className="py-2">Total</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {record.labour?.map(l => (
                    <tr key={l.id} className="border-b border-border">
                      <td className="py-2">{l.description}</td>
                      <td className="py-2">{l.hours}</td>
                      <td className="py-2">₹{Number(l.hourly_rate).toLocaleString()}</td>
                      <td className="py-2 font-bold">₹{Number(l.total_cost).toLocaleString()}</td>
                      <td className="py-2 text-right">
                        {isEditable && (
                          <Button variant="ghost" size="sm" onClick={() => handleRemoveLabour(l.id)} icon={<Trash2 className="h-4 w-4 text-red-500" />} />
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {isEditable && (
                <div className="grid grid-cols-1 md:grid-cols-4 gap-2 pt-2 border-t border-border items-end">
                  <Input label="Description" value={labourDesc} onChange={e => setLabourDesc(e.target.value)} />
                  <Input label="Hours" type="number" min="0.5" step="0.5" value={labourHours} onChange={e => setLabourHours(e.target.value)} />
                  <Input label="Rate (₹/hr)" type="number" min="0" value={labourRate} onChange={e => setLabourRate(e.target.value)} />
                  <Button onClick={handleAddLabour} variant="outline" size="sm" icon={<Plus className="h-4 w-4" />}>Add Labour</Button>
                </div>
              )}
            </div>
          )}

          {activeTab === 'docs' && (
            <div className="space-y-3">
              {record.documents?.length > 0 ? (
                <ul className="space-y-2">
                  {record.documents.map(d => (
                    <li key={d.id} className="flex items-center justify-between p-2.5 bg-background rounded border border-border">
                      <span className="text-sm font-medium">{d.document_name || d.document_id}</span>
                      {d.signed_url && (
                        <a href={d.signed_url} target="_blank" rel="noreferrer">
                          <Button variant="ghost" size="sm" icon={<Download className="h-4 w-4" />}>Open</Button>
                        </a>
                      )}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-sm text-content-secondary">No invoices or receipts attached yet.</p>
              )}
              <div className="grid grid-cols-1 md:grid-cols-3 gap-2 pt-2 border-t border-border items-end">
                <div>
                  <label className="block text-xs font-semibold text-content-secondary mb-1">Invoice File</label>
                  <input type="file" onChange={e => setFile(e.target.files?.[0] || null)} className="text-xs w-full" />
                </div>
                <Input label="Warranty / Retention Expiry *" type="date" value={docExpiry} onChange={e => setDocExpiry(e.target.value)} />
                <Button onClick={handleUploadDocument} variant="outline" size="sm" disabled={!file}>Attach Invoice</Button>
              </div>
            </div>
          )}

          {activeTab === 'complete' && isEditable && (
            <div className="space-y-4 bg-emerald-50/50 border border-emerald-200 rounded-xl p-4">
              <h5 className="font-bold text-emerald-900">Finalize & Complete Maintenance Work Order</h5>
              <p className="text-xs text-emerald-800">
                Completing this work order updates the vehicle service odometer, recalculates next preventive due dates, deducts linked spare parts stock, and creates a pending Expense claim.
              </p>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <Input label="Final Odometer (km)" type="number" value={completeOdo} onChange={e => setCompleteOdo(e.target.value)} />
                <Input label="Downtime Hours" type="number" step="0.5" value={completeDowntime} onChange={e => setCompleteDowntime(e.target.value)} />
                <Input label="Next Service Due Odometer (km)" type="number" value={nextDueKm} onChange={e => setNextDueKm(e.target.value)} />
                <Input label="Next Service Due Date" type="date" value={nextDueDate} onChange={e => setNextDueDate(e.target.value)} />
              </div>
              <Input label="Completion Remarks" value={completeNotes} onChange={e => setCompleteNotes(e.target.value)} placeholder="Summary of repairs performed..." />
              <label className="flex items-center gap-2 text-sm text-content">
                <input type="checkbox" checked={deductInv} onChange={e => setDeductInv(e.target.checked)} className="h-4 w-4 accent-emerald-600" />
                Automatically deduct unissued linked spare parts from inventory
              </label>
              <div className="flex justify-end">
                <Button variant="success" onClick={handleCompleteService} icon={<CheckCircle className="h-4 w-4" />}>
                  Confirm & Complete Service
                </Button>
              </div>
            </div>
          )}
        </div>
      )}
    </Modal>
  );
}
