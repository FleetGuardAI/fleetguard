/**
 * Shared GPS coordinate and freshness validation helpers.
 * Rejects null, undefined, empty string, booleans, non-finite numbers,
 * out-of-range coordinates, and Null Island (0, 0) BEFORE Number() coercion.
 */
export function isValidCoord(lat, lng) {
  if (
    lat === null ||
    lat === undefined ||
    lat === '' ||
    typeof lat === 'boolean' ||
    lng === null ||
    lng === undefined ||
    lng === '' ||
    typeof lng === 'boolean'
  ) {
    return false;
  }
  const la = Number(lat);
  const lo = Number(lng);
  if (!Number.isFinite(la) || !Number.isFinite(lo)) return false;
  if (la < -90 || la > 90 || lo < -180 || lo > 180) return false;
  if (Math.abs(la) < 1e-6 && Math.abs(lo) < 1e-6) return false;
  return true;
}

export function toValidCoord(pt) {
  if (!pt) return null;
  const rawLat = Array.isArray(pt) ? pt[0] : (pt.lat ?? pt.latitude);
  const rawLng = Array.isArray(pt) ? pt[1] : (pt.lng ?? pt.longitude);
  if (!isValidCoord(rawLat, rawLng)) return null;
  return { lat: Number(rawLat), lng: Number(rawLng) };
}

/**
 * Unified FleetGuard GPS Freshness Standard:
 *   <= 15 min            -> 'LIVE'
 *   > 15 min and <= 24h  -> 'STALE'
 *   > 24h / null / >+2m  -> 'OFFLINE'
 */
export function classifyGpsFreshness(timestamp, nowMs = Date.now()) {
  if (!timestamp) return 'OFFLINE';
  const ms = typeof timestamp === 'number' ? timestamp : Date.parse(timestamp);
  if (!Number.isFinite(ms)) return 'OFFLINE';
  if (ms > nowMs + 2 * 60 * 1000) return 'OFFLINE';
  const ageMs = nowMs - ms;
  if (ageMs <= 15 * 60 * 1000) return 'LIVE';
  if (ageMs <= 24 * 60 * 60 * 1000) return 'STALE';
  return 'OFFLINE';
}
