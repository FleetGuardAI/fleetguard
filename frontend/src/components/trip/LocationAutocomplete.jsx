import React, { useState, useEffect, useRef } from 'react';
import { useMapsLibrary } from '@vis.gl/react-google-maps';
import { MapPin, X, Loader2, AlertCircle } from 'lucide-react';
import { locationApi } from '@/api/locationApi';
import { cn } from '@/utils/cn';
import { isValidCoord } from '@/utils/coords';

function extractText(val) {
  if (!val) return '';
  if (typeof val === 'string') return val;
  if (typeof val.text === 'string') return val.text;
  if (typeof val.toString === 'function') return val.toString();
  return '';
}

export function LocationAutocomplete({
  value,
  onChange,
  placeholder = 'Search location...',
  icon: Icon = MapPin,
  className,
}) {
  const placesLib = useMapsLibrary('places');

  const [query, setQuery] = useState(value?.description || value?.address || '');
  const [predictions, setPredictions] = useState([]);
  const [isOpen, setIsOpen] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [hasSearched, setHasSearched] = useState(false);
  const [lookupError, setLookupError] = useState(null);
  const [sessionToken, setSessionToken] = useState(null);

  const wrapperRef = useRef(null);
  const sdkTokenRef = useRef(null);
  const requestIdRef = useRef(0);
  const suppressNextSearchRef = useRef(false);

  // Sync external `value` resets (e.g., when TripForm clears newStopLoc after adding a waypoint)
  useEffect(() => {
    if (!value) {
      suppressNextSearchRef.current = true;
      setQuery('');
      setPredictions([]);
      setIsOpen(false);
      setHasSearched(false);
      setLookupError(null);
      return;
    }
    const nextLabel = value.description || value.address || '';
    if (nextLabel) {
      suppressNextSearchRef.current = true;
      setQuery(nextLabel);
    }
  }, [value]);

  // Generate backend fallback session token on mount or when consumed
  useEffect(() => {
    if (!sessionToken) {
      setSessionToken(Math.random().toString(36).substring(2) + Date.now().toString(36));
    }
  }, [sessionToken]);

  // Handle click outside to close dropdown
  useEffect(() => {
    function handleClickOutside(event) {
      if (wrapperRef.current && !wrapperRef.current.contains(event.target)) {
        setIsOpen(false);
      }
    }
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  // Debounced search using Google Places API (New) SDK with backend proxy fallback
  useEffect(() => {
    const trimmed = (query || '').trim();
    if (!trimmed || trimmed.length < 2) {
      setPredictions([]);
      setHasSearched(false);
      setLookupError(null);
      setIsLoading(false);
      return;
    }

    if (suppressNextSearchRef.current) {
      suppressNextSearchRef.current = false;
      return;
    }

    if (
      value &&
      value.lat != null &&
      value.lng != null &&
      trimmed === (value.description || value.address || '').trim()
    ) {
      return;
    }

    const reqId = ++requestIdRef.current;
    const timer = setTimeout(async () => {
      setIsLoading(true);
      setLookupError(null);

      let results = null;
      let lastError = null;

      // 1. Try Google Maps JS Places API (New) AutocompleteSuggestion if loaded
      if (placesLib?.AutocompleteSuggestion?.fetchAutocompleteSuggestions) {
        try {
          if (!sdkTokenRef.current && placesLib.AutocompleteSessionToken) {
            sdkTokenRef.current = new placesLib.AutocompleteSessionToken();
          }
          const req = {
            input: trimmed,
            includedRegionCodes: ['in'],
          };
          if (sdkTokenRef.current) {
            req.sessionToken = sdkTokenRef.current;
          }
          const response =
            await placesLib.AutocompleteSuggestion.fetchAutocompleteSuggestions(req);
          const suggestions = response?.suggestions || [];
          results = suggestions
            .map((item) => item?.placePrediction)
            .filter(Boolean)
            .map((pred) => {
              const description = extractText(pred.text);
              const mainText =
                extractText(pred.mainText) ||
                (description ? description.split(',')[0].trim() : '');
              const secondaryText = extractText(pred.secondaryText);
              return {
                place_id: pred.placeId || description,
                description: description || mainText,
                main_text: mainText,
                secondary_text: secondaryText,
                rawPrediction: pred,
              };
            });
        } catch (sdkErr) {
          lastError = sdkErr;
          console.error('Google Places SDK AutocompleteSuggestion error:', sdkErr);
        }
      }

      // 2. Fallback to backend /api/v1/locations/autocomplete proxy
      if (results === null) {
        try {
          const backendResults = await locationApi.autocomplete(trimmed, sessionToken);
          results = Array.isArray(backendResults) ? backendResults : [];
        } catch (apiErr) {
          lastError = apiErr;
          console.error('Location autocomplete API error:', apiErr);
        }
      }

      if (reqId !== requestIdRef.current) return;

      if (results !== null) {
        setPredictions(results);
        setLookupError(null);
      } else {
        setPredictions([]);
        setLookupError(
          lastError?.detail ||
            lastError?.message ||
            'Unable to fetch location suggestions. Check Google Places API (New) configuration.'
        );
      }
      setHasSearched(true);
      setIsOpen(true);
      setIsLoading(false);
    }, 300);

    return () => clearTimeout(timer);
  }, [query, sessionToken, value, placesLib]);

  const handleSelect = async (prediction) => {
    suppressNextSearchRef.current = true;
    setQuery(prediction.description || prediction.main_text || '');
    setIsOpen(false);
    setLookupError(null);
    setIsLoading(true);

    try {
      let resolved = null;

      if (prediction.rawPrediction?.toPlace) {
        const place = prediction.rawPrediction.toPlace();
        await place.fetchFields({
          fields: ['id', 'formattedAddress', 'location'],
        });
        const lat =
          typeof place.location?.lat === 'function'
            ? place.location.lat()
            : place.location?.lat;
        const lng =
          typeof place.location?.lng === 'function'
            ? place.location.lng()
            : place.location?.lng;
        resolved = {
          place_id: place.id || prediction.place_id,
          description: prediction.description || place.formattedAddress,
          address: place.formattedAddress || prediction.description,
          lat,
          lng,
        };
      } else {
        const details = await locationApi.getPlaceDetails(
          prediction.place_id,
          sessionToken
        );
        resolved = {
          place_id: prediction.place_id,
          description: prediction.description,
          address: details?.formatted_address || prediction.description,
          lat: details?.lat,
          lng: details?.lng,
        };
      }

      if (!isValidCoord(resolved?.lat, resolved?.lng)) {
        setLookupError('Selected place is missing valid coordinates. Please choose another suggestion.');
        onChange(null);
        return;
      }

      onChange(resolved);
      sdkTokenRef.current = null;
      setSessionToken(null);
    } catch (error) {
      console.error('Place details error:', error);
      setLookupError(error?.detail || error?.message || 'Failed to load place coordinates.');
      onChange(null);
    } finally {
      setIsLoading(false);
    }
  };

  const handleClear = () => {
    suppressNextSearchRef.current = true;
    setQuery('');
    setPredictions([]);
    setIsOpen(false);
    setHasSearched(false);
    setLookupError(null);
    sdkTokenRef.current = null;
    onChange(null);
  };

  const showDropdown =
    isOpen && (predictions.length > 0 || (hasSearched && !isLoading && !lookupError));

  return (
    <div
      ref={wrapperRef}
      className={cn('relative w-full', isOpen ? 'z-[70]' : 'z-10', className)}
    >
      <div className="relative flex items-center">
        <Icon className="absolute left-3 w-4 h-4 text-content-muted" />
        <input
          type="text"
          className="w-full h-11 pl-10 pr-10 bg-surface border border-border rounded-xl text-content placeholder:text-content-muted focus:outline-none focus:border-brand-500 focus:ring-1 focus:ring-brand-500 transition-all text-sm"
          placeholder={placeholder}
          value={query}
          onChange={(e) => {
            const nextText = e.target.value;
            suppressNextSearchRef.current = false;
            setQuery(nextText);
            setLookupError(null);
            if (value && (value.lat != null || value.lng != null || value.place_id != null)) {
              onChange({
                description: nextText,
                address: nextText,
                lat: null,
                lng: null,
                place_id: null,
              });
            }
          }}
          onFocus={() => {
            if (predictions.length > 0 || lookupError) setIsOpen(true);
          }}
        />
        {isLoading ? (
          <Loader2 className="absolute right-3 w-4 h-4 text-content-muted animate-spin" />
        ) : query ? (
          <button
            type="button"
            onClick={handleClear}
            aria-label="Clear location"
            className="absolute right-3 p-1 rounded-full hover:bg-background transition-colors text-content-muted hover:text-content"
          >
            <X className="w-4 h-4" />
          </button>
        ) : null}
      </div>

      {lookupError && (
        <div
          role="alert"
          className="mt-1.5 px-3 py-2 text-xs text-rose-700 bg-rose-50 border border-rose-200 rounded-lg flex items-center gap-2"
        >
          <AlertCircle className="w-4 h-4 shrink-0 text-rose-600" />
          <span>{lookupError}</span>
        </div>
      )}

      {showDropdown && (
        <div className="absolute z-[100] w-full mt-1 bg-white border border-border rounded-xl shadow-lg overflow-hidden">
          {predictions.length > 0 ? (
            <ul className="max-h-60 overflow-y-auto py-1">
              {predictions.map((p) => (
                <li
                  key={p.place_id || p.description}
                  onClick={() => handleSelect(p)}
                  className="px-4 py-2 hover:bg-slate-50 cursor-pointer flex flex-col transition-colors border-b border-border/50 last:border-0"
                >
                  <span className="text-sm font-medium text-content">
                    {p.main_text || p.description}
                  </span>
                  {p.secondary_text && (
                    <span className="text-xs text-content-muted truncate">
                      {p.secondary_text}
                    </span>
                  )}
                </li>
              ))}
            </ul>
          ) : (
            <div className="px-4 py-3 text-xs text-content-muted">
              No matching locations found
            </div>
          )}
        </div>
      )}
    </div>
  );
}
