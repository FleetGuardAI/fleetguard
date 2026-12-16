import { describe, it, expect, vi, beforeEach } from 'vitest';
import React from 'react';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';

let mockPlacesLib = null;

vi.mock('@vis.gl/react-google-maps', () => ({
  useMapsLibrary: () => mockPlacesLib,
}));

vi.mock('@/api/locationApi', () => ({
  locationApi: {
    autocomplete: vi.fn(),
    getPlaceDetails: vi.fn(),
  },
}));

import { locationApi } from '@/api/locationApi';
import { LocationAutocomplete } from '@/components/trip/LocationAutocomplete';

describe('LocationAutocomplete', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockPlacesLib = null;
  });

  it('uses Google Places API (New) AutocompleteSuggestion and resolves coordinates on select', async () => {
    const fetchFields = vi.fn().mockResolvedValue({});
    const toPlace = vi.fn(() => ({
      id: 'ChIJ-ZAziWruCzkRj6B-sh1HvZs',
      formattedAddress: 'Bijnor, Uttar Pradesh, India',
      location: { lat: () => 29.3724, lng: () => 78.1358 },
      fetchFields,
    }));

    mockPlacesLib = {
      AutocompleteSessionToken: class MockToken {},
      AutocompleteSuggestion: {
        fetchAutocompleteSuggestions: vi.fn().mockResolvedValue({
          suggestions: [
            {
              placePrediction: {
                placeId: 'ChIJ-ZAziWruCzkRj6B-sh1HvZs',
                text: { toString: () => 'Bijnor, Uttar Pradesh, India' },
                mainText: { toString: () => 'Bijnor' },
                secondaryText: { toString: () => 'Uttar Pradesh, India' },
                toPlace,
              },
            },
          ],
        }),
      },
    };

    const handleChange = vi.fn();
    render(
      <LocationAutocomplete
        value={null}
        onChange={handleChange}
        placeholder="Search origin..."
      />
    );

    const input = screen.getByPlaceholderText('Search origin...');
    fireEvent.change(input, { target: { value: 'bij' } });

    await waitFor(() => {
      expect(screen.getByText('Bijnor')).toBeInTheDocument();
    });
    expect(screen.getByText('Uttar Pradesh, India')).toBeInTheDocument();
    expect(locationApi.autocomplete).not.toHaveBeenCalled();

    fireEvent.click(screen.getByText('Bijnor'));

    await waitFor(() => {
      expect(handleChange).toHaveBeenCalledWith({
        place_id: 'ChIJ-ZAziWruCzkRj6B-sh1HvZs',
        description: 'Bijnor, Uttar Pradesh, India',
        address: 'Bijnor, Uttar Pradesh, India',
        lat: 29.3724,
        lng: 78.1358,
      });
    });
  });

  it('falls back to backend /v1/locations/autocomplete when Places SDK fails and surfaces errors if both fail', async () => {
    const consoleSpy = vi.spyOn(console, 'error').mockImplementation(() => {});

    mockPlacesLib = {
      AutocompleteSessionToken: class MockToken {},
      AutocompleteSuggestion: {
        fetchAutocompleteSuggestions: vi.fn().mockRejectedValue(new Error('SDK blocked')),
      },
    };
    locationApi.autocomplete.mockResolvedValue([
      {
        place_id: 'backend-1',
        description: 'Bijapur, Karnataka, India',
        main_text: 'Bijapur',
        secondary_text: 'Karnataka, India',
      },
    ]);

    render(<LocationAutocomplete value={null} onChange={vi.fn()} placeholder="Search origin..." />);
    fireEvent.change(screen.getByPlaceholderText('Search origin...'), {
      target: { value: 'bij' },
    });

    await waitFor(() => {
      expect(screen.getByText('Bijapur')).toBeInTheDocument();
    });
    expect(consoleSpy).toHaveBeenCalled();

    // Now simulate both SDK and backend failing -> shows visible alert instead of silent nothing
    locationApi.autocomplete.mockRejectedValue(new Error('Upstream 403 PERMISSION_DENIED'));
    fireEvent.change(screen.getByPlaceholderText('Search origin...'), {
      target: { value: 'bijn' },
    });

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent('Upstream 403 PERMISSION_DENIED');
    });

    consoleSpy.mockRestore();
  });

  it('clears query when parent resets value to null (Intermediate Stops flow)', async () => {
    const { rerender } = render(
      <LocationAutocomplete
        value={{ description: 'Jaipur, Rajasthan' }}
        onChange={vi.fn()}
        placeholder="Add stop..."
      />
    );

    const input = screen.getByPlaceholderText('Add stop...');
    expect(input.value).toBe('Jaipur, Rajasthan');

    rerender(
      <LocationAutocomplete
        value={null}
        onChange={vi.fn()}
        placeholder="Add stop..."
      />
    );

    expect(input.value).toBe('');
  });
});
