import { describe, it, expect, vi, beforeEach } from 'vitest';
import { screen, fireEvent, waitFor } from '@testing-library/react';
import { Route, Routes, useLocation } from 'react-router-dom';
import { renderWithMemoryRouter } from '@/utils/test-utils';
import ChatBox from '@/pages/chatbox/ChatBox';
import { Sidebar } from '@/components/shared/Sidebar';
import DashboardOverview from '@/pages/DashboardOverview';
import api from '@/api/client';
import * as authApi from '@/api/authApi';
import * as subscriptionApi from '@/api/subscriptionApi';
import * as dashboardApi from '@/api/dashboardApi';

vi.mock('@/api/authApi', () => ({
  getCurrentUser: vi.fn(),
  logout: vi.fn(),
}));

vi.mock('@/api/subscriptionApi', () => ({
  getSubscriptionPlans: vi.fn(),
  estimateSubscriptionPricing: vi.fn(),
  submitSubscriptionRequest: vi.fn(),
  getMySubscription: vi.fn(),
}));

vi.mock('@/api/dashboardApi', () => ({
  getFleetHealth: vi.fn(),
  getDashboardData: vi.fn(),
  getUpcomingAlerts: vi.fn(),
}));

vi.mock('@/api/telematicsApi', () => ({
  getLiveTracking: vi.fn().mockResolvedValue([]),
}));

vi.mock('@/hooks/useFleetWebSocket', () => ({
  useFleetWebSocket: vi.fn(),
}));

function LocationStateSpy() {
  const loc = useLocation();
  return <div data-testid="nav-state">{JSON.stringify({ path: loc.pathname, state: loc.state })}</div>;
}

describe('the vahan AI Co-Pilot Redesign & Navigation Entry Points', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    Element.prototype.scrollIntoView = vi.fn();

    authApi.getCurrentUser.mockResolvedValue({
      id: 1,
      name: 'Fleet Owner',
      role: 'COMPANY_ADMIN',
      permissions: ['dashboard.view', 'vehicles.view', 'reports.view'],
    });

    subscriptionApi.getMySubscription.mockResolvedValue({
      company_id: 10,
      company_name: 'Demo Fleet',
      plan_code: 'GROWTH',
      plan_name: 'Growth',
      effective_status: 'ACTIVE',
      vehicle_limit: 50,
      active_vehicles: 12,
      is_over_limit: false,
      entitlements: [
        'owner_dashboard',
        'operational_intelligence',
        'fleet_management',
        'basic_reports',
      ],
    });

    dashboardApi.getFleetHealth.mockResolvedValue({ status: 'healthy', active_vehicles: 12 });
    dashboardApi.getDashboardData.mockResolvedValue({
      kpis: { active_trucks: 12, pending_approvals: 2, theft_alerts: 1, total_expenses_month: 85000 },
      recentActivity: [],
      fuelChart: [],
    });
    dashboardApi.getUpcomingAlerts.mockResolvedValue([]);
  });

  it('shows AI Co-Pilot in Sidebar under OVERVIEW right below Dashboard', async () => {
    renderWithMemoryRouter(
      <Sidebar collapsed={false} onToggle={() => {}} mobileOpen={false} onMobileClose={() => {}} />,
      { initialEntries: ['/dashboard'] }
    );

    const copilotLink = await screen.findByRole('link', { name: /AI Co-Pilot/i });
    expect(copilotLink).toHaveAttribute('href', '/dashboard/chatbox');
  });

  it('Dashboard Copilot bar shows Recent Chats button and top 3 non-trivial recent chats dropdown', async () => {
    const now = new Date().toISOString();
    vi.spyOn(api.copilot, 'getConversations').mockResolvedValue({
      conversations: [
        { id: 'c-hi', title: 'hi', message_count: 2, last_message_preview: 'hi', updated_at: now },
        { id: 'c-1', title: 'Fuel leak on HR55AB1422', message_count: 4, updated_at: now },
        { id: 'c-2', title: 'Dehradun delay summary', message_count: 3, updated_at: now },
        { id: 'c-3', title: 'Ramesh trip khata', message_count: 6, updated_at: now },
        { id: 'c-4', title: 'Old fourth thread', message_count: 4, updated_at: now },
      ],
      total_count: 5,
    });

    renderWithMemoryRouter(
      <Routes>
        <Route path="/dashboard" element={<DashboardOverview />} />
        <Route path="/dashboard/chatbox" element={<LocationStateSpy />} />
      </Routes>,
      { initialEntries: ['/dashboard'] }
    );

    const input = await screen.findByPlaceholderText(/Ask something/i);
    expect(screen.getByRole('button', { name: /Recent Chats/i })).toBeInTheDocument();

    fireEvent.focus(input);

    await waitFor(() => {
      expect(screen.getByTestId('dashboard-copilot-dropdown')).toBeInTheDocument();
    });

    expect(screen.getByText('Fuel leak on HR55AB1422')).toBeInTheDocument();
    expect(screen.getByText('Dehradun delay summary')).toBeInTheDocument();
    expect(screen.getByText('Ramesh trip khata')).toBeInTheDocument();
    expect(screen.queryByText('Old fourth thread')).not.toBeInTheDocument();

    fireEvent.click(screen.getByText('Fuel leak on HR55AB1422'));
    await waitFor(() => {
      expect(screen.getByTestId('nav-state').textContent).toContain('"conversationId":"c-1"');
    });
  });

  it('renders two-pane workspace with recency groups, search filter, 2x2 starter cards, and rename/delete actions', async () => {
    const now = new Date();
    const yesterday = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1, 12, 0, 0);
    const fiveDaysAgo = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 4, 12, 0, 0);
    const twoWeeksAgo = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 14, 12, 0, 0);

    vi.spyOn(api.copilot, 'getConversations').mockResolvedValue({
      conversations: [
        { id: 't1', title: 'Today Fuel Check', message_count: 2, updated_at: now.toISOString() },
        { id: 't2', title: 'Yesterday Route Audit', message_count: 2, updated_at: yesterday.toISOString() },
        { id: 't3', title: 'Weekly Delay Review', message_count: 2, updated_at: fiveDaysAgo.toISOString() },
        { id: 't4', title: 'Older Ledger Note', message_count: 2, updated_at: twoWeeksAgo.toISOString() },
      ],
      total_count: 4,
    });
    const renameSpy = vi
      .spyOn(api.copilot, 'updateConversationTitle')
      .mockResolvedValue({ id: 't1', title: 'Updated Fuel Check' });
    const deleteSpy = vi.spyOn(api.copilot, 'deleteConversation').mockResolvedValue({ success: true });

    renderWithMemoryRouter(<ChatBox />, { initialEntries: ['/dashboard/chatbox'] });

    // Empty state 2x2 starter cards
    expect(screen.getByTestId('copilot-empty-state')).toBeInTheDocument();
    expect(screen.getByText('Fleet Health Overview')).toBeInTheDocument();
    expect(screen.getByText('Check Fuel Spend Spikes')).toBeInTheDocument();
    expect(screen.getByText("Summarize Today's Delays")).toBeInTheDocument();
    expect(screen.getByText('Pending Settlements & Approvals')).toBeInTheDocument();

    // Recency groups
    await waitFor(() => {
      expect(screen.getByText('Today Fuel Check')).toBeInTheDocument();
    });
    expect(screen.getByText('Today')).toBeInTheDocument();
    expect(screen.getAllByText('Yesterday').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('Previous 7 Days')).toBeInTheDocument();
    expect(screen.getByText('Older')).toBeInTheDocument();

    // Search filters conversations
    const searchInput = screen.getByLabelText('Search conversations');
    fireEvent.change(searchInput, { target: { value: 'Yesterday' } });
    expect(screen.getByText('Yesterday Route Audit')).toBeInTheDocument();
    expect(screen.queryByText('Today Fuel Check')).not.toBeInTheDocument();

    fireEvent.change(searchInput, { target: { value: '' } });

    // Rename workflow
    fireEvent.click(screen.getByRole('button', { name: 'Rename Today Fuel Check' }));
    const renameInput = screen.getByLabelText('Rename conversation title');
    fireEvent.change(renameInput, { target: { value: 'Updated Fuel Check' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save title' }));
    await waitFor(() => {
      expect(renameSpy).toHaveBeenCalledWith('t1', { title: 'Updated Fuel Check' });
      expect(screen.getByText('Updated Fuel Check')).toBeInTheDocument();
    });

    // Delete workflow with confirmation
    fireEvent.click(screen.getByRole('button', { name: 'Delete Yesterday Route Audit' }));
    expect(screen.getByText('Delete Conversation?')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
    await waitFor(() => {
      expect(deleteSpy).toHaveBeenCalledWith('t2');
    });
  });

  it('strips internal context prefixes from user bubbles, renders removable context chip, and handles copy & error retry', async () => {
    vi.spyOn(api.copilot, 'getConversations').mockResolvedValue({
      conversations: [
        { id: 'c-ctx', title: 'Trip Delay Check', message_count: 2, updated_at: new Date().toISOString() },
      ],
      total_count: 1,
    });
    vi.spyOn(api.copilot, 'getConversation').mockResolvedValue({
      id: 'c-ctx',
      title: 'Trip Delay Check',
      messages: [
        {
          id: 101,
          sequence_number: 1,
          role: 'user',
          content: '[Context: screen=/trips/10] [Trip Verified: TRP-E23C63DA] Why is this trip delayed?',
          created_at: new Date().toISOString(),
        },
        {
          id: 102,
          sequence_number: 2,
          role: 'assistant',
          content: 'Truck halted near Shahpura for 2 hours.',
          message_metadata: { tools_used: ['get_trips'] },
          created_at: new Date().toISOString(),
        },
      ],
    });

    Object.assign(navigator, {
      clipboard: {
        writeText: vi.fn().mockResolvedValue(undefined),
      },
    });

    renderWithMemoryRouter(<ChatBox />, {
      initialEntries: [
        {
          pathname: '/dashboard/chatbox',
          state: {
            conversationId: 'c-ctx',
            context: {
              entity_type: 'trip',
              entity_code: 'TRP-E23C63DA',
              route: 'Jodhpur → Dehradun',
            },
          },
        },
      ],
    });

    // Context chip rendered and removable
    const chip = await screen.findByTestId('copilot-context-chip');
    expect(chip).toHaveTextContent('Viewing Trip TRP-E23C63DA · Jodhpur → Dehradun');
    fireEvent.click(screen.getByRole('button', { name: 'Remove attached context' }));
    expect(screen.queryByTestId('copilot-context-chip')).not.toBeInTheDocument();

    // Stripped prefix in user bubble
    await waitFor(() => {
      expect(screen.getByText('Why is this trip delayed?')).toBeInTheDocument();
    });
    expect(screen.queryByText(/\[Context:/)).not.toBeInTheDocument();
    expect(screen.queryByText(/\[Trip Verified:/)).not.toBeInTheDocument();

    // Completed tool badge & copy action
    expect(screen.getByTestId('tool-status-completed')).toHaveTextContent('Reviewing active trips');
    fireEvent.click(screen.getByRole('button', { name: 'Copy response' }));
    await waitFor(() => {
      expect(navigator.clipboard.writeText).toHaveBeenCalledWith('Truck halted near Shahpura for 2 hours.');
      expect(screen.getByText('Copied')).toBeInTheDocument();
    });

    // Error alert card with 1-click Retry
    const streamSpy = vi
      .spyOn(api.copilot, 'chatStream')
      .mockRejectedValueOnce(new Error('Gemini rate limit exceeded'))
      .mockImplementationOnce(async (_payload, { onEvent }) => {
        onEvent('token', { delta: 'Recovered response' });
        onEvent('done', { conversation_id: 'c-ctx', message_id: 205, metadata: {} });
      });

    const composer = screen.getByPlaceholderText(/Ask where trucks are/i);
    fireEvent.change(composer, { target: { value: 'Check fuel log' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }));

    const errCard = await screen.findByTestId('copilot-error-card');
    expect(errCard).toHaveTextContent('Gemini rate limit exceeded');

    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    await waitFor(() => {
      expect(streamSpy).toHaveBeenCalledTimes(2);
      expect(screen.getByText('Recovered response')).toBeInTheDocument();
    });
  });
});
