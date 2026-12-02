import api from './client';

const rawApiUrl = (import.meta.env.VITE_API_URL || '/api').trim();
const trimmedBase = rawApiUrl.replace(/\/+$/, '');
const API_BASE = (trimmedBase && !trimmedBase.endsWith('/api'))
  ? `${trimmedBase}/api`
  : (trimmedBase || '/api');

async function publicFetch(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || res.statusText || 'Request failed');
  }
  return data;
}

export const iamApi = {
  getSummary: () => api.get('/v1/iam/summary'),

  // Users Directory & Overrides
  listUsers: (params = {}) => {
    const clean = Object.fromEntries(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== ''));
    const qs = new URLSearchParams(clean).toString();
    return api.get(`/v1/iam/users${qs ? `?${qs}` : ''}`);
  },
  getUser: (userId) => api.get(`/v1/iam/users/${userId}`),
  updateUser: (userId, payload) => api.patch(`/v1/iam/users/${userId}`, payload),
  assignRole: (userId, payload) => api.post(`/v1/iam/users/${userId}/assign-role`, payload),
  updateUserPermissions: (userId, overrides) => api.put(`/v1/iam/users/${userId}/permissions`, { overrides }),
  updateUserStatus: (userId, payload) => api.post(`/v1/iam/users/${userId}/status`, payload),
  revokeUserSessions: (userId) => api.post(`/v1/iam/users/${userId}/revoke-sessions`, {}),
  revokeSession: (sessionId) => api.post(`/v1/iam/sessions/${sessionId}/revoke`, {}),
  resetUserAccess: (userId) => api.post(`/v1/iam/users/${userId}/reset-access`, {}),
  deactivateUser: (userId) => api.delete(`/v1/iam/users/${userId}`),

  // Invitations & Onboarding
  listInvitations: (params = {}) => {
    const clean = Object.fromEntries(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== ''));
    const qs = new URLSearchParams(clean).toString();
    return api.get(`/v1/iam/invitations${qs ? `?${qs}` : ''}`);
  },
  createInvitation: (payload) => api.post('/v1/iam/invitations', payload),
  resendInvitation: (invitationId) => api.post(`/v1/iam/invitations/${invitationId}/resend`, {}),
  generateInviteQr: (invitationId) => api.post(`/v1/iam/invitations/${invitationId}/generate-qr`, {}),
  revokeInvitation: (invitationId) => api.post(`/v1/iam/invitations/${invitationId}/revoke`, {}),
  previewInvitation: (token, isQr = false) => {
    const param = isQr ? `qr_token=${encodeURIComponent(token)}` : `token=${encodeURIComponent(token)}`;
    return publicFetch(`/v1/iam/invitations/preview?${param}`);
  },
  acceptInvitation: (payload) => publicFetch('/v1/iam/invitations/accept', { method: 'POST', body: JSON.stringify(payload) }),
  verifyStaffQr: (payload) => publicFetch('/v1/iam/invitations/qr-verify', { method: 'POST', body: JSON.stringify(payload) }),

  // Roles & Granular Matrix
  getPermissionsCatalog: () => api.get('/v1/iam/permissions'),
  listRoles: () => api.get('/v1/iam/roles'),
  createRole: (payload) => api.post('/v1/iam/roles', payload),
  updateRole: (roleId, payload) => api.patch(`/v1/iam/roles/${roleId}`, payload),
  duplicateRole: (roleId, name) => {
    const qs = name ? `?name=${encodeURIComponent(name)}` : '';
    return api.post(`/v1/iam/roles/${roleId}/duplicate${qs}`, {});
  },
  deleteRole: (roleId) => api.delete(`/v1/iam/roles/${roleId}`),

  // Departments
  listDepartments: () => api.get('/v1/iam/departments'),
  createDepartment: (payload) => api.post('/v1/iam/departments', payload),
  updateDepartment: (deptId, payload) => api.patch(`/v1/iam/departments/${deptId}`, payload),
  deleteDepartment: (deptId) => api.delete(`/v1/iam/departments/${deptId}`),

  // Audit Logs
  listAuditLogs: (params = {}) => {
    const clean = Object.fromEntries(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== ''));
    const qs = new URLSearchParams(clean).toString();
    return api.get(`/v1/iam/audit-logs${qs ? `?${qs}` : ''}`);
  },
};

export default iamApi;
