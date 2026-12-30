import { describe, it, expect, vi, beforeEach } from 'vitest';
import { screen, waitFor, fireEvent } from '@testing-library/react';
import { Route, Routes, useLocation } from 'react-router-dom';
import { renderWithMemoryRouter } from '@/utils/test-utils';
import AppLayout from '@/layouts/AppLayout';
import DashboardOverview from '@/pages/DashboardOverview';
import VehicleList from '@/pages/vehicles/VehicleList';
import { BRAND_NAME } from '@/config/brand';
import * as authApi from '@/api/authApi';
import * as subscriptionApi from '@/api/subscriptionApi';
import * as dashboardApi from '@/api/dashboardApi';
import * as vehicleApi from '@/api/vehicleApi';
import * as telematicsApi from '@/api/telematicsApi';

vi.mock('@/api/authApi', () => ({
  getCurrentUser: vi.fn(),
  logout: vi.fn(),
}));

vi.mock('@/api/subscriptionApi', () => ({
  getSubscriptionPlans: vi.fn(),
  estimateSubscriptionPricing: vi.fn(),
  submitSubscriptionRequest: vi.fn(),
  getMySubscription: vi.fn(),
}));

vi.mock('@/api/dashboardApi', () => ({
  getFleetHealth: vi.fn(),
  getDashboardData: vi.fn(),
  getUpcomingAlerts: vi.fn(),
}));

vi.mock('@/api/vehicleApi', () => ({
  getVehicles: vi.fn(),
  deleteVehicle: vi.fn(),
}));

vi.mock('@/api/telematicsApi', () => ({
  getLiveTracking: vi.fn(),
}));

vi.mock('@/hooks/useFleetWebSocket', () => ({
  useFleetWebSocket: vi.fn(),
}));

function LocationSpy() {
  const loc = useLocation();
  return <div data-testid="route-spy">{loc.pathname + loc.search}</div>;
}

describe('Dashboard v2 Anodized Graphite & Warm Paper Layout', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    authApi.getCurrentUser.mockResolvedValue({
      id: 1,
      name: 'Suryansh Chaudhary',
      role: 'COMPANY_ADMIN',
      permissions: [
        'dashboard.view',
        'trips.view',
        'trips.create',
        'fuel.view',
        'expenses.view',
        'payments.view',
        'vehicles.view',
        'drivers.view',
        'maintenance.view',
        'hardware_assets.view',
        'documents.view',
        'reports.view',
        'company_settings.view',
        'users.view',
        'roles.view',
        'audit_logs.view',
        'support.view',
      ],
    });

    subscriptionApi.getMySubscription.mockResolvedValue({
      company_id: 10,
      company_name: 'SC1 Transport',
      plan_code: 'PRO',
      plan_name: 'Pro',
      effective_status: 'ACTIVE',
      vehicle_limit: 100,
      active_vehicles: 18,
      is_over_limit: false,
      entitlements: [
        'owner_dashboard',
        'trip_management',
        'fleet_management',
        'driver_management',
        'gps_tracking',
        'fuel_analytics',
        'expense_management',
        'maintenance_management',
        'document_management',
        'operational_intelligence',
        'basic_reports',
        'advanced_reports',
        'team_management',
      ],
    });

    dashboardApi.getFleetHealth.mockResolvedValue({
      status: 'healthy',
      active_vehicles: 12,
      total_vehicles: 18,
      fleet_avg_kmpl: 4.1,
    });

    dashboardApi.getDashboardData.mockResolvedValue({
      kpis: {
        active_trucks: 12,
        total_trucks: 18,
        pending_approvals: 3,
        theft_alerts: 1,
        flagged_variance_inr: 9720,
        fleet_avg_kmpl: 4.1,
        total_expenses_month: 285000,
      },
      recentActivity: [
        {
          id: 'act-1',
          type: 'fuel',
          truck_plate: 'UP 12 AZ 2390',
          title: 'Delhi → Dehradun · 210 L',
          amount: 18900,
          status: 'flagged',
          date: '2026-12-30T08:45:00Z',
        },
        {
          id: 'act-2',
          type: 'fuel',
          truck_plate: 'UP 16 AT 4512',
          title: 'Mumbai → Ahmedabad · 145 L',
          amount: 13050,
          status: 'verified',
          date: '2026-12-30T06:00:00Z',
        },
      ],
      fuelChart: [],
    });

    dashboardApi.getUpcomingAlerts.mockResolvedValue([
      {
        id: 'fuel-alert-1',
        severity: 'critical',
        text: 'Fuel leak flagged · +108 L on UP 12 AZ 2390',
      },
    ]);

    vehicleApi.getVehicles.mockResolvedValue([
      {
        id: 101,
        license_plate: 'UP 12 AZ 2390',
        make: 'Ashok Leyland',
        model: '2820',
        driver_name: 'Arnav Chauhan',
        is_active: true,
        speed_kmh: 52,
        current_km: 142390,
        avg_km_per_liter: 4.1,
      },
      {
        id: 102,
        license_plate: 'HR 55 AC 8821',
        make: 'Tata',
        model: 'Prima',
        driver_name: 'Bhaskar Adhikary',
        is_active: true,
        gps_offline: true,
        offline_hours: 23,
      },
    ]);

    telematicsApi.getLiveTracking.mockResolvedValue([
      {
        vehicle_id: 101,
        license_plate: 'UP 12 AZ 2390',
        driver_name: 'Arnav Chauhan',
        route: 'Delhi → Dehradun',
        speed_kmh: 52,
        status: 'moving',
        odometer: 142390,
        avg_kmpl: 4.1,
        lat: 28.6139,
        lng: 77.209,
      },
      {
        vehicle_id: 102,
        license_plate: 'HR 55 AC 8821',
        driver_name: 'Bhaskar Adhikary',
        route: 'Roorkee bypass',
        speed_kmh: 0,
        status: 'offline',
        offline_hours: 23,
        lat: 29.8543,
        lng: 77.888,
      },
    ]);
  });

  it('renders all 16 restored Sidebar links, footer widgets, and compact v2 AppLayout header controls', async () => {
    renderWithMemoryRouter(
      <Routes>
        <Route path="/dashboard" element={<AppLayout />}>
          <Route index element={<div>Today body</div>} />
        </Route>
        <Route path="/dashboard/trips/new" element={<LocationSpy />} />
      </Routes>,
      { initialEntries: ['/dashboard'] }
    );

    expect(await screen.findByText(BRAND_NAME)).toBeInTheDocument();

    const expectedLinks = [
      'Today',
      'AI Co-Pilot',
      'Reports & Analytics',
      'Vehicles',
      'Drivers',
      'Hardware Assets',
      'Documents',
      'Trips',
      'Fuel Management',
      'Expense Management',
      'Payments',
      'Maintenance',
      'System Users',
      'Roles & Permissions',
      'Audit Logs',
      'Settings',
    ];
    for (const label of expectedLinks) {
      expect(await screen.findByRole('link', { name: label })).toBeInTheDocument();
    }

    expect(screen.getByTestId('sidebar-subscription-card')).toBeInTheDocument();
    expect(screen.getByText('Company Owner')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Open support/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Log out/i })).toBeInTheDocument();

    expect(screen.getByPlaceholderText(/Ask Vahan/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Play morning brief/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /New trip/i }));
    expect(await screen.findByTestId('route-spy')).toHaveTextContent('/dashboard/trips/new');
  });

  it('renders Today KPI strip without hardcoded 4.1 fallback and shows quick Copilot chips', async () => {
    dashboardApi.getFleetHealth.mockResolvedValueOnce({ status: 'healthy', active_vehicles: 12 });
    dashboardApi.getDashboardData.mockResolvedValueOnce({
      kpis: { active_trucks: 12, total_trucks: 18, pending_approvals: 3, theft_alerts: 1 },
      recentActivity: [
        {
          id: 'act-1',
          type: 'fuel',
          truck_plate: 'UP 12 AZ 2390',
          title: 'Delhi → Dehradun · 210 L',
          amount: 18900,
          status: 'flagged',
          date: '2026-12-30T08:45:00Z',
        },
        {
          id: 'act-2',
          type: 'fuel',
          truck_plate: 'UP 16 AT 4512',
          title: 'Mumbai → Ahmedabad · 145 L',
          amount: 13050,
          status: 'verified',
          date: '2026-12-30T06:00:00Z',
        },
      ],
      fuelChart: [],
    });

    renderWithMemoryRouter(<DashboardOverview />, { initialEntries: ['/dashboard'] });

    expect(await screen.findByText('Needs your decision')).toBeInTheDocument();
    expect(screen.getByText('Fuel variance flagged')).toBeInTheDocument();
    expect(screen.getByText('Recent fuel & trip khata')).toBeInTheDocument();
    expect(screen.getByText('Live vehicles')).toBeInTheDocument();
    expect(screen.getByText("Summarize today's delays")).toBeInTheDocument();
    expect(screen.getByText('Trips missing GPS')).toBeInTheDocument();
    expect(screen.getByText('Clear stale trips')).toBeInTheDocument();
    expect(screen.getByText('Fuel spend spikes')).toBeInTheDocument();
    expect(screen.queryByText('4.1 km/L')).not.toBeInTheDocument();
    expect(screen.getAllByText('—').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('UP 12 AZ 2390').length).toBeGreaterThanOrEqual(1);

    fireEvent.click(screen.getByRole('tab', { name: 'Flagged' }));
    expect(screen.queryByText(/Mumbai → Ahmedabad/i)).not.toBeInTheDocument();
    expect(screen.getByText(/Delhi → Dehradun/i)).toBeInTheDocument();
  });

  it('renders Live fleet tracking split view on /dashboard/vehicles?view=live', async () => {
    renderWithMemoryRouter(<VehicleList />, {
      initialEntries: ['/dashboard/vehicles?view=live'],
    });

    expect(await screen.findByText('Live vehicles')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^All/ })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^Moving/ })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^Offline/ })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Open trip khata/i })).toBeInTheDocument();
  });
});
