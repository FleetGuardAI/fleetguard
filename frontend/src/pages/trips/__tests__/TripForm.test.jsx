import { describe, it, expect, vi, beforeEach } from 'vitest';
import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

vi.mock('@vis.gl/react-google-maps', () => ({
  useMapsLibrary: () => null,
  APIProvider: ({ children }) => <div>{children}</div>,
  Map: ({ children }) => <div>{children}</div>,
  AdvancedMarker: ({ children }) => <div>{children}</div>,
  InfoWindow: ({ children }) => <div>{children}</div>,
  useMap: () => null,
}));

vi.mock('@/api/vehicleApi', () => ({
  getVehicles: vi.fn().mockResolvedValue([{ id: 1, registration_number: 'RJ14-TEST-01' }]),
}));
vi.mock('@/api/driverApi', () => ({
  getDrivers: vi.fn().mockResolvedValue([{ id: 2, name: 'Test Driver' }]),
}));
vi.mock('@/api/tripApi', () => ({
  createTrip: vi.fn(),
  evaluateTripIntelligence: vi.fn().mockResolvedValue({}),
  recommendTripAssets: vi.fn().mockResolvedValue({}),
  getCorridorBenchmark: vi.fn().mockResolvedValue(null),
}));
vi.mock('@/api/locationApi', () => ({
  locationApi: {
    autocomplete: vi.fn().mockResolvedValue([]),
    getPlaceDetails: vi.fn(),
    optimizeRoutes: vi.fn(),
    calculateRoute: vi.fn(),
    decodePolyline: vi.fn(() => []),
  },
}));
vi.mock('@/components/ui/Toast', () => ({
  useToast: () => ({ success: vi.fn(), error: vi.fn() }),
}));

import TripForm from '@/pages/trips/TripForm';
import { createTrip } from '@/api/tripApi';

describe('TripForm coordinate guardrails', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('requires valid pickup/dropoff coordinates before enabling dispatch', async () => {
    render(
      <MemoryRouter>
        <TripForm />
      </MemoryRouter>
    );

    const dispatchBtn = await screen.findByRole('button', { name: /Dispatch Trip/i });
    expect(dispatchBtn).toBeDisabled();

    // Selecting vehicle and driver without valid place coordinates still leaves Dispatch disabled
    const selects = screen.getAllByRole('combobox');
    fireEvent.change(selects[1], { target: { value: '1' } });
    fireEvent.change(selects[2], { target: { value: '2' } });
    expect(dispatchBtn).toBeDisabled();
    expect(createTrip).not.toHaveBeenCalled();
  });
});
