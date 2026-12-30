import { screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { renderWithMemoryRouter } from '@/utils/test-utils';
import { Sidebar } from '@/components/shared/Sidebar';
import { FeatureGuard } from '@/components/shared/FeatureGuard';
import VehicleList from '@/pages/vehicles/VehicleList';
import * as authApi from '@/api/authApi';
import * as subscriptionApi from '@/api/subscriptionApi';
import * as vehicleApi from '@/api/vehicleApi';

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

vi.mock('@/api/vehicleApi', () => ({
  getVehicles: vi.fn().mockResolvedValue([]),
  deleteVehicle: vi.fn(),
}));

describe('Dynamic Subscription Feature Visibility & Vehicle Limits', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    authApi.getCurrentUser.mockResolvedValue({
      id: 1,
      name: 'Fleet Owner',
      role: 'COMPANY_ADMIN',
      permissions: [
        'dashboard.view',
        'vehicles.view',
        'drivers.view',
        'hardware_assets.view',
        'maintenance.view',
        'reports.view',
        'users.view',
      ],
    });
  });

  it('hides Growth/Pro modules from Sidebar and locks FeatureGuard for Starter company', async () => {
    subscriptionApi.getMySubscription.mockResolvedValue({
      company_id: 10,
      company_name: 'Starter Co',
      plan_code: 'STARTER',
      plan_name: 'Starter',
      effective_status: 'ACTIVE',
      vehicle_limit: 10,
      active_vehicles: 4,
      is_over_limit: false,
      entitlements: ['owner_dashboard', 'fleet_management', 'driver_management', 'basic_reports'],
    });

    renderWithMemoryRouter(
      <>
        <Sidebar collapsed={false} onToggle={() => {}} mobileOpen={false} onMobileClose={() => {}} />
        <FeatureGuard feature="gps_tracking">
          <div>Protected GPS Map</div>
        </FeatureGuard>
      </>,
      { initialEntries: ['/dashboard'] }
    );

    await waitFor(() => {
      expect(screen.getByTestId('sidebar-subscription-card')).toBeInTheDocument();
    });

    expect(screen.getByText('Vehicles')).toBeInTheDocument();
    expect(screen.queryByText('Hardware Assets')).not.toBeInTheDocument();
    expect(screen.queryByText('Maintenance')).not.toBeInTheDocument();
    expect(screen.queryByText('System Users')).not.toBeInTheDocument();

    expect(screen.queryByText('Protected GPS Map')).not.toBeInTheDocument();
    expect(screen.getByText(/Unlock GPS Tracking/i)).toBeInTheDocument();
  });

  it('shows Growth modules in Sidebar and enforces VehicleList limit warning at capacity', async () => {
    subscriptionApi.getMySubscription.mockResolvedValue({
      company_id: 11,
      company_name: 'Growth Co',
      plan_code: 'GROWTH',
      plan_name: 'Growth',
      effective_status: 'ACTIVE',
      vehicle_limit: 25,
      active_vehicles: 25,
      is_over_limit: false,
      entitlements: [
        'owner_dashboard',
        'fleet_management',
        'gps_tracking',
        'maintenance_management',
        'team_management',
      ],
    });
    vehicleApi.getVehicles.mockResolvedValue([
      {
        id: 1,
        license_plate: 'MH12AB1234',
        make: 'Tata',
        model: 'Prima',
        year: 2024,
        tank_capacity: 400,
        is_active: true,
      },
    ]);

    renderWithMemoryRouter(
      <>
        <Sidebar collapsed={false} onToggle={() => {}} mobileOpen={false} onMobileClose={() => {}} />
        <VehicleList />
      </>,
      { initialEntries: ['/dashboard/vehicles'] }
    );

    await waitFor(() => {
      expect(screen.getByTestId('vehicle-limit-banner')).toBeInTheDocument();
    });

    expect(screen.getAllByText('Hardware Assets').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Maintenance').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/25\/25/).length).toBeGreaterThanOrEqual(2);
    expect(screen.getByRole('button', { name: /Add Vehicle/i })).toBeDisabled();
  });
});
