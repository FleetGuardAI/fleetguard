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
  getFuelDashboardKPIs: vi.fn(),
  getFuelTransactions: vi.fn(),
  getFuelVehicles: vi.fn(),
  getFuelAnalytics: vi.fn(),
  getFuelAlerts: vi.fn(),
  getFuelTelemetry: vi.fn(),
  getFuelLogs: vi.fn(),
  acknowledgeTheftAlert: vi.fn(),
  resolveTheftAlert: vi.fn(),
  createFuelEntry: vi.fn(),
  getFuelSensors: vi.fn(),
  registerFuelSensor: vi.fn(),
  calibrateFuelSensor: vi.fn(),
  testFuelSensor: vi.fn(),
  getVehicleFuelDetail: vi.fn(),
}));

vi.mock('@/api/vehicleApi', () => ({
  getVehicles: vi.fn(),
}));

const mockVehicles = [
  { id: 1, license_plate: 'MH-12-AB-1234', make: 'Tata Prima', status: 'active' },
  { id: 2, license_plate: 'KA-01-CD-5678', make: 'Ashok Leyland', status: 'active' },
];

const mockKPIs = {
  total_expenditure: 525000,
  total_liters: 5500,
  avg_price_per_liter: 95.45,
  avg_km_per_liter: 4.2,
  active_sensors: 3,
  theft_alert_count: 1,
  pending_fuel_expenses: 2,
  today_liters: 320,
};

const mockTransactions = [
  {
    id: 101,
    vehicle_id: 1,
    vehicle_plate: 'MH-12-AB-1234',
    driver_name: 'Ramesh Kumar',
    timestamp: '2026-11-29T10:00:00Z',
    amount_liters: 150,
    price_per_liter: 95.5,
    total_cost: 14325,
    fuel_type: 'DIESEL',
    station: 'Shell Expressway Hub',
    odometer: 45200,
    origin_type: 'DRIVER_EXPENSE',
    receipt_url: null,
  },
];

const mockFuelVehicles = [
  {
    vehicle_id: 1,
    license_plate: 'MH-12-AB-1234',
    fuel_level_percent: 68,
    sensor_status: 'ONLINE',
    last_refuel_at: '2026-11-29T10:00:00Z',
    avg_km_per_liter: 4.1,
    total_liters: 2800,
  },
];

const mockAnalytics = {
  consumption_trend: [
    { date: '2026-11-24', liters: 450 },
    { date: '2026-11-25', liters: 520 },
  ],
  vehicle_rankings: [
    { vehicle_id: 1, license_plate: 'MH-12-AB-1234', km_per_liter: 4.5 },
    { vehicle_id: 2, license_plate: 'KA-01-CD-5678', km_per_liter: 3.8 },
  ],
};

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
    alert_status: 'NEW',
  },
];

describe('FuelDashboard Component', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vehicleApi.getVehicles.mockResolvedValue(mockVehicles);
    fuelApi.getFuelDashboardKPIs.mockResolvedValue(mockKPIs);
    fuelApi.getFuelTransactions.mockResolvedValue(mockTransactions);
    fuelApi.getFuelVehicles.mockResolvedValue(mockFuelVehicles);
    fuelApi.getFuelAnalytics.mockResolvedValue(mockAnalytics);
    fuelApi.getFuelAlerts.mockResolvedValue(mockAlerts);
    fuelApi.getFuelTelemetry.mockResolvedValue(mockTelemetry);
    fuelApi.getFuelLogs.mockResolvedValue([]);
  });

  it('renders dashboard header and KPI cards', async () => {
    renderWithMemoryRouter(<FuelDashboard />);

    expect(screen.getByText('Fuel Intelligence')).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByText('Total Fuel Expenditure')).toBeInTheDocument();
      expect(screen.getByText('Total Liters Consumed')).toBeInTheDocument();
      expect(screen.getByText('Active Sensors')).toBeInTheDocument();
      expect(screen.getByText('Theft Alerts')).toBeInTheDocument();
    });
  });

  it('renders period filter buttons', async () => {
    renderWithMemoryRouter(<FuelDashboard />);

    expect(screen.getByText('Today')).toBeInTheDocument();
    expect(screen.getByText('7 Days')).toBeInTheDocument();
    expect(screen.getByText('30 Days')).toBeInTheDocument();
    expect(screen.getByText('This Month')).toBeInTheDocument();
    expect(screen.getByText('Last Month')).toBeInTheDocument();
  });

  it('renders all 4 tab buttons', async () => {
    renderWithMemoryRouter(<FuelDashboard />);

    expect(screen.getByText('Overview & Analytics')).toBeInTheDocument();
    expect(screen.getByText('Vehicle Fuel Performance')).toBeInTheDocument();
    expect(screen.getByText('Fuel Transactions')).toBeInTheDocument();
    expect(screen.getByText('Theft & Anomaly Alerts')).toBeInTheDocument();
  });

  it('shows overview tab with telemetry chart and theft detection by default', async () => {
    renderWithMemoryRouter(<FuelDashboard />);

    await waitFor(() => {
      expect(screen.getByText('Fuel Level Telemetry (Liters)')).toBeInTheDocument();
      expect(screen.getByText('Theft Detection')).toBeInTheDocument();
    });
  });

  it('switches to transactions tab and shows transaction data', async () => {
    renderWithMemoryRouter(<FuelDashboard />);

    fireEvent.click(screen.getByText('Fuel Transactions'));

    await waitFor(() => {
      expect(screen.getByText('MH-12-AB-1234')).toBeInTheDocument();
      expect(screen.getByText('Shell Expressway Hub')).toBeInTheDocument();
      expect(screen.getByText('Driver Expense')).toBeInTheDocument();
    });
  });

  it('shows empty state when no transactions exist', async () => {
    fuelApi.getFuelTransactions.mockResolvedValue([]);

    renderWithMemoryRouter(<FuelDashboard />);

    fireEvent.click(screen.getByText('Fuel Transactions'));

    await waitFor(() => {
      expect(screen.getByText('No Fuel Transactions')).toBeInTheDocument();
    });
  });

  it('switches to vehicle performance tab and shows vehicle data', async () => {
    renderWithMemoryRouter(<FuelDashboard />);

    fireEvent.click(screen.getByText('Vehicle Fuel Performance'));

    await waitFor(() => {
      expect(screen.getByText('MH-12-AB-1234')).toBeInTheDocument();
    });
  });

  it('switches to alerts tab and shows alert data', async () => {
    renderWithMemoryRouter(<FuelDashboard />);

    fireEvent.click(screen.getByText('Theft & Anomaly Alerts'));

    await waitFor(() => {
      expect(screen.getByText('MH-12-AB-1234')).toBeInTheDocument();
      expect(screen.getByText('New')).toBeInTheDocument();
    });
  });

  it('shows empty state when no alerts exist', async () => {
    fuelApi.getFuelAlerts.mockResolvedValue([]);

    renderWithMemoryRouter(<FuelDashboard />);

    fireEvent.click(screen.getByText('Theft & Anomaly Alerts'));

    await waitFor(() => {
      expect(screen.getByText('No Fuel Alerts')).toBeInTheDocument();
    });
  });

  it('renders Loader component without ReferenceError', async () => {
    // Return a delayed promise for telemetry to test the Loader component
    let resolveTelemetry;
    const pendingTelemetry = new Promise((resolve) => {
      resolveTelemetry = resolve;
    });
    fuelApi.getFuelTelemetry.mockReturnValue(pendingTelemetry);

    renderWithMemoryRouter(<FuelDashboard />);

    // Verify loading state is shown without throwing ReferenceError
    await waitFor(() => {
      expect(fuelApi.getFuelTelemetry).toHaveBeenCalled();
    });

    // Resolve telemetry data
    resolveTelemetry(mockTelemetry);

    await waitFor(() => {
      expect(screen.getByText('Fuel Level Telemetry (Liters)')).toBeInTheDocument();
    });
  });

  it('renders action buttons: Export CSV, Add Sensor, Add Fuel Entry', () => {
    renderWithMemoryRouter(<FuelDashboard />);

    expect(screen.getByText('Export CSV')).toBeInTheDocument();
    expect(screen.getByText('Add Sensor')).toBeInTheDocument();
    expect(screen.getByText('Add Fuel Entry')).toBeInTheDocument();
  });

  it('renders Fuel router root correctly', async () => {
    renderWithMemoryRouter(<Fuel />, { initialEntries: ['/'] });

    await waitFor(() => {
      expect(screen.getByText('Fuel Intelligence')).toBeInTheDocument();
    });
  });
});
