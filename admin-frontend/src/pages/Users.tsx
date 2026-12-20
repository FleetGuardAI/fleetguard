import { useCallback, useEffect, useState } from 'react';
import {
  Building2,
  CheckCircle2,
  Copy,
  Edit3,
  KeyRound,
  Mail,
  Plus,
  RefreshCw,
  Search,
  Send,
  ShieldCheck,
  UserCheck,
  UserX,
  X,
} from 'lucide-react';
import {
  adminSaasApi,
  adminUsersApi,
  getApiErrorMessage,
  type AdminPortalUserRecord,
  type AdminUsersSummary,
} from '../api';
import { useAuth } from '../AuthContext';

const PAGE_SIZE = 20;

export default function Users() {
  const { user: currentAdmin } = useAuth();
  const [tab, setTab] = useState<'portal' | 'tenants'>('portal');

  // Portal Users State
  const [portalUsers, setPortalUsers] = useState<AdminPortalUserRecord[]>([]);
  const [summary, setSummary] = useState<AdminUsersSummary | null>(null);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const [search, setSearch] = useState('');
  const [roleFilter, setRoleFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [sortBy, setSortBy] = useState('created_at');
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('desc');

  // Tenant Company Admins State
  const [companyAdmins, setCompanyAdmins] = useState<any[]>([]);
  const [tenantLoading, setTenantLoading] = useState(false);

  // Add User Modal
  const [addOpen, setAddOpen] = useState(false);
  const [addForm, setAddForm] = useState({
    full_name: '',
    email: '',
    phone: '',
    role: 'EMPLOYEE' as 'SUPER_ADMIN' | 'EMPLOYEE',
    notes: '',
  });
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState('');
  const [inviteOutcome, setInviteOutcome] = useState<any>(null);

  // Edit User Modal
  const [editTarget, setEditTarget] = useState<AdminPortalUserRecord | null>(null);
  const [editForm, setEditForm] = useState({
    full_name: '',
    phone: '',
    role: 'EMPLOYEE' as 'SUPER_ADMIN' | 'EMPLOYEE',
    is_active: true,
    notes: '',
  });
  const [savingEdit, setSavingEdit] = useState(false);
  const [editError, setEditError] = useState('');

  // Action link banner (Resend Invite / Password Reset)
  const [actionBanner, setActionBanner] = useState<{
    title: string;
    url: string;
    deliveryStatus: string;
    deliveryError?: string | null;
  } | null>(null);

  const fetchPortalUsers = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const params: Record<string, string | number> = {
        limit: PAGE_SIZE,
        offset: page * PAGE_SIZE,
        sort_by: sortBy,
        sort_dir: sortDir,
      };
      if (search.trim()) params.q = search.trim();
      if (roleFilter) params.role = roleFilter;
      if (statusFilter) params.status = statusFilter;

      const res = await adminUsersApi.list(params);
      setPortalUsers(res.data.items || []);
      setTotal(res.data.total || 0);
      setSummary(res.data.summary || null);
    } catch (err) {
      setError(getApiErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [page, sortBy, sortDir, search, roleFilter, statusFilter]);

  useEffect(() => {
    void fetchPortalUsers();
  }, [fetchPortalUsers]);

  const fetchCompanyAdmins = useCallback(async () => {
    setTenantLoading(true);
    try {
      const res = await adminSaasApi.getUsersDirectory();
      setCompanyAdmins(res.data.company_admins || []);
    } catch (err) {
      setError(getApiErrorMessage(err));
    } finally {
      setTenantLoading(false);
    }
  }, []);

  useEffect(() => {
    if (tab === 'tenants' && companyAdmins.length === 0) {
      void fetchCompanyAdmins();
    }
  }, [tab, companyAdmins.length, fetchCompanyAdmins]);

  const handleCreateUser = async (e: React.FormEvent) => {
    e.preventDefault();
    if (creating) return;
    setCreating(true);
    setCreateError('');
    try {
      const res = await adminUsersApi.create({
        full_name: addForm.full_name.trim(),
        email: addForm.email.trim().toLowerCase(),
        phone: addForm.phone.trim() || null,
        role: addForm.role,
        notes: addForm.notes.trim() || null,
      });
      setInviteOutcome(res.data);
      await fetchPortalUsers();
    } catch (err) {
      setCreateError(getApiErrorMessage(err));
    } finally {
      setCreating(false);
    }
  };

  const openEditModal = (u: AdminPortalUserRecord) => {
    setEditTarget(u);
    setEditForm({
      full_name: u.full_name,
      phone: u.phone || '',
      role: u.role,
      is_active: u.is_active,
      notes: u.notes || '',
    });
    setEditError('');
  };

  const handleSaveEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editTarget || savingEdit) return;
    setSavingEdit(true);
    setEditError('');
    try {
      const payload: any = {
        full_name: editForm.full_name.trim(),
        phone: editForm.phone.trim() || null,
        notes: editForm.notes.trim() || null,
      };
      if (editTarget.id !== currentAdmin?.id) {
        payload.role = editForm.role;
        if (editTarget.account_status !== 'PENDING_ACTIVATION') {
          payload.is_active = editForm.is_active;
        }
      }
      await adminUsersApi.update(editTarget.id, payload);
      setEditTarget(null);
      await fetchPortalUsers();
    } catch (err) {
      setEditError(getApiErrorMessage(err));
    } finally {
      setSavingEdit(false);
    }
  };

  const handleResendInvite = async (u: AdminPortalUserRecord) => {
    try {
      const res = await adminUsersApi.resendInvite(u.id);
      setActionBanner({
        title: `Activation Link Issued for ${u.email}`,
        url: res.data.activation_url,
        deliveryStatus: res.data.delivery_status,
        deliveryError: res.data.delivery_error,
      });
      await fetchPortalUsers();
    } catch (err) {
      setError(getApiErrorMessage(err));
    }
  };

  const handlePasswordReset = async (u: AdminPortalUserRecord) => {
    try {
      const res = await adminUsersApi.initiatePasswordReset(u.id);
      setActionBanner({
        title: `Password Reset Link Issued for ${u.email}`,
        url: res.data.reset_url,
        deliveryStatus: res.data.delivery_status,
        deliveryError: res.data.delivery_error,
      });
    } catch (err) {
      setError(getApiErrorMessage(err));
    }
  };

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">Administrative User Management</h1>
          <p className="mt-1 text-sm text-slate-500">
            Manage Super Admin &amp; Employee accounts, secure invitation links, and tenant administrator directories.
          </p>
        </div>

        <div className="flex items-center gap-2.5">
          <button
            type="button"
            onClick={() => (tab === 'portal' ? fetchPortalUsers() : fetchCompanyAdmins())}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw size={14} />
            Refresh
          </button>
          <button
            type="button"
            onClick={() => {
              setAddForm({ full_name: '', email: '', phone: '', role: 'EMPLOYEE', notes: '' });
              setCreateError('');
              setInviteOutcome(null);
              setAddOpen(true);
            }}
            className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-4 py-2 text-sm font-semibold text-white shadow-xs hover:bg-emerald-700"
          >
            <Plus size={16} />
            Add New User
          </button>
        </div>
      </div>

      {/* KPI Strip */}
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-5">
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs">
          <div className="text-xs font-semibold uppercase text-slate-500">Total Admin Users</div>
          <div className="mt-1 text-2xl font-bold text-slate-900">{summary?.total ?? 0}</div>
        </div>
        <div className="rounded-2xl border border-emerald-200 bg-white p-4 shadow-xs">
          <div className="text-xs font-semibold uppercase text-slate-500">Active</div>
          <div className="mt-1 text-2xl font-bold text-emerald-700">{summary?.active ?? 0}</div>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs">
          <div className="text-xs font-semibold uppercase text-slate-500">Inactive / Pending</div>
          <div className="mt-1 text-2xl font-bold text-amber-600">{summary?.inactive ?? 0}</div>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs">
          <div className="text-xs font-semibold uppercase text-slate-500">Super Admins</div>
          <div className="mt-1 text-2xl font-bold text-slate-900">{summary?.super_admin_count ?? 0}</div>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs">
          <div className="text-xs font-semibold uppercase text-slate-500">Employees</div>
          <div className="mt-1 text-2xl font-bold text-slate-900">{summary?.employee_count ?? 0}</div>
        </div>
      </div>

      {actionBanner && (
        <div className="rounded-2xl border border-emerald-200 bg-emerald-50/90 p-4 text-sm space-y-2">
          <div className="flex items-start justify-between gap-2">
            <div className="font-bold text-emerald-900">{actionBanner.title}</div>
            <button onClick={() => setActionBanner(null)} className="text-emerald-700 hover:text-emerald-900">
              <X size={16} />
            </button>
          </div>
          <div className="text-xs text-emerald-900">
            Delivery status:{' '}
            <span className="font-bold">
              {actionBanner.deliveryStatus === 'SENT' ? 'Email Sent via SMTP' : 'Pending Manual Sharing (SMTP Not Configured)'}
            </span>
            {actionBanner.deliveryError && ` — ${actionBanner.deliveryError}`}
          </div>
          <div className="flex items-center gap-2">
            <input
              readOnly
              value={actionBanner.url}
              className="w-full rounded-lg border border-emerald-200 bg-white px-3 py-1.5 font-mono text-xs text-slate-800"
            />
            <button
              type="button"
              onClick={() => navigator.clipboard?.writeText(actionBanner.url)}
              className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
            >
              <Copy size={13} /> Copy
            </button>
          </div>
        </div>
      )}

      {error && <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">{error}</div>}

      {/* Tabs */}
      <div className="flex gap-2 border-b border-slate-200">
        <button
          type="button"
          onClick={() => setTab('portal')}
          className={`inline-flex items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-semibold transition ${
            tab === 'portal'
              ? 'border-emerald-600 text-emerald-700'
              : 'border-transparent text-slate-500 hover:text-slate-800'
          }`}
        >
          <ShieldCheck size={16} />
          Portal Team ({summary?.total ?? portalUsers.length})
        </button>
        <button
          type="button"
          onClick={() => setTab('tenants')}
          className={`inline-flex items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-semibold transition ${
            tab === 'tenants'
              ? 'border-emerald-600 text-emerald-700'
              : 'border-transparent text-slate-500 hover:text-slate-800'
          }`}
        >
          <Building2 size={16} />
          Tenant Company Admins
        </button>
      </div>

      {tab === 'portal' ? (
        <div className="space-y-4">
          {/* Search & Filter Bar */}
          <div className="grid grid-cols-1 gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs md:grid-cols-5">
            <div className="relative md:col-span-2">
              <Search size={15} className="absolute left-3 top-2.5 text-slate-400" />
              <input
                type="text"
                placeholder="Search name, email, or phone..."
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value);
                  setPage(0);
                }}
                className="w-full rounded-xl border border-slate-200 pl-9 pr-3 py-2 text-sm focus:border-emerald-500 focus:outline-none"
              />
            </div>
            <select
              aria-label="Filter by role"
              value={roleFilter}
              onChange={(e) => {
                setRoleFilter(e.target.value);
                setPage(0);
              }}
              className="rounded-xl border border-slate-200 px-3 py-2 text-sm"
            >
              <option value="">All Roles</option>
              <option value="SUPER_ADMIN">SUPER_ADMIN</option>
              <option value="EMPLOYEE">EMPLOYEE</option>
            </select>
            <select
              aria-label="Filter by status"
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setPage(0);
              }}
              className="rounded-xl border border-slate-200 px-3 py-2 text-sm"
            >
              <option value="">All Statuses</option>
              <option value="ACTIVE">ACTIVE</option>
              <option value="PENDING_ACTIVATION">PENDING ACTIVATION</option>
              <option value="INACTIVE">INACTIVE</option>
            </select>
            <select
              aria-label="Sort users"
              value={`${sortBy}:${sortDir}`}
              onChange={(e) => {
                const [by, dir] = e.target.value.split(':');
                setSortBy(by);
                setSortDir(dir as 'asc' | 'desc');
              }}
              className="rounded-xl border border-slate-200 px-3 py-2 text-sm"
            >
              <option value="created_at:desc">Newest First</option>
              <option value="created_at:asc">Oldest First</option>
              <option value="full_name:asc">Name (A-Z)</option>
              <option value="last_login:desc">Recent Login</option>
            </select>
          </div>

          <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs">
            {loading ? (
              <div className="flex h-48 items-center justify-center">
                <div className="h-8 w-8 animate-spin rounded-full border-b-2 border-emerald-600" />
              </div>
            ) : portalUsers.length === 0 ? (
              <div className="py-12 text-center text-sm text-slate-500">
                No administrative users match your current filters.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="border-b border-slate-200 bg-slate-50 text-xs font-semibold uppercase text-slate-500">
                    <tr>
                      <th className="px-4 py-3">Administrator</th>
                      <th className="px-4 py-3">Role</th>
                      <th className="px-4 py-3">Account Status</th>
                      <th className="px-4 py-3">Created</th>
                      <th className="px-4 py-3">Last Login</th>
                      <th className="px-4 py-3 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {portalUsers.map((u) => (
                      <tr key={u.id} className="hover:bg-slate-50/70">
                        <td className="px-4 py-3.5">
                          <div className="font-semibold text-slate-900">
                            {u.full_name}
                            {u.id === currentAdmin?.id && (
                              <span className="ml-2 rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-bold text-emerald-800">
                                YOU
                              </span>
                            )}
                          </div>
                          <div className="text-xs text-slate-500">
                            {u.email}
                            {u.phone ? ` • ${u.phone}` : ''}
                          </div>
                        </td>
                        <td className="px-4 py-3.5">
                          <span
                            className={`rounded-md px-2 py-0.5 text-xs font-bold ${
                              u.role === 'SUPER_ADMIN'
                                ? 'bg-emerald-50 text-emerald-800 border border-emerald-200'
                                : 'bg-slate-100 text-slate-700'
                            }`}
                          >
                            {u.role}
                          </span>
                        </td>
                        <td className="px-4 py-3.5">
                          <span
                            className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                              u.account_status === 'PENDING_ACTIVATION'
                                ? 'bg-amber-50 text-amber-700'
                                : u.is_active
                                  ? 'bg-emerald-50 text-emerald-700'
                                  : 'bg-red-50 text-red-700'
                            }`}
                          >
                            {u.account_status === 'PENDING_ACTIVATION'
                              ? 'PENDING INVITE'
                              : u.is_active
                                ? 'ACTIVE'
                                : 'INACTIVE'}
                          </span>
                        </td>
                        <td className="px-4 py-3.5 text-xs text-slate-500">
                          <div>{new Date(u.created_at).toLocaleDateString()}</div>
                          <div className="text-[11px] text-slate-400">by {u.created_by_name || 'System'}</div>
                        </td>
                        <td className="px-4 py-3.5 text-xs text-slate-500">
                          {u.last_login ? new Date(u.last_login).toLocaleString() : 'Never'}
                        </td>
                        <td className="px-4 py-3.5">
                          <div className="flex items-center justify-end gap-1.5">
                            <button
                              type="button"
                              onClick={() => openEditModal(u)}
                              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                              title="Edit profile or role"
                            >
                              <Edit3 size={12} /> Edit
                            </button>
                            {u.account_status === 'PENDING_ACTIVATION' ? (
                              <button
                                type="button"
                                onClick={() => handleResendInvite(u)}
                                className="inline-flex items-center gap-1 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1 text-xs font-semibold text-amber-800 hover:bg-amber-100"
                              >
                                <Send size={12} /> Invite Link
                              </button>
                            ) : (
                              <button
                                type="button"
                                onClick={() => handlePasswordReset(u)}
                                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                                title="Initiate password reset"
                              >
                                <KeyRound size={12} /> Reset
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {/* Pagination */}
            {total > PAGE_SIZE && (
              <div className="flex items-center justify-between border-t border-slate-100 px-4 py-3 text-xs text-slate-600">
                <span>
                  Showing {page * PAGE_SIZE + 1}–{Math.min((page + 1) * PAGE_SIZE, total)} of {total}
                </span>
                <div className="flex gap-2">
                  <button
                    type="button"
                    disabled={page === 0}
                    onClick={() => setPage((p) => Math.max(0, p - 1))}
                    className="rounded-lg border border-slate-200 px-3 py-1 font-semibold disabled:opacity-40"
                  >
                    Previous
                  </button>
                  <button
                    type="button"
                    disabled={page + 1 >= totalPages}
                    onClick={() => setPage((p) => p + 1)}
                    className="rounded-lg border border-slate-200 px-3 py-1 font-semibold disabled:opacity-40"
                  >
                    Next
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      ) : (
        <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs">
          {tenantLoading ? (
            <div className="flex h-48 items-center justify-center">
              <div className="h-8 w-8 animate-spin rounded-full border-b-2 border-emerald-600" />
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-slate-200 bg-slate-50 text-xs font-semibold uppercase text-slate-500">
                  <tr>
                    <th className="px-4 py-3">Company</th>
                    <th className="px-4 py-3">Admin Name</th>
                    <th className="px-4 py-3">Contact</th>
                    <th className="px-4 py-3">Role</th>
                    <th className="px-4 py-3">Account Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {companyAdmins.map((u) => (
                    <tr key={u.id}>
                      <td className="px-4 py-3 font-medium text-slate-900">
                        #{u.company_id} &mdash; {u.company_name}
                      </td>
                      <td className="px-4 py-3 font-semibold text-slate-800">{u.full_name}</td>
                      <td className="px-4 py-3 text-xs text-slate-600">
                        <div>{u.email || '—'}</div>
                        <div>{u.mobile_number}</div>
                      </td>
                      <td className="px-4 py-3 text-xs font-semibold text-slate-700">{u.role}</td>
                      <td className="px-4 py-3">
                        <span
                          className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                            u.account_status === 'PENDING_INVITATION'
                              ? 'bg-amber-50 text-amber-700'
                              : u.is_active
                                ? 'bg-emerald-50 text-emerald-700'
                                : 'bg-red-50 text-red-700'
                          }`}
                        >
                          {u.account_status || (u.is_active ? 'ACTIVE' : 'INACTIVE')}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* Add New Administrative User Modal */}
      {addOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs">
          <div className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-start justify-between border-b border-slate-100 pb-4">
              <div>
                <h2 className="text-lg font-bold text-slate-900">Add New Administrative User</h2>
                <p className="text-xs text-slate-500">
                  Generates a single-use, expiring activation link so the user sets their own password.
                </p>
              </div>
              <button onClick={() => setAddOpen(false)} className="rounded-lg p-1 text-slate-400 hover:bg-slate-100">
                <X size={18} />
              </button>
            </div>

            {inviteOutcome ? (
              <div className="mt-5 space-y-4">
                <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-4 space-y-3">
                  <div className="flex items-center gap-2 font-bold text-emerald-800">
                    <CheckCircle2 size={18} />
                    <span>Account Created ({inviteOutcome.user.role})</span>
                  </div>
                  <div className="text-xs text-emerald-900">
                    <Mail size={13} className="inline mr-1" />
                    {inviteOutcome.delivery_status === 'SENT'
                      ? `Activation email sent to ${inviteOutcome.user.email}.`
                      : `Pending invitation delivery (SMTP not configured on backend). Share the secure one-time link below directly with ${inviteOutcome.user.full_name}.`}
                  </div>
                  <div className="flex items-center gap-2">
                    <input
                      readOnly
                      value={inviteOutcome.activation_url}
                      className="w-full rounded-lg border border-emerald-200 bg-white px-3 py-2 font-mono text-xs text-slate-800"
                    />
                    <button
                      type="button"
                      onClick={() => navigator.clipboard?.writeText(inviteOutcome.activation_url)}
                      className="rounded-lg bg-emerald-600 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-700"
                    >
                      Copy
                    </button>
                  </div>
                </div>
                <div className="flex justify-end">
                  <button
                    type="button"
                    onClick={() => setAddOpen(false)}
                    className="rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white"
                  >
                    Done
                  </button>
                </div>
              </div>
            ) : (
              <form onSubmit={handleCreateUser} className="mt-5 space-y-4">
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-700">Full Name *</label>
                  <input
                    required
                    value={addForm.full_name}
                    onChange={(e) => setAddForm((p) => ({ ...p, full_name: e.target.value }))}
                    className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-700">Official Email Address *</label>
                  <input
                    type="email"
                    required
                    value={addForm.email}
                    onChange={(e) => setAddForm((p) => ({ ...p, email: e.target.value }))}
                    className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm"
                  />
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-slate-700">Phone Number</label>
                    <input
                      value={addForm.phone}
                      onChange={(e) => setAddForm((p) => ({ ...p, phone: e.target.value }))}
                      placeholder="+91 98..."
                      className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-slate-700">Assigned Role *</label>
                    <select
                      value={addForm.role}
                      onChange={(e) => setAddForm((p) => ({ ...p, role: e.target.value as 'SUPER_ADMIN' | 'EMPLOYEE' }))}
                      className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm font-semibold"
                    >
                      <option value="EMPLOYEE">EMPLOYEE</option>
                      <option value="SUPER_ADMIN">SUPER_ADMIN</option>
                    </select>
                  </div>
                </div>
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-700">Account Notes (optional)</label>
                  <textarea
                    rows={2}
                    value={addForm.notes}
                    onChange={(e) => setAddForm((p) => ({ ...p, notes: e.target.value }))}
                    className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm"
                  />
                </div>

                {createError && (
                  <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-700">{createError}</div>
                )}

                <div className="flex justify-end gap-2 pt-2">
                  <button
                    type="button"
                    onClick={() => setAddOpen(false)}
                    className="rounded-xl border border-slate-200 px-4 py-2 text-xs font-semibold text-slate-700"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={creating}
                    className="rounded-xl bg-emerald-600 px-5 py-2 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
                  >
                    {creating ? 'Creating Invitation...' : 'Create User & Send Invite'}
                  </button>
                </div>
              </form>
            )}
          </div>
        </div>
      )}

      {/* Edit User Modal */}
      {editTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs">
          <div className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-start justify-between border-b border-slate-100 pb-4">
              <div>
                <h2 className="text-lg font-bold text-slate-900">Edit Administrative User</h2>
                <p className="text-xs text-slate-500">{editTarget.email}</p>
              </div>
              <button onClick={() => setEditTarget(null)} className="rounded-lg p-1 text-slate-400 hover:bg-slate-100">
                <X size={18} />
              </button>
            </div>

            <form onSubmit={handleSaveEdit} className="mt-5 space-y-4">
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">Full Name</label>
                <input
                  required
                  value={editForm.full_name}
                  onChange={(e) => setEditForm((p) => ({ ...p, full_name: e.target.value }))}
                  className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-700">Phone</label>
                  <input
                    value={editForm.phone}
                    onChange={(e) => setEditForm((p) => ({ ...p, phone: e.target.value }))}
                    className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-700">Role</label>
                  <select
                    disabled={editTarget.id === currentAdmin?.id}
                    value={editForm.role}
                    onChange={(e) => setEditForm((p) => ({ ...p, role: e.target.value as 'SUPER_ADMIN' | 'EMPLOYEE' }))}
                    className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm font-semibold disabled:bg-slate-100"
                  >
                    <option value="EMPLOYEE">EMPLOYEE</option>
                    <option value="SUPER_ADMIN">SUPER_ADMIN</option>
                  </select>
                </div>
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">Notes</label>
                <textarea
                  rows={2}
                  value={editForm.notes}
                  onChange={(e) => setEditForm((p) => ({ ...p, notes: e.target.value }))}
                  className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm"
                />
              </div>

              {editTarget.id !== currentAdmin?.id && editTarget.account_status !== 'PENDING_ACTIVATION' && (
                <div className="flex items-center justify-between rounded-xl border border-slate-200 bg-slate-50 px-4 py-3">
                  <div>
                    <div className="text-xs font-bold text-slate-800">Account Active Status</div>
                    <div className="text-[11px] text-slate-500">Deactivating revokes active sessions immediately.</div>
                  </div>
                  <button
                    type="button"
                    onClick={() => setEditForm((p) => ({ ...p, is_active: !p.is_active }))}
                    className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-bold ${
                      editForm.is_active ? 'bg-emerald-600 text-white' : 'bg-red-600 text-white'
                    }`}
                  >
                    {editForm.is_active ? <UserCheck size={13} /> : <UserX size={13} />}
                    {editForm.is_active ? 'ACTIVE' : 'INACTIVE'}
                  </button>
                </div>
              )}

              {editError && (
                <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-700">{editError}</div>
              )}

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setEditTarget(null)}
                  className="rounded-xl border border-slate-200 px-4 py-2 text-xs font-semibold text-slate-700"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={savingEdit}
                  className="rounded-xl bg-emerald-600 px-5 py-2 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
                >
                  {savingEdit ? 'Saving...' : 'Save Changes'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
