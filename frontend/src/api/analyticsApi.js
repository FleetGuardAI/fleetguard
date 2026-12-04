import api from './client';

const rawApiUrl = (import.meta.env.VITE_API_URL || '/api').trim();
const trimmedBase = rawApiUrl.replace(/\/+$/, '');
const API_BASE = (trimmedBase && !trimmedBase.endsWith('/api'))
  ? `${trimmedBase}/api`
  : (trimmedBase || '/api');

function cleanParams(params = {}) {
  return Object.fromEntries(
    Object.entries(params).filter(([k, v]) => v !== undefined && v !== null && v !== '' && (k === 'period' || v !== 'all'))
  );
}

function getAuthHeader() {
  try {
    const localToken = localStorage.getItem('fleetguard_token');
    const sessionToken = sessionStorage.getItem('fleetguard_token');
    const token = localToken || sessionToken;
    if (!token) return {};
    const tokenType = localToken
      ? localStorage.getItem('fleetguard_token_type') || 'Bearer'
      : sessionStorage.getItem('fleetguard_token_type') || 'Bearer';
    return { Authorization: `${tokenType} ${token}` };
  } catch {
    return {};
  }
}

async function fetchBinaryDownload(path, fallbackFilename) {
  const res = await fetch(`${API_BASE}${path}`, {
    method: 'GET',
    headers: getAuthHeader(),
  });
  if (!res.ok) {
    let msg = `Download failed (${res.status})`;
    try {
      const errData = await res.json();
      msg = errData.detail || errData.message || msg;
    } catch {
      // ignore json parse errors
    }
    const err = new Error(msg);
    err.status = res.status;
    throw err;
  }
  const blob = await res.blob();
  const disp = res.headers.get('Content-Disposition') || '';
  const match = disp.match(/filename="?([^"]+)"?/i);
  return {
    blob,
    filename: match ? match[1] : fallbackFilename,
  };
}

export const analyticsApi = {
  getOverview: (params = {}, options = {}) => {
    const qs = new URLSearchParams(cleanParams(params)).toString();
    return api.get(`/v1/analytics/overview${qs ? `?${qs}` : ''}`, options);
  },

  getFinancial: (params = {}, options = {}) => {
    const qs = new URLSearchParams(cleanParams(params)).toString();
    return api.get(`/v1/analytics/financial${qs ? `?${qs}` : ''}`, options);
  },

  getFleetVehicles: (params = {}, options = {}) => {
    const qs = new URLSearchParams(cleanParams(params)).toString();
    return api.get(`/v1/analytics/fleet${qs ? `?${qs}` : ''}`, options);
  },

  getDrivers: (params = {}, options = {}) => {
    const qs = new URLSearchParams(cleanParams(params)).toString();
    return api.get(`/v1/analytics/drivers${qs ? `?${qs}` : ''}`, options);
  },

  getFuel: (params = {}, options = {}) => {
    const qs = new URLSearchParams(cleanParams(params)).toString();
    return api.get(`/v1/analytics/fuel${qs ? `?${qs}` : ''}`, options);
  },

  getRoutes: (params = {}, options = {}) => {
    const qs = new URLSearchParams(cleanParams(params)).toString();
    return api.get(`/v1/analytics/routes${qs ? `?${qs}` : ''}`, options);
  },

  getMaintenance: (params = {}, options = {}) => {
    const qs = new URLSearchParams(cleanParams(params)).toString();
    return api.get(`/v1/analytics/maintenance${qs ? `?${qs}` : ''}`, options);
  },

  getCompliance: (params = {}, options = {}) => {
    const qs = new URLSearchParams(cleanParams(params)).toString();
    return api.get(`/v1/analytics/compliance${qs ? `?${qs}` : ''}`, options);
  },

  // Exports
  downloadInstantExport: (format, params = {}) => {
    const fmt = String(format || 'PDF').toUpperCase();
    const qs = new URLSearchParams(cleanParams({ ...params, file_format: fmt })).toString();
    const ext = fmt === 'EXCEL' || fmt === 'XLSX' ? 'xlsx' : fmt.toLowerCase();
    return fetchBinaryDownload(
      `/v1/analytics/export${qs ? `?${qs}` : ''}`,
      `vahan_report_${new Date().toISOString().split('T')[0]}.${ext}`
    );
  },

  // Builder, Configs & Archive
  listTemplates: (options = {}) => api.get('/v1/analytics/reports/templates', options),
  previewReport: (payload, options = {}) => api.post('/v1/analytics/reports/preview', payload, options),
  generateReport: (payload) => api.post('/v1/analytics/reports/generate', payload),

  listSavedConfigs: (options = {}) => api.get('/v1/analytics/reports/configs', options),
  saveConfig: (payload) => api.post('/v1/analytics/reports/configs', payload),
  deleteSavedConfig: (configId) => api.delete(`/v1/analytics/reports/configs/${configId}`),

  listArchivedReports: (params = {}, options = {}) => {
    const qs = new URLSearchParams(cleanParams(params)).toString();
    return api.get(`/v1/analytics/reports${qs ? `?${qs}` : ''}`, options);
  },
  getArchivedReportDetail: (reportId, options = {}) => api.get(`/v1/analytics/reports/${reportId}`, options),
  downloadArchivedReport: (reportId, fallbackName = 'vahan_report.pdf') =>
    fetchBinaryDownload(`/v1/analytics/reports/${reportId}/download`, fallbackName),
  regenerateArchivedReport: (reportId) => api.post(`/v1/analytics/reports/${reportId}/regenerate`, {}),
  deleteArchivedReport: (reportId) => api.delete(`/v1/analytics/reports/${reportId}`),

  // Schedules
  listSchedules: (options = {}) => api.get('/v1/analytics/schedules', options),
  createSchedule: (payload) => api.post('/v1/analytics/schedules', payload),
  updateSchedule: (scheduleId, payload) => api.patch(`/v1/analytics/schedules/${scheduleId}`, payload),
  runScheduleNow: (scheduleId) => api.post(`/v1/analytics/schedules/${scheduleId}/run-now`, {}),
  deleteSchedule: (scheduleId) => api.delete(`/v1/analytics/schedules/${scheduleId}`),
};

export default analyticsApi;
