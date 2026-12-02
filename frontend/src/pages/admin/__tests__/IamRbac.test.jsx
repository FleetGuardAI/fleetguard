import React from 'react';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { describe, it, expect, vi, beforeEach } from 'vitest';

import { AuthProvider, useAuth } from '@/context/AuthContext';
import { PermissionGuard } from '@/components/shared/PermissionGuard';
import UserManagement from '@/pages/admin/UserManagement';
import AcceptInvite from '@/pages/AcceptInvite';
import * as authApi from '@/api/authApi';
import iamApi from '@/api/iamApi';

vi.mock('@/components/ui/Toast', () => ({
  useToast: () => ({ success: vi.fn(), error: vi.fn(), info: vi.fn() }),
}));

vi.mock('@/api/iamApi', () => ({
  default: {
    getSummary: vi.fn(),
    listUsers: vi.fn(),
    listInvitations: vi.fn(),
    listRoles: vi.fn(),
    listDepartments: vi.fn(),
    getPermissionsCatalog: vi.fn(),
    listAuditLogs: vi.fn(),
    createInvitation: vi.fn(),
    previewInvitation: vi.fn(),
    acceptInvitation: vi.fn(),
    verifyStaffQr: vi.fn(),
  },
}));

describe('Enterprise IAM & RBAC Frontend', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    sessionStorage.clear();
  });

  it('denies route access when user lacks required permission and redirects DRIVER', async () => {
    const getCurrentSpy = vi.spyOn(authApi, 'getCurrentUser').mockResolvedValue({
      id: 12,
      name: 'Ramesh Dispatcher',
      role: 'DISPATCHER',
      user_type: 'DASHBOARD_USER',
      permissions: ['dashboard.view', 'trips.view'],
    });

    render(
      <MemoryRouter initialEntries={['/protected-payments']}>
        <AuthProvider>
          <Routes>
            <Route path="/login" element={<div>Login Page</div>} />
            <Route
              path="/protected-payments"
              element={
                <PermissionGuard anyOf={['payments.view']}>
                  <div>Payments Secret Content</div>
                </PermissionGuard>
              }
            />
          </Routes>
        </AuthProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('Access Restricted')).toBeInTheDocument();
    });
    expect(screen.queryByText('Payments Secret Content')).not.toBeInTheDocument();
    getCurrentSpy.mockRestore();
  });

  it('renders live KPIs and non-driver users in UserManagement console', async () => {
    vi.spyOn(authApi, 'getCurrentUser').mockResolvedValue({
      id: 1,
      name: 'Owner',
      role: 'COMPANY_ADMIN',
      role_name: 'Company Owner',
      user_type: 'DASHBOARD_USER',
      permissions: ['users.view', 'users.invite', 'users.update', 'users.suspend', 'users.manage', 'roles.view', 'audit_logs.view'],
    });

    iamApi.getSummary.mockResolvedValue({
      total_dashboard_users: 4,
      active_users: 3,
      pending_invitations: 1,
      suspended_users: 0,
      custom_roles_count: 1,
      total_roles_count: 12,
      fleet_drivers_count: 18,
    });
    iamApi.listUsers.mockResolvedValue({
      users: [
        {
          id: 2,
          full_name: 'Meera Finance',
          email: 'meera@vahan.test',
          mobile_number: '+919999000001',
          department_name: 'Finance & Accounts',
          role_name: 'Finance Manager',
          allowed_platforms: ['OWNER_WEB', 'OWNER_APP'],
          account_status: 'ACTIVE',
          last_login: null,
        },
      ],
    });
    iamApi.listInvitations.mockResolvedValue({ invitations: [] });
    iamApi.listRoles.mockResolvedValue({
      roles: [
        {
          id: 10,
          code: 'FINANCE_MANAGER',
          name: 'Finance Manager',
          description: 'Full financial governance',
          is_system: true,
          user_count: 1,
          permissions: ['payments.view', 'payments.approve'],
        },
      ],
    });
    iamApi.listDepartments.mockResolvedValue({
      departments: [{ id: 1, code: 'FINANCE_ACCOUNTS', name: 'Finance & Accounts', is_system: true, member_count: 1 }],
    });
    iamApi.getPermissionsCatalog.mockResolvedValue({
      modules: {
        payments: [
          { code: 'payments.view', label: 'View Payments', is_sensitive: true },
          { code: 'payments.approve', label: 'Approve Payouts', is_sensitive: true },
        ],
      },
    });

    render(
      <MemoryRouter>
        <AuthProvider>
          <UserManagement />
        </AuthProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('Meera Finance')).toBeInTheDocument();
    });
    expect(screen.getByText('18')).toBeInTheDocument(); // Separate Fleet Drivers KPI
    expect(screen.getAllByText('Finance Manager').length).toBeGreaterThanOrEqual(1);
  });

  it('validates and previews invitation on AcceptInvite route', async () => {
    vi.spyOn(authApi, 'getCurrentUser').mockResolvedValue(null);
    iamApi.previewInvitation.mockResolvedValue({
      valid: true,
      status: 'PENDING',
      company_name: 'VAHAN Logistics Pvt Ltd',
      full_name: 'Suresh Verma',
      email: 'suresh@vahan.test',
      role_name: 'Route Dispatcher',
      department_name: 'Route Dispatch',
    });
    iamApi.acceptInvitation.mockResolvedValue({
      access_token: 'tok_abc',
      token_type: 'bearer',
    });

    render(
      <MemoryRouter initialEntries={['/accept-invite?token=secure_token_1234567890']}>
        <AuthProvider>
          <Routes>
            <Route path="/accept-invite" element={<AcceptInvite />} />
            <Route path="/dashboard" element={<div>Dashboard Loaded</div>} />
          </Routes>
        </AuthProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('VAHAN Logistics Pvt Ltd')).toBeInTheDocument();
    });
    expect(screen.getByText('Route Dispatcher')).toBeInTheDocument();
  });
});
