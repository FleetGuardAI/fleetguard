import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, act } from '@testing-library/react';
import React from 'react';
import { useFleetWebSocket } from '../useFleetWebSocket';
import { useOwnerWebSocket } from '../useOwnerWebSocket';
import * as apiClient from '@/api/client';

vi.mock('@/api/client', () => ({
  refreshSessionCookie: vi.fn(),
}));

class MockWebSocket {
  static instances = [];
  static OPEN = 1;

  constructor(url) {
    this.url = url;
    this.readyState = 0;
    this.sent = [];
    this.closedWith = null;
    MockWebSocket.instances.push(this);
  }

  send(data) {
    this.sent.push(JSON.parse(data));
  }

  close(code = 1000, reason = '') {
    this.readyState = 3;
    this.closedWith = { code, reason };
  }

  triggerOpen() {
    this.readyState = 1;
    this.onopen?.();
  }

  triggerMessage(payload) {
    this.onmessage?.({ data: JSON.stringify(payload) });
  }

  triggerClose(code = 1000, reason = '') {
    this.readyState = 3;
    this.onclose?.({ code, reason });
  }
}

function FleetHookHarness({ onEvent, enabled = true }) {
  const { connected } = useFleetWebSocket(onEvent, { enabled });
  return <div data-testid="status">{connected ? 'connected' : 'disconnected'}</div>;
}

function OwnerHookHarness({ onEvent, enabled = true }) {
  useOwnerWebSocket(onEvent, enabled);
  return null;
}

describe('useFleetWebSocket & useOwnerWebSocket auth refresh and lifecycle', () => {
  const originalWs = globalThis.WebSocket;

  beforeEach(() => {
    vi.useFakeTimers();
    MockWebSocket.instances = [];
    globalThis.WebSocket = MockWebSocket;
    localStorage.clear();
    sessionStorage.clear();
    vi.clearAllMocks();
  });

  afterEach(() => {
    globalThis.WebSocket = originalWs;
    vi.useRealTimers();
  });

  it('refreshes session cookie on close 1008 before reconnecting, and stops if refresh fails', async () => {
    localStorage.setItem('fleetguard_user', JSON.stringify({ company_id: 42 }));
    apiClient.refreshSessionCookie
      .mockResolvedValueOnce(true)
      .mockResolvedValueOnce(false);

    const onEvent = vi.fn();
    render(<FleetHookHarness onEvent={onEvent} />);

    expect(MockWebSocket.instances).toHaveLength(1);
    expect(MockWebSocket.instances[0].url).toContain('/api/v1/ws/fleet/42');

    // Close with 1008 (expired cookie) -> should call refreshSessionCookie and reconnect
    await act(async () => {
      MockWebSocket.instances[0].triggerClose(1008, 'policy');
    });
    expect(apiClient.refreshSessionCookie).toHaveBeenCalledTimes(1);

    await act(async () => {
      vi.advanceTimersByTime(3500);
    });
    expect(MockWebSocket.instances).toHaveLength(2);

    // Second 1008 where refresh fails -> should NOT schedule any third reconnect
    await act(async () => {
      MockWebSocket.instances[1].triggerClose(1008, 'expired');
      vi.advanceTimersByTime(20000);
    });
    expect(apiClient.refreshSessionCookie).toHaveBeenCalledTimes(2);
    expect(MockWebSocket.instances).toHaveLength(2);
  });

  it('re-binds OwnerWebSocket cleanly on login hydration and company switch/logout', async () => {
    const onEvent = vi.fn();
    render(<OwnerHookHarness onEvent={onEvent} />);

    // Initially no company_id stored -> no socket
    expect(MockWebSocket.instances).toHaveLength(0);

    // Login completes -> fleetguard:auth-changed connects socket for company 10
    act(() => {
      localStorage.setItem('fleetguard_user', JSON.stringify({ company_id: 10 }));
      window.dispatchEvent(new Event('fleetguard:auth-changed'));
    });
    expect(MockWebSocket.instances).toHaveLength(1);
    expect(MockWebSocket.instances[0].url).toContain('/api/v1/ws/fleet/10');

    // Logout -> disconnects immediately
    act(() => {
      localStorage.removeItem('fleetguard_user');
      window.dispatchEvent(new Event('fleetguard:auth-changed'));
    });
    expect(MockWebSocket.instances[0].closedWith).not.toBeNull();
  });
});
