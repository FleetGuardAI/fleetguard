/**
 * the vahan API Client
 * Fetch wrapper for communicating with the FastAPI backend.
 * @module api/client
 */


const rawApiUrl = (import.meta.env.VITE_API_URL || '/api').trim();
const trimmedBase = rawApiUrl.replace(/\/+$/, '').replace(/\/v1$/i, '');
export const API_BASE = (trimmedBase && !trimmedBase.endsWith('/api'))
  ? `${trimmedBase}/api`
  : (trimmedBase || '/api');


export class ApiError extends Error {
  constructor(message, { status = 0, statusText = '', data = null, detail = null, isNetworkError = false } = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.statusText = statusText;
    this.data = data;
    this.detail = detail;
    this.isNetworkError = isNetworkError;
  }
}

function getApiErrorMessage(error, status = 0) {
  let detailMsg = '';
  if (error?.detail) {
    if (typeof error.detail === 'string') {
      detailMsg = error.detail;
    } else if (Array.isArray(error.detail)) {
      detailMsg = error.detail
        .map(item => {
          if (typeof item === 'string') return item;
          if (item.loc) return `${item.loc.filter(Boolean).join('.')}: ${item.msg}`;
          return item.msg || item.message || JSON.stringify(item);
        })
        .join('; ');
    } else if (typeof error.detail === 'object') {
      detailMsg = error.detail.message || error.detail.error || JSON.stringify(error.detail);
    } else {
      detailMsg = String(error.detail);
    }
  } else if (error?.message) {
    detailMsg = error.message;
  }

  if (status === 400) return detailMsg || 'Bad request. Please verify the submitted data.';
  if (status === 401) return detailMsg || 'Your session has expired. Please log in again.';
  if (status === 403) return detailMsg || 'Permission denied. You are not authorized for this action.';
  if (status === 404) return detailMsg || 'Requested resource or endpoint was not found.';
  if (status === 409) return detailMsg || 'Conflict detected. A duplicate record already exists.';
  if (status === 422) return detailMsg || 'Validation failed. Please check field formats.';
  if (status >= 500) return detailMsg ? `Server error (${status}): ${detailMsg}` : `Server error (${status}). Please try again shortly.`;
  return detailMsg || 'An unexpected error occurred.';
}

export function resolveAbortSignal(candidate) {
  if (!candidate) return undefined;
  if (typeof AbortSignal !== 'undefined' && candidate instanceof AbortSignal) {
    return candidate;
  }
  if (typeof candidate === 'object' && candidate !== null && 'signal' in candidate) {
    return resolveAbortSignal(candidate.signal);
  }
  return undefined;
}

const MUTATING_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);
const DEFAULT_REQUEST_TIMEOUT_MS = 45000;
let activeRefreshPromise = null;
let inMemoryCsrfToken = null;
let refreshAttemptBlocked = false;

const CSRF_SESSION_KEY = 'fg_csrf_token';

function isPublicAuthRoutePath(pathname = '') {
  if (!pathname) return false;
  return (
    pathname === '/' ||
    pathname.startsWith('/login') ||
    pathname.startsWith('/plans') ||
    pathname.startsWith('/request-plan') ||
    pathname.startsWith('/register') ||
    pathname.startsWith('/forgot-password') ||
    pathname.startsWith('/accept-invite') ||
    pathname.startsWith('/downloads') ||
    pathname.startsWith('/track/') ||
    pathname.startsWith('/bridge/')
  );
}

export function resetRefreshAttemptGuard() {
  refreshAttemptBlocked = false;
}

export function captureCsrfFromResponse(response) {
  const token = response?.headers?.get?.('X-CSRF-Token');
  if (token && String(token).trim()) {
    const clean = String(token).trim();
    inMemoryCsrfToken = clean;
    try {
      if (typeof sessionStorage !== 'undefined') {
        sessionStorage.setItem(CSRF_SESSION_KEY, clean);
      }
    } catch {
      // ignore storage errors in restricted contexts
    }
  }
}

function raceWithTimeout(fetchPromise, timeoutMs) {
  if (typeof timeoutMs !== 'number' || timeoutMs <= 0) {
    return fetchPromise;
  }
  let timer = null;
  const timeoutPromise = new Promise((_, reject) => {
    timer = setTimeout(() => {
      reject(
        new ApiError('Request timed out while waiting for the server. Please try again.', {
          status: 408,
          isNetworkError: true,
        })
      );
    }, timeoutMs);
  });
  return Promise.race([fetchPromise, timeoutPromise]).finally(() => {
    if (timer) clearTimeout(timer);
  });
}

export function getCookieValue(name) {
  if (typeof document === 'undefined' || !document.cookie) return null;
  const prefix = `${name}=`;
  const parts = document.cookie.split(';');
  for (let i = 0; i < parts.length; i += 1) {
    const trimmed = parts[i].trim();
    if (trimmed.startsWith(prefix)) {
      return decodeURIComponent(trimmed.slice(prefix.length));
    }
  }
  return null;
}

export function getCsrfHeaders(method = 'GET') {
  const upper = String(method || 'GET').toUpperCase();
  if (!MUTATING_METHODS.has(upper)) return {};
  let cachedSessionCsrf = null;
  try {
    if (typeof sessionStorage !== 'undefined') {
      cachedSessionCsrf = sessionStorage.getItem(CSRF_SESSION_KEY);
    }
  } catch {
    cachedSessionCsrf = null;
  }
  const csrfToken = getCookieValue('fg_csrf_token') || inMemoryCsrfToken || cachedSessionCsrf;
  return csrfToken ? { 'X-CSRF-Token': csrfToken } : {};
}

export function clearLegacyAuthStorage() {
  inMemoryCsrfToken = null;
  if (typeof localStorage !== 'undefined') {
    localStorage.removeItem('fleetguard_token');
    localStorage.removeItem('fleetguard_token_type');
    localStorage.removeItem('fleetguard_user');
  }
  if (typeof sessionStorage !== 'undefined') {
    sessionStorage.removeItem('fleetguard_token');
    sessionStorage.removeItem('fleetguard_token_type');
    sessionStorage.removeItem('fleetguard_user');
    sessionStorage.removeItem(CSRF_SESSION_KEY);
  }
}

export async function refreshSessionCookie() {
  if (refreshAttemptBlocked) return false;
  if (activeRefreshPromise) return activeRefreshPromise;
  activeRefreshPromise = (async () => {
    try {
      const res = await fetch(`${API_BASE}/v1/auth/refresh`, {
        method: 'POST',
        credentials: 'include',
        headers: {
          'Content-Type': 'application/json',
          'X-Client-Type': 'web',
          ...getCsrfHeaders('POST'),
        },
        body: JSON.stringify({}),
      });
      captureCsrfFromResponse(res);
      if (!res.ok) {
        if (res.status === 401 || res.status === 403) {
          refreshAttemptBlocked = true;
          clearLegacyAuthStorage();
        }
        return false;
      }
      refreshAttemptBlocked = false;
      return true;
    } catch {
      return false;
    } finally {
      activeRefreshPromise = null;
    }
  })();
  return activeRefreshPromise;
}

function redirectToExpiredLogin() {
  clearLegacyAuthStorage();
  if (typeof window !== 'undefined' && !isPublicAuthRoutePath(window.location.pathname)) {
    window.location.href = '/login?expired=true';
  }
}

export async function uploadAuthenticatedFormData(endpointPath, formData, fallbackError = 'Upload failed') {
  const cleanPath = endpointPath.startsWith('/') ? endpointPath : `/${endpointPath}`;
  const runUpload = () =>
    fetch(`${API_BASE}${cleanPath}`, {
      method: 'POST',
      credentials: 'include',
      headers: {
        ...getCsrfHeaders('POST'),
      },
      body: formData,
    });

  let res = await runUpload();
  if (res.status === 401) {
    const refreshed = await refreshSessionCookie();
    if (refreshed) {
      res = await runUpload();
    } else {
      redirectToExpiredLogin();
    }
  }
  if (!res.ok) {
    let msg = `${fallbackError} (${res.status})`;
    try {
      const errData = await res.json();
      msg = errData.detail || errData.message || msg;
    } catch {
      // ignore non-JSON error payloads
    }
    throw new Error(msg);
  }
  return await res.json();
}

/**
 * @param {string} endpoint - API path (e.g. '/dashboard/kpis')
 * @param {RequestInit} [options] - Fetch options
 * @returns {Promise<any>}
 */
async function request(endpoint, options = {}) {
  let cleanEndpoint = endpoint.startsWith('/') ? endpoint : `/${endpoint}`;
  if (API_BASE.endsWith('/api') && cleanEndpoint.startsWith('/api/')) {
    cleanEndpoint = cleanEndpoint.substring(4);
  }
  const url = `${API_BASE}${cleanEndpoint}`;

  const method = String(options.method || 'GET').toUpperCase();
  const isFormData = typeof FormData !== 'undefined' && options.body instanceof FormData;
  const headers = {
    ...(isFormData ? {} : { 'Content-Type': 'application/json' }),
    ...getCsrfHeaders(method),
    ...options.headers,
  };
  if (isFormData && headers['Content-Type']) {
    delete headers['Content-Type'];
  }

  // Safely extract signal: only attach if candidate resolves to a valid native AbortSignal
  const { signal: rawSignal, _retriedAfterRefresh, ...safeOptions } = options;
  const config = {
    ...safeOptions,
    method,
    credentials: 'include',
    headers,
  };

  const validSignal = resolveAbortSignal(rawSignal);
  if (validSignal) {
    config.signal = validSignal;
  }

  const timeoutMs = options.timeoutMs ?? DEFAULT_REQUEST_TIMEOUT_MS;

  try {
    const response = await raceWithTimeout(fetch(url, config), timeoutMs);
    captureCsrfFromResponse(response);
    if (response.status === 401) {
      const canAttemptRefresh =
        !_retriedAfterRefresh &&
        !cleanEndpoint.startsWith('/v1/auth/refresh') &&
        !cleanEndpoint.startsWith('/v1/auth/login') &&
        !cleanEndpoint.startsWith('/v1/auth/register') &&
        !cleanEndpoint.startsWith('/v1/subscriptions/plans') &&
        !cleanEndpoint.startsWith('/v1/subscriptions/estimate') &&
        !cleanEndpoint.startsWith('/v1/subscriptions/requests');
      if (canAttemptRefresh) {
        const refreshed = await refreshSessionCookie();
        if (refreshed) {
          return await request(endpoint, { ...options, _retriedAfterRefresh: true });
        }
      }
      redirectToExpiredLogin();
      throw new ApiError('Your session has expired. Please log in again.', {
        status: 401,
        statusText: response.statusText,
      });
    }
    if (!response.ok) {
      const errorData = await response.json().catch(() => ({ detail: response.statusText }));
      const message = getApiErrorMessage(errorData, response.status);
      throw new ApiError(message, {
        status: response.status,
        statusText: response.statusText,
        data: errorData,
        detail: errorData.detail,
      });
    }
    if (response.status === 204) return null;
    
    const data = await response.json();
    return data;
  } catch (err) {
    if (err?.name === 'AbortError') {
      throw err;
    }
    if (err instanceof ApiError) {
      console.warn(`[the vahan API] ${endpoint} failed (${err.status}):`, err.message);
      throw err;
    }
    const networkErr = new ApiError(
      'Network error: Unable to reach the server. Please check your internet connection.',
      { status: 0, isNetworkError: true, data: { originalMessage: err.message } }
    );
    console.warn(`[the vahan API] ${endpoint} network failure:`, err.message);
    throw networkErr;
  }
}

async function uploadCopilotMultipart(path, formData) {
  const url = `${API_BASE}${path}`;
  const executeFetch = () =>
    fetch(url, {
      method: 'POST',
      credentials: 'include',
      headers: {
        ...getCsrfHeaders('POST'),
      },
      body: formData,
    });

  let response = await executeFetch();
  captureCsrfFromResponse(response);
  if (response.status === 401) {
    const refreshed = await refreshSessionCookie();
    if (refreshed) {
      response = await executeFetch();
      captureCsrfFromResponse(response);
    } else {
      redirectToExpiredLogin();
      throw new ApiError('Your session has expired. Please log in again.', {
        status: 401,
        statusText: response.statusText,
      });
    }
  }

  if (!response.ok) {
    const errorData = await response.json().catch(() => ({ detail: response.statusText }));
    throw new ApiError(getApiErrorMessage(errorData, response.status), {
      status: response.status,
      statusText: response.statusText,
      data: errorData,
      detail: errorData.detail,
    });
  }

  return await response.json();
}

export async function fetchAuthenticatedBlob(endpoint) {
  let cleanEndpoint = endpoint.startsWith('/') ? endpoint : `/${endpoint}`;
  if (API_BASE.endsWith('/api') && cleanEndpoint.startsWith('/api/')) {
    cleanEndpoint = cleanEndpoint.substring(4);
  }
  const url = `${API_BASE}${cleanEndpoint}`;

  const runFetch = () =>
    raceWithTimeout(
      fetch(url, {
        method: 'GET',
        credentials: 'include',
        headers: {
          ...getCsrfHeaders('GET'),
        },
      }),
      DEFAULT_REQUEST_TIMEOUT_MS
    );

  let response = await runFetch();
  captureCsrfFromResponse(response);
  if (response.status === 401) {
    const refreshed = await refreshSessionCookie();
    if (refreshed) {
      response = await runFetch();
      captureCsrfFromResponse(response);
    } else {
      redirectToExpiredLogin();
      throw new ApiError('Your session has expired. Please log in again.', {
        status: 401,
        statusText: response.statusText,
      });
    }
  }
  if (!response.ok) {
    const errData = await response.json().catch(() => ({ detail: response.statusText }));
    throw new ApiError(getApiErrorMessage(errData, response.status), {
      status: response.status,
      statusText: response.statusText,
      data: errData,
      detail: errData?.detail,
    });
  }
  const blob = await response.blob();
  const disp = response.headers.get('Content-Disposition') || '';
  const match = disp.match(/filename="?([^"]+)"?/i);
  return {
    blob,
    filename: match ? match[1] : null,
    contentType: response.headers.get('Content-Type') || blob.type || 'application/octet-stream',
  };
}

const api = {
  // Generic methods
  get: (url, options = {}) => request(url, { ...options, method: 'GET' }),
  post: (url, body, options = {}) =>
    request(url, {
      ...options,
      method: 'POST',
      body: typeof FormData !== 'undefined' && body instanceof FormData ? body : JSON.stringify(body),
    }),
  put: (url, body, options = {}) => request(url, { ...options, method: 'PUT', body: JSON.stringify(body) }),
  patch: (url, body, options = {}) => request(url, { ...options, method: 'PATCH', body: JSON.stringify(body) }),
  delete: (url, options = {}) => request(url, { ...options, method: 'DELETE' }),

  // ── Dashboard (existing) ───────────────────────────────────
  dashboard: {
    getKPIs: () => request('/dashboard/kpis'),
    getRecentActivity: (limit = 20) => request(`/dashboard/recent-activity?limit=${limit}`),
  },

  // ── Tickets (existing) ────────────────────────────────────
  tickets: {
    list: (params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/tickets${query ? `?${query}` : ''}`);
    },
    get: (id) => request(`/tickets/${id}`),
    create: (data) => request('/tickets', { method: 'POST', body: JSON.stringify(data) }),
    action: (id, payload) =>
      request(`/tickets/${id}/action`, { method: 'POST', body: JSON.stringify(payload) }),
  },

  // ── Support Tickets (/api/v1/support/tickets) ──────────────
  support: {
    list: (params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/support/tickets${query ? `?${query}` : ''}`);
    },
    get: (id) => request(`/v1/support/tickets/${id}`),
    create: (data) => request('/v1/support/tickets', { method: 'POST', body: JSON.stringify(data) }),
    getMessages: (id) => request(`/v1/support/tickets/${id}/messages`),
    sendMessage: (id, data) => request(`/v1/support/tickets/${id}/messages`, { method: 'POST', body: JSON.stringify(data) }),
  },

  // ── Drivers (/api/v1/drivers) ─────────────────
  drivers: {
    list: (params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/drivers${query ? `?${query}` : ''}`);
    },
    get: (id) => request(`/v1/drivers/${id}`),
    create: (data) => request('/v1/drivers', { method: 'POST', body: JSON.stringify(data) }),
    update: (id, data) => request(`/v1/drivers/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
    delete: (id) => request(`/v1/drivers/${id}`, { method: 'DELETE' }),
  },

  // ── Vehicles (/api/v1/vehicles) ───────────────────
  trucks: {
    list: (params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/vehicles${query ? `?${query}` : ''}`);
    },
    get: (id) => request(`/v1/vehicles/${id}`),
    create: (data) => request('/v1/vehicles', { method: 'POST', body: JSON.stringify(data) }),
    update: (id, data) => request(`/v1/vehicles/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
    delete: (id) => request(`/v1/vehicles/${id}`, { method: 'DELETE' }),
  },

  // ── Copilot (/api/v1/copilot) ─────────────────
  copilot: {
    getMorningBriefing: (limit = 5) => request(`/v1/copilot/morning-briefing?limit=${limit}`),
    saveFindingResolution: (data) =>
      request('/v1/copilot/findings/resolutions', { method: 'POST', body: JSON.stringify(data) }),
    getFindingResolutions: (params = {}) => {
      const q = new URLSearchParams(params).toString();
      return request(`/v1/copilot/findings/resolutions${q ? `?${q}` : ''}`);
    },
    deleteFindingResolution: (findingKey) =>
      request(`/v1/copilot/findings/resolutions/${encodeURIComponent(findingKey)}`, {
        method: 'DELETE',
      }),
    chat: (data) => request('/v1/copilot/chat', { method: 'POST', body: JSON.stringify(data) }),
    extractReceipt: (formData) => uploadCopilotMultipart('/v1/copilot/receipts/extract', formData),
    transcribeVoice: (formData) => uploadCopilotMultipart('/v1/copilot/voice/transcribe', formData),
    chatStream: async (data, { signal, onEvent } = {}) => {
      const url = `${API_BASE}/v1/copilot/chat/stream`;
      const validSignal = resolveAbortSignal(signal);
      const executeFetch = () =>
        fetch(url, {
          method: 'POST',
          credentials: 'include',
          headers: {
            'Content-Type': 'application/json',
            Accept: 'text/event-stream',
            ...getCsrfHeaders('POST'),
          },
          body: JSON.stringify(data),
          ...(validSignal ? { signal: validSignal } : {}),
        });

      let response = await executeFetch();
      if (response.status === 401) {
        const refreshed = await refreshSessionCookie();
        if (refreshed) {
          response = await executeFetch();
        } else {
          redirectToExpiredLogin();
          throw new ApiError('Your session has expired. Please log in again.', {
            status: 401,
            statusText: response.statusText,
          });
        }
      }

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({ detail: response.statusText }));
        throw new ApiError(getApiErrorMessage(errorData, response.status), {
          status: response.status,
          statusText: response.statusText,
          data: errorData,
          detail: errorData.detail,
        });
      }

      if (!response.body || typeof response.body.getReader !== 'function') {
        throw new ApiError('Streaming response body is unavailable.', { status: response.status });
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder('utf-8');
      let buffer = '';

      const dispatchFrame = (rawFrame) => {
        const lines = rawFrame.split('\n');
        let eventName = 'message';
        const dataLines = [];
        for (const line of lines) {
          if (!line || line.startsWith(':')) continue;
          if (line.startsWith('event:')) {
            eventName = line.slice(6).trim();
          } else if (line.startsWith('data:')) {
            dataLines.push(line.slice(5).trimStart());
          }
        }
        if (dataLines.length === 0) return;
        const dataStr = dataLines.join('\n');
        let parsed = dataStr;
        try {
          parsed = JSON.parse(dataStr);
        } catch {
          // pass raw string if non-JSON
        }
        onEvent?.(eventName, parsed);
      };

      while (true) {
        const { done, value } = await reader.read();
        if (done) {
          buffer += decoder.decode().replace(/\r\n/g, '\n');
          if (buffer.trim()) {
            dispatchFrame(buffer);
          }
          break;
        }
        buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n');
        let sepIdx = buffer.indexOf('\n\n');
        while (sepIdx !== -1) {
          const frame = buffer.slice(0, sepIdx);
          buffer = buffer.slice(sepIdx + 2);
          if (frame.trim()) {
            dispatchFrame(frame);
          }
          sepIdx = buffer.indexOf('\n\n');
        }
      }
    },
    getConversations: (params = {}) => {
      const q = new URLSearchParams(params).toString();
      return request(`/v1/copilot/conversations${q ? `?${q}` : ''}`);
    },
    getConversation: (id) => request(`/v1/copilot/conversations/${id}`),
    createConversation: (data = {}) => request('/v1/copilot/conversations', { method: 'POST', body: JSON.stringify(data) }),
    updateConversationTitle: (id, data) => request(`/v1/copilot/conversations/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
    deleteConversation: (id) => request(`/v1/copilot/conversations/${id}`, { method: 'DELETE' }),
    clearConversations: () => request('/v1/copilot/conversations', { method: 'DELETE' }),
  },

  // ── Fuel Intelligence & Telematics ─────────────────────────────
  fuel: {
    getDashboard: (params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/fuel/dashboard${query ? `?${query}` : ''}`);
    },
    getAnalytics: (params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/fuel/analytics${query ? `?${query}` : ''}`);
    },
    getVehicles: () => request('/v1/fuel/vehicles'),
    getVehicleDetail: (truckId) => request(`/v1/fuel/vehicles/${truckId}`),
    getSensors: () => request('/v1/fuel/sensors'),
    registerSensor: (data) => request('/v1/fuel/sensors', { method: 'POST', body: JSON.stringify(data) }),
    calibrateSensor: (sensorId, data) => request(`/v1/fuel/sensors/${sensorId}/calibrate`, { method: 'POST', body: JSON.stringify(data) }),
    testSensor: (sensorId) => request(`/v1/fuel/sensors/${sensorId}/test`, { method: 'POST' }),
    getLogs: (truckId, hours = 24) => request(`/v1/fuel/logs/${truckId}?hours=${hours}`),
    getTransactions: (params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/fuel/transactions${query ? `?${query}` : ''}`);
    },
    createTransaction: (data, options = {}) =>
      request('/v1/fuel/transactions', {
        method: 'POST',
        body: JSON.stringify(data),
        ...options,
      }),
    getChartData: (truckId, hours = 24) => request(`/v1/fuel/chart/${truckId}?hours=${hours}`),
    getAlerts: (params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/fuel/alerts${query ? `?${query}` : ''}`);
    },
    acknowledgeAlert: (alertId) => request(`/v1/fuel/alerts/${alertId}/acknowledge`, { method: 'POST' }),
    resolveAlert: (alertId, data = {}) => request(`/v1/fuel/alerts/${alertId}/resolve`, { method: 'POST', body: JSON.stringify(data) }),
    ingest: (data) => request('/v1/fuel/ingest', { method: 'POST', body: JSON.stringify(data) }),
    exportReport: (params = {}) => {
      const query = new URLSearchParams(params).toString();
      return `/v1/fuel/reports/export${query ? `?${query}` : ''}`;
    },
  },

  // ── Trip Domain (NEW - /api/v1/trips) ──────────────────────
  trips: {
    list: (params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/trips${query ? `?${query}` : ''}`);
    },
    get: (id) => request(`/v1/trips/${id}`),
    create: (data) => request('/v1/trips', { method: 'POST', body: JSON.stringify(data) }),
    update: (id, data) => request(`/v1/trips/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
    search: (params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/trips/search${query ? `?${query}` : ''}`);
    },
    byVehicle: (vehicleId, params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/vehicles/${vehicleId}/trips${query ? `?${query}` : ''}`);
    },
    byDriver: (driverId, params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/drivers/${driverId}/trips${query ? `?${query}` : ''}`);
    },
    intelligence: (tripId) => request(`/v1/trips/${tripId}/intelligence`),
  },

  // ── Expense Domain (/api/v1/expenses) ─────────
  expenses: {
    list: (params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/expenses/search${query ? `?${query}` : ''}`);
    },
    get: (id) => request(`/v1/expenses/${id}`),
    create: (data) => request('/v1/expenses', { method: 'POST', body: JSON.stringify(data) }),
    update: (id, data) => request(`/v1/expenses/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
    delete: (id) => request(`/v1/expenses/${id}`, { method: 'DELETE' }),
    approve: (id, data = {}) => request(`/v1/expenses/${id}/approve`, { method: 'POST', body: JSON.stringify(data) }),
    reject: (id, data) => request(`/v1/expenses/${id}/reject`, { method: 'POST', body: JSON.stringify(data) }),
    requestCorrection: (id, data) => request(`/v1/expenses/${id}/request-correction`, { method: 'POST', body: JSON.stringify(data) }),
    pay: (id, data) => request(`/v1/expenses/${id}/pay`, { method: 'POST', body: JSON.stringify(data) }),
    cancel: (id, data = {}) => request(`/v1/expenses/${id}/cancel`, { method: 'POST', body: JSON.stringify(data) }),
    history: (id) => request(`/v1/expenses/${id}/history`),
    analytics: (params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/expenses/analytics${query ? `?${query}` : ''}`);
    },
    categories: () => request('/v1/expenses/categories'),
    receipt: (id) => request(`/v1/expenses/${id}/receipt`),
    uploadReceipt: (formData) =>
      uploadAuthenticatedFormData('/v1/expenses/receipt/upload', formData, 'Receipt upload failed'),
    byVehicle: (vehicleId, params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/vehicles/${vehicleId}/expenses${query ? `?${query}` : ''}`);
    },
    byDriver: (driverId, params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/drivers/${driverId}/expenses${query ? `?${query}` : ''}`);
    },
    byTrip: (tripId, params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/trips/${tripId}/expenses${query ? `?${query}` : ''}`);
    },
  },

  // ── SOS / Emergency (NEW - /api/v1/sos) ─────────
  sos: {
    list: (params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/sos/active${query ? `?${query}` : ''}`);
    },
    resolve: (id, notes) => request(`/v1/sos/${id}/resolve`, { method: 'POST', body: JSON.stringify({ notes }) }),
  },
  // ── Owner Dashboard (NEW - /api/v1/owner/dashboard) ─────────
  ownerDashboard: {
    getKPIs: () => request('/v1/owner/dashboard/kpis'),
  },

  // ── Telematics / Tracking ─────────
  telematics: {
    getLiveFleet: (options = {}) => request('/v1/tracking/fleet/live', options),
    getDrivers: (params = {}, options = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/tracking/drivers${query ? `?${query}` : ''}`, options);
    },
    getDriverTrips: (driverId, params = {}, options = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/tracking/driver/${driverId}/trips${query ? `?${query}` : ''}`, options);
    },
    getLocations: (driverId, params = {}, options = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/tracking/driver/${driverId}/locations${query ? `?${query}` : ''}`, options);
    },
    getAnalytics: (driverId, params = {}, options = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/tracking/driver/${driverId}/analytics${query ? `?${query}` : ''}`, options);
    },
    getTripRoute: (tripId, options = {}) => request(`/v1/tracking/trip/${tripId}/route`, options),
  },

  maintenance: {
    list: (params = {}) => {
      const cleanParams = Object.fromEntries(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== ''));
      const query = new URLSearchParams(cleanParams).toString();
      return request(`/v1/maintenance${query ? `?${query}` : ''}`);
    },
    get: (id) => request(`/v1/maintenance/${id}`),
    create: (data) => request('/v1/maintenance', { method: 'POST', body: data }),
    update: (id, data) => request(`/v1/maintenance/${id}`, { method: 'PATCH', body: data }),
    complete: (id, data = {}) => request(`/v1/maintenance/${id}/complete`, { method: 'POST', body: data }),
    serviceTypes: () => request('/v1/maintenance/service-types'),
    search: (params = {}) => {
      const cleanParams = Object.fromEntries(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== ''));
      const query = new URLSearchParams(cleanParams).toString();
      return request(`/v1/maintenance/search${query ? `?${query}` : ''}`);
    },
    byVehicle: (vehicleId, params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/vehicles/${vehicleId}/maintenance${query ? `?${query}` : ''}`);
    },
    analytics: (params = {}) => {
      const cleanParams = Object.fromEntries(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== ''));
      const query = new URLSearchParams(cleanParams).toString();
      return request(`/v1/maintenance/analytics${query ? `?${query}` : ''}`);
    },
    addTask: (id, data) => request(`/v1/maintenance/${id}/tasks`, { method: 'POST', body: data }),
    updateTask: (id, taskId, data) => request(`/v1/maintenance/${id}/tasks/${taskId}`, { method: 'PATCH', body: data }),
    removeTask: (id, taskId) => request(`/v1/maintenance/${id}/tasks/${taskId}`, { method: 'DELETE' }),
    addPart: (id, data) => request(`/v1/maintenance/${id}/parts`, { method: 'POST', body: data }),
    updatePart: (id, partId, data) => request(`/v1/maintenance/${id}/parts/${partId}`, { method: 'PATCH', body: data }),
    removePart: (id, partId) => request(`/v1/maintenance/${id}/parts/${partId}`, { method: 'DELETE' }),
    addLabour: (id, data) => request(`/v1/maintenance/${id}/labour`, { method: 'POST', body: data }),
    updateLabour: (id, labourId, data) => request(`/v1/maintenance/${id}/labour/${labourId}`, { method: 'PATCH', body: data }),
    removeLabour: (id, labourId) => request(`/v1/maintenance/${id}/labour/${labourId}`, { method: 'DELETE' }),
    addDocument: (id, data) => request(`/v1/maintenance/${id}/documents`, { method: 'POST', body: data }),
    getDocuments: (id) => request(`/v1/maintenance/${id}/documents`),
    removeDocument: (id, docId) => request(`/v1/maintenance/${id}/documents/${docId}`, { method: 'DELETE' }),
    schedules: (params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/maintenance/schedules${query ? `?${query}` : ''}`);
    },
    createSchedule: (data) => request('/v1/maintenance/schedules', { method: 'POST', body: data }),
    updateSchedule: (id, data) => request(`/v1/maintenance/schedules/${id}`, { method: 'PATCH', body: data }),
    deleteSchedule: (id) => request(`/v1/maintenance/schedules/${id}`, { method: 'DELETE' }),
    evaluateDue: () => request('/v1/maintenance/evaluate-due', { method: 'POST' }),
    inventory: (params = {}) => {
      const cleanParams = Object.fromEntries(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== ''));
      const query = new URLSearchParams(cleanParams).toString();
      return request(`/v1/maintenance/inventory${query ? `?${query}` : ''}`);
    },
    createInventoryPart: (data) => request('/v1/maintenance/inventory', { method: 'POST', body: data }),
    updateInventoryPart: (id, data) => request(`/v1/maintenance/inventory/${id}`, { method: 'PATCH', body: data }),
    deleteInventoryPart: (id) => request(`/v1/maintenance/inventory/${id}`, { method: 'DELETE' }),
    adjustInventoryStock: (id, data) => request(`/v1/maintenance/inventory/${id}/stock`, { method: 'POST', body: data }),
    inventoryMovements: (params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/maintenance/inventory/movements${query ? `?${query}` : ''}`);
    },
    breakdowns: (params = {}) => {
      const cleanParams = Object.fromEntries(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== ''));
      const query = new URLSearchParams(cleanParams).toString();
      return request(`/v1/maintenance/breakdowns${query ? `?${query}` : ''}`);
    },
    createBreakdown: (data) => request('/v1/maintenance/breakdowns', { method: 'POST', body: data }),
    updateBreakdown: (id, data) => request(`/v1/maintenance/breakdowns/${id}`, { method: 'PATCH', body: data }),
  },

  // (duplicate expenses block removed — see expenses definition above)

  // ── Vehicle Domain (NEW - /api/v1/vehicles) ────────────────
  vehicles: {
    list: (params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/vehicles${query ? `?${query}` : ''}`);
    },
    get: (id) => request(`/v1/vehicles/${id}`),
    economics: (id, params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/vehicles/${id}/economics${query ? `?${query}` : ''}`);
    },
    fleetEconomics: (params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/fleet/economics${query ? `?${query}` : ''}`);
    },
  },

  // ── Driver Domain (NEW - /api/v1/drivers) ──────────────────
  driversDomain: {
    list: (params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/drivers${query ? `?${query}` : ''}`);
    },
    get: (id) => request(`/v1/drivers/${id}`),
  },

  // ── Asset Domain (NEW - /api/v1/assets) ────────────────────
  assets: {
    list: (params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/assets${query ? `?${query}` : ''}`);
    },
    get: (id) => request(`/v1/assets/${id}`),
    byVehicle: (vehicleId, params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/vehicles/${vehicleId}/assets${query ? `?${query}` : ''}`);
    },
    createHardware: (data) => request('/v1/assets/hardware', { method: 'POST', body: JSON.stringify(data) }),
  },

  // ── Universal Hardware & Telematics Domain (/api/v1/assets/hardware) ──
  hardware: {
    getStats: () => request('/v1/assets/hardware/stats'),
    getProtocols: () => request('/v1/assets/hardware/protocols'),
    getDevices: (params = {}) => {
      const cleanParams = {};
      Object.entries(params).forEach(([k, v]) => {
        if (v !== undefined && v !== null && v !== '') {
          cleanParams[k] = v;
        }
      });
      const query = new URLSearchParams(cleanParams).toString();
      return request(`/v1/assets/hardware/devices${query ? `?${query}` : ''}`);
    },
    getDevice: (id) => request(`/v1/assets/hardware/devices/${id}`),
    registerDevice: (data) => request('/v1/assets/hardware/register', { method: 'POST', body: JSON.stringify(data) }),
    updateDevice: (id, data) => request(`/v1/assets/hardware/devices/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
    reassignVehicle: (id, data) => request(`/v1/assets/hardware/devices/${id}/reassign`, { method: 'POST', body: JSON.stringify(data) }),
    disconnectDevice: (id) => request(`/v1/assets/hardware/devices/${id}/disconnect`, { method: 'POST' }),
    removeDevice: (id) => request(`/v1/assets/hardware/devices/${id}`, { method: 'DELETE' }),
    testConnection: (id) => request(`/v1/assets/hardware/devices/${id}/test-connection`, { method: 'POST' }),
    getLocations: (id, params = {}) => {
      const cleanParams = {};
      Object.entries(params).forEach(([k, v]) => {
        if (v !== undefined && v !== null && v !== '') {
          cleanParams[k] = v;
        }
      });
      const query = new URLSearchParams(cleanParams).toString();
      return request(`/v1/assets/hardware/devices/${id}/locations${query ? `?${query}` : ''}`);
    },
    getProviders: () => request('/v1/assets/hardware/providers'),
    createProvider: (data) => request('/v1/assets/hardware/providers', { method: 'POST', body: JSON.stringify(data) }),
    testProvider: (id) => request(`/v1/assets/hardware/providers/${id}/test`, { method: 'POST' }),
    syncProvider: (id) => request(`/v1/assets/hardware/providers/${id}/sync`, { method: 'POST' }),
    deleteProvider: (id) => request(`/v1/assets/hardware/providers/${id}`, { method: 'DELETE' }),
  },

  // ── Tyre Domain (NEW - /api/v1/tyres) ──────────────────────
  tyres: {
    list: (params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/tyres${query ? `?${query}` : ''}`);
    },
    get: (id) => request(`/v1/tyres/${id}`),
    byVehicle: (vehicleId, params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/vehicles/${vehicleId}/tyres${query ? `?${query}` : ''}`);
    },
    inventorySummary: () => request('/v1/tyres/inventory/summary'),
    inventoryValuation: () => request('/v1/tyres/inventory/valuation'),
    register: (data) => request('/v1/tyres', { method: 'POST', body: JSON.stringify(data) }),
    install: (serial, data) => request(`/v1/tyres/${serial}/install`, { method: 'POST', body: JSON.stringify(data) }),
    remove: (serial, data) => request(`/v1/tyres/${serial}/remove`, { method: 'POST', body: JSON.stringify(data) }),
    rotate: (serial, data) => request(`/v1/tyres/${serial}/rotate`, { method: 'POST', body: JSON.stringify(data) }),
    retread: (serial, data) => request(`/v1/tyres/${serial}/retread`, { method: 'POST', body: JSON.stringify(data) }),
    repair: (serial, data) => request(`/v1/tyres/${serial}/repair`, { method: 'POST', body: JSON.stringify(data) }),
    retire: (serial, data) => request(`/v1/tyres/${serial}/retire`, { method: 'POST', body: JSON.stringify(data) }),
  },


  // ── Documents (NEW - /api/v1/documents) ────────────────────
  documents: {
    list: (params = {}) => {
      const cleanParams = Object.fromEntries(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== ''));
      const query = new URLSearchParams(cleanParams).toString();
      return request(`/v1/documents${query ? `?${query}` : ''}`);
    },
    get: (id) => request(`/v1/documents/${id}`),
    update: (id, data) => request(`/v1/documents/${id}`, { method: 'PATCH', body: data }),
    remove: (id) => request(`/v1/documents/${id}`, { method: 'DELETE' }),
    expirySummary: () => request('/v1/documents/expiry/summary'),
    expiryConfig: () => request('/v1/documents/expiry/config'),
    updateExpiryConfig: (data) => request('/v1/documents/expiry/config', { method: 'PUT', body: data }),
    sweepExpiry: () => request('/v1/documents/expiry/sweep', { method: 'POST' }),
    upload: async (formData) =>
      uploadAuthenticatedFormData('/v1/documents', formData, 'Upload failed'),
  },

  // ── Operational Events (NEW - /api/v1/events) ──────────────
  events: {
    list: (params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/events${query ? `?${query}` : ''}`);
    },
    get: (id) => request(`/v1/events/${id}`),
    getEvidence: (id) => request(`/v1/events/${id}/evidence`),
    create: (data) => request('/v1/events', { method: 'POST', body: JSON.stringify(data) }),
  },

  // ── Fleet (NEW - /api/v1/fleet) ──────────────────────────────
  fleet: {
    createInvite: (data) => request('/v1/fleet/invite', { method: 'POST', body: JSON.stringify(data) }),
    generateInvite: (data = {}) => request('/v1/fleet/invite', { method: 'POST', body: JSON.stringify(data) }),
    listInvites: () => request('/v1/fleet/invites'),
  },

  // ── Auth (NEW - /api/v1/auth) ──────────────────────────────
  auth: {
    updateCompany: (data) => request('/v1/auth/company', { method: 'PATCH', body: JSON.stringify(data) }),
  },

  // ── Intelligence Domain (NEW - /api/v1/intelligence) ───────
  intelligence: {
    getFleetHealth: () => request('/v1/intelligence/fleet-health'),
  },

  // ── Fuel Intelligence Domain (NEW - /api/v1/intelligence/fuel) ───────
  fuelIntelligence: {
    summary: (params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/intelligence/fuel/summary${query ? `?${query}` : ''}`);
    },
    truckDetail: (truckId, params = {}) => {
      const query = new URLSearchParams(params).toString();
      return request(`/v1/intelligence/fuel/trucks/${encodeURIComponent(truckId)}${query ? `?${query}` : ''}`);
    },
  },

  // ── Operations Engine (/api/v1/dashboard/operations-engine & /api/v1/intelligence/operations) ──
  operationsEngine: {
    getDashboard: () => request('/v1/dashboard/operations-engine'),
    getInsights: () => request('/v1/intelligence/operations/insights'),
    getOperations: () => request('/v1/intelligence/operations'),
  },


  // (duplicate fleet block removed — see fleet definition above)
  
  // ── Generic REST Methods ───────────────────────────────
  get: (url, options = {}) => request(url, { ...options, method: 'GET' }),
  post: (url, body, options = {}) => request(url, {
    ...options,
    method: 'POST',
    body: body === undefined || body === null ? undefined : (body instanceof FormData ? body : JSON.stringify(body)),
  }),
  put: (url, body, options = {}) => request(url, {
    ...options,
    method: 'PUT',
    body: body === undefined || body === null ? undefined : (body instanceof FormData ? body : JSON.stringify(body)),
  }),
  patch: (url, body, options = {}) => request(url, {
    ...options,
    method: 'PATCH',
    body: body === undefined || body === null ? undefined : (body instanceof FormData ? body : JSON.stringify(body)),
  }),
  delete: (url, options = {}) => request(url, { ...options, method: 'DELETE' }),
};

export default api;
