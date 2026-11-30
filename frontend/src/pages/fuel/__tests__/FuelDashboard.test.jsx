import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { renderWithMemoryRouter, screen, waitFor, fireEvent } from '@/utils/test-utils';
import FuelDashboard from '../FuelDashboard';
import Fuel from '../Fuel';
import * as fuelApi from '@/api/fuelApi';
import * as vehicleApi from '@/api/vehicleApi';

// Mock Recharts to avoid jsdom zero-dimension bounding issues
vi.mock('recharts', async () => {
  const actual = await vi.importActual('recharts');
  return {
    ...actual,
    ResponsiveContainer: ({ children }) => (
      <div data-testid="responsive-container" style={{ width: 800, height: 300 }}>
        {children}
      </div>
    ),
  };
});

// Mock APIs
vi.mock('@/api/fuelApi', () => ({
  getFuelLogs: vi.fn(),
  getFuelTelemetry: vi.fn(),
  getFuelAlerts: vi.fn(),
  createFuelEntry: vi.fn(),
}));

vi.mock('@/api/vehicleApi', () => ({
  getVehicles: vi.fn(),
}));

const mockVehicles = [
  { id: 1, license_plate: 'MH-12-AB-1234', make: 'Tata Prima', status: 'active' },
  { id: 2, license_plate: 'KA-01-CD-5678', make: 'Ashok Leyland', status: 'active' },
];

const mockLogs = [
  {
    id: 101,
    truck_id: 1,
    truck_plate: 'MH-12-AB-1234',
    date: '2026-11-29T10:00:00Z',
    quantity_liters: 150,
    price_per_liter: 95.5,
    total_amount: 14325,
    station: 'Shell Expressway Hub',
    odometer: 45200,
    status: 'COMPLETED',
  },
];

const mockTelemetry = [
  {
    timestamp: '2026-11-30T08:00:00Z',
    expected_level: 280,
    actual_filtered_level: 278,
    raw_level: 279,
    is_theft_alert: false,
  },
  {
    timestamp: '2026-11-30T09:00:00Z',
    expected_level: 270,
    actual_filtered_level: 240,
    raw_level: 238,
    is_theft_alert: true,
  },
];

const mockAlerts = [
  {
    id: 999,
    truck_id: 1,
    truck_plate: 'MH-12-AB-1234',
    timestamp: '2026-11-30T09:00:00Z',
    fuel_drop_liters: 30,
    filtered_level_before: 270,
    filtered_level_after: 240,
    speed: 0,
    latitude: 18.5204,
    longitude: 73.8567,
  },
];

describe('FuelDashboard Component', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vehicleApi.getVehicles.mockResolvedValue(mockVehicles);
    fuelApi.getFuelLogs.mockResolvedValue(mockLogs);
    fuelApi.getFuelAlerts.mockResolvedValue(mockAlerts);
    fuelApi.getFuelTelemetry.mockResolvedValue(mockTelemetry);
  });

  it('renders fuel logs directory without crashing and displays data correctly', async () => {
    renderWithMemoryRouter(<FuelDashboard />);

    // Header title check
    expect(screen.getByText('Fuel Management')).toBeInTheDocument();
    expect(screen.getByText('Fuel Logs Directory')).toBeInTheDocument();

    // Verify row data rendered
    await waitFor(() => {
      expect(screen.getByText('MH-12-AB-1234')).toBeInTheDocument();
      expect(screen.getByText('Shell Expressway Hub')).toBeInTheDocument();
      expect(screen.getByText('150 L')).toBeInTheDocument();
    });
  });

  it('displays empty state when no fuel logs exist', async () => {
    fuelApi.getFuelLogs.mockResolvedValue([]);

    renderWithMemoryRouter(<FuelDashboard />);

    await waitFor(() => {
      expect(screen.getByText('No Refuel Transactions logged')).toBeInTheDocument();
    });
  });

  it('displays error state when fuel logs fetch fails and allows retry', async () => {
    fuelApi.getFuelLogs.mockRejectedValueOnce(new Error('Network Error'));

    renderWithMemoryRouter(<FuelDashboard />);

    await waitFor(() => {
      expect(screen.getByText('Failed to Load Logs')).toBeInTheDocument();
    });

    // Retry recovery
    fuelApi.getFuelLogs.mockResolvedValue(mockLogs);
    fireEvent.click(screen.getByRole('button', { name: /try again/i }));

    await waitFor(() => {
      expect(screen.getByText('MH-12-AB-1234')).toBeInTheDocument();
    });
  });

  it('switches to analytics tab and renders Loader and telemetry without ReferenceError', async () => {
    // Return a delayed promise for telemetry to test the Loader component
    let resolveTelemetry;
    const pendingTelemetry = new Promise((resolve) => {
      resolveTelemetry = resolve;
    });
    fuelApi.getFuelTelemetry.mockReturnValue(pendingTelemetry);

    renderWithMemoryRouter(<FuelDashboard />);

    // Switch to Analytics tab
    const analyticsTabButton = screen.getByText('Fuel Analytics & Theft Telematics');
    fireEvent.click(analyticsTabButton);

    // Verify loading state is shown and Loader executes without throwing ReferenceError
    await waitFor(() => {
      expect(fuelApi.getFuelTelemetry).toHaveBeenCalledWith('1');
    });

    // Resolve telemetry data
    resolveTelemetry(mockTelemetry);

    await waitFor(() => {
      expect(screen.getByText('Fuel Sensor level Curves (Liters)')).toBeInTheDocument();
      expect(screen.getByText('Theft Detection Analytics')).toBeInTheDocument();
      expect(screen.getByText('Historical Theft Alarms Log')).toBeInTheDocument();
    });
  });

  it('renders Fuel router root and sub-route correctly', async () => {
    renderWithMemoryRouter(<Fuel />, { initialEntries: ['/'] });

    await waitFor(() => {
      expect(screen.getByText('Fuel Management')).toBeInTheDocument();
    });
  });
});
