import { useEffect, useState, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Search,
  RefreshCw,
  Building2,
  Eye,
  X,
  CheckCircle2,
  AlertTriangle,
  FileSpreadsheet,
} from 'lucide-react';
import { useAuth } from '../AuthContext';
import { adminSaasApi, getApiErrorMessage, type PlanRequestItem } from '../api';

const STATUS_BADGES: Record<string, string> = {
  PENDING: 'bg-amber-50 text-amber-700 border-amber-200',
  UNDER_REVIEW: 'bg-blue-50 text-blue-700 border-blue-200',
  APPROVED: 'bg-teal-50 text-teal-700 border-teal-200',
  REJECTED: 'bg-red-50 text-red-700 border-red-200',
  PROVISIONED: 'bg-emerald-50 text-emerald-700 border-emerald-200',
};

const SHEET_BADGES: Record<string, string> = {
  SYNCED: 'bg-emerald-50 text-emerald-700',
  FAILED: 'bg-red-50 text-red-700',
  PENDING: 'bg-amber-50 text-amber-700',
  DISABLED: 'bg-slate-100 text-slate-600',
};

function formatInr(v: number) {
  return new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 }).format(v || 0);
}

export default function PlanRequests() {
  const navigate = useNavigate();
  const { isSuperAdmin } = useAuth();
  const [items, setItems] = useState<PlanRequestItem[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const [search, setSearch] = useState('');
  const [planFilter, setPlanFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [sortBy, setSortBy] = useState('created_at');
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('desc');

  const [selected, setSelected] = useState<PlanRequestItem | null>(null);
  const [editStatus, setEditStatus] = useState('PENDING');
  const [editNotes, setEditNotes] = useState('');
  const [saving, setSaving] = useState(false);
  const [syncingId, setSyncingId] = useState<string | null>(null);
  const [actionMsg, setActionMsg] = useState('');

  const fetchRequests = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const params: Record<string, string> = { sort_by: sortBy, sort_dir: sortDir };
      if (search.trim()) params.q = search.trim();
      if (planFilter) params.plan_code = planFilter;
      if (statusFilter) params.status = statusFilter;
      const res = await adminSaasApi.getPlanRequests(params);
      setItems(res.data.items || []);
      setTotal(res.data.total || 0);
    } catch (err) {
      setError(getApiErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [search, planFilter, statusFilter, sortBy, sortDir]);

  useEffect(() => {
    fetchRequests();
  }, [fetchRequests]);

  const openDetail = (row: PlanRequestItem) => {
    setSelected(row);
    setEditStatus(row.request_status);
    setEditNotes(row.admin_notes || '');
    setActionMsg('');
  };

  const handleUpdateStatus = async () => {
    if (!selected || saving) return;
    setSaving(true);
    setActionMsg('');
    try {
      const res = await adminSaasApi.updatePlanRequestStatus(selected.request_id, {
        request_status: editStatus,
        admin_notes: editNotes,
      });
      setSelected(res.data);
      setActionMsg('Status updated and synchronized.');
      await fetchRequests();
    } catch (err) {
      setActionMsg(getApiErrorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  const handleRetrySheetSync = async (reqId: string) => {
    if (syncingId) return;
    setSyncingId(reqId);
    try {
      const res = await adminSaasApi.syncPlanRequestToSheet(reqId);
      if (selected?.request_id === reqId) {
        setSelected(res.data);
      }
      await fetchRequests();
    } catch (err) {
      setError(getApiErrorMessage(err));
    } finally {
      setSyncingId(null);
    }
  };

  const goProvision = (reqId: string) => {
    navigate(`/companies?fromRequest=${encodeURIComponent(reqId)}`);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight">Plan Requests</h1>
          <p className="mt-1 text-sm text-slate-500">
            Review customer subscription requests, synchronize with Google Sheets, and provision new companies.
          </p>
        </div>
        <button
          onClick={fetchRequests}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw size={15} />
          Refresh ({total})
        </button>
      </div>

      {/* Filters */}
      <div className="grid grid-cols-1 gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm md:grid-cols-5">
        <div className="relative md:col-span-2">
          <Search size={16} className="absolute left-3 top-2.5 text-slate-400" />
          <input
            type="text"
            placeholder="Search request ID, company, contact, email, city..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full rounded-lg border border-slate-200 pl-9 pr-3 py-2 text-sm focus:border-emerald-500 focus:outline-none"
          />
        </div>
        <select
          value={planFilter}
          onChange={(e) => setPlanFilter(e.target.value)}
          className="rounded-lg border border-slate-200 px-3 py-2 text-sm focus:border-emerald-500 focus:outline-none"
        >
          <option value="">All Plans</option>
          <option value="STARTER">Starter (₹299)</option>
          <option value="GROWTH">Growth (₹599)</option>
          <option value="PRO">Pro (₹899)</option>
        </select>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded-lg border border-slate-200 px-3 py-2 text-sm focus:border-emerald-500 focus:outline-none"
        >
          <option value="">All Statuses</option>
          <option value="PENDING">PENDING</option>
          <option value="UNDER_REVIEW">UNDER REVIEW</option>
          <option value="APPROVED">APPROVED</option>
          <option value="REJECTED">REJECTED</option>
          <option value="PROVISIONED">PROVISIONED</option>
        </select>
        <div className="flex gap-2">
          <select
            value={`${sortBy}:${sortDir}`}
            onChange={(e) => {
              const [col, dir] = e.target.value.split(':');
              setSortBy(col);
              setSortDir((dir as 'asc' | 'desc') || 'desc');
            }}
            className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm focus:border-emerald-500 focus:outline-none"
          >
            <option value="created_at:desc">Newest First</option>
            <option value="created_at:asc">Oldest First</option>
            <option value="estimated_monthly_amount:desc">Highest Revenue</option>
            <option value="requested_vehicle_quantity:desc">Most Vehicles</option>
            <option value="company_name:asc">Company A–Z</option>
          </select>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-700">{error}</div>
      )}

      {/* Table */}
      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
        {loading ? (
          <div className="flex h-48 items-center justify-center">
            <div className="h-8 w-8 animate-spin rounded-full border-b-2 border-emerald-600" />
          </div>
        ) : items.length === 0 ? (
          <div className="p-12 text-center text-sm text-slate-500">
            No subscription requests match your filters.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs font-semibold uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3">Company / Request</th>
                  <th className="px-4 py-3">Contact</th>
                  <th className="px-4 py-3">Plan &amp; Vehicles</th>
                  <th className="px-4 py-3">Est. Monthly</th>
                  <th className="px-4 py-3">Status &amp; Sheet</th>
                  <th className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {items.map((r) => (
                  <tr key={r.request_id} className="hover:bg-slate-50/70">
                    <td className="px-4 py-3.5">
                      <div className="font-semibold text-slate-900">{r.company_name}</div>
                      <div className="text-xs text-slate-500">
                        {r.city}, {r.state} &bull; <span className="font-mono">{r.request_id}</span>
                      </div>
                      <div className="text-[11px] text-slate-400">
                        {new Date(r.created_at).toLocaleString()}
                      </div>
                    </td>
                    <td className="px-4 py-3.5">
                      <div className="font-medium text-slate-800">{r.contact_person_name}</div>
                      <div className="text-xs text-slate-500">{r.email}</div>
                      <div className="text-xs text-slate-500">{r.phone_number}</div>
                    </td>
                    <td className="px-4 py-3.5">
                      <span className="inline-block rounded-md bg-slate-100 px-2 py-0.5 text-xs font-bold text-slate-800">
                        {r.plan_code}
                      </span>
                      <div className="mt-1 text-xs text-slate-600">
                        {r.requested_vehicle_quantity} trucks &times; ₹{formatInr(r.price_per_truck)}
                      </div>
                    </td>
                    <td className="px-4 py-3.5">
                      <div className="font-bold text-slate-900">₹{formatInr(r.estimated_monthly_amount)}/mo</div>
                      <div className="text-[11px] text-slate-500">
                        Total w/ GST: ₹{formatInr(r.estimated_total_with_gst)}
                      </div>
                    </td>
                    <td className="px-4 py-3.5 space-y-1">
                      <div>
                        <span
                          className={`inline-block rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${
                            STATUS_BADGES[r.request_status] || 'bg-slate-100 text-slate-700'
                          }`}
                        >
                          {r.request_status.replace('_', ' ')}
                        </span>
                      </div>
                      <div className="flex items-center gap-1.5">
                        <span
                          className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                            SHEET_BADGES[r.google_sheet_sync_status] || 'bg-slate-100 text-slate-600'
                          }`}
                        >
                          <FileSpreadsheet size={11} />
                          Sheet: {r.google_sheet_sync_status}
                        </span>
                        {r.google_sheet_sync_status !== 'SYNCED' && (
                          <button
                            type="button"
                            onClick={() => handleRetrySheetSync(r.request_id)}
                            disabled={syncingId === r.request_id}
                            className="text-[11px] font-semibold text-emerald-700 hover:underline disabled:opacity-50"
                          >
                            {syncingId === r.request_id ? 'Syncing...' : 'Retry'}
                          </button>
                        )}
                      </div>
                    </td>
                    <td className="px-4 py-3.5 text-right">
                      <div className="inline-flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => openDetail(r)}
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100"
                        >
                          <Eye size={13} />
                          Inspect
                        </button>
                        {isSuperAdmin && !r.created_company_id && r.request_status !== 'PROVISIONED' && r.request_status !== 'REJECTED' ? (
                          <button
                            type="button"
                            onClick={() => goProvision(r.request_id)}
                            className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
                          >
                            <Building2 size={13} />
                            Create Company
                          </button>
                        ) : r.created_company_id ? (
                          <span className="text-xs font-semibold text-emerald-700">
                            Co #{r.created_company_id}
                          </span>
                        ) : null}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Request Detail Modal */}
      {selected && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs">
          <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-start justify-between border-b border-slate-100 pb-4">
              <div>
                <span className="font-mono text-xs font-bold text-emerald-700">{selected.request_id}</span>
                <h2 className="mt-0.5 text-xl font-bold text-slate-900">{selected.company_name}</h2>
              </div>
              <button onClick={() => setSelected(null)} className="rounded-lg p-1 text-slate-400 hover:bg-slate-100">
                <X size={20} />
              </button>
            </div>

            <div className="mt-5 grid grid-cols-2 gap-4 text-sm">
              <div>
                <div className="text-xs text-slate-500">Contact Person</div>
                <div className="font-semibold text-slate-900">{selected.contact_person_name}</div>
              </div>
              <div>
                <div className="text-xs text-slate-500">Email / Phone</div>
                <div className="font-medium text-slate-800">{selected.email}</div>
                <div className="text-xs text-slate-600">{selected.phone_number}</div>
              </div>
              <div>
                <div className="text-xs text-slate-500">Location</div>
                <div className="font-medium text-slate-800">
                  {selected.city}, {selected.state}, {selected.country}
                </div>
              </div>
              <div>
                <div className="text-xs text-slate-500">Requested Plan &amp; Fleet</div>
                <div className="font-semibold text-slate-900">
                  {selected.plan_name || selected.plan_code} &bull; {selected.requested_vehicle_quantity} trucks
                </div>
                <div className="text-xs text-emerald-700">
                  ₹{formatInr(selected.estimated_monthly_amount)}/mo (+ ₹{formatInr(selected.estimated_gst_amount)} GST)
                </div>
              </div>
            </div>

            {selected.additional_requirements && (
              <div className="mt-4 rounded-xl bg-slate-50 p-3 text-xs text-slate-700">
                <span className="font-semibold text-slate-900">Requirements: </span>
                {selected.additional_requirements}
              </div>
            )}

            {/* Google Sheet diagnostics */}
            <div className="mt-4 rounded-xl border border-slate-200 p-3.5 text-xs">
              <div className="flex items-center justify-between">
                <span className="font-semibold text-slate-800">
                  Google Sheets Sync: {selected.google_sheet_sync_status}
                  {selected.google_sheet_row_number ? ` (Row #${selected.google_sheet_row_number})` : ''}
                </span>
                <button
                  type="button"
                  onClick={() => handleRetrySheetSync(selected.request_id)}
                  className="font-semibold text-emerald-700 hover:underline"
                >
                  Sync Now
                </button>
              </div>
              {selected.google_sheet_last_error && (
                <div className="mt-1 flex items-center gap-1 text-red-600">
                  <AlertTriangle size={13} />
                  <span>{selected.google_sheet_last_error}</span>
                </div>
              )}
            </div>

            {/* Review Status Controls */}
            <div className="mt-5 space-y-3 border-t border-slate-100 pt-4">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-700">Request Status</label>
                  <select
                    value={editStatus}
                    disabled={Boolean(selected.created_company_id)}
                    onChange={(e) => setEditStatus(e.target.value)}
                    className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm disabled:bg-slate-50"
                  >
                    <option value="PENDING">PENDING</option>
                    <option value="UNDER_REVIEW">UNDER REVIEW</option>
                    <option value="APPROVED">APPROVED</option>
                    <option value="REJECTED">REJECTED</option>
                    {selected.created_company_id && <option value="PROVISIONED">PROVISIONED</option>}
                  </select>
                </div>
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">Admin Notes</label>
                <textarea
                  rows={2}
                  value={editNotes}
                  onChange={(e) => setEditNotes(e.target.value)}
                  placeholder="Internal review comments synced to Google Sheets..."
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
                />
              </div>
              {actionMsg && (
                <div className="flex items-center gap-1.5 text-xs font-medium text-emerald-700">
                  <CheckCircle2 size={14} />
                  <span>{actionMsg}</span>
                </div>
              )}
            </div>

            <div className="mt-6 flex flex-wrap items-center justify-between gap-3">
              {isSuperAdmin && !selected.created_company_id && selected.request_status !== 'PROVISIONED' ? (
                <button
                  type="button"
                  onClick={() => goProvision(selected.request_id)}
                  className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700"
                >
                  <Building2 size={16} />
                  Create Company From Request
                </button>
              ) : selected.created_company_id ? (
                <div className="text-xs font-semibold text-emerald-700">
                  Provisioned as Company #{selected.created_company_id}
                </div>
              ) : (
                <div className="text-xs text-slate-400">
                  Company creation requires Super Admin privileges.
                </div>
              )}

              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => setSelected(null)}
                  className="rounded-lg border border-slate-200 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
                >
                  Close
                </button>
                <button
                  type="button"
                  onClick={handleUpdateStatus}
                  disabled={saving || Boolean(selected.created_company_id)}
                  className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
                >
                  {saving ? 'Saving...' : 'Save Status'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
