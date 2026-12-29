import { describe, it, expect, vi, beforeEach } from 'vitest';
import React from 'react';
import { render, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

const wsConstructorSpy = vi.fn();

vi.mock('@/api/tripApi', () => ({
  getTripById: vi.fn().mockResolvedValue({
    id: 42,
    trip_id: 'TRP-0042',
    status: 'IN_PROGRESS',
    driver_id: 7,
    truck_id: 9,
    start_point: 'Pune',
    end_point: 'Jaipur',
    timeline: [],
    waypoints: [],
  }),
  getLiveTripIntelligence: vi.fn().mockResolvedValue({
    health_status: 'HEALTHY',
    snapshot_available: true,
    expected_profit: 12000,
    projected_profit: 12000,
    profit_erosion: 0,
    deviations: [],
    elapsed_hours: 1.5,
    actual_distance: 80,
    expected_distance: 200,
    actual_cost_so_far: 2000,
    warnings: [],
  }),
  getTripSettlement: vi.fn().mockResolvedValue(null),
  getVehicles: vi.fn().mockResolvedValue([]),
  getDrivers: vi.fn().mockResolvedValue([]),
  getActiveTripRoute: vi.fn().mockResolvedValue(null),
  getTripRouteVersions: vi.fn().mockResolvedValue([]),
  getTripDeviations: vi.fn().mockResolvedValue([]),
  getTripBreadcrumbs: vi.fn().mockResolvedValue({ total_points: 0, points: [], stops: [] }),
  getTripExpenses: vi.fn().mockResolvedValue([]),
  getTripVerification: vi.fn().mockResolvedValue(null),
}));

vi.mock('@/context/AuthContext', () => ({
  useAuth: () => ({ user: { id: 1, company_id: 55 } }),
}));
vi.mock('@/components/ui/Toast', () => ({
  useToast: () => ({ success: vi.fn(), error: vi.fn() }),
}));
vi.mock('@/components/trip/TripDocumentsPanel', () => ({
  default: () => <div />,
}));

import TripDetail from '@/pages/trips/TripDetail';

describe('TripDetail + LiveTripHealthCard WebSocket deduplication', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    globalThis.WebSocket = class MockWebSocket {
      static OPEN = 1;
      constructor(url) {
        wsConstructorSpy(url);
        this.readyState = 1;
      }
      send() {}
      close() {
        this.readyState = 3;
      }
    };
  });

  it('opens only one /ws/fleet/{companyId} connection when rendering TripDetail with LiveTripHealthCard', async () => {
    render(
      <MemoryRouter initialEntries={['/dashboard/trips/42']}>
        <Routes>
          <Route path="/dashboard/trips/:id" element={<TripDetail />} />
        </Routes>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(wsConstructorSpy).toHaveBeenCalled();
    });
    expect(wsConstructorSpy).toHaveBeenCalledTimes(1);
    expect(wsConstructorSpy.mock.calls[0][0]).toContain('/api/v1/ws/fleet/55');
  });
});
