import { useEffect, useRef } from 'react';
import { getStoredUser } from '@/api/authApi';

/**
 * Subscribe to live company WebSocket events (/api/v1/ws/fleet/{companyId}).
 * Automatically reconnects on drop and calls `onEvent(msg)` safely.
 */
export function useOwnerWebSocket(onEvent, enabled = true) {
  const callbackRef = useRef(onEvent);
  callbackRef.current = onEvent;

  useEffect(() => {
    if (!enabled) return;
    const user = getStoredUser();
    const companyId = user?.company_id;
    const token =
      localStorage.getItem('fleetguard_token') ||
      sessionStorage.getItem('fleetguard_token');
    if (!companyId || !token) return;

    const rawApiUrl = (import.meta.env.VITE_API_URL || '').trim();
    let wsBase = '';
    if (rawApiUrl.startsWith('http://') || rawApiUrl.startsWith('https://')) {
      wsBase = rawApiUrl.replace(/^http/, 'ws').replace(/\/api\/?$/, '').replace(/\/+$/, '');
    } else if (typeof window !== 'undefined') {
      const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      wsBase = `${proto}//${window.location.host}`;
    }
    if (!wsBase) return;

    let ws = null;
    let timer = null;
    let pingTimer = null;
    let closed = false;

    const connect = () => {
      if (closed) return;
      try {
        ws = new WebSocket(`${wsBase}/api/v1/ws/fleet/${companyId}?token=${encodeURIComponent(token)}`);
        ws.onopen = () => {
          pingTimer = setInterval(() => {
            if (ws && ws.readyState === WebSocket.OPEN) {
              ws.send(JSON.stringify({ type: 'ping' }));
            }
          }, 25000);
        };
        ws.onmessage = (event) => {
          try {
            const parsed = JSON.parse(event.data);
            if (parsed && parsed.type && parsed.type !== 'pong' && parsed.type !== 'ack') {
              callbackRef.current?.(parsed);
            }
          } catch {
            // ignore non-json frames
          }
        };
        ws.onclose = () => {
          if (pingTimer) clearInterval(pingTimer);
          if (!closed) {
            timer = setTimeout(connect, 5000);
          }
        };
        ws.onerror = () => {
          // handled by onclose
        };
      } catch {
        // ignore ws init failure in SSR/test
      }
    };

    connect();

    return () => {
      closed = true;
      if (timer) clearTimeout(timer);
      if (pingTimer) clearInterval(pingTimer);
      try {
        ws?.close();
      } catch {
        // ignore
      }
    };
  }, [enabled]);
}
