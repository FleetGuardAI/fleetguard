import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { renderWithMemoryRouter, screen, waitFor, fireEvent } from '@/utils/test-utils';
import { OperationsEngine } from '../OperationsEngine';
import api from '@/api/client';

// Mock the API client
vi.mock('@/api/client', () => ({
  default: {
    operationsEngine: {
      getDashboard: vi.fn(),
      getInsights: vi.fn(),
      getOperations: vi.fn(),
    },
  },
}));

const mockFullData = {
  success: true,
  data: {
    fleet: {
      total_vehicles: 12,
      active_vehicles: 10,
      vehicles_on_trip: 6,
      idle_vehicles: 4,
      utilization_percentage: 50.0,
    },
    trips: {
      total: 25,
      ongoing: 6,
      completed: 18,
      delayed: 1,
      completion_rate: 72.0,
    },
    drivers: {
      total: 15,
      active: 12,
      assigned: 6,
      unassigned: 6,
    },
    financials: {
      revenue: 450000,
      expenses: 280000,
      fuel_expenses: 150000,
      maintenance_expenses: 60000,
      net_profit: 170000,
      profit_margin: 37.8,
    },
    maintenance: {
      pending: 3,
      overdue: 1,
    },
    telemetry: {
      total_vehicles: 12,
      gps_connected: 8,
      driver_app_tracked: 2,
      manual_tracked: 0,
      untracked: 2,
      stale: 0,
      coverage_percentage: 83.3,
    },
    alerts: [
      {
        id: 'alert_delayed_trips',
        severity: 'critical',
        category: 'trip',
        title: 'Delayed Trips Alert',
        message: '1 trip currently exceeds estimated arrival schedule.',
        timestamp: '2026-11-30T10:00:00Z',
        action_label: 'View Trips',
        action_link: '/dashboard/trips',
      },
    ],
    insights: [
      {
        id: 'fleet_utilization',
        type: 'efficiency',
        title: 'Fleet Utilization',
        primaryValue: '50.0%',
        secondaryValue: '6 of 12 vehicles active on trips',
        trend: '4 idle',
        status: 'Healthy',
        description: 'Active Fleet Deployment',
      },
      {
        id: 'financial_margin',
        type: 'revenue',
        title: 'Revenue & Margins',
        primaryValue: '₹1,70,000',
        secondaryValue: 'Revenue ₹4,50,000 · Exp ₹2,80,000',
        trend: '+37.8% margin',
        status: 'Healthy',
        description: 'Net Operational Profit',
      },
    ],
    generated_at: '2026-11-30T10:00:00Z',
  },
  insights: [
    {
      id: 'fleet_utilization',
      type: 'efficiency',
      title: 'Fleet Utilization',
      primaryValue: '50.0%',
      secondaryValue: '6 of 12 vehicles active on trips',
      trend: '4 idle',
      status: 'Healthy',
      description: 'Active Fleet Deployment',
    },
  ],
};

const mockEmptyData = {
  success: true,
  data: {
    fleet: { total_vehicles: 0, active_vehicles: 0, vehicles_on_trip: 0, idle_vehicles: 0, utilization_percentage: 0 },
    trips: { total: 0, ongoing: 0, completed: 0, delayed: 0, completion_rate: 0 },
    drivers: { total: 0, active: 0, assigned: 0, unassigned: 0 },
    financials: { revenue: 0, expenses: 0, fuel_expenses: 0, maintenance_expenses: 0, net_profit: 0, profit_margin: 0 },
    maintenance: { pending: 0, overdue: 0 },
    telemetry: { total_vehicles: 0, gps_connected: 0, driver_app_tracked: 0, manual_tracked: 0, untracked: 0, stale: 0, coverage_percentage: 0 },
    alerts: [],
    insights: [],
    generated_at: '2026-11-30T10:00:00Z',
  },
  insights: [],
};

describe('OperationsEngine Component', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders operations intelligence with quick-stats, cards, and actionable alerts', async () => {
    api.operationsEngine.getDashboard.mockResolvedValue(mockFullData);

    renderWithMemoryRouter(<OperationsEngine />);

    await waitFor(() => {
      // Header check
      expect(screen.getByText('Operations Engine')).toBeInTheDocument();

      // Quick-stats ribbon
      expect(screen.getByText('50%')).toBeInTheDocument();
      expect(screen.getByText('37.8%')).toBeInTheDocument();
      expect(screen.getByText('83.3%')).toBeInTheDocument();
      expect(screen.getByText('Delayed Trips Alert')).toBeInTheDocument();
      expect(screen.getByText('View Trips')).toBeInTheDocument();

      // Insight Cards
      expect(screen.getAllByText('Fleet Utilization').length).toBeGreaterThanOrEqual(1);
      expect(screen.getByText('Revenue & Margins')).toBeInTheDocument();
      expect(screen.getByText('₹1,70,000')).toBeInTheDocument();
    });
  });

  it('triggers refresh when manual refresh icon is clicked', async () => {
    api.operationsEngine.getDashboard.mockResolvedValue(mockFullData);

    renderWithMemoryRouter(<OperationsEngine />);

    await waitFor(() => {
      expect(screen.getByText('50%')).toBeInTheDocument();
    });

    // Click refresh button
    const refreshBtn = screen.getByTitle('Refresh Operations Engine');
    fireEvent.click(refreshBtn);

    await waitFor(() => {
      expect(api.operationsEngine.getDashboard).toHaveBeenCalledTimes(2);
    });
  });

  it('displays genuine empty state when fleet has zero operational assets', async () => {
    api.operationsEngine.getDashboard.mockResolvedValue(mockEmptyData);

    renderWithMemoryRouter(<OperationsEngine />);

    await waitFor(() => {
      expect(screen.getByText('Operations Engine is ready')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /add vehicle/i })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /create trip/i })).toBeInTheDocument();
    });
  });

  it('renders error state and retry button on network failure', async () => {
    api.operationsEngine.getDashboard.mockRejectedValue(new Error('Network Connection Failed'));
    api.operationsEngine.getInsights.mockRejectedValue(new Error('Network Connection Failed'));

    renderWithMemoryRouter(<OperationsEngine />);

    await waitFor(() => {
      expect(screen.getByText('Operations Engine unavailable')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /retry analysis/i })).toBeInTheDocument();
    });

    // Retry recovery
    api.operationsEngine.getDashboard.mockResolvedValue(mockFullData);
    fireEvent.click(screen.getByRole('button', { name: /retry analysis/i }));

    await waitFor(() => {
      expect(screen.getByText('50%')).toBeInTheDocument();
    });
  });
});
