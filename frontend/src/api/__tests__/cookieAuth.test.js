import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import api from '../client';
import { getCurrentUser, login, logout } from '../authApi';

describe('HttpOnly Cookie & Double-Submit CSRF Auth Migration', () => {
  let originalFetch;

  beforeEach(() => {
    originalFetch = global.fetch;
    localStorage.clear();
    sessionStorage.clear();
    document.cookie = 'fg_csrf_token=; Max-Age=0; path=/';
  });

  afterEach(() => {
    global.fetch = originalFetch;
    document.cookie = 'fg_csrf_token=; Max-Age=0; path=/';
    vi.restoreAllMocks();
  });

  it('sends credentials: include on GET without Authorization header or CSRF header', async () => {
    localStorage.setItem('fleetguard_token', 'stale-token-must-be-ignored');
    document.cookie = 'fg_csrf_token=csrf-secret-123; path=/';

    let capturedConfig = null;
    global.fetch = vi.fn().mockImplementation((_url, config) => {
      capturedConfig = config;
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => ({ total_vehicles: 3 }),
      });
    });

    await api.get('/dashboard/kpis');
    expect(capturedConfig.credentials).toBe('include');
    expect(capturedConfig.headers.Authorization).toBeUndefined();
    expect(capturedConfig.headers['X-CSRF-Token']).toBeUndefined();
  });

  it('attaches X-CSRF-Token from fg_csrf_token cookie on mutating POST/PATCH/DELETE requests', async () => {
    document.cookie = 'fg_csrf_token=csrf-double-submit-xyz; path=/';
    const captured = [];

    global.fetch = vi.fn().mockImplementation((url, config) => {
      captured.push({ url, config });
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => ({ ok: true }),
      });
    });

    await api.post('/v1/vehicles', { registration_number: 'MH12AB1234' });
    await api.patch('/v1/vehicles/1', { make: 'Tata' });
    await api.delete('/v1/vehicles/1');

    expect(captured).toHaveLength(3);
    for (const item of captured) {
      expect(item.config.credentials).toBe('include');
      expect(item.config.headers['X-CSRF-Token']).toBe('csrf-double-submit-xyz');
      expect(item.config.headers.Authorization).toBeUndefined();
    }
  });

  it('getCurrentUser bootstraps via /v1/auth/me and silently refreshes on 401', async () => {
    document.cookie = 'fg_csrf_token=csrf-refresh-token-1; path=/';
    const calls = [];

    global.fetch = vi
      .fn()
      .mockImplementationOnce((url, config) => {
        calls.push({ url, config });
        return Promise.resolve({ ok: false, status: 401, json: async () => ({ detail: 'Expired' }) });
      })
      .mockImplementationOnce((url, config) => {
        calls.push({ url, config });
        return Promise.resolve({ ok: true, status: 200, json: async () => ({ token_type: 'bearer' }) });
      })
      .mockImplementationOnce((url, config) => {
        calls.push({ url, config });
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({
            user: { id: 7, company_id: 2, full_name: 'Owner User', mobile_number: '+919999999999', role: 'COMPANY_ADMIN', is_active: true },
            company: { id: 2, company_name: 'Acme Logistics' },
            role: 'COMPANY_ADMIN',
          }),
        });
      });

    const user = await getCurrentUser();
    expect(user).not.toBeNull();
    expect(user.id).toBe(7);
    expect(user.name).toBe('Owner User');
    expect(calls[0].url).toMatch(/\/v1\/auth\/me$/);
    expect(calls[0].config.credentials).toBe('include');
    expect(calls[1].url).toMatch(/\/v1\/auth\/refresh$/);
    expect(calls[1].config.credentials).toBe('include');
    expect(calls[1].config.headers['X-CSRF-Token']).toBe('csrf-refresh-token-1');
    expect(calls[1].config.headers['X-Client-Type']).toBe('web');
    expect(calls[2].url).toMatch(/\/v1\/auth\/me$/);
  });

  it('login never persists access_token or refresh_token in localStorage or sessionStorage', async () => {
    global.fetch = vi
      .fn()
      .mockImplementationOnce((url, config) => {
        expect(url).toMatch(/\/v1\/auth\/login$/);
        expect(config.credentials).toBe('include');
        expect(config.headers['X-Client-Type']).toBe('web');
        return Promise.resolve({ ok: true, status: 200, json: async () => ({ token_type: 'bearer' }) });
      })
      .mockImplementationOnce((url, config) => {
        expect(url).toMatch(/\/v1\/auth\/me$/);
        expect(config.credentials).toBe('include');
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({
            user: { id: 10, company_id: 4, full_name: 'Fleet Boss', mobile_number: '+919876543210', role: 'COMPANY_ADMIN', is_active: true },
            company: { id: 4, company_name: 'Delta Fleet' },
            role: 'COMPANY_ADMIN',
          }),
        });
      });

    const res = await login('owner@delta.test', 'StrongPass123!', { rememberMe: true });
    expect(res.success).toBe(true);
    expect(res.user.name).toBe('Fleet Boss');
    expect(localStorage.getItem('fleetguard_token')).toBeNull();
    expect(sessionStorage.getItem('fleetguard_token')).toBeNull();
  });

  it('logout sends credentials: include and X-CSRF-Token header', async () => {
    document.cookie = 'fg_csrf_token=csrf-logout-val; path=/';
    let capturedLogout = null;

    global.fetch = vi.fn().mockImplementation((url, config) => {
      capturedLogout = { url, config };
      return Promise.resolve({ ok: true, status: 200, json: async () => ({ message: 'Logged out' }) });
    });

    await logout();
    expect(capturedLogout.url).toMatch(/\/v1\/auth\/logout$/);
    expect(capturedLogout.config.credentials).toBe('include');
    expect(capturedLogout.config.headers['X-CSRF-Token']).toBe('csrf-logout-val');
  });

  it('login reports session-cookie failure instead of false driver error when /auth/me returns 401', async () => {
    global.fetch = vi
      .fn()
      .mockImplementationOnce(() => Promise.resolve({ ok: true, status: 200, json: async () => ({ token_type: 'bearer' }) }))
      .mockImplementationOnce(() => Promise.resolve({ ok: false, status: 401, json: async () => ({ detail: 'Could not validate credentials.' }) }))
      .mockImplementationOnce(() => Promise.resolve({ ok: false, status: 401, json: async () => ({ detail: 'No refresh cookie' }) }));

    await expect(login('vaishanvivashishth@gmail.com', 'Password2')).rejects.toThrow(
      /did not retain the session cookie/i
    );
  });

  it('login throws driver restriction error only when /auth/me identifies a DRIVER account', async () => {
    global.fetch = vi
      .fn()
      .mockImplementationOnce(() => Promise.resolve({ ok: true, status: 200, json: async () => ({ token_type: 'bearer' }) }))
      .mockImplementationOnce(() =>
        Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({
            user: { id: 9, company_id: 1, full_name: 'Driver User', mobile_number: '+919800000000', role: 'DRIVER', user_type: 'DRIVER', is_active: true },
            company: { id: 1, company_name: 'Acme' },
            role: 'DRIVER',
          }),
        })
      );

    await expect(login('driver@acme.test', 'Password2')).rejects.toThrow(
      /Drivers must use the VAHAN Driver App/i
    );
  });

  it('captures X-CSRF-Token response header in memory for cross-origin mutations without document.cookie', async () => {
    const captured = [];
    global.fetch = vi
      .fn()
      .mockImplementationOnce(() =>
        Promise.resolve({
          ok: true,
          status: 200,
          headers: new Headers({ 'X-CSRF-Token': 'cross-origin-csrf-abc' }),
          json: async () => ({ token_type: 'bearer' }),
        })
      )
      .mockImplementationOnce(() =>
        Promise.resolve({
          ok: true,
          status: 200,
          headers: new Headers({ 'X-CSRF-Token': 'cross-origin-csrf-abc' }),
          json: async () => ({
            user: { id: 10, company_id: 4, full_name: 'Owner', mobile_number: '+919876543210', role: 'COMPANY_ADMIN', is_active: true },
            company: { id: 4, company_name: 'Delta Fleet' },
            role: 'COMPANY_ADMIN',
          }),
        })
      )
      .mockImplementationOnce((url, config) => {
        captured.push({ url, config });
        return Promise.resolve({
          ok: true,
          status: 200,
          headers: new Headers(),
          json: async () => ({ ok: true }),
        });
      });

    await login('owner@delta.test', 'StrongPass123!');
    await api.post('/v1/vehicles', { registration_number: 'MH12AB1234' });
    expect(captured).toHaveLength(1);
    expect(captured[0].config.headers['X-CSRF-Token']).toBe('cross-origin-csrf-abc');
  });
});
