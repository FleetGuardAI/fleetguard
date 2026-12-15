/**
 * FleetGuard — Frontend Google Maps Configuration
 * Reads runtime Vite environment variables cleanly without hardcoding keys.
 */

export const MAP_PROVIDER = (
  import.meta.env?.VITE_MAP_PROVIDER || 'google'
)
  .trim()
  .toLowerCase();

export const GOOGLE_MAPS_API_KEY = (
  import.meta.env?.VITE_GOOGLE_MAPS_API_KEY || ''
).trim();

// Default to Google's DEMO_MAP_ID in local dev so <AdvancedMarker> works before
// a custom Cloud Map ID is provisioned.
const rawMapId = (import.meta.env?.VITE_GOOGLE_MAPS_MAP_ID || '').trim();
export const GOOGLE_MAPS_MAP_ID =
  rawMapId && rawMapId !== 'YOUR_MAP_ID_OR_LEAVE_BLANK'
    ? rawMapId
    : 'DEMO_MAP_ID';

export const DEFAULT_INDIA_CENTER = { lat: 22.5937, lng: 78.9629 };
