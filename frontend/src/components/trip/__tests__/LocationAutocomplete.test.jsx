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

  it('rejects coordinate-less place details, keeps lookupError visible outside dropdown, and clears coords on manual edit', async () => {
    const consoleSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
    const fetchFields = vi.fn().mockRejectedValue(new Error('Places details 403'));
    const validFetchFields = vi.fn().mockResolvedValue({});

    mockPlacesLib = {
      AutocompleteSessionToken: class MockToken {},
      AutocompleteSuggestion: {
        fetchAutocompleteSuggestions: vi.fn().mockResolvedValue({
          suggestions: [
            {
              placePrediction: {
                placeId: 'pid-bad',
                text: { toString: () => 'Broken Place, India' },
                mainText: { toString: () => 'Broken Place' },
                secondaryText: { toString: () => 'India' },
                toPlace: () => ({ fetchFields }),
              },
            },
            {
              placePrediction: {
                placeId: 'pid-good',
                text: { toString: () => 'Jaipur, Rajasthan, India' },
                mainText: { toString: () => 'Jaipur' },
                secondaryText: { toString: () => 'Rajasthan, India' },
                toPlace: () => ({
                  id: 'pid-good',
                  formattedAddress: 'Jaipur, Rajasthan, India',
                  location: { lat: () => 26.9124, lng: () => 75.7873 },
                  fetchFields: validFetchFields,
                }),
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
    fireEvent.change(input, { target: { value: 'ja' } });

    await waitFor(() => {
      expect(screen.getByText('Broken Place')).toBeInTheDocument();
    });

    // Clicking failed place closes dropdown, calls onChange(null) (NOT without coords), and shows visible alert
    fireEvent.click(screen.getByText('Broken Place'));
    await waitFor(() => {
      expect(handleChange).toHaveBeenCalledWith(null);
      expect(screen.getByRole('alert')).toHaveTextContent('Places details 403');
    });
    expect(handleChange).not.toHaveBeenCalledWith(
      expect.objectContaining({ place_id: 'pid-bad' })
    );

    // Selecting valid place succeeds, then manual text edit clears lat/lng/place_id
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value: 'jaip' } });
    await waitFor(() => {
      expect(screen.getByText('Jaipur')).toBeInTheDocument();
    });
    fireEvent.click(screen.getByText('Jaipur'));
    await waitFor(() => {
      expect(handleChange).toHaveBeenLastCalledWith(
        expect.objectContaining({ place_id: 'pid-good', lat: 26.9124, lng: 75.7873 })
      );
    });

    // Simulate parent passing selected value and user typing a manual edit -> clears coords
    const { rerender } = render(
      <LocationAutocomplete
        value={{
          place_id: 'pid-good',
          description: 'Jaipur, Rajasthan, India',
          lat: 26.9124,
          lng: 75.7873,
        }}
        onChange={handleChange}
        placeholder="Edit origin..."
      />
    );
    const editInput = screen.getByPlaceholderText('Edit origin...');
    fireEvent.change(editInput, { target: { value: 'Jaipur Custom' } });
    expect(handleChange).toHaveBeenLastCalledWith(
      expect.objectContaining({
        description: 'Jaipur Custom',
        lat: null,
        lng: null,
        place_id: null,
      })
    );
    consoleSpy.mockRestore();
  });
});
