/**
 * the vahan Authentication API Service
 * Integrates with FastAPI backend HttpOnly cookie + double-submit CSRF layer.
 */

import * as clientApi from './client';

const rawApiUrl = (import.meta.env.VITE_API_URL || '/api').trim();
const trimmedBase = rawApiUrl.replace(/\/+$/, '');
const API_BASE = (trimmedBase && !trimmedBase.endsWith('/api'))
  ? `${trimmedBase}/api`
  : (trimmedBase || '/api');

const hasExport = (name) => Object.prototype.hasOwnProperty.call(clientApi, name);
const captureCsrfFromResponse = (res) =>
  hasExport('captureCsrfFromResponse') && typeof clientApi.captureCsrfFromResponse === 'function'
    ? clientApi.captureCsrfFromResponse(res)
    : undefined;
const clearLegacyAuthStorage = () =>
  hasExport('clearLegacyAuthStorage') && typeof clientApi.clearLegacyAuthStorage === 'function'
    ? clientApi.clearLegacyAuthStorage()
    : undefined;
const getCsrfHeaders = (method) =>
  hasExport('getCsrfHeaders') && typeof clientApi.getCsrfHeaders === 'function'
    ? clientApi.getCsrfHeaders(method)
    : {};
const refreshSessionCookie = () =>
  hasExport('refreshSessionCookie') && typeof clientApi.refreshSessionCookie === 'function'
    ? clientApi.refreshSessionCookie()
    : Promise.resolve(false);

let cachedUserProfile = null;

function formatApiError(detail, fallbackMessage) {
  if (!detail) return fallbackMessage;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail.map(err => {
      const field = Array.isArray(err.loc) ? err.loc[err.loc.length - 1] : 'Field';
      return `${field}: ${err.msg}`;
    }).join(' | ');
  }
  if (typeof detail === 'object') {
    return detail.message || detail.error || fallbackMessage;
  }
  return fallbackMessage;
}

function getAuthStorage(rememberMe = true) {
  return rememberMe ? localStorage : sessionStorage;
}

function notifyAuthChanged() {
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new Event('fleetguard:auth-changed'));
  }
}

export function persistSessionToken() {
  notifyAuthChanged();
}

function persistUser(user, rememberMe = true) {
  cachedUserProfile = user;
  try {
    const storage = getAuthStorage(rememberMe);
    storage.setItem('fleetguard_user', JSON.stringify(user));
  } catch {
    // ignore storage errors in restricted contexts
  }
  notifyAuthChanged();
}

function getCachedUser() {
  if (cachedUserProfile) return cachedUserProfile;
  try {
    const local = localStorage.getItem('fleetguard_user');
    if (local) return JSON.parse(local);
    const session = sessionStorage.getItem('fleetguard_user');
    return session ? JSON.parse(session) : null;
  } catch {
    return null;
  }
}

export function clearAuth() {
  cachedUserProfile = null;
  clearLegacyAuthStorage();
  notifyAuthChanged();
}

/**
 * Log in a user using email OR mobile number.
 * Server sets HttpOnly auth cookies and readable fg_csrf_token cookie.
 *
 * @param {string} identifier - User's email address or mobile number
 * @param {string} password - User's plain password
 * @param {object} [options]
 * @param {boolean} [options.rememberMe=true]
 * @returns {Promise<{ success: boolean, user: object }>}
 */
export async function login(identifier, password, options = {}) {
  const { rememberMe = true } = options;
  const isEmail = identifier.includes('@');

  const payload = {
    password,
    email: isEmail ? identifier : null,
    mobile_number: !isEmail ? identifier : null,
    remember_me: rememberMe,
    platform: 'OWNER_WEB',
  };

  const response = await fetch(`${API_BASE}/v1/auth/login`, {
    method: 'POST',
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
      'X-Client-Type': 'web',
    },
    body: JSON.stringify(payload),
  });

  if (!response.ok) {
    const errorData = await response.json().catch(() => ({ detail: 'Authentication failed.' }));
    throw new Error(errorData.detail || 'Invalid credentials.');
  }

  clearAuth();
  captureCsrfFromResponse(response);

  // Retrieve details of the authenticated user via HttpOnly session cookie
  const user = await fetchCurrentUserProfile(rememberMe, { throwOnFailure: true });
  return { success: true, user };
}

/**
 * Register a company and primary admin account.
 * Mirrors backend CompanyRegistrationRequest; server sets HttpOnly cookies on success.
 *
 * @param {{ company_name: string, owner_name: string, mobile_number: string, email?: string, password: string, confirm_password: string }} payload
 * @param {object} [options]
 * @param {boolean} [options.rememberMe=true]
 * @returns {Promise<{ success: boolean, user: object }>}
 */
export async function registerCompany(payload, options = {}) {
  const { rememberMe = true } = options;
  const response = await fetch(`${API_BASE}/v1/auth/register`, {
    method: 'POST',
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
      'X-Client-Type': 'web',
    },
    body: JSON.stringify(payload),
  });

  if (!response.ok) {
    const errorData = await response.json().catch(() => ({ detail: 'Registration failed.' }));
    throw new Error(formatApiError(errorData.detail, 'Registration failed.'));
  }

  const data = await response.json();
  clearAuth();
  captureCsrfFromResponse(response);

  const user = mapAuthUser({
    user: data.user,
    company: data.company,
    role: data.user?.role,
  });

  persistUser(user, rememberMe);
  return { success: true, user };
}

/**
 * Request password reset token by email or mobile identifier.
 *
 * @param {string} identifier
 * @returns {Promise<{ message: string, reset_token?: string, expires_at?: string }>}
 */
export async function requestPasswordReset(identifier) {
  const response = await fetch(`${API_BASE}/v1/auth/forgot-password/request`, {
    method: 'POST',
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      identifier,
    }),
  });

  if (!response.ok) {
    const errorData = await response.json().catch(() => ({ detail: 'Could not process request.' }));
    throw new Error(errorData.detail || 'Could not process request.');
  }

  return response.json();
}

/**
 * Reset password using one-time reset token.
 *
 * @param {{ reset_token: string, new_password: string, confirm_password: string }} payload
 * @returns {Promise<{ message: string }>}
 */
export async function resetPassword(payload) {
  const response = await fetch(`${API_BASE}/v1/auth/forgot-password/reset`, {
    method: 'POST',
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(payload),
  });

  if (!response.ok) {
    const errorData = await response.json().catch(() => ({ detail: 'Password reset failed.' }));
    throw new Error(errorData.detail || 'Password reset failed.');
  }

  return response.json();
}

/**
 * Log out of the system.
 * Revokes server session and clears HttpOnly + CSRF cookies.
 */
export async function logout() {
  try {
    await fetch(`${API_BASE}/v1/auth/logout`, {
      method: 'POST',
      credentials: 'include',
      headers: {
        ...getCsrfHeaders('POST'),
      },
    });
  } catch (e) {
    console.warn("Failed to logout from backend:", e);
  }

  clearAuth();
  if (typeof sessionStorage !== 'undefined') {
    sessionStorage.clear();
  }

  return { success: true };
}

function mapAuthUser(data) {
  const backendUser = data?.user || {};
  const backendCompany = data?.company || null;
  const permissions = Array.isArray(data?.permissions)
    ? data.permissions
    : (Array.isArray(backendUser.permissions) ? backendUser.permissions : []);

  return {
    ...backendUser,
    name: backendUser.full_name,
    phone: backendUser.mobile_number,
    mobile_number: backendUser.mobile_number,
    company_id: backendUser.company_id,
    is_active: backendUser.is_active,
    last_login: backendUser.last_login,
    role: data?.role || backendUser.role,
    user_type: data?.user_type || backendUser.user_type || 'DASHBOARD_USER',
    department_id: data?.department_id ?? backendUser.department_id ?? null,
    department_name: data?.department_name || backendUser.department_name || null,
    primary_role_id: data?.primary_role_id ?? backendUser.primary_role_id ?? null,
    role_name: data?.role_name || backendUser.role_name || null,
    allowed_platforms: data?.allowed_platforms || backendUser.allowed_platforms || ['OWNER_WEB'],
    account_status: data?.account_status || backendUser.account_status || 'ACTIVE',
    permissions,
    company: backendCompany,
  };
}

async function fetchCurrentUserProfile(preferredRememberMe = true, { throwOnFailure = false } = {}) {
  try {
    let response = await fetch(`${API_BASE}/v1/auth/me`, {
      method: 'GET',
      credentials: 'include',
    });

    if (response.status === 401) {
      const refreshed = await refreshSessionCookie();
      if (refreshed) {
        response = await fetch(`${API_BASE}/v1/auth/me`, {
          method: 'GET',
          credentials: 'include',
        });
      }
    }

    captureCsrfFromResponse(response);

    if (!response.ok) {
      clearAuth();
      if (throwOnFailure) {
        const errorData = await response.json().catch(() => null);
        if (response.status === 401) {
          throw new Error(
            errorData?.detail && errorData.detail !== 'Could not validate credentials.'
              ? formatApiError(errorData.detail, 'Session could not be verified.')
              : 'Login succeeded, but your browser did not retain the session cookie. Please allow cookies for this site and try again.'
          );
        }
        throw new Error(formatApiError(errorData?.detail, 'Unable to load your account profile.'));
      }
      return null;
    }

    const data = await response.json();
    const user = mapAuthUser(data);

    if (user.role === 'DRIVER' || user.user_type === 'DRIVER') {
      clearAuth();
      if (throwOnFailure) {
        throw new Error('Access denied: this portal is for Fleet Owners and Staff. Drivers must use the VAHAN Driver App.');
      }
      return null;
    }

    persistUser(user, preferredRememberMe);
    return user;
  } catch (err) {
    if (throwOnFailure) {
      throw err;
    }
    console.warn('[the vahan Auth] Failed to restore session from server:', err.message);
    return getCachedUser();
  }
}

/**
 * Bootstrap or validate active user session via HttpOnly cookie + silent refresh fallback.
 *
 * @returns {Promise<object | null>} Mapped user profile object or null
 */
export async function getCurrentUser(preferredRememberMe = true) {
  return fetchCurrentUserProfile(preferredRememberMe, { throwOnFailure: false });
}

/**
 * Update the details of the company for the active session.
 *
 * @param {{ company_name?: string, owner_name?: string, mobile_number?: string, email?: string }} payload
 * @returns {Promise<{ success: boolean, user: object }>}
 */
export async function updateCompany(payload) {
  const runPatch = () =>
    fetch(`${API_BASE}/v1/auth/company`, {
      method: 'PATCH',
      credentials: 'include',
      headers: {
        'Content-Type': 'application/json',
        ...getCsrfHeaders('PATCH'),
      },
      body: JSON.stringify(payload),
    });

  let response = await runPatch();
  if (response.status === 401) {
    const refreshed = await refreshSessionCookie();
    if (refreshed) {
      response = await runPatch();
    }
  }

  if (!response.ok) {
    const errorData = await response.json().catch(() => ({ detail: 'Failed to update company profile.' }));
    throw new Error(errorData.detail || 'Failed to update company profile.');
  }

  const data = await response.json();
  const user = mapAuthUser(data);

  persistUser(user, true);
  return { success: true, user };
}

export function getStoredUser() {
  return getCachedUser();
}

/**
 * Generate a short-lived QR token for Owner App pairing.
 */
export async function generateOwnerQR() {
  const runPost = () =>
    fetch(`${API_BASE}/v1/auth/owner-qr/generate`, {
      method: 'POST',
      credentials: 'include',
      headers: {
        ...getCsrfHeaders('POST'),
      },
    });

  let response = await runPost();
  if (response.status === 401) {
    const refreshed = await refreshSessionCookie();
    if (refreshed) {
      response = await runPost();
    }
  }

  if (!response.ok) {
    const errorData = await response.json().catch(() => ({ detail: 'Failed to generate QR token.' }));
    throw new Error(errorData.detail || 'Failed to generate QR token.');
  }

  return response.json();
}

/**
 * Request an OTP for login via identifier.
 */
export async function requestOtp(identifier) {
  const response = await fetch(`${API_BASE}/v1/auth/request-otp`, {
    method: 'POST',
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ identifier }),
  });

  if (!response.ok) {
    const errorData = await response.json().catch(() => ({ detail: 'Failed to request OTP.' }));
    throw new Error(errorData.detail || 'Failed to request OTP.');
  }

  return response.json();
}

/**
 * Verify an OTP and establish an HttpOnly cookie session.
 */
export async function verifyOtp(identifier, req_id, code, options = {}) {
  const { rememberMe = true, msg91Token = null } = options;
  const response = await fetch(`${API_BASE}/v1/auth/verify-otp`, {
    method: 'POST',
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
      'X-Client-Type': 'web',
    },
    body: JSON.stringify({
      identifier,
      req_id: req_id || null,
      code: code || null,
      msg91_token: msg91Token,
    }),
  });

  if (!response.ok) {
    const errorData = await response.json().catch(() => ({ detail: 'Failed to verify OTP.' }));
    throw new Error(errorData.detail || 'Invalid or expired OTP.');
  }

  clearAuth();
  captureCsrfFromResponse(response);

  const user = await fetchCurrentUserProfile(rememberMe, { throwOnFailure: true });
  return { success: true, user };
}

/**
 * Resend an OTP.
 */
export async function resendOtp(req_id, channel = 'SMS') {
  const response = await fetch(`${API_BASE}/v1/auth/resend-otp`, {
    method: 'POST',
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ req_id, channel }),
  });

  if (!response.ok) {
    const errorData = await response.json().catch(() => ({ detail: 'Failed to resend OTP.' }));
    throw new Error(errorData.detail || 'Failed to resend OTP.');
  }

  return response.json();
}

