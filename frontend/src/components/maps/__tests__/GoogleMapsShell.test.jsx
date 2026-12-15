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

import { GOOGLE_MAPS_MAP_ID } from '@/config/maps';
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
});
