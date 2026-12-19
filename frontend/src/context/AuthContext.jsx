import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { useLocation } from 'react-router-dom';
import * as authApi from '@/api/authApi';

const AuthContext = createContext({
  user: null,
  loading: true,
  permissions: [],
  isOwner: false,
  can: () => false,
  canAny: () => false,
  refreshUser: async () => null,
  logout: async () => {},
});

function normalizeCode(code) {
  if (!code) return '';
  const lower = String(code).trim().toLowerCase();
  const [mod, act] = lower.split('.');
  if (act === 'edit') return `${mod}.update`;
  return lower;
}

function isPublicAuthRoute(pathname = '') {
  if (!pathname) return false;
  return (
    pathname.startsWith('/login') ||
    pathname.startsWith('/plans') ||
    pathname.startsWith('/request-plan') ||
    pathname.startsWith('/register') ||
    pathname.startsWith('/forgot-password') ||
    pathname.startsWith('/downloads') ||
    pathname.startsWith('/track/') ||
    pathname.startsWith('/bridge/')
  );
}

function safeGetStoredUser() {
  try {
    const raw =
      (typeof localStorage !== 'undefined' ? localStorage.getItem('fleetguard_user') : null) ||
      (typeof sessionStorage !== 'undefined' ? sessionStorage.getItem('fleetguard_user') : null);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export function AuthProvider({ children }) {
  const location = useLocation();
  const [user, setUser] = useState(() => safeGetStoredUser());
  const [loading, setLoading] = useState(true);

  const refreshUser = useCallback(async () => {
    try {
      const fn = Object.prototype.hasOwnProperty.call(authApi, 'getCurrentUser') ? authApi.getCurrentUser : null;
      const live = typeof fn === 'function' ? await fn() : null;
      setUser(live);
      return live;
    } catch {
      setUser(null);
      return null;
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const pathname = location?.pathname || '';
    const storedUser = safeGetStoredUser();
    if (!storedUser && isPublicAuthRoute(pathname)) {
      setUser(null);
      setLoading(false);
    } else {
      refreshUser();
    }
    const onAuthChanged = () => {
      setUser(safeGetStoredUser());
    };
    window.addEventListener('fleetguard:auth-changed', onAuthChanged);
    window.addEventListener('storage', onAuthChanged);
    return () => {
      window.removeEventListener('fleetguard:auth-changed', onAuthChanged);
      window.removeEventListener('storage', onAuthChanged);
    };
  }, [location?.pathname, refreshUser]);

  const permissions = useMemo(() => {
    if (!user || user.role === 'DRIVER' || user.user_type === 'DRIVER') return [];
    return Array.isArray(user.permissions) ? user.permissions.map(normalizeCode) : [];
  }, [user]);

  const permSet = useMemo(() => new Set(permissions), [permissions]);

  const isOwner = useMemo(() => {
    if (!user || user.role === 'DRIVER' || user.user_type === 'DRIVER') return false;
    return user.role === 'COMPANY_ADMIN' || user.role === 'owner' || user.role_name === 'Company Owner';
  }, [user]);

  const can = useCallback((perm) => {
    if (!user || user.role === 'DRIVER' || user.user_type === 'DRIVER') return false;
    if (!perm) return true;
    const code = normalizeCode(perm);
    if (permSet.has(code)) return true;
    // Graceful fallback only when permissions haven't loaded on a legacy owner payload
    if (permissions.length === 0 && (user.role === 'COMPANY_ADMIN' || user.role === 'owner')) return true;
    return false;
  }, [user, permSet, permissions.length]);

  const canAny = useCallback((perms = []) => {
    if (!Array.isArray(perms) || perms.length === 0) return true;
    return perms.some((p) => can(p));
  }, [can]);

  const logout = useCallback(async () => {
    const fn = Object.prototype.hasOwnProperty.call(authApi, 'logout') ? authApi.logout : null;
    if (typeof fn === 'function') {
      await fn();
    } else {
      try {
        localStorage.removeItem('fleetguard_token');
        localStorage.removeItem('fleetguard_token_type');
        localStorage.removeItem('fleetguard_user');
        sessionStorage.removeItem('fleetguard_token');
        sessionStorage.removeItem('fleetguard_token_type');
        sessionStorage.removeItem('fleetguard_user');
      } catch {
        // Ignore storage errors in restricted environments
      }
    }
    setUser(null);
  }, []);

  const value = useMemo(() => ({
    user,
    loading,
    permissions,
    isOwner,
    can,
    canAny,
    refreshUser,
    logout,
  }), [user, loading, permissions, isOwner, can, canAny, refreshUser, logout]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  return useContext(AuthContext);
}

export default AuthContext;
