import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import api, { clearAdminCsrfCache } from './api';

export interface AdminUser {
  id: number;
  full_name: string;
  email: string;
  phone?: string | null;
  account_status?: string;
  is_active?: boolean;
  notes?: string | null;
  created_at?: string;
  last_login?: string | null;
  role?: { id: number; name: 'SUPER_ADMIN' | 'EMPLOYEE' | string } | null;
  permissions?: string[];
}

interface AuthContextType {
  user: AdminUser | null;
  roleName: 'SUPER_ADMIN' | 'EMPLOYEE' | '';
  isSuperAdmin: boolean;
  permissions: string[];
  can: (permission: string) => boolean;
  isAuthenticated: boolean;
  isLoading: boolean;
  login: () => Promise<boolean>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

function isPublicAdminPath(pathname: string): boolean {
  return pathname.startsWith('/accept-invite');
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AdminUser | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(true);

  const bootstrapSession = useCallback(async (): Promise<boolean> => {
    try {
      const response = await api.get<AdminUser>('/auth/me');
      setUser(response.data);
      return true;
    } catch {
      setUser(null);
      return false;
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    localStorage.removeItem('admin_token');
    if (typeof window !== 'undefined' && isPublicAdminPath(window.location.pathname)) {
      setIsLoading(false);
      return;
    }
    void bootstrapSession();
  }, [bootstrapSession]);

  const login = useCallback(async (): Promise<boolean> => {
    setIsLoading(true);
    return await bootstrapSession();
  }, [bootstrapSession]);

  const logout = useCallback(async (): Promise<void> => {
    try {
      await api.post('/auth/logout');
    } catch {
      // ignore backend logout failures on stale cookies
    } finally {
      localStorage.removeItem('admin_token');
      clearAdminCsrfCache();
      setUser(null);
    }
  }, []);

  const roleName = useMemo<'SUPER_ADMIN' | 'EMPLOYEE' | ''>(() => {
    const raw = (user?.role?.name || '').toUpperCase();
    if (raw === 'SUPER_ADMIN') return 'SUPER_ADMIN';
    if (raw === 'EMPLOYEE') return 'EMPLOYEE';
    return '';
  }, [user]);

  const isSuperAdmin = roleName === 'SUPER_ADMIN';

  const permissions = useMemo(
    () => (Array.isArray(user?.permissions) ? user!.permissions! : []),
    [user]
  );
  const permSet = useMemo(() => new Set(permissions), [permissions]);

  const can = useCallback(
    (permission: string): boolean => {
      if (!user) return false;
      if (isSuperAdmin) return true;
      if (!permission) return true;
      return permSet.has(permission);
    },
    [user, isSuperAdmin, permSet]
  );

  const value = useMemo(
    () => ({
      user,
      roleName,
      isSuperAdmin,
      permissions,
      can,
      isAuthenticated: user !== null,
      isLoading,
      login,
      logout,
    }),
    [user, roleName, isSuperAdmin, permissions, can, isLoading, login, logout]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (context === undefined) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}
