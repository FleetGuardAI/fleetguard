import { useEffect, useRef, useState } from 'react';

function getFleetAuthContext() {
  try {
    const token =
      localStorage.getItem('fleetguard_token') ||
      sessionStorage.getItem('fleetguard_token');
    const rawUser =
      localStorage.getItem('fleetguard_user') ||
      sessionStorage.getItem('fleetguard_user');
    const parsed = rawUser ? JSON.parse(rawUser) : null;
    const companyId = parsed?.company?.id || parsed?.user?.company_id || parsed?.company_id || null;
    return { token, companyId };
  } catch {
    return { token: null, companyId: null };
  }
}

function buildFleetWsUrl(companyId, token) {
  const rawApiUrl = (import.meta.env.VITE_API_URL || '').trim().replace(/\/+$/, '');
  let wsOrigin;
  if (rawApiUrl && (rawApiUrl.startsWith('http://') || rawApiUrl.startsWith('https://'))) {
    const baseWithoutApi = rawApiUrl.endsWith('/api') ? rawApiUrl.slice(0, -4) : rawApiUrl;
    wsOrigin = baseWithoutApi.replace(/^http/, 'ws');
  } else if (typeof window !== 'undefined' && window.location?.origin) {
    wsOrigin = window.location.origin.replace(/^http/, 'ws');
  } else {
    return null;
  }
  return `${wsOrigin}/api/v1/ws/fleet/${companyId}?token=${encodeURIComponent(token)}`;
}

/**
 * Subscribe to real-time company fleet & trip WebSocket events.
 * Fails gracefully in test environments or when auth is absent.
 */
export function useFleetWebSocket(onEvent, { enabled = true } = {}) {
  const [connected, setConnected] = useState(false);
  const onEventRef = useRef(onEvent);
  onEventRef.current = onEvent;

  useEffect(() => {
    if (!enabled || typeof WebSocket === 'undefined') return undefined;

    const { token, companyId } = getFleetAuthContext();
    if (!token || !companyId) return undefined;

    const url = buildFleetWsUrl(companyId, token);
    if (!url) return undefined;

    let ws = null;
    let pingTimer = null;
    let reconnectTimer = null;
    let closedByCleanup = false;
    let attempt = 0;

    const connect = () => {
      if (closedByCleanup) return;
      try {
        ws = new WebSocket(url);
      } catch {
        return;
      }

      ws.onopen = () => {
        attempt = 0;
        setConnected(true);
        pingTimer = setInterval(() => {
          if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: 'ping' }));
          }
        }, 30000);
      };

      ws.onmessage = (evt) => {
        try {
          const msg = JSON.parse(evt.data);
          if (msg && msg.type && msg.type !== 'pong' && msg.type !== 'connection_established') {
            onEventRef.current?.(msg);
          }
        } catch {
          // ignore malformed messages
        }
      };

      ws.onclose = () => {
        setConnected(false);
        if (pingTimer) clearInterval(pingTimer);
        if (!closedByCleanup) {
          attempt += 1;
          const delay = Math.min(15000, 2000 * Math.pow(1.5, Math.min(attempt, 5)));
          reconnectTimer = setTimeout(connect, delay);
        }
      };

      ws.onerror = () => {
        try {
          ws?.close();
        } catch {
          // ignore
        }
      };
    };

    connect();

    return () => {
      closedByCleanup = true;
      setConnected(false);
      if (pingTimer) clearInterval(pingTimer);
      if (reconnectTimer) clearTimeout(reconnectTimer);
      try {
        ws?.close();
      } catch {
        // ignore
      }
    };
  }, [enabled]);

  return { connected };
}
