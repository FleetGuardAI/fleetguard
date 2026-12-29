import { useEffect, useRef, useState } from 'react';
import { getStoredUser } from '@/api/authApi';
import * as apiClient from '@/api/client';
import { useAuth } from '@/context/AuthContext';

function resolveOwnerCompanyId(authUser) {
  const fromCtx = authUser?.company_id || authUser?.company?.id || authUser?.user?.company_id || null;
  if (fromCtx) return fromCtx;
  const user = getStoredUser();
  return user?.company_id || user?.company?.id || null;
}

/**
 * Subscribe to live company WebSocket events (/api/v1/ws/fleet/{companyId}).
 * Automatically reconnects on drop, refreshes expired sessions on 1008,
 * and re-binds cleanly on login/logout or company change.
 */
export function useOwnerWebSocket(onEvent, enabled = true) {
  const { user } = useAuth();
  const [companyId, setCompanyId] = useState(() => resolveOwnerCompanyId(user));
  const callbackRef = useRef(onEvent);
  callbackRef.current = onEvent;

  useEffect(() => {
    setCompanyId(resolveOwnerCompanyId(user));
  }, [user]);

  useEffect(() => {
    if (typeof window === 'undefined') return undefined;
    const syncCompany = () => {
      setCompanyId(resolveOwnerCompanyId(user));
    };
    window.addEventListener('fleetguard:auth-changed', syncCompany);
    window.addEventListener('storage', syncCompany);
    return () => {
      window.removeEventListener('fleetguard:auth-changed', syncCompany);
      window.removeEventListener('storage', syncCompany);
    };
  }, [user]);

  useEffect(() => {
    if (!enabled || !companyId || typeof WebSocket === 'undefined') return undefined;

    const rawApiUrl = (import.meta.env.VITE_API_URL || '').trim();
    let wsBase = '';
    if (rawApiUrl.startsWith('http://') || rawApiUrl.startsWith('https://')) {
      wsBase = rawApiUrl.replace(/^http/, 'ws').replace(/\/api\/?$/, '').replace(/\/+$/, '');
    } else if (typeof window !== 'undefined') {
      const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      wsBase = `${proto}//${window.location.host}`;
    }
    if (!wsBase) return undefined;

    let ws = null;
    let timer = null;
    let pingTimer = null;
    let pongTimeoutTimer = null;
    let closed = false;
    let attempt = 0;

    const clearTimers = () => {
      if (timer) {
        clearTimeout(timer);
        timer = null;
      }
      if (pingTimer) {
        clearInterval(pingTimer);
        pingTimer = null;
      }
      if (pongTimeoutTimer) {
        clearTimeout(pongTimeoutTimer);
        pongTimeoutTimer = null;
      }
    };

    const connect = () => {
      if (closed) return;
      clearTimers();
      try {
        ws = new WebSocket(`${wsBase}/api/v1/ws/fleet/${companyId}`);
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
          }, 25000);
        };
        ws.onmessage = (event) => {
          if (pongTimeoutTimer) {
            clearTimeout(pongTimeoutTimer);
            pongTimeoutTimer = null;
          }
          attempt = 0;
          try {
            const parsed = JSON.parse(event.data);
            if (
              parsed &&
              parsed.type &&
              parsed.type !== 'pong' &&
              parsed.type !== 'ack' &&
              parsed.type !== 'connection_established'
            ) {
              callbackRef.current?.(parsed);
            }
          } catch {
            // ignore non-json frames
          }
        };
        ws.onclose = async (evt) => {
          clearTimers();
          if (closed) return;
          attempt += 1;
          if (evt?.code === 1008) {
            const refreshFn =
              typeof apiClient.refreshSessionCookie === 'function'
                ? apiClient.refreshSessionCookie
                : null;
            if (!refreshFn) return;
            const refreshed = await refreshFn().catch(() => false);
            if (!refreshed || closed) {
              return;
            }
          }
          const delay = Math.min(15000, 2000 * Math.pow(1.5, Math.min(attempt, 5)));
          timer = setTimeout(connect, delay);
        };
        ws.onerror = () => {
          try {
            ws?.close();
          } catch {
            // ignore
          }
        };
      } catch {
        // ignore ws init failure in SSR/test
      }
    };

    connect();

    return () => {
      closed = true;
      clearTimers();
      try {
        ws?.close();
      } catch {
        // ignore
      }
    };
  }, [enabled, companyId]);
}
