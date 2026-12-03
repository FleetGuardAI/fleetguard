import api from './client';

const rawApiUrl = (import.meta.env.VITE_API_URL || '/api').trim();
const trimmedBase = rawApiUrl.replace(/\/+$/, '');
const API_BASE = (trimmedBase && !trimmedBase.endsWith('/api'))
  ? `${trimmedBase}/api`
  : (trimmedBase || '/api');

function cleanParams(params = {}) {
  return Object.fromEntries(
    Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== '')
  );
}

function getAuthToken() {
  try {
    return (
      localStorage.getItem('fleetguard_token') ||
      sessionStorage.getItem('fleetguard_token') ||
      ''
    );
  } catch {
    return '';
  }
}

export const auditApi = {
  listLogs: (params = {}) => {
    const qs = new URLSearchParams(cleanParams(params)).toString();
    return api.get(`/v1/audit/logs${qs ? `?${qs}` : ''}`);
  },

  getKpis: () => api.get('/v1/audit/kpis'),

  getFacets: () => api.get('/v1/audit/facets'),

  getTimeline: (params = {}) => {
    const qs = new URLSearchParams(cleanParams(params)).toString();
    return api.get(`/v1/audit/timeline${qs ? `?${qs}` : ''}`);
  },

  getLogDetail: (eventId) => api.get(`/v1/audit/logs/${eventId}`),

  listSecurityAlerts: (params = {}) => {
    const qs = new URLSearchParams(cleanParams(params)).toString();
    return api.get(`/v1/audit/security/alerts${qs ? `?${qs}` : ''}`);
  },

  updateSecurityAlertStatus: (alertId, payload) =>
    api.patch(`/v1/audit/security/alerts/${alertId}`, payload),

  verifyIntegrity: (limit = 1000) => api.get(`/v1/audit/integrity?limit=${limit}`),

  getPolicy: () => api.get('/v1/audit/policy'),

  updatePolicy: (payload) => api.put('/v1/audit/policy', payload),

  downloadExport: async (format, params = {}) => {
    const tzOffsetMinutes = -new Date().getTimezoneOffset();
    const qs = new URLSearchParams(
      cleanParams({ ...params, tz_offset_minutes: tzOffsetMinutes })
    ).toString();
    const token = getAuthToken();
    const res = await fetch(`${API_BASE}/v1/audit/export/${format}${qs ? `?${qs}` : ''}`, {
      method: 'GET',
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) {
      let msg = `Export failed (${res.status})`;
      try {
        const errData = await res.json();
        msg = errData.detail || errData.message || msg;
      } catch {
        // ignore JSON parse errors
      }
      const err = new Error(msg);
      err.status = res.status;
      throw err;
    }
    const blob = await res.blob();
    const disp = res.headers.get('Content-Disposition') || '';
    const match = disp.match(/filename="?([^"]+)"?/i);
    const ext = format === 'pdf' ? 'pdf' : 'csv';
    const fallbackName = `vahan_audit_${new Date().toISOString().split('T')[0]}.${ext}`;
    return {
      blob,
      filename: match ? match[1] : fallbackName,
    };
  },
};

export default auditApi;
