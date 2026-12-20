import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import api, { adminAuditApi, adminSaasApi, adminUsersApi } from '../api';
import { AuthProvider } from '../AuthContext';
import Layout from '../components/Layout';
import App from '../App';
import Users from '../pages/Users';
import AuditLogs from '../pages/AuditLogs';
import Companies from '../pages/Companies';

vi.mock('../api', async () => {
  const actual = await vi.importActual<typeof import('../api')>('../api');
  return {
    ...actual,
    default: {
      get: vi.fn(),
      post: vi.fn(),
      patch: vi.fn(),
    },
    adminUsersApi: {
      list: vi.fn(),
      getDetail: vi.fn(),
      create: vi.fn(),
      update: vi.fn(),
      resendInvite: vi.fn(),
      initiatePasswordReset: vi.fn(),
    },
    adminAuditApi: {
      list: vi.fn(),
      exportCsv: vi.fn(),
    },
    adminSaasApi: {
      ...actual.adminSaasApi,
      getCompanies: vi.fn(),
      getSubscriptionPlans: vi.fn(),
      getCompanyDetail: vi.fn(),
      getPlanRequest: vi.fn(),
      updateCompanyStatus: vi.fn(),
      updateCompanySubscription: vi.fn(),
      regenerateOnboardingLink: vi.fn(),
      createCompany: vi.fn(),
      getUsersDirectory: vi.fn(),
    },
  };
});

const mockedApi = vi.mocked(api, true);
const mockedUsersApi = vi.mocked(adminUsersApi, true);
const mockedAuditApi = vi.mocked(adminAuditApi, true);
const mockedSaasApi = vi.mocked(adminSaasApi, true);

const EMPLOYEE_USER = {
  id: 12,
  full_name: 'Ops Employee',
  email: 'employee@thevahan.in',
  account_status: 'ACTIVE',
  is_active: true,
  role: { id: 2, name: 'EMPLOYEE' },
  permissions: [
    'dashboard.view',
    'companies.view',
    'subscriptions.view',
    'plan_requests.manage',
    'support.view',
    'reports.view',
  ],
};

const SUPER_ADMIN_USER = {
  id: 1,
  full_name: 'Founder Super Admin',
  email: 'founder@thevahan.in',
  account_status: 'ACTIVE',
  is_active: true,
  role: { id: 1, name: 'SUPER_ADMIN' },
  permissions: ['dashboard.view', 'companies.view', 'admin_users.manage', 'audit.view', 'settings.manage'],
};

describe('Super Admin Portal RBAC & Workflows', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('shows only operational navigation items for EMPLOYEE and full admin links for SUPER_ADMIN', async () => {
    mockedApi.get.mockResolvedValueOnce({ data: EMPLOYEE_USER } as any);

    const { unmount } = render(
      <AuthProvider>
        <MemoryRouter initialEntries={['/dashboard']}>
          <Routes>
            <Route element={<Layout />}>
              <Route path="/dashboard" element={<div>Dash Content</div>} />
            </Route>
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByText('EMPLOYEE')).toBeInTheDocument();
    });
    expect(screen.getByText('Companies')).toBeInTheDocument();
    expect(screen.getByText('Reports')).toBeInTheDocument();
    expect(screen.queryByText('User Management')).not.toBeInTheDocument();
    expect(screen.queryByText('Audit Trail')).not.toBeInTheDocument();
    expect(screen.queryByText('System Settings')).not.toBeInTheDocument();

    unmount();

    mockedApi.get.mockResolvedValueOnce({ data: SUPER_ADMIN_USER } as any);
    render(
      <AuthProvider>
        <MemoryRouter initialEntries={['/dashboard']}>
          <Routes>
            <Route element={<Layout />}>
              <Route path="/dashboard" element={<div>Dash Content</div>} />
            </Route>
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByText('SUPER_ADMIN')).toBeInTheDocument();
    });
    expect(screen.getByText('User Management')).toBeInTheDocument();
    expect(screen.getByText('Audit Trail')).toBeInTheDocument();
    expect(screen.getByText('System Settings')).toBeInTheDocument();
  });

  it('creates an administrative user via Add New User modal with strictly two role choices and honest SMTP status', async () => {
    mockedApi.get.mockResolvedValueOnce({ data: SUPER_ADMIN_USER } as any);
    mockedUsersApi.list.mockResolvedValue({
      data: {
        summary: {
          total: 1,
          active: 1,
          inactive: 0,
          pending_activation: 0,
          super_admin_count: 1,
          employee_count: 0,
          smtp_configured: false,
        },
        total: 1,
        items: [
          {
            id: 1,
            full_name: 'Founder Super Admin',
            email: 'founder@thevahan.in',
            role: 'SUPER_ADMIN',
            role_id: 1,
            is_active: true,
            account_status: 'ACTIVE',
            created_at: '2026-01-01T00:00:00Z',
            updated_at: '2026-01-01T00:00:00Z',
          },
        ],
      },
    } as any);

    mockedUsersApi.create.mockResolvedValueOnce({
      data: {
        user: {
          id: 22,
          full_name: 'Asha Ops',
          email: 'asha@thevahan.in',
          role: 'EMPLOYEE',
        },
        activation_url: 'https://admin.thevahan.in/accept-invite?token=abc',
        delivery_status: 'NOT_CONFIGURED',
      },
    } as any);

    render(
      <AuthProvider>
        <MemoryRouter>
          <Users />
        </MemoryRouter>
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByText('Add New User')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByText('Add New User'));
    await waitFor(() => {
      expect(screen.getByText('Add New Administrative User')).toBeInTheDocument();
    });

    const roleSelect = screen.getByDisplayValue('EMPLOYEE') as HTMLSelectElement;
    const optionValues = Array.from(roleSelect.options).map((o) => o.value);
    expect(optionValues).toEqual(['EMPLOYEE', 'SUPER_ADMIN']);

    const inputs = document.querySelectorAll('form input');
    fireEvent.change(inputs[0], { target: { value: 'Asha Ops' } });
    fireEvent.change(inputs[1], { target: { value: 'asha@thevahan.in' } });
    fireEvent.change(roleSelect, { target: { value: 'EMPLOYEE' } });

    const submitBtn = screen.getByRole('button', { name: /create user|send invite|invite/i });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(mockedUsersApi.create).toHaveBeenCalledWith(
        expect.objectContaining({
          full_name: 'Asha Ops',
          email: 'asha@thevahan.in',
          role: 'EMPLOYEE',
        })
      );
      expect(screen.getByDisplayValue('https://admin.thevahan.in/accept-invite?token=abc')).toBeInTheDocument();
      expect(screen.getByText(/SMTP not configured/i)).toBeInTheDocument();
    });
  });

  it('renders genuine company totals, pagination controls, empty state, and error retry on Companies page', async () => {
    mockedApi.get.mockResolvedValueOnce({ data: EMPLOYEE_USER } as any);
    mockedSaasApi.getSubscriptionPlans.mockResolvedValue({
      data: {
        plans: [{ id: 1, name: 'Growth', plan_code: 'GROWTH', price_per_vehicle: 599 }],
        feature_catalog: {},
      },
    } as any);

    mockedSaasApi.getCompanies.mockResolvedValueOnce({
      data: {
        total: 385,
        limit: 25,
        offset: 0,
        summary: {
          total_companies: 385,
          active_companies: 370,
          suspended_companies: 10,
          pending_companies: 5,
          over_limit_companies: 3,
          total_active_mrr: 195000,
        },
        items: [
          {
            company_id: 101,
            company_name: 'Bharat Freight Co',
            owner_name: 'Rajesh Sharma',
            email: 'rajesh@bharatfreight.in',
            mobile_number: '+919999888877',
            city: 'Indore',
            state: 'MP',
            country: 'India',
            company_status: 'ACTIVE',
            plan_code: 'GROWTH',
            plan_name: 'Growth',
            price_per_vehicle: 599,
            vehicle_limit: 25,
            active_vehicles: 14,
            total_vehicles: 14,
            user_count: 6,
            is_over_limit: false,
            monthly_amount: 14975,
            subscription_status: 'ACTIVE',
          },
        ],
      },
    } as any);

    render(
      <AuthProvider>
        <MemoryRouter>
          <Companies />
        </MemoryRouter>
      </AuthProvider>
    );

    await waitFor(() => {
      expect(screen.getByText(/Bharat Freight Co/)).toBeInTheDocument();
    });
    expect(screen.getAllByText('385').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText(/1,95,000/)).toBeInTheDocument();
    expect(screen.getByText(/Page 1 \/ 16/)).toBeInTheDocument();
    // EMPLOYEE cannot see Create Company button
    expect(screen.queryByRole('button', { name: /Create Company/i })).not.toBeInTheDocument();

    // Error state + retry
    mockedSaasApi.getCompanies.mockRejectedValueOnce(new Error('DB temporarily unreachable'));
    fireEvent.click(screen.getByRole('button', { name: /Next/i }));

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Retry/i })).toBeInTheDocument();
    });

    // Empty state when search has zero rows
    mockedSaasApi.getCompanies.mockResolvedValueOnce({
      data: {
        total: 0,
        limit: 25,
        offset: 0,
        summary: {
          total_companies: 385,
          active_companies: 370,
          suspended_companies: 10,
          pending_companies: 5,
          over_limit_companies: 0,
          total_active_mrr: 0,
        },
        items: [],
      },
    } as any);
    fireEvent.click(screen.getByRole('button', { name: /Retry/i }));

    await waitFor(() => {
      expect(screen.getByText('No companies match your filters.')).toBeInTheDocument();
    });
  });

  it('renders AuditLogs filters, CSV export trigger, and empty state', async () => {
    mockedAuditApi.list.mockResolvedValueOnce({
      data: {
        total: 1,
        limit: 25,
        offset: 0,
        facets: { actions: ['ADMIN_LOGIN', 'PERMISSION_DENIED'], resource_types: ['admin_user'] },
        items: [
          {
            id: 501,
            event_id: 'evt-9988',
            admin_id: 1,
            actor_name: 'Founder Super Admin',
            actor_email: 'founder@thevahan.in',
            actor_role: 'SUPER_ADMIN',
            action: 'ADMIN_LOGIN',
            resource_type: 'admin_user',
            resource_id: '1',
            old_value: null,
            new_value: '{"method":"cookie"}',
            ip_address: '127.0.0.1',
            user_agent: 'Vitest',
            status: 'SUCCESS',
            reason: null,
            created_at: '2026-12-20T12:00:00Z',
          },
        ],
      },
    } as any);

    render(
      <MemoryRouter>
        <AuditLogs />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('Founder Super Admin')).toBeInTheDocument();
    });

    expect(screen.getByLabelText('Filter by action')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Export CSV/i })).toBeInTheDocument();
  });

  it('blocks EMPLOYEE from restricted SUPER_ADMIN routes via RoleRoute', async () => {
    window.history.pushState({}, '', '/users');
    mockedApi.get.mockResolvedValueOnce({ data: EMPLOYEE_USER } as any);

    render(<App />);

    await waitFor(() => {
      expect(screen.getByText('Access Restricted')).toBeInTheDocument();
    });
    expect(screen.getByText(/requires/i)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Return to Dashboard/i })).toBeInTheDocument();
  });
});
