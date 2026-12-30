import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Users, UserPlus, Shield, Building2, History, Search, QrCode, RefreshCw,
  CheckCircle2, Ban, KeyRound, LogOut, Copy, Check, Trash2, CopyPlus,
  Laptop, Smartphone, Key, ShieldAlert, X, Lock
} from 'lucide-react';
import { QRCodeSVG } from 'qrcode.react';
import { Link } from 'react-router-dom';
import iamApi from '@/api/iamApi';
import { useAuth } from '@/context/AuthContext';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Badge } from '@/components/ui/Badge';
import { Modal } from '@/components/ui/Modal';
import { Loader } from '@/components/ui/Loader';
import { useToast } from '@/components/ui/Toast';
import { SettingsSubNav } from '@/components/shared/WorkspaceSubNav';
import { cn } from '@/utils/cn';

const PLATFORM_OPTIONS = [
  { id: 'OWNER_WEB', label: 'Owner Web Dashboard', icon: Laptop },
  { id: 'OWNER_APP', label: 'Owner Mobile App', icon: Smartphone },
  { id: 'API_SERVICE', label: 'API Service Access', icon: Key },
];

const STATUS_BADGE = {
  ACTIVE: 'bg-emerald-50 text-emerald-800 border-emerald-200',
  SUSPENDED: 'bg-red-50 text-red-700 border-red-200',
  INACTIVE: 'bg-slate-100 text-slate-600 border-slate-200',
  PENDING: 'bg-amber-50 text-amber-800 border-amber-200',
  ACCEPTED: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  REVOKED: 'bg-red-50 text-red-700 border-red-200',
  EXPIRED: 'bg-slate-100 text-slate-500 border-slate-200',
};

function formatDate(iso) {
  if (!iso) return 'Never';
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

export default function UserManagement() {
  const { user: currentUser, can, canAny } = useAuth();
  const { success, error } = useToast();

  const [activeTab, setActiveTab] = useState('users');
  const [loading, setLoading] = useState(true);

  const [summary, setSummary] = useState({
    total_dashboard_users: 0,
    active_users: 0,
    pending_invitations: 0,
    suspended_users: 0,
    custom_roles_count: 0,
    fleet_drivers_count: 0,
  });
  const [users, setUsers] = useState([]);
  const [invitations, setInvitations] = useState([]);
  const [roles, setRoles] = useState([]);
  const [departments, setDepartments] = useState([]);
  const [catalogModules, setCatalogModules] = useState({});
  const [auditLogs, setAuditLogs] = useState([]);

  // Filters
  const [search, setSearch] = useState('');
  const [filterDept, setFilterDept] = useState('');
  const [filterRole, setFilterRole] = useState('');
  const [filterStatus, setFilterStatus] = useState('');
  const [filterPlatform, setFilterPlatform] = useState('');
  const [auditSearch, setAuditSearch] = useState('');

  // Invite Modal
  const [inviteOpen, setInviteOpen] = useState(false);
  const [inviteSubmitting, setInviteSubmitting] = useState(false);
  const [createdInviteResult, setCreatedInviteResult] = useState(null);
  const [copiedKey, setCopiedKey] = useState('');
  const [inviteForm, setInviteForm] = useState({
    full_name: '',
    email: '',
    phone_number: '',
    department_id: '',
    role_id: '',
    allowed_platforms: ['OWNER_WEB'],
    account_start_date: '',
    generate_qr: true,
  });

  // Active Invite QR modal
  const [qrViewInvite, setQrViewInvite] = useState(null);

  // User Detail & Permission Override Drawer
  const [selectedUserDetail, setSelectedUserDetail] = useState(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [overrideDraft, setOverrideDraft] = useState({}); // { code: 'GRANT' | 'DENY' | null }
  const [profileDraft, setProfileDraft] = useState({});
  const [savingDetail, setSavingDetail] = useState(false);
  const [resetResult, setResetResult] = useState(null);

  // Roles Tab State
  const [selectedRoleId, setSelectedRoleId] = useState(null);
  const [rolePermDraft, setRolePermDraft] = useState(new Set());
  const [savingRole, setSavingRole] = useState(false);
  const [newRoleModalOpen, setNewRoleModalOpen] = useState(false);
  const [newRoleForm, setNewRoleForm] = useState({ name: '', description: '', department_id: '' });

  // Department Tab State
  const [deptModalOpen, setDeptModalOpen] = useState(false);
  const [deptForm, setDeptForm] = useState({ name: '', description: '' });

  const canInvite = canAny(['users.invite', 'users.manage']);
  const canEditUsers = canAny(['users.update', 'users.manage']);
  const canSuspend = canAny(['users.suspend', 'users.manage']);
  const canManageRoles = canAny(['roles.create', 'roles.update', 'roles.manage']);
  const canViewAudit = canAny(['audit_logs.view', 'audit_logs.export']);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [sumRes, usrRes, invRes, roleRes, deptRes, catRes] = await Promise.allSettled([
        iamApi.getSummary(),
        iamApi.listUsers({
          search,
          department_id: filterDept,
          role_id: filterRole,
          account_status: filterStatus,
          platform: filterPlatform,
        }),
        iamApi.listInvitations(),
        iamApi.listRoles(),
        iamApi.listDepartments(),
        iamApi.getPermissionsCatalog(),
      ]);

      if (sumRes.status === 'fulfilled' && sumRes.value) setSummary(sumRes.value);
      if (usrRes.status === 'fulfilled' && usrRes.value) setUsers(usrRes.value.users || []);
      if (invRes.status === 'fulfilled' && invRes.value) setInvitations(invRes.value.invitations || []);
      if (roleRes.status === 'fulfilled' && roleRes.value) {
        const list = roleRes.value.roles || [];
        setRoles(list);
        if (list.length > 0 && !selectedRoleId) {
          setSelectedRoleId(list[0].id);
          setRolePermDraft(new Set(list[0].permissions || []));
        } else if (selectedRoleId) {
          const active = list.find((r) => r.id === selectedRoleId);
          if (active) setRolePermDraft(new Set(active.permissions || []));
        }
      }
      if (deptRes.status === 'fulfilled' && deptRes.value) setDepartments(deptRes.value.departments || []);
      if (catRes.status === 'fulfilled' && catRes.value) setCatalogModules(catRes.value.modules || {});
    } catch (err) {
      error('IAM Load Failed', err.message || 'Could not load System Users data.');
    } finally {
      setLoading(false);
    }
  }, [search, filterDept, filterRole, filterStatus, filterPlatform, selectedRoleId, error]);

  const loadAudit = useCallback(async () => {
    if (!canViewAudit) return;
    try {
      const res = await iamApi.listAuditLogs({ action: auditSearch });
      setAuditLogs(res?.logs || []);
    } catch {
      setAuditLogs([]);
    }
  }, [canViewAudit, auditSearch]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  useEffect(() => {
    if (activeTab === 'audit') {
      loadAudit();
    }
  }, [activeTab, loadAudit]);

  // Role selected inside Invite Modal for Live Permission Preview
  const inviteSelectedRole = useMemo(
    () => roles.find((r) => String(r.id) === String(inviteForm.role_id)) || null,
    [roles, inviteForm.role_id]
  );

  const selectedRoleObj = useMemo(
    () => roles.find((r) => r.id === selectedRoleId) || null,
    [roles, selectedRoleId]
  );

  const copyText = async (label, value) => {
    try {
      await navigator.clipboard.writeText(value);
      setCopiedKey(label);
      setTimeout(() => setCopiedKey(''), 1800);
    } catch {
      error('Copy Failed', 'Could not access clipboard.');
    }
  };

  const handleOpenInvite = () => {
    const defaultRole = roles.find((r) => r.code !== 'COMPANY_OWNER') || roles[0];
    setCreatedInviteResult(null);
    setInviteForm({
      full_name: '',
      email: '',
      phone_number: '',
      department_id: defaultRole?.department_id ? String(defaultRole.department_id) : '',
      role_id: defaultRole ? String(defaultRole.id) : '',
      allowed_platforms: ['OWNER_WEB'],
      account_start_date: '',
      generate_qr: true,
    });
    setInviteOpen(true);
  };

  const handleSubmitInvite = async (e) => {
    e.preventDefault();
    if (!inviteForm.full_name.trim() || !inviteForm.email.trim() || !inviteForm.phone_number.trim() || !inviteForm.role_id) {
      error('Validation Error', 'Name, email, phone number, and role are required.');
      return;
    }
    setInviteSubmitting(true);
    try {
      const res = await iamApi.createInvitation({
        full_name: inviteForm.full_name.trim(),
        email: inviteForm.email.trim(),
        phone_number: inviteForm.phone_number.trim(),
        role_id: Number(inviteForm.role_id),
        department_id: inviteForm.department_id ? Number(inviteForm.department_id) : null,
        allowed_platforms: inviteForm.allowed_platforms.length ? inviteForm.allowed_platforms : ['OWNER_WEB'],
        account_start_date: inviteForm.account_start_date || null,
        generate_qr: inviteForm.generate_qr,
      });
      setCreatedInviteResult(res);
      success('Invitation Issued', `Secure onboarding invite created for ${res.full_name}.`);
      loadAll();
    } catch (err) {
      error('Invite Failed', err.message || 'Could not create team invitation.');
    } finally {
      setInviteSubmitting(false);
    }
  };

  const handleOpenUserDetail = async (userId) => {
    setDetailLoading(true);
    setResetResult(null);
    try {
      const detail = await iamApi.getUser(userId);
      setSelectedUserDetail(detail);
      setProfileDraft({
        full_name: detail.full_name || '',
        mobile_number: detail.mobile_number || '',
        department_id: detail.department_id ? String(detail.department_id) : '',
        primary_role_id: detail.primary_role_id ? String(detail.primary_role_id) : '',
        allowed_platforms: detail.allowed_platforms || ['OWNER_WEB'],
      });
      const draft = {};
      (detail.permissions?.grants || []).forEach((c) => { draft[c] = 'GRANT'; });
      (detail.permissions?.denies || []).forEach((c) => { draft[c] = 'DENY'; });
      setOverrideDraft(draft);
    } catch (err) {
      error('Load Failed', err.message || 'Could not load user profile.');
    } finally {
      setDetailLoading(false);
    }
  };

  const handleSaveUserProfileAndRole = async () => {
    if (!selectedUserDetail) return;
    setSavingDetail(true);
    try {
      await iamApi.updateUser(selectedUserDetail.id, {
        full_name: profileDraft.full_name,
        mobile_number: profileDraft.mobile_number,
        department_id: profileDraft.department_id ? Number(profileDraft.department_id) : null,
        allowed_platforms: profileDraft.allowed_platforms,
      });
      if (profileDraft.primary_role_id && Number(profileDraft.primary_role_id) !== selectedUserDetail.primary_role_id) {
        await iamApi.assignRole(selectedUserDetail.id, {
          role_id: Number(profileDraft.primary_role_id),
          department_id: profileDraft.department_id ? Number(profileDraft.department_id) : null,
        });
      }
      success('User Updated', 'Profile, role, and platform access saved.');
      await handleOpenUserDetail(selectedUserDetail.id);
      loadAll();
    } catch (err) {
      error('Save Failed', err.message || 'Could not update user.');
    } finally {
      setSavingDetail(false);
    }
  };

  const handleSaveUserOverrides = async () => {
    if (!selectedUserDetail) return;
    setSavingDetail(true);
    try {
      const existingGrants = new Set(selectedUserDetail.permissions?.grants || []);
      const existingDenies = new Set(selectedUserDetail.permissions?.denies || []);
      const allCodes = new Set([...existingGrants, ...existingDenies, ...Object.keys(overrideDraft)]);
      const overrides = [];
      allCodes.forEach((code) => {
        const nextEffect = overrideDraft[code];
        if (nextEffect === 'GRANT' || nextEffect === 'DENY') {
          overrides.push({ permission_code: code, effect: nextEffect });
        } else if (existingGrants.has(code) || existingDenies.has(code)) {
          overrides.push({ permission_code: code, effect: 'REMOVE' });
        }
      });
      await iamApi.updateUserPermissions(selectedUserDetail.id, overrides);
      success('Overrides Saved', 'Effective permission policy updated immediately.');
      await handleOpenUserDetail(selectedUserDetail.id);
    } catch (err) {
      error('Permission Update Denied', err.message || 'Could not save permission overrides.');
    } finally {
      setSavingDetail(false);
    }
  };

  const handleStatusToggle = async (targetUser, nextStatus) => {
    try {
      await iamApi.updateUserStatus(targetUser.id, { account_status: nextStatus });
      success('Status Updated', `${targetUser.full_name} marked ${nextStatus}.`);
      if (selectedUserDetail?.id === targetUser.id) {
        handleOpenUserDetail(targetUser.id);
      }
      loadAll();
    } catch (err) {
      error('Action Blocked', err.message || 'Could not change user status.');
    }
  };

  const handleRevokeAllSessions = async (userId) => {
    try {
      const res = await iamApi.revokeUserSessions(userId);
      success('Sessions Revoked', res.message || 'All active sessions terminated.');
      if (selectedUserDetail?.id === userId) handleOpenUserDetail(userId);
    } catch (err) {
      error('Revoke Failed', err.message || 'Could not revoke sessions.');
    }
  };

  const handleResetAccess = async (userId) => {
    try {
      const res = await iamApi.resetUserAccess(userId);
      setResetResult(res);
      success('Access Reset Issued', 'Existing sessions revoked and temporary reset token created.');
      if (selectedUserDetail?.id === userId) handleOpenUserDetail(userId);
    } catch (err) {
      error('Reset Failed', err.message || 'Could not issue password reset.');
    }
  };

  const handleSaveRolePermissions = async () => {
    if (!selectedRoleObj) return;
    setSavingRole(true);
    try {
      await iamApi.updateRole(selectedRoleObj.id, {
        permission_codes: Array.from(rolePermDraft),
      });
      success('Role Updated', `Permissions saved for ${selectedRoleObj.name}.`);
      loadAll();
    } catch (err) {
      error('Role Save Failed', err.message || 'Could not save role permissions.');
    } finally {
      setSavingRole(false);
    }
  };

  const handleCreateCustomRole = async (e) => {
    e.preventDefault();
    if (!newRoleForm.name.trim()) return;
    try {
      const created = await iamApi.createRole({
        name: newRoleForm.name.trim(),
        description: newRoleForm.description.trim() || null,
        department_id: newRoleForm.department_id ? Number(newRoleForm.department_id) : null,
        permission_codes: ['dashboard.view'],
      });
      setNewRoleModalOpen(false);
      setNewRoleForm({ name: '', description: '', department_id: '' });
      setSelectedRoleId(created.id);
      setRolePermDraft(new Set(created.permissions || []));
      success('Custom Role Created', `Role "${created.name}" is ready for configuration.`);
      loadAll();
    } catch (err) {
      error('Create Role Failed', err.message || 'Could not create role.');
    }
  };

  const handleCreateDepartment = async (e) => {
    e.preventDefault();
    if (!deptForm.name.trim()) return;
    try {
      await iamApi.createDepartment({
        name: deptForm.name.trim(),
        description: deptForm.description.trim() || null,
      });
      setDeptModalOpen(false);
      setDeptForm({ name: '', description: '' });
      success('Department Added', 'New organizational department created.');
      loadAll();
    } catch (err) {
      error('Department Error', err.message || 'Could not add department.');
    }
  };

  return (
    <div className="space-y-6 max-w-[1440px] mx-auto font-v2">
      <SettingsSubNav />
      {/* Graphite v2 Enterprise Header */}
      <div className="rounded-[8px] bg-[#1C1F22] v2-graphite-sheen border border-white/[0.08] p-6 text-[#F5F4F0] shadow-v2-card flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
        <div className="space-y-1.5">
          <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded-[5px] bg-white/[0.08] border border-white/[0.12] text-xs font-medium text-[#F5F4F0]">
            <Shield className="w-3.5 h-3.5 text-[#D9A11B]" />
            Enterprise IAM &amp; Least-Privilege RBAC
          </div>
          <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight">System Users &amp; Access Governance</h1>
          <p className="text-sm text-[#A8ADB5] max-w-2xl">
            Manage dashboard executives, dispatchers, finance &amp; maintenance staff, granular 20-module permissions, and platform bindings.
            Fleet drivers are isolated exclusively to the Drivers module &amp; Driver App.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2.5">
          <Button
            variant="outline"
            onClick={loadAll}
            className="bg-white/10 border-white/25 text-white hover:bg-white/20 gap-2"
          >
            <RefreshCw className="w-4 h-4" />
            Refresh
          </Button>
          {canInvite && (
            <Button
              onClick={handleOpenInvite}
              className="bg-white text-[#087540] hover:bg-emerald-50 font-semibold shadow-sm gap-2"
            >
              <UserPlus className="w-4 h-4" />
              Invite Team User
            </Button>
          )}
        </div>
      </div>

      {/* 6 Real Live KPI Cards */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3.5">
        {[
          { label: 'Dashboard Users', value: summary.total_dashboard_users, accent: 'text-slate-900', sub: 'Non-driver staff' },
          { label: 'Active Users', value: summary.active_users, accent: 'text-[#0F9D58]', sub: 'Verified access' },
          { label: 'Pending Invites', value: summary.pending_invitations, accent: 'text-amber-600', sub: 'Single-use links' },
          { label: 'Suspended / Inactive', value: summary.suspended_users, accent: 'text-red-600', sub: 'Locked or disabled' },
          { label: 'Custom Roles', value: summary.custom_roles_count, accent: 'text-emerald-700', sub: `${summary.total_roles_count || 11} total roles` },
          { label: 'Fleet Drivers', value: summary.fleet_drivers_count, accent: 'text-slate-700', sub: 'Driver App only', link: '/dashboard/drivers' },
        ].map((kpi) => (
          <div key={kpi.label} className="bg-white/95 rounded-2xl border border-emerald-100 p-4 shadow-sm hover:shadow-md transition-shadow">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">{kpi.label}</p>
            <p className={cn('text-2xl font-bold mt-1', kpi.accent)}>{kpi.value ?? 0}</p>
            {kpi.link ? (
              <Link to={kpi.link} className="text-[11px] font-medium text-[#0F9D58] hover:underline mt-0.5 inline-block">
                {kpi.sub} &rarr;
              </Link>
            ) : (
              <p className="text-[11px] text-slate-500 mt-0.5">{kpi.sub}</p>
            )}
          </div>
        ))}
      </div>

      {/* Navigation Tabs */}
      <div className="flex flex-wrap items-center gap-2 bg-white p-1.5 rounded-2xl border border-slate-200 shadow-sm w-fit">
        {[
          { id: 'users', label: 'Users & Invitations', icon: Users },
          { id: 'roles', label: 'Roles & Permission Matrix', icon: Shield },
          { id: 'departments', label: 'Departments', icon: Building2 },
          ...(canViewAudit ? [{ id: 'audit', label: 'Access Audit Logs', icon: History }] : []),
        ].map((tab) => {
          const Icon = tab.icon;
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id)}
              className={cn(
                'flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold transition-all',
                active
                  ? 'bg-[#0F9D58] text-white shadow-sm'
                  : 'text-slate-600 hover:bg-emerald-50 hover:text-[#087540]'
              )}
            >
              <Icon className="w-4 h-4" />
              {tab.label}
            </button>
          );
        })}
      </div>

      {loading && users.length === 0 ? (
        <div className="flex justify-center py-20"><Loader size="lg" /></div>
      ) : null}

      {/* TAB 1: USERS & INVITATIONS */}
      {activeTab === 'users' && (
        <div className="space-y-6">
          {/* Filters */}
          <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-sm grid grid-cols-1 md:grid-cols-5 gap-3">
            <div className="md:col-span-2 relative">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-3" />
              <Input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search name, email, or mobile..."
                className="pl-9"
              />
            </div>
            <select
              value={filterDept}
              onChange={(e) => setFilterDept(e.target.value)}
              className="rounded-xl border border-slate-200 px-3 py-2 text-sm bg-white text-slate-700"
            >
              <option value="">All Departments</option>
              {departments.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
            </select>
            <select
              value={filterRole}
              onChange={(e) => setFilterRole(e.target.value)}
              className="rounded-xl border border-slate-200 px-3 py-2 text-sm bg-white text-slate-700"
            >
              <option value="">All Roles</option>
              {roles.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
            </select>
            <select
              value={filterStatus}
              onChange={(e) => setFilterStatus(e.target.value)}
              className="rounded-xl border border-slate-200 px-3 py-2 text-sm bg-white text-slate-700"
            >
              <option value="">All Statuses</option>
              <option value="ACTIVE">Active</option>
              <option value="SUSPENDED">Suspended</option>
              <option value="INACTIVE">Inactive</option>
            </select>
          </div>

          {/* Users Table */}
          <div className="bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden">
            <div className="px-5 py-4 border-b border-slate-100 flex items-center justify-between">
              <div>
                <h2 className="text-base font-bold text-slate-900">Team Directory ({users.length})</h2>
                <p className="text-xs text-slate-500">Click any member to inspect effective permissions, overrides, and active sessions.</p>
              </div>
              <select
                value={filterPlatform}
                onChange={(e) => setFilterPlatform(e.target.value)}
                className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs bg-slate-50 text-slate-700"
              >
                <option value="">All Platforms</option>
                <option value="OWNER_WEB">Owner Web</option>
                <option value="OWNER_APP">Owner App</option>
                <option value="API_SERVICE">API Service</option>
              </select>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="bg-slate-50/80 text-xs font-semibold text-slate-500 uppercase tracking-wider border-b border-slate-200">
                  <tr>
                    <th className="py-3 px-4">Team Member</th>
                    <th className="py-3 px-4">Department</th>
                    <th className="py-3 px-4">Role</th>
                    <th className="py-3 px-4">Allowed Platforms</th>
                    <th className="py-3 px-4">Status</th>
                    <th className="py-3 px-4">Last Login</th>
                    <th className="py-3 px-4 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {users.map((u) => (
                    <tr key={u.id} className="hover:bg-emerald-50/30 transition-colors">
                      <td className="py-3.5 px-4">
                        <button
                          onClick={() => handleOpenUserDetail(u.id)}
                          className="text-left group"
                        >
                          <p className="font-semibold text-slate-900 group-hover:text-[#087540]">
                            {u.full_name} {currentUser?.id === u.id && <span className="text-[11px] text-emerald-700">(You)</span>}
                          </p>
                          <p className="text-xs text-slate-500">{u.email || '—'} · {u.mobile_number}</p>
                        </button>
                      </td>
                      <td className="py-3.5 px-4 text-xs font-medium text-slate-700">
                        {u.department_name || 'Unassigned'}
                      </td>
                      <td className="py-3.5 px-4">
                        <span className="inline-flex items-center px-2.5 py-1 rounded-lg text-xs font-semibold bg-emerald-50 text-[#087540] border border-emerald-200">
                          {u.role_name}
                        </span>
                      </td>
                      <td className="py-3.5 px-4">
                        <div className="flex flex-wrap gap-1">
                          {(u.allowed_platforms || []).map((p) => (
                            <span key={p} className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 text-[11px] font-medium">
                              {p.replace('_', ' ')}
                            </span>
                          ))}
                        </div>
                      </td>
                      <td className="py-3.5 px-4">
                        <span className={cn('px-2.5 py-1 rounded-full text-xs font-semibold border', STATUS_BADGE[u.account_status] || STATUS_BADGE.ACTIVE)}>
                          {u.account_status}
                        </span>
                      </td>
                      <td className="py-3.5 px-4 text-xs text-slate-500">{formatDate(u.last_login)}</td>
                      <td className="py-3.5 px-4 text-right space-x-1.5">
                        <Button size="sm" variant="outline" onClick={() => handleOpenUserDetail(u.id)}>
                          Manage
                        </Button>
                        {canSuspend && currentUser?.id !== u.id && (
                          u.account_status === 'ACTIVE' ? (
                            <Button
                              size="sm"
                              variant="ghost"
                              className="text-red-600 hover:bg-red-50"
                              onClick={() => handleStatusToggle(u, 'SUSPENDED')}
                            >
                              Suspend
                            </Button>
                          ) : (
                            <Button
                              size="sm"
                              variant="ghost"
                              className="text-emerald-700 hover:bg-emerald-50"
                              onClick={() => handleStatusToggle(u, 'ACTIVE')}
                            >
                              Activate
                            </Button>
                          )
                        )}
                      </td>
                    </tr>
                  ))}
                  {users.length === 0 && (
                    <tr>
                      <td colSpan={7} className="py-10 text-center text-sm text-slate-500">
                        No system users matched your filter criteria.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>

          {/* Invitations Queue */}
          <div className="bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden">
            <div className="px-5 py-4 border-b border-slate-100 flex items-center justify-between">
              <div>
                <h2 className="text-base font-bold text-slate-900">Team Invitations &amp; Onboarding Tokens ({invitations.length})</h2>
                <p className="text-xs text-slate-500">Cryptographically random, SHA-256 hashed, strictly single-use email links and short-lived staff QR codes.</p>
              </div>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="bg-slate-50/80 text-xs font-semibold text-slate-500 uppercase tracking-wider border-b border-slate-200">
                  <tr>
                    <th className="py-3 px-4">Invitee</th>
                    <th className="py-3 px-4">Role &amp; Dept</th>
                    <th className="py-3 px-4">Status</th>
                    <th className="py-3 px-4">Expires</th>
                    <th className="py-3 px-4 text-right">Onboarding Controls</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {invitations.map((inv) => (
                    <tr key={inv.id} className="hover:bg-slate-50/70">
                      <td className="py-3 px-4">
                        <p className="font-semibold text-slate-900">{inv.full_name}</p>
                        <p className="text-xs text-slate-500">{inv.email} · {inv.phone_number}</p>
                      </td>
                      <td className="py-3 px-4 text-xs">
                        <span className="font-semibold text-[#087540]">{inv.role_name}</span>
                        {inv.department_name && <span className="text-slate-500"> · {inv.department_name}</span>}
                      </td>
                      <td className="py-3 px-4">
                        <span className={cn('px-2.5 py-0.5 rounded-full text-xs font-semibold border', STATUS_BADGE[inv.status] || STATUS_BADGE.PENDING)}>
                          {inv.status}
                        </span>
                      </td>
                      <td className="py-3 px-4 text-xs text-slate-500">{formatDate(inv.expires_at)}</td>
                      <td className="py-3 px-4 text-right space-x-2">
                        {inv.status === 'PENDING' && canInvite && (
                          <>
                            <Button
                              size="sm"
                              variant="outline"
                              onClick={async () => {
                                try {
                                  const qr = await iamApi.generateInviteQr(inv.id);
                                  setQrViewInvite({ ...inv, ...qr });
                                } catch (e) {
                                  error('QR Error', e.message);
                                }
                              }}
                              className="gap-1.5"
                            >
                              <QrCode className="w-3.5 h-3.5" />
                              Staff QR
                            </Button>
                            <Button
                              size="sm"
                              variant="outline"
                              onClick={async () => {
                                try {
                                  const resent = await iamApi.resendInvitation(inv.id);
                                  setCreatedInviteResult(resent);
                                  setInviteOpen(true);
                                  loadAll();
                                } catch (e) {
                                  error('Resend Error', e.message);
                                }
                              }}
                            >
                              Reissue Link
                            </Button>
                            <Button
                              size="sm"
                              variant="ghost"
                              className="text-red-600"
                              onClick={async () => {
                                try {
                                  await iamApi.revokeInvitation(inv.id);
                                  success('Revoked', 'Invitation revoked.');
                                  loadAll();
                                } catch (e) {
                                  error('Revoke Failed', e.message);
                                }
                              }}
                            >
                              Revoke
                            </Button>
                          </>
                        )}
                      </td>
                    </tr>
                  ))}
                  {invitations.length === 0 && (
                    <tr>
                      <td colSpan={5} className="py-8 text-center text-sm text-slate-500">
                        No pending or past invitations yet.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* TAB 2: ROLES & 20-MODULE PERMISSION MATRIX */}
      {activeTab === 'roles' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
          <div className="lg:col-span-4 bg-white rounded-2xl border border-slate-200 p-4 shadow-sm space-y-3 h-fit">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-bold text-slate-900">Tenant Roles ({roles.length})</h2>
              {canManageRoles && (
                <Button size="sm" onClick={() => setNewRoleModalOpen(true)} className="bg-[#0F9D58] hover:bg-[#087540] text-white">
                  + Custom Role
                </Button>
              )}
            </div>
            <div className="space-y-2 max-h-[600px] overflow-y-auto pr-1">
              {roles.map((r) => {
                const active = r.id === selectedRoleId;
                return (
                  <button
                    key={r.id}
                    onClick={() => {
                      setSelectedRoleId(r.id);
                      setRolePermDraft(new Set(r.permissions || []));
                    }}
                    className={cn(
                      'w-full text-left p-3.5 rounded-xl border transition-all',
                      active
                        ? 'bg-emerald-50/90 border-[#0F9D58] shadow-sm'
                        : 'bg-white border-slate-200 hover:border-emerald-200'
                    )}
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-sm text-slate-900">{r.name}</span>
                      <span className="text-[11px] font-semibold px-2 py-0.5 rounded bg-slate-100 text-slate-600">
                        {r.user_count} user{r.user_count === 1 ? '' : 's'}
                      </span>
                    </div>
                    <p className="text-xs text-slate-500 mt-1 line-clamp-2">{r.description}</p>
                    <div className="flex items-center gap-2 mt-2 text-[11px]">
                      <span className={cn('px-2 py-0.5 rounded font-medium', r.is_system ? 'bg-slate-100 text-slate-600' : 'bg-emerald-100 text-emerald-800')}>
                        {r.is_system ? 'Predefined' : 'Custom Role'}
                      </span>
                      <span className="text-slate-500">{r.permissions?.length || 0} permissions</span>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="lg:col-span-8 bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-5">
            {selectedRoleObj ? (
              <>
                <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 border-b border-slate-100 pb-4">
                  <div>
                    <h2 className="text-lg font-bold text-slate-900">{selectedRoleObj.name}</h2>
                    <p className="text-xs text-slate-500">{selectedRoleObj.description}</p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    {canManageRoles && (
                      <>
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={async () => {
                            try {
                              const dup = await iamApi.duplicateRole(selectedRoleObj.id);
                              success('Role Duplicated', `Created "${dup.name}".`);
                              setSelectedRoleId(dup.id);
                              loadAll();
                            } catch (e) {
                              error('Duplicate Failed', e.message);
                            }
                          }}
                          className="gap-1.5"
                        >
                          <CopyPlus className="w-3.5 h-3.5" /> Duplicate
                        </Button>
                        {!selectedRoleObj.is_system && (
                          <Button
                            size="sm"
                            variant="ghost"
                            className="text-red-600 hover:bg-red-50 gap-1"
                            onClick={async () => {
                              try {
                                await iamApi.deleteRole(selectedRoleObj.id);
                                success('Role Deleted', 'Custom role removed.');
                                setSelectedRoleId(null);
                                loadAll();
                              } catch (e) {
                                error('Delete Blocked', e.message);
                              }
                            }}
                          >
                            <Trash2 className="w-3.5 h-3.5" /> Delete
                          </Button>
                        )}
                        {selectedRoleObj.code !== 'COMPANY_OWNER' && (
                          <Button
                            size="sm"
                            loading={savingRole}
                            onClick={handleSaveRolePermissions}
                            className="bg-[#0F9D58] hover:bg-[#087540] text-white"
                          >
                            Save Matrix Changes
                          </Button>
                        )}
                      </>
                    )}
                  </div>
                </div>

                {selectedRoleObj.code === 'COMPANY_OWNER' && (
                  <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-900 font-medium">
                    Company Owner holds full tenant governance across all modules. Duplicate this role to customize delegated leadership roles.
                  </div>
                )}

                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  {Object.entries(catalogModules).map(([modName, perms]) => {
                    const allChecked = perms.every((p) => rolePermDraft.has(p.code));
                    const disabled = !canManageRoles || selectedRoleObj.code === 'COMPANY_OWNER';
                    return (
                      <div key={modName} className="rounded-xl border border-slate-200 p-3.5 bg-slate-50/50 space-y-2.5">
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-bold uppercase tracking-wider text-slate-800">
                            {modName.replace('_', ' ')}
                          </span>
                          {!disabled && (
                            <button
                              type="button"
                              onClick={() => {
                                setRolePermDraft((prev) => {
                                  const next = new Set(prev);
                                  perms.forEach((p) => (allChecked ? next.delete(p.code) : next.add(p.code)));
                                  return next;
                                });
                              }}
                              className="text-[11px] font-semibold text-[#0F9D58] hover:underline"
                            >
                              {allChecked ? 'Deselect All' : 'Select All'}
                            </button>
                          )}
                        </div>
                        <div className="grid grid-cols-1 gap-1.5">
                          {perms.map((p) => {
                            const checked = rolePermDraft.has(p.code);
                            return (
                              <label
                                key={p.code}
                                className={cn(
                                  'flex items-center justify-between px-2.5 py-1.5 rounded-lg text-xs border transition-colors',
                                  checked ? 'bg-white border-emerald-200 text-slate-900' : 'bg-transparent border-transparent text-slate-600',
                                  disabled ? 'opacity-80 cursor-default' : 'cursor-pointer hover:bg-white'
                                )}
                              >
                                <span className="flex items-center gap-2">
                                  <input
                                    type="checkbox"
                                    disabled={disabled}
                                    checked={checked}
                                    onChange={() => {
                                      setRolePermDraft((prev) => {
                                        const next = new Set(prev);
                                        if (next.has(p.code)) next.delete(p.code);
                                        else next.add(p.code);
                                        return next;
                                      });
                                    }}
                                    className="rounded text-[#0F9D58] focus:ring-[#0F9D58]"
                                  />
                                  <span>{p.label}</span>
                                </span>
                                {p.is_sensitive && (
                                  <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-50 text-amber-800 font-semibold border border-amber-200">
                                    Sensitive
                                  </span>
                                )}
                              </label>
                            );
                          })}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </>
            ) : (
              <p className="text-sm text-slate-500">Select a role to view and configure permissions.</p>
            )}
          </div>
        </div>
      )}

      {/* TAB 3: DEPARTMENTS */}
      {activeTab === 'departments' && (
        <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-base font-bold text-slate-900">Organizational Departments ({departments.length})</h2>
              <p className="text-xs text-slate-500">Structured tenant teams for reporting lines, role templates, and filtering.</p>
            </div>
            {canManageRoles && (
              <Button onClick={() => setDeptModalOpen(true)} className="bg-[#0F9D58] hover:bg-[#087540] text-white">
                + Add Department
              </Button>
            )}
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            {departments.map((d) => (
              <div key={d.id} className="rounded-xl border border-emerald-100 p-4 bg-gradient-to-br from-white to-emerald-50/30 flex flex-col justify-between gap-3">
                <div>
                  <div className="flex items-center justify-between">
                    <h3 className="font-bold text-slate-900">{d.name}</h3>
                    <span className="text-xs font-semibold px-2 py-0.5 rounded-full bg-emerald-50 text-[#087540] border border-emerald-200">
                      {d.member_count} members
                    </span>
                  </div>
                  <p className="text-xs text-slate-500 mt-1">{d.description || 'Fleet operations department'}</p>
                </div>
                <div className="flex items-center justify-between text-[11px] pt-2 border-t border-slate-100">
                  <span className="font-mono text-slate-500">{d.code}</span>
                  {!d.is_system && d.member_count === 0 && canManageRoles && (
                    <button
                      onClick={async () => {
                        try {
                          await iamApi.deleteDepartment(d.id);
                          success('Deleted', 'Department removed.');
                          loadAll();
                        } catch (e) {
                          error('Delete Failed', e.message);
                        }
                      }}
                      className="text-red-600 font-semibold hover:underline"
                    >
                      Delete
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* TAB 4: IAM SECURITY & AUDIT LOGS */}
      {activeTab === 'audit' && canViewAudit && (
        <div className="bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden">
          <div className="px-5 py-4 border-b border-slate-100 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
            <div>
              <h2 className="text-base font-bold text-slate-900">Immutable IAM &amp; Access Audit Trail</h2>
              <p className="text-xs text-slate-500">Every invitation, role change, permission override, failed login lockout, and session revocation.</p>
            </div>
            <Input
              value={auditSearch}
              onChange={(e) => setAuditSearch(e.target.value)}
              placeholder="Filter by action (e.g. INVITE, LOCKED, ROLE)..."
              className="max-w-xs"
            />
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 text-slate-500 uppercase border-b border-slate-200">
                <tr>
                  <th className="py-3 px-4">Timestamp</th>
                  <th className="py-3 px-4">Actor</th>
                  <th className="py-3 px-4">Action</th>
                  <th className="py-3 px-4">Resource</th>
                  <th className="py-3 px-4">Result</th>
                  <th className="py-3 px-4">IP Address</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {auditLogs.map((l) => (
                  <tr key={l.id} className="hover:bg-slate-50">
                    <td className="py-3 px-4 text-slate-500 whitespace-nowrap">{formatDate(l.created_at)}</td>
                    <td className="py-3 px-4 font-medium text-slate-900">{l.actor_email || 'System'}</td>
                    <td className="py-3 px-4 font-mono font-semibold text-[#087540]">{l.action}</td>
                    <td className="py-3 px-4 text-slate-700">{l.resource_type} {l.resource_id ? `#${l.resource_id}` : ''}</td>
                    <td className="py-3 px-4">
                      <span className={cn('px-2 py-0.5 rounded font-semibold', l.result === 'FAILURE' ? 'bg-red-50 text-red-700' : 'bg-emerald-50 text-emerald-700')}>
                        {l.result}
                      </span>
                    </td>
                    <td className="py-3 px-4 text-slate-500 font-mono">{l.ip_address || '—'}</td>
                  </tr>
                ))}
                {auditLogs.length === 0 && (
                  <tr>
                    <td colSpan={6} className="py-8 text-center text-slate-500">No IAM audit events recorded yet.</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* INVITE TEAM USER MODAL WITH LIVE ROLE PERMISSION PREVIEW */}
      <Modal
        open={inviteOpen}
        onClose={() => setInviteOpen(false)}
        size="xl"
        title={createdInviteResult ? 'Team Invitation Created' : 'Invite Dashboard / Team User'}
        description={
          createdInviteResult
            ? 'Share the single-use onboarding link or short-lived QR code below. Tokens are never retrievable again after closing.'
            : 'Assign a department, least-privilege role, and platform access. Fleet Drivers must be onboarded from Drivers.'
        }
      >
        {createdInviteResult ? (
          <div className="p-6 space-y-5">
            <div className="rounded-xl bg-emerald-50 border border-emerald-200 p-4 flex items-center justify-between gap-3">
              <div>
                <p className="text-sm font-bold text-emerald-950">{createdInviteResult.full_name}</p>
                <p className="text-xs text-emerald-800">
                  {createdInviteResult.email} · Role: <strong>{createdInviteResult.role_name}</strong>
                </p>
              </div>
              <span className="px-2.5 py-1 rounded-full bg-white text-[#087540] text-xs font-bold border border-emerald-200">
                Single-Use Active
              </span>
            </div>

            {createdInviteResult.invite_url && (
              <div className="space-y-1.5">
                <label className="text-xs font-semibold text-slate-700">Email Onboarding Link (Single-Use)</label>
                <div className="flex gap-2">
                  <Input readOnly value={createdInviteResult.invite_url} className="font-mono text-xs" />
                  <Button
                    variant="outline"
                    onClick={() => copyText('url', createdInviteResult.invite_url)}
                    className="gap-1.5 shrink-0"
                  >
                    {copiedKey === 'url' ? <Check className="w-4 h-4 text-emerald-600" /> : <Copy className="w-4 h-4" />}
                    Copy
                  </Button>
                </div>
              </div>
            )}

            {createdInviteResult.qr_payload && (
              <div className="flex flex-col sm:flex-row items-center gap-5 p-4 rounded-xl border border-slate-200 bg-slate-50">
                <div className="p-3 bg-white rounded-xl border border-emerald-200 shadow-sm">
                  <QRCodeSVG
                    value={`${window.location.origin}/accept-invite?qr_token=${createdInviteResult.qr_token}`}
                    size={140}
                    level="H"
                  />
                </div>
                <div className="space-y-2 text-xs text-slate-600">
                  <p className="text-sm font-bold text-slate-900">Single-Use Staff Onboarding QR</p>
                  <p>Valid once until {formatDate(createdInviteResult.expires_at)}. Scanning prompts password creation and binds the assigned role.</p>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => copyText('qr', `${window.location.origin}/accept-invite?qr_token=${createdInviteResult.qr_token}`)}
                  >
                    {copiedKey === 'qr' ? 'Copied QR URL' : 'Copy QR Accept URL'}
                  </Button>
                </div>
              </div>
            )}

            <div className="flex justify-end">
              <Button onClick={() => setInviteOpen(false)} className="bg-[#0F9D58] hover:bg-[#087540] text-white">Done</Button>
            </div>
          </div>
        ) : (
          <form onSubmit={handleSubmitInvite} className="p-6 grid grid-cols-1 lg:grid-cols-12 gap-5">
            <div className="lg:col-span-7 space-y-3.5">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Full Name *</label>
                  <Input
                    required
                    value={inviteForm.full_name}
                    onChange={(e) => setInviteForm({ ...inviteForm, full_name: e.target.value })}
                    placeholder="e.g. Suresh Verma"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Mobile Number *</label>
                  <Input
                    required
                    value={inviteForm.phone_number}
                    onChange={(e) => setInviteForm({ ...inviteForm, phone_number: e.target.value })}
                    placeholder="+919876543210"
                  />
                </div>
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Work Email *</label>
                <Input
                  type="email"
                  required
                  value={inviteForm.email}
                  onChange={(e) => setInviteForm({ ...inviteForm, email: e.target.value })}
                  placeholder="name@company.com"
                />
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Department</label>
                  <select
                    value={inviteForm.department_id}
                    onChange={(e) => setInviteForm({ ...inviteForm, department_id: e.target.value })}
                    className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm bg-white"
                  >
                    <option value="">Select department</option>
                    {departments.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Assigned Role *</label>
                  <select
                    required
                    value={inviteForm.role_id}
                    onChange={(e) => {
                      const nextRole = roles.find((r) => String(r.id) === e.target.value);
                      setInviteForm({
                        ...inviteForm,
                        role_id: e.target.value,
                        department_id: nextRole?.department_id ? String(nextRole.department_id) : inviteForm.department_id,
                      });
                    }}
                    className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm bg-white"
                  >
                    {roles.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
                  </select>
                </div>
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1.5">Allowed Platforms</label>
                <div className="flex flex-wrap gap-2">
                  {PLATFORM_OPTIONS.map((plat) => {
                    const checked = inviteForm.allowed_platforms.includes(plat.id);
                    const Icon = plat.icon;
                    return (
                      <button
                        type="button"
                        key={plat.id}
                        onClick={() => {
                          setInviteForm((prev) => {
                            const has = prev.allowed_platforms.includes(plat.id);
                            const next = has
                              ? prev.allowed_platforms.filter((p) => p !== plat.id)
                              : [...prev.allowed_platforms, plat.id];
                            return { ...prev, allowed_platforms: next.length ? next : ['OWNER_WEB'] };
                          });
                        }}
                        className={cn(
                          'flex items-center gap-1.5 px-3 py-1.5 rounded-xl border text-xs font-semibold transition-colors',
                          checked
                            ? 'bg-emerald-50 border-[#0F9D58] text-[#087540]'
                            : 'bg-white border-slate-200 text-slate-600'
                        )}
                      >
                        <Icon className="w-3.5 h-3.5" />
                        {plat.label}
                      </button>
                    );
                  })}
                </div>
                <p className="text-[11px] text-slate-500 mt-1">Driver Mobile App access is strictly segregated to verified Driver identities.</p>
              </div>

              <label className="flex items-center gap-2 text-xs font-medium text-slate-700 pt-1">
                <input
                  type="checkbox"
                  checked={inviteForm.generate_qr}
                  onChange={(e) => setInviteForm({ ...inviteForm, generate_qr: e.target.checked })}
                  className="rounded text-[#0F9D58]"
                />
                Generate single-use Staff Onboarding QR code alongside email link
              </label>

              <div className="flex justify-end gap-2 pt-2">
                <Button type="button" variant="outline" onClick={() => setInviteOpen(false)}>Cancel</Button>
                <Button type="submit" loading={inviteSubmitting} className="bg-[#0F9D58] hover:bg-[#087540] text-white">
                  Send Secure Invitation
                </Button>
              </div>
            </div>

            {/* Live Inherited Permission Preview */}
            <div className="lg:col-span-5 rounded-2xl bg-slate-50 border border-slate-200 p-4 flex flex-col justify-between">
              <div className="space-y-2">
                <p className="text-xs font-bold uppercase tracking-wider text-emerald-800">
                  Live Role Permission Preview
                </p>
                <p className="text-sm font-bold text-slate-900">{inviteSelectedRole?.name || 'Select Role'}</p>
                <p className="text-xs text-slate-500">{inviteSelectedRole?.description}</p>
                <div className="max-h-60 overflow-y-auto pt-2 flex flex-wrap gap-1.5">
                  {(inviteSelectedRole?.permissions || []).map((code) => (
                    <span
                      key={code}
                      className="px-2 py-0.5 rounded bg-white border border-emerald-200 text-[11px] font-mono text-[#087540]"
                    >
                      {code}
                    </span>
                  ))}
                </div>
              </div>
              <p className="text-[11px] text-slate-500 pt-3 border-t border-slate-200 mt-3">
                Total inherited permissions: <strong>{inviteSelectedRole?.permissions?.length || 0}</strong>. Individual GRANT/DENY overrides can be customized anytime after onboarding.
              </p>
            </div>
          </form>
        )}
      </Modal>

      {/* STAFF INVITE QR MODAL */}
      <Modal
        open={Boolean(qrViewInvite)}
        onClose={() => setQrViewInvite(null)}
        title="Staff Onboarding QR (Single-Use)"
        description={qrViewInvite ? `Assigned to ${qrViewInvite.full_name} (${qrViewInvite.role_name})` : ''}
      >
        {qrViewInvite && (
          <div className="p-6 flex flex-col items-center space-y-4 text-center">
            <div className="p-4 rounded-2xl bg-white border-2 border-emerald-200 shadow-sm">
              <QRCodeSVG
                value={`${window.location.origin}/accept-invite?qr_token=${qrViewInvite.qr_token}`}
                size={180}
                level="H"
              />
            </div>
            <p className="text-xs text-slate-600 max-w-sm">
              Valid once until {formatDate(qrViewInvite.expires_at)}. Scanning prompts password creation and immediately revokes the token after activation.
            </p>
            <Button
              variant="outline"
              onClick={() => copyText('modalqr', `${window.location.origin}/accept-invite?qr_token=${qrViewInvite.qr_token}`)}
            >
              {copiedKey === 'modalqr' ? 'Copied Accept URL' : 'Copy QR Accept URL'}
            </Button>
          </div>
        )}
      </Modal>

      {/* USER DETAIL, OVERRIDES & ACTIVE SESSIONS MODAL */}
      <Modal
        open={Boolean(selectedUserDetail) || detailLoading}
        onClose={() => setSelectedUserDetail(null)}
        size="xl"
        title={selectedUserDetail ? `Access Profile — ${selectedUserDetail.full_name}` : 'Loading User Profile...'}
        description={selectedUserDetail ? `${selectedUserDetail.email || '—'} · ${selectedUserDetail.role_name}` : ''}
      >
        {detailLoading ? (
          <div className="py-16 flex justify-center"><Loader size="lg" /></div>
        ) : selectedUserDetail && (
          <div className="p-6 space-y-6 max-h-[78vh] overflow-y-auto">
            {/* Profile, Role & Platform Bindings */}
            <div className="grid grid-cols-1 md:grid-cols-4 gap-3 bg-slate-50 p-4 rounded-xl border border-slate-200">
              <div>
                <label className="text-[11px] font-semibold text-slate-600">Full Name</label>
                <Input
                  value={profileDraft.full_name || ''}
                  onChange={(e) => setProfileDraft({ ...profileDraft, full_name: e.target.value })}
                />
              </div>
              <div>
                <label className="text-[11px] font-semibold text-slate-600">Department</label>
                <select
                  value={profileDraft.department_id || ''}
                  onChange={(e) => setProfileDraft({ ...profileDraft, department_id: e.target.value })}
                  className="w-full rounded-xl border border-slate-200 px-2.5 py-2 text-sm bg-white"
                >
                  <option value="">Unassigned</option>
                  {departments.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
                </select>
              </div>
              <div>
                <label className="text-[11px] font-semibold text-slate-600">Primary Role</label>
                <select
                  value={profileDraft.primary_role_id || ''}
                  onChange={(e) => setProfileDraft({ ...profileDraft, primary_role_id: e.target.value })}
                  className="w-full rounded-xl border border-slate-200 px-2.5 py-2 text-sm bg-white"
                >
                  {roles.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
                </select>
              </div>
              <div className="flex items-end">
                {canEditUsers && (
                  <Button
                    loading={savingDetail}
                    onClick={handleSaveUserProfileAndRole}
                    className="w-full bg-[#0F9D58] hover:bg-[#087540] text-white"
                  >
                    Save Profile &amp; Role
                  </Button>
                )}
              </div>
              <div className="md:col-span-4 flex flex-wrap items-center gap-2 pt-1">
                <span className="text-xs font-semibold text-slate-600 mr-1">Platforms:</span>
                {PLATFORM_OPTIONS.map((plat) => {
                  const checked = (profileDraft.allowed_platforms || []).includes(plat.id);
                  return (
                    <button
                      type="button"
                      key={plat.id}
                      onClick={() => {
                        setProfileDraft((prev) => {
                          const curr = prev.allowed_platforms || [];
                          const next = curr.includes(plat.id) ? curr.filter((x) => x !== plat.id) : [...curr, plat.id];
                          return { ...prev, allowed_platforms: next.length ? next : ['OWNER_WEB'] };
                        });
                      }}
                      className={cn(
                        'px-2.5 py-1 rounded-lg text-xs font-semibold border',
                        checked ? 'bg-emerald-50 border-[#0F9D58] text-[#087540]' : 'bg-white border-slate-200 text-slate-500'
                      )}
                    >
                      {plat.label}
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Security Actions */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-y border-slate-100 py-3">
              <div className="text-xs text-slate-600">
                Active Sessions: <strong>{selectedUserDetail.active_sessions?.length || 0}</strong> ·
                Effective Permissions: <strong>{selectedUserDetail.permissions?.effective?.length || 0}</strong>
              </div>
              <div className="flex flex-wrap gap-2">
                {canEditUsers && (
                  <Button size="sm" variant="outline" onClick={() => handleResetAccess(selectedUserDetail.id)} className="gap-1.5">
                    <KeyRound className="w-3.5 h-3.5" /> Reset Access Token
                  </Button>
                )}
                {canSuspend && (
                  <Button size="sm" variant="outline" onClick={() => handleRevokeAllSessions(selectedUserDetail.id)} className="text-red-600 border-red-200 gap-1.5">
                    <LogOut className="w-3.5 h-3.5" /> Force Logout All Sessions
                  </Button>
                )}
              </div>
            </div>

            {resetResult && (
              <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-900 space-y-1">
                <p className="font-bold">Temporary One-Time Reset Token Generated (expires {formatDate(resetResult.expires_at)}):</p>
                <code className="block bg-white px-2.5 py-1.5 rounded border border-amber-200 font-mono select-all">
                  {resetResult.reset_token}
                </code>
              </div>
            )}

            {/* User Permission Overrides (Inherited + GRANT - DENY) */}
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <div>
                  <h3 className="text-sm font-bold text-slate-900">Effective Permissions &amp; Explicit Overrides</h3>
                  <p className="text-xs text-slate-500">
                    Formula: <code>(Role Inherited + Explicit GRANT) - Explicit DENY</code>. Explicit DENY always wins.
                  </p>
                </div>
                {canEditUsers && (
                  <Button size="sm" loading={savingDetail} onClick={handleSaveUserOverrides} className="bg-[#0F9D58] hover:bg-[#087540] text-white">
                    Save Overrides
                  </Button>
                )}
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 max-h-72 overflow-y-auto pr-1">
                {Object.entries(catalogModules).map(([modName, perms]) => (
                  <div key={modName} className="rounded-xl border border-slate-200 p-3 bg-white space-y-1.5">
                    <p className="text-[11px] font-bold uppercase tracking-wider text-slate-700">{modName.replace('_', ' ')}</p>
                    {perms.map((p) => {
                      const inherited = (selectedUserDetail.permissions?.inherited || []).includes(p.code);
                      const draftEffect = overrideDraft[p.code] || null;
                      return (
                        <div key={p.code} className="flex items-center justify-between text-xs py-1 border-b border-slate-50 last:border-0">
                          <div className="pr-2">
                            <span className="font-medium text-slate-800">{p.label}</span>
                            {inherited && !draftEffect && (
                              <span className="ml-1.5 text-[10px] text-emerald-700 font-semibold">(Inherited)</span>
                            )}
                          </div>
                          <div className="flex items-center gap-1 shrink-0">
                            {['GRANT', 'DENY'].map((eff) => {
                              const active = draftEffect === eff;
                              return (
                                <button
                                  type="button"
                                  key={eff}
                                  disabled={!canEditUsers}
                                  onClick={() => {
                                    setOverrideDraft((prev) => ({
                                      ...prev,
                                      [p.code]: prev[p.code] === eff ? null : eff,
                                    }));
                                  }}
                                  className={cn(
                                    'px-2 py-0.5 rounded text-[10px] font-bold border transition-colors',
                                    active && eff === 'GRANT' && 'bg-[#0F9D58] border-[#0F9D58] text-white',
                                    active && eff === 'DENY' && 'bg-red-600 border-red-600 text-white',
                                    !active && 'bg-slate-50 border-slate-200 text-slate-500 hover:bg-slate-100'
                                  )}
                                >
                                  {eff}
                                </button>
                              );
                            })}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                ))}
              </div>
            </div>
          </div>
        )}
      </Modal>

      {/* CREATE CUSTOM ROLE MODAL */}
      <Modal
        open={newRoleModalOpen}
        onClose={() => setNewRoleModalOpen(false)}
        title="Create Custom Role"
        description="Define a new least-privilege tenant role; configure exact permissions after creation."
      >
        <form onSubmit={handleCreateCustomRole} className="p-6 space-y-4">
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Role Name *</label>
            <Input
              required
              value={newRoleForm.name}
              onChange={(e) => setNewRoleForm({ ...newRoleForm, name: e.target.value })}
              placeholder="e.g. Regional Compliance Officer"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Primary Department</label>
            <select
              value={newRoleForm.department_id}
              onChange={(e) => setNewRoleForm({ ...newRoleForm, department_id: e.target.value })}
              className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm bg-white"
            >
              <option value="">Any Department</option>
              {departments.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
            </select>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Description</label>
            <Input
              value={newRoleForm.description}
              onChange={(e) => setNewRoleForm({ ...newRoleForm, description: e.target.value })}
              placeholder="Summary of responsibilities"
            />
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setNewRoleModalOpen(false)}>Cancel</Button>
            <Button type="submit" className="bg-[#0F9D58] hover:bg-[#087540] text-white">Create Role</Button>
          </div>
        </form>
      </Modal>

      {/* CREATE DEPARTMENT MODAL */}
      <Modal
        open={deptModalOpen}
        onClose={() => setDeptModalOpen(false)}
        title="Create Department"
      >
        <form onSubmit={handleCreateDepartment} className="p-6 space-y-4">
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Department Name *</label>
            <Input
              required
              value={deptForm.name}
              onChange={(e) => setDeptForm({ ...deptForm, name: e.target.value })}
              placeholder="e.g. Cold Chain Operations"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Description</label>
            <Input
              value={deptForm.description}
              onChange={(e) => setDeptForm({ ...deptForm, description: e.target.value })}
              placeholder="Purpose of this team"
            />
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setDeptModalOpen(false)}>Cancel</Button>
            <Button type="submit" className="bg-[#0F9D58] hover:bg-[#087540] text-white">Create Department</Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
