import React from 'react';
import { render, screen, waitFor, fireEvent, act } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, it, expect, vi, beforeEach } from 'vitest';

import { AuthProvider } from '@/context/AuthContext';
import AuditLogs from '@/pages/admin/AuditLogs';
import * as authApi from '@/api/authApi';
import auditApi from '@/api/auditApi';

let capturedWsHandler = null;

vi.mock('@/components/ui/Toast', () => ({
  useToast: () => ({ success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() }),
}));

vi.mock('@/hooks/useOwnerWebSocket', () => ({
  useOwnerWebSocket: (onEvent) => {
    capturedWsHandler = onEvent;
  },
}));

vi.mock('@/api/auditApi', () => ({
  default: {
    listLogs: vi.fn(),
    getKpis: vi.fn(),
    getFacets: vi.fn(),
    getTimeline: vi.fn(),
    getLogDetail: vi.fn(),
    listSecurityAlerts: vi.fn(),
    updateSecurityAlertStatus: vi.fn(),
    verifyIntegrity: vi.fn(),
    getPolicy: vi.fn(),
    updatePolicy: vi.fn(),
    downloadExport: vi.fn(),
  },
}));

const SAMPLE_LOG = {
  id: 101,
  event_uuid: 'evt-uuid-101',
  actor_user_id: 7,
  actor_name: 'Vikram Owner',
  actor_email: 'vikram@vahan.test',
  actor_identity_type: 'OWNER',
  actor_role: 'Company Owner',
  actor_department: 'Administration',
  action: 'EXPENSE_APPROVED',
  action_label: 'Approved expense claim',
  category: 'FINANCIAL',
  resource_type: 'EXPENSE',
  resource_id: 'EXP-44',
  resource_name: 'Diesel Refill Highway',
  previous_value: { status: 'PENDING', approved_amount: null },
  new_value: { status: 'APPROVED', approved_amount: 4200 },
  ip_address: '103.21.44.8',
  device_info: 'Chrome · Windows',
  user_agent: 'Mozilla/5.0 Chrome/128.0',
  source_app: 'OWNER_WEB',
  request_id: 'req-9988aa',
  endpoint: '/api/expenses/44/approve',
  http_method: 'POST',
  result: 'SUCCESS',
  severity: 'INFO',
  prev_hash: 'GENESIS',
  event_hash: 'abcdef1234567890abcdef',
  created_at: '2026-12-03T10:15:00Z',
};

const SAMPLE_KPIS = {
  total_events_today: 18,
  total_events_yesterday: 12,
  total_events_delta_pct: 50.0,
  total_events_all_time: 140,
  successful_events_today: 15,
  failed_actions_today: 3,
  security_events_today: 4,
  authentication_events_today: 6,
  administrative_changes_today: 2,
  active_users_today: 5,
  suspicious_activities_open: 1,
  high_critical_alerts_open: 1,
};

function setupDefaultMocks(permissions = ['audit_logs.view', 'audit_logs.export', 'company_settings.update']) {
  vi.spyOn(authApi, 'getCurrentUser').mockResolvedValue({
    id: 7,
    name: 'Vikram Owner',
    role: 'COMPANY_ADMIN',
    user_type: 'OWNER',
    permissions,
  });
  auditApi.getKpis.mockResolvedValue(SAMPLE_KPIS);
  auditApi.getFacets.mockResolvedValue({
    categories: ['FINANCIAL', 'AUTH_SECURITY'],
    source_apps: ['OWNER_WEB', 'DRIVER_APP'],
    resource_types: ['EXPENSE', 'VEHICLE'],
    identity_types: ['OWNER', 'DRIVER'],
    results: ['SUCCESS', 'FAILURE', 'DENIED'],
    actors: [{ id: 7, name: 'Vikram Owner', email: 'vikram@vahan.test', identity_type: 'OWNER' }],
  });
  auditApi.listLogs.mockResolvedValue({
    logs: [SAMPLE_LOG],
    items: [SAMPLE_LOG],
    total: 1,
    page: 1,
    page_size: 25,
    total_pages: 1,
  });
  auditApi.getTimeline.mockResolvedValue({ events: [SAMPLE_LOG], latest_id: 101, count: 1 });
  auditApi.getLogDetail.mockResolvedValue({
    event: SAMPLE_LOG,
    related_by_request_id: [],
    actor_recent_events: [
      { ...SAMPLE_LOG, id: 99, action: 'LOGIN_SUCCESS', action_label: 'Signed in successfully', resource_type: 'USER_AUTH', resource_id: '7' },
    ],
    resource_history: [],
    nearby_time_window: [],
  });
  auditApi.listSecurityAlerts.mockResolvedValue({
    alerts: [
      {
        id: 501,
        rule_code: 'LOGIN_BRUTE_FORCE',
        severity: 'HIGH',
        status: 'OPEN',
        title: 'Repeated failed login threshold reached',
        description: '5 failed attempts from 185.20.1.9',
        actor_name: 'Suspicious IP',
        ip_address: '185.20.1.9',
        occurrence_count: 5,
        related_event_ids: [101],
        last_seen_at: '2026-12-03T10:10:00Z',
      },
    ],
    total: 1,
  });
  auditApi.updateSecurityAlertStatus.mockResolvedValue({ alert: { id: 501, status: 'RESOLVED' } });
  auditApi.verifyIntegrity.mockResolvedValue({
    status: 'VERIFIED',
    checked_count: 140,
    valid_count: 140,
    broken_links: [],
    latest_hash: 'abcdef1234567890abcdef',
  });
  auditApi.getPolicy.mockResolvedValue({
    policy: {
      hot_retention_days: 365,
      archive_retention_days: 2555,
      auto_archive_enabled: true,
      brute_force_threshold: 5,
      forbidden_burst_threshold: 5,
      window_minutes: 15,
    },
  });
  auditApi.downloadExport.mockResolvedValue({
    blob: new Blob(['col1,col2\n1,2'], { type: 'text/csv' }),
    filename: 'vahan_audit_logs.csv',
  });
}

describe('Enterprise Audit Logs & Security Center UI', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    capturedWsHandler = null;
    localStorage.setItem('fleetguard_token', 'fake-jwt-token');
    global.URL.createObjectURL = vi.fn(() => 'blob:mock-url');
    global.URL.revokeObjectURL = vi.fn();
  });

  it('renders KPI cards, table, filters, event detail inspector diff, and WebSocket live event', async () => {
    setupDefaultMocks();

    render(
      <MemoryRouter>
        <AuthProvider>
          <AuditLogs />
        </AuthProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('Audit Logs & Security Center')).toBeInTheDocument();
      expect(screen.getByText('Approved expense claim')).toBeInTheDocument();
    });

    // KPI values & delta
    expect(screen.getByText('18')).toBeInTheDocument();
    expect(screen.getByText('+50% vs yesterday')).toBeInTheDocument();
    expect(screen.getByText('Export CSV')).toBeInTheDocument();
    expect(screen.getByText('Export PDF')).toBeInTheDocument();

    // Open inspector modal on row click
    fireEvent.click(screen.getByText('Approved expense claim'));
    await waitFor(() => {
      expect(auditApi.getLogDetail).toHaveBeenCalledWith(
        101,
        expect.objectContaining({ signal: expect.any(AbortSignal) })
      );
      expect(screen.getByText('Change History (Before / After Diff)')).toBeInTheDocument();
      expect(screen.getByText('4200')).toBeInTheDocument();
    });

    // Pivot to Investigate Related tab inside modal
    fireEvent.click(screen.getByText('Investigate Related'));
    await waitFor(() => {
      expect(screen.getByText('Signed in successfully')).toBeInTheDocument();
    });

    // Simulate incoming WebSocket real-time audit event
    if (capturedWsHandler) {
      act(() => {
        capturedWsHandler({
          type: 'audit_event_created',
          data: {
            ...SAMPLE_LOG,
            id: 102,
            action: 'DRIVER_CREATED',
            action_label: 'Onboarded driver profile',
            category: 'FLEET_OPERATIONS',
          },
        });
      });
    }
    await waitFor(() => {
      expect(screen.getByText('Onboarded driver profile')).toBeInTheDocument();
    });
  });

  it('hides export buttons without audit_logs.export permission and supports security alert triage & integrity check', async () => {
    setupDefaultMocks(['audit_logs.view', 'company_settings.update']);

    render(
      <MemoryRouter>
        <AuthProvider>
          <AuditLogs />
        </AuthProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('Audit Logs & Security Center')).toBeInTheDocument();
    });

    // User lacks audit_logs.export -> CSV/PDF export buttons must not be shown
    expect(screen.queryByText('Export CSV')).not.toBeInTheDocument();
    expect(screen.queryByText('Export PDF')).not.toBeInTheDocument();

    // Switch to Security Monitoring tab & triage alert
    fireEvent.click(screen.getByText('Security Monitoring'));
    await waitFor(() => {
      expect(screen.getByText('Repeated failed login threshold reached')).toBeInTheDocument();
    });
    fireEvent.click(screen.getByText('Review / Triage'));
    await waitFor(() => {
      expect(screen.getByText('Review Security Alert')).toBeInTheDocument();
    });
    fireEvent.click(screen.getByText('Save Review'));
    await waitFor(() => {
      expect(auditApi.updateSecurityAlertStatus).toHaveBeenCalledWith(501, expect.objectContaining({ status: 'INVESTIGATING' }));
    });

    // Verify Integrity Check tab
    fireEvent.click(screen.getByText('Integrity & Governance'));
    fireEvent.click(screen.getByRole('button', { name: 'Run Verification' }));
    await waitFor(() => {
      expect(auditApi.verifyIntegrity).toHaveBeenCalled();
      expect(screen.getByText('VERIFIED')).toBeInTheDocument();
    });
  });

  it('distinguishes HTTP 404 backend failure from an empty audit history and retries cleanly', async () => {
    setupDefaultMocks();
    const err404 = Object.assign(new Error('Not Found'), { status: 404 });
    auditApi.listLogs.mockRejectedValueOnce(err404);

    render(
      <MemoryRouter>
        <AuthProvider>
          <AuditLogs />
        </AuthProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('Audit Service Endpoint Unavailable (404)')).toBeInTheDocument();
    });
    // Must NEVER misrepresent a 404 error as an empty audit history
    expect(screen.queryByText('No audit events recorded yet.')).not.toBeInTheDocument();

    // Retry recovers when backend responds 200
    auditApi.listLogs.mockResolvedValueOnce({ logs: [SAMPLE_LOG], items: [SAMPLE_LOG], total: 1, page: 1, page_size: 25, total_pages: 1 });
    fireEvent.click(screen.getByRole('button', { name: 'Retry Request' }));
    await waitFor(() => {
      expect(screen.getByText('Approved expense claim')).toBeInTheDocument();
    });
  });
});
