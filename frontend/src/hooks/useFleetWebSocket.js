import { useEffect, useRef, useState } from 'react';
import * as apiClient from '@/api/client';
import { useAuth } from '@/context/AuthContext';

function getFleetAuthContext() {
  try {
    const rawUser =
      (typeof localStorage !== 'undefined' ? localStorage.getItem('fleetguard_user') : null) ||
      (typeof sessionStorage !== 'undefined' ? sessionStorage.getItem('fleetguard_user') : null);
    const parsed = rawUser ? JSON.parse(rawUser) : null;
    const companyId = parsed?.company?.id || parsed?.user?.company_id || parsed?.company_id || null;
    return { companyId };
  } catch {
    return { companyId: null };
  }
}

function resolveCompanyId(authUser) {
  const fromContext =
    authUser?.company?.id || authUser?.user?.company_id || authUser?.company_id || null;
  if (fromContext) return fromContext;
  return getFleetAuthContext().companyId;
}

function buildFleetWsUrl(companyId) {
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
  return `${wsOrigin}/api/v1/ws/fleet/${companyId}`;
}

/**
 * Subscribe to real-time company fleet & trip WebSocket events.
 * Fails gracefully in test environments or when auth is absent.
 */
export function useFleetWebSocket(onEvent, { enabled = true } = {}) {
  const { user } = useAuth();
  const [connected, setConnected] = useState(false);
  const [companyId, setCompanyId] = useState(() => resolveCompanyId(user));
  const onEventRef = useRef(onEvent);
  onEventRef.current = onEvent;

  useEffect(() => {
    setCompanyId(resolveCompanyId(user));
  }, [user]);

  useEffect(() => {
    if (typeof window === 'undefined') return undefined;
    const syncAuthCompany = () => {
      setCompanyId(resolveCompanyId(user));
    };
    window.addEventListener('fleetguard:auth-changed', syncAuthCompany);
    window.addEventListener('storage', syncAuthCompany);
    return () => {
      window.removeEventListener('fleetguard:auth-changed', syncAuthCompany);
      window.removeEventListener('storage', syncAuthCompany);
    };
  }, [user]);

  useEffect(() => {
    if (!enabled || !companyId || typeof WebSocket === 'undefined') {
      setConnected(false);
      return undefined;
    }

    const url = buildFleetWsUrl(companyId);
    if (!url) return undefined;

    let ws = null;
    let pingTimer = null;
    let pongTimeoutTimer = null;
    let reconnectTimer = null;
    let closedByCleanup = false;
    let attempt = 0;

    const clearTimers = () => {
      if (pingTimer) {
        clearInterval(pingTimer);
        pingTimer = null;
      }
      if (pongTimeoutTimer) {
        clearTimeout(pongTimeoutTimer);
        pongTimeoutTimer = null;
      }
      if (reconnectTimer) {
        clearTimeout(reconnectTimer);
        reconnectTimer = null;
      }
    };

    const scheduleReconnect = (delayMs) => {
      if (closedByCleanup) return;
      reconnectTimer = setTimeout(connect, delayMs);
    };

    const connect = () => {
      if (closedByCleanup) return;
      clearTimers();
      try {
        ws = new WebSocket(url);
      } catch {
        attempt += 1;
        const delay = Math.min(15000, 2000 * Math.pow(1.5, Math.min(attempt, 5)));
        scheduleReconnect(delay);
        return;
      }

      ws.onopen = () => {
        pingTimer = setInterval(() => {
          if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: 'ping' }));
            if (pongTimeoutTimer) clearTimeout(pongTimeoutTimer);
            pongTimeoutTimer = setTimeout(() => {
              try {
                ws?.close(4000, 'pong_timeout');
              } catch {
                // ignore
              }
            }, 15000);
          }
        }, 30000);
      };

      ws.onmessage = (evt) => {
        if (pongTimeoutTimer) {
          clearTimeout(pongTimeoutTimer);
          pongTimeoutTimer = null;
        }
        attempt = 0;
        setConnected(true);
        try {
          const msg = JSON.parse(evt.data);
          if (msg && msg.type && msg.type !== 'pong' && msg.type !== 'connection_established') {
            onEventRef.current?.(msg);
          }
        } catch {
          // ignore malformed messages
        }
      };

      ws.onclose = async (evt) => {
        setConnected(false);
        clearTimers();
        if (closedByCleanup) return;

        attempt += 1;
        if (evt?.code === 1008) {
          const refreshFn =
            typeof apiClient.refreshSessionCookie === 'function'
              ? apiClient.refreshSessionCookie
              : null;
          if (!refreshFn) return;
          const refreshed = await refreshFn().catch(() => false);
          if (!refreshed || closedByCleanup) {
            return;
          }
        }

        const delay = Math.min(15000, 2000 * Math.pow(1.5, Math.min(attempt, 5)));
        scheduleReconnect(delay);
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
      clearTimers();
      try {
        ws?.close();
      } catch {
        // ignore
      }
    };
  }, [enabled, companyId]);

  return { connected };
}
