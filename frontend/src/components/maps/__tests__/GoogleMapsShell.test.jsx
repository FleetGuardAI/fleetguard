import { describe, it, expect, vi, beforeEach } from 'vitest';
import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter, Routes, Route, useNavigate } from 'react-router-dom';

let mapMountCount = 0;
let mapUnmountCount = 0;

vi.mock('@vis.gl/react-google-maps', () => {
  const MapMock = ({ mapId, children }) => {
    React.useEffect(() => {
      mapMountCount += 1;
      return () => {
        mapUnmountCount += 1;
      };
    }, []);
    return (
      <div data-testid="mock-google-map" data-map-id={mapId}>
        {children}
      </div>
    );
  };
  return {
    APIProvider: ({ children }) => <div data-testid="mock-api-provider">{children}</div>,
    Map: MapMock,
    AdvancedMarker: ({ children }) => <div data-testid="mock-advanced-marker">{children}</div>,
    InfoWindow: ({ children }) => <div data-testid="mock-info-window">{children}</div>,
    useMap: () => null,
  };
});

vi.mock('@/api/telematicsApi', () => ({
  getTrackingDrivers: vi.fn().mockResolvedValue([]),
  getDriverTrips: vi.fn().mockResolvedValue([]),
  getDriverLocations: vi.fn().mockResolvedValue({ points: [], gaps: [], stops: [], total_points: 0 }),
  getDriverAnalytics: vi.fn().mockResolvedValue(null),
  getTripRoute: vi.fn().mockResolvedValue([]),
}));

import { GOOGLE_MAPS_MAP_ID } from '@/config/maps';
import { isValidCoord } from '@/utils/coords';
import { getDriverLocations } from '@/api/telematicsApi';
import {
  MapQuotaFallbackView,
  SafeGoogleMapGuard,
} from '@/components/maps/GoogleMapsShell';
import { RouteMap } from '@/components/trip/RouteMap';
import { PersistentMapProvider, usePersistentMap } from '@/context/PersistentMapContext';
import { FleetMap } from '@/pages/dashboard-ai/FleetMap';

describe('Google Maps Migration & Guardrails', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mapMountCount = 0;
    mapUnmountCount = 0;
  });

  it('defaults GOOGLE_MAPS_MAP_ID to DEMO_MAP_ID when VITE_GOOGLE_MAPS_MAP_ID is unset', () => {
    expect(GOOGLE_MAPS_MAP_ID).toBe('DEMO_MAP_ID');
  });

  it('renders graceful quota fallback banner and tabular coordinates when Maps API fails or key is missing', () => {
    render(
      <RouteMap
        origin={{ lat: 28.6139, lng: 77.209 }}
        destination={{ lat: 19.076, lng: 72.8777 }}
        currentPosition={{ lat: 25.4358, lng: 81.8463, label: 'RJ14-AA-1234' }}
      />
    );

    expect(screen.getByTestId('map-quota-fallback')).toBeInTheDocument();
    expect(screen.getByText(/Route Map Unavailable/i)).toBeInTheDocument();
    expect(screen.getByText('RJ14-AA-1234')).toBeInTheDocument();
    expect(screen.getByText('25.43580, 81.84630')).toBeInTheDocument();
  });

  it('displays explicit fallback view with custom reason in MapQuotaFallbackView', () => {
    render(
      <SafeGoogleMapGuard
        fallback={
          <MapQuotaFallbackView
            title="Live Fleet Map Unavailable"
            reason="Daily Google Maps quota exceeded."
            rows={[{ id: 1, label: 'MH12-TR-9988', lat: 18.5204, lng: 73.8567, status: '48 km/h' }]}
          />
        }
      >
        <div>Should not render when no key</div>
      </SafeGoogleMapGuard>
    );

    expect(screen.getByText('Live Fleet Map Unavailable')).toBeInTheDocument();
    expect(screen.getByText('Daily Google Maps quota exceeded.')).toBeInTheDocument();
    expect(screen.getByText('MH12-TR-9988')).toBeInTheDocument();
  });

  it('keeps FleetMap mounted and toggles CSS hidden across Dashboard, Trips, and Assets navigation', async () => {
    function DashboardTab() {
      const { registerSlot } = usePersistentMap();
      React.useEffect(() => {
        registerSlot(true);
        return () => registerSlot(false);
      }, [registerSlot]);
      return <div data-testid="tab-dashboard">Dashboard View</div>;
    }

    function PersistentHost() {
      const { isSlotActive } = usePersistentMap();
      const navigate = useNavigate();
      return (
        <div>
          <button onClick={() => navigate('/dashboard')}>Go Dashboard</button>
          <button onClick={() => navigate('/dashboard/trips')}>Go Trips</button>
          <button onClick={() => navigate('/dashboard/assets')}>Go Assets</button>
          <Routes>
            <Route path="/dashboard" element={<DashboardTab />} />
            <Route path="/dashboard/trips" element={<div data-testid="tab-trips">Trips View</div>} />
            <Route path="/dashboard/assets" element={<div data-testid="tab-assets">Assets View</div>} />
          </Routes>
          <div
            data-testid="persistent-fleet-map-layer"
            className={!isSlotActive ? 'hidden' : ''}
          >
            <FleetMap trucks={[]} />
          </div>
        </div>
      );
    }

    render(
      <MemoryRouter initialEntries={['/dashboard']}>
        <PersistentMapProvider>
          <PersistentHost />
        </PersistentMapProvider>
      </MemoryRouter>
    );

    const mapLayer = screen.getByTestId('persistent-fleet-map-layer');
    expect(screen.getByTestId('tab-dashboard')).toBeInTheDocument();
    expect(mapLayer).not.toHaveClass('hidden');

    fireEvent.click(screen.getByText('Go Trips'));
    expect(screen.getByTestId('tab-trips')).toBeInTheDocument();
    expect(mapLayer).toHaveClass('hidden');

    fireEvent.click(screen.getByText('Go Assets'));
    expect(screen.getByTestId('tab-assets')).toBeInTheDocument();
    expect(mapLayer).toHaveClass('hidden');

    fireEvent.click(screen.getByText('Go Dashboard'));
    await waitFor(() => {
      expect(screen.getByTestId('tab-dashboard')).toBeInTheDocument();
      expect(mapLayer).not.toHaveClass('hidden');
    });

    // Map layer remained in the DOM the entire time without unmounting
    expect(screen.getAllByTestId('persistent-fleet-map-layer')).toHaveLength(1);
  });

  it('rejects null, empty-string, and (0,0) coordinates while parsing numeric strings in MapQuotaFallbackView', () => {
    expect(isValidCoord(null, null)).toBe(false);
    expect(isValidCoord('', '')).toBe(false);
    expect(isValidCoord(0, 0)).toBe(false);
    expect(isValidCoord('0', '0')).toBe(false);
    expect(isValidCoord('26.9124', '75.7873')).toBe(true);

    render(
      <MapQuotaFallbackView
        rows={[
          { id: 1, label: 'Zero Truck', lat: 0, lng: 0, status: 'Invalid' },
          { id: 2, label: 'Empty Truck', lat: '', lng: '', status: 'Invalid' },
          { id: 3, label: 'String Truck', lat: '18.5204', lng: '73.8567', status: 'LIVE' },
        ]}
      />
    );

    expect(screen.getByText('String Truck')).toBeInTheDocument();
    expect(screen.getByText('18.52040, 73.85670')).toBeInTheDocument();
    expect(screen.getAllByText('N/A')).toHaveLength(2);
  });

  it('FleetMap renders staleness badges, vehicle_registration, ignores (0,0), and passes downsample_max', async () => {
    const nowIso = new Date().toISOString();
    const staleIso = new Date(Date.now() - 2 * 3600 * 1000).toISOString();

    render(
      <MemoryRouter initialEntries={['/dashboard?expand=true&driver_id=10']}>
        <FleetMap
          trucks={[
            {
              id: 10,
              driver_name: 'Ramesh',
              vehicle_registration: 'RJ14-TR-1010',
              lat: 26.9124,
              lng: 75.7873,
              speed_kmh: 48,
              status: 'active',
              lastUpdate: nowIso,
            },
            {
              id: 11,
              driver_name: 'Stale Driver',
              vehicle_registration: 'MH12-ST-2020',
              lat: 19.076,
              lng: 72.8777,
              speed_kmh: 0,
              status: 'idle',
              lastUpdate: staleIso,
            },
            {
              id: 12,
              driver_name: 'Null Island',
              vehicle_registration: 'BAD-0000',
              lat: 0,
              lng: 0,
              status: 'active',
              lastUpdate: nowIso,
            },
          ]}
        />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(getDriverLocations).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({ downsample_max: 600 }),
        expect.anything()
      );
    });
    expect(screen.getByText(/RJ14-TR-1010/)).toBeInTheDocument();
    expect(screen.getByText(/MH12-ST-2020/)).toBeInTheDocument();
    expect(screen.queryByText(/BAD-0000/)).not.toBeInTheDocument();
    expect(screen.getAllByText(/LIVE|STALE/).length).toBeGreaterThanOrEqual(2);
  });
});
