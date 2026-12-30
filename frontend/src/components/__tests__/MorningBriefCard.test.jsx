import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import MorningBriefCard, { getTimeOfDayBriefingLabel } from '../MorningBriefCard';
import api from '@/api/client';

vi.mock('@/api/client', () => ({
  default: {
    copilot: {
      getMorningBriefing: vi.fn(),
      saveFindingResolution: vi.fn(),
      deleteFindingResolution: vi.fn(),
    },
    events: {
      get: vi.fn(),
      getEvidence: vi.fn(),
    },
  },
}));

const MOCK_BRIEFING = {
  generated_at: '2026-12-10T01:00:00Z',
  total_exceptions: 2,
  total_estimated_inr_at_risk: 32700,
  headline: '2 priority exceptions detected today with ₹32,700 estimated ₹ impact at risk.',
  items: [
    {
      id: 'fuel:11:FIND-FUEL-SPEND-SURGE',
      domain: 'fuel',
      severity: 'high',
      estimated_inr_impact: 14200,
      urgency_score: 707.0,
      title: 'Fuel Spend Increased by 65.0%',
      summary: 'Fuel expenditure rose sharply over the past 7 days.',
      entity_type: 'vehicle',
      entity_id: '11',
      citations: [
        {
          event_id: 'evt-fuel-11',
          event_type: 'FUEL_FILLED',
          occurred_at: '2026-12-08T10:00:00Z',
          verification_status: 'VERIFIED',
          label: 'Fuel · ₹14,200',
        },
      ],
      suggested_copilot_prompt: 'Investigate the ₹14,200 fuel spike on UP-16-AB-1234',
      action_handoff: '/dashboard/expenses',
    },
    {
      id: 'maintenance:11:FIND-MAINT-OVERDUE-11',
      domain: 'maintenance',
      severity: 'critical',
      estimated_inr_impact: 18500,
      urgency_score: 1385.0,
      title: 'Overdue Maintenance: UP-16-AB-1234',
      summary: 'Vehicle exceeded scheduled service interval.',
      entity_type: 'vehicle',
      entity_id: '11',
      citations: [],
      suggested_copilot_prompt: 'Inspect maintenance priority for UP-16-AB-1234',
      action_handoff: '/dashboard/maintenance',
    },
  ],
};

function ChatboxCapture() {
  const loc = useLocation();
  return (
    <div data-testid="chatbox-state">
      {JSON.stringify(loc.state)}
    </div>
  );
}

describe('MorningBriefCard Component', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    sessionStorage.clear();
  });

  it('renders ranked items, total INR at risk badge, and invokes onAskCopilot with prompt and context', async () => {
    api.copilot.getMorningBriefing.mockResolvedValue(MOCK_BRIEFING);
    const onAskCopilot = vi.fn();
    const onSelectCitation = vi.fn();

    render(
      <MemoryRouter>
        <MorningBriefCard
          limit={5}
          onAskCopilot={onAskCopilot}
          onSelectCitation={onSelectCitation}
        />
      </MemoryRouter>
    );

    const expectedLabel = getTimeOfDayBriefingLabel();
    await waitFor(() => {
      expect(screen.getByText(expectedLabel)).toBeInTheDocument();
    });

    expect(screen.getByText(/₹32,700 ₹ at risk/)).toBeInTheDocument();
    expect(screen.getByText('Fuel Spend Increased by 65.0%')).toBeInTheDocument();
    expect(screen.getByText('Overdue Maintenance: UP-16-AB-1234')).toBeInTheDocument();
    expect(screen.getByText('₹14,200')).toBeInTheDocument();

    // Click citation chip [E1]
    const chip = screen.getByRole('button', { name: /Inspect citation E1/i });
    fireEvent.click(chip);
    expect(onSelectCitation).toHaveBeenCalledWith(
      expect.objectContaining({ event_id: 'evt-fuel-11', ref: 'E1' })
    );

    // Click Ask Copilot on first item
    const askButtons = screen.getAllByRole('button', { name: /Ask Copilot/i });
    fireEvent.click(askButtons[0]);
    expect(onAskCopilot).toHaveBeenCalledWith(
      expect.objectContaining({
        id: 'fuel:11:FIND-FUEL-SPEND-SURGE',
        suggested_copilot_prompt: 'Investigate the ₹14,200 fuel spike on UP-16-AB-1234',
      }),
      {
        screen: 'morning_briefing',
        entity_type: 'vehicle',
        entity_id: '11',
      }
    );

    // Open overflow menu for first item to access Open link
    fireEvent.click(screen.getByRole('button', { name: /More actions for Fuel Spend Increased by 65\.0%/i }));
    const openLinks = screen.getAllByRole('link', { name: /Open/i });
    expect(openLinks[0]).toHaveAttribute('href', '/dashboard/expenses');

    fireEvent.click(screen.getByRole('button', { name: /More actions for Overdue Maintenance: UP-16-AB-1234/i }));
    const openLinks2 = screen.getAllByRole('link', { name: /Open/i });
    expect(openLinks2[0]).toHaveAttribute('href', '/dashboard/maintenance');
  });

  it('navigates to /dashboard/chatbox with prompt and entity context when no onAskCopilot override is passed', async () => {
    api.copilot.getMorningBriefing.mockResolvedValue(MOCK_BRIEFING);

    render(
      <MemoryRouter initialEntries={['/dashboard']}>
        <Routes>
          <Route path="/dashboard" element={<MorningBriefCard dismissible />} />
          <Route path="/dashboard/chatbox" element={<ChatboxCapture />} />
        </Routes>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('Fuel Spend Increased by 65.0%')).toBeInTheDocument();
    });

    const askButtons = screen.getAllByRole('button', { name: /Ask Copilot/i });
    fireEvent.click(askButtons[0]);

    await waitFor(() => {
      const captured = screen.getByTestId('chatbox-state').textContent;
      expect(captured).toContain('Investigate the ₹14,200 fuel spike on UP-16-AB-1234');
      expect(captured).toContain('"entity_type":"vehicle"');
      expect(captured).toContain('"entity_id":"11"');
    });
  });

  it('persists daily dismissal via sessionStorage without storing tokens', async () => {
    api.copilot.getMorningBriefing.mockResolvedValue(MOCK_BRIEFING);

    render(
      <MemoryRouter>
        <MorningBriefCard dismissible />
      </MemoryRouter>
    );

    const expectedLabel = getTimeOfDayBriefingLabel();
    await waitFor(() => {
      expect(screen.getByText(expectedLabel)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Dismiss briefing for today/i }));
    expect(screen.queryByText(expectedLabel)).not.toBeInTheDocument();

    const todayKey = `fleetguard_morning_brief_dismissed_${new Date().toISOString().slice(0, 10)}`;
    expect(sessionStorage.getItem(todayKey)).toBe('1');
  });

  it('submits snooze + note via Snooze / Explain popover and renders Follow-up Due badge', async () => {
    const briefingWithFollowUp = {
      ...MOCK_BRIEFING,
      items: [
        {
          ...MOCK_BRIEFING.items[0],
          follow_up_due: true,
          prior_resolution: {
            status: 'SNOOZED',
            reason_note: 'Driver explained: AC repair',
            snoozed_until: '2026-12-09T00:00:00Z',
          },
        },
        MOCK_BRIEFING.items[1],
      ],
    };
    api.copilot.getMorningBriefing.mockResolvedValue(briefingWithFollowUp);
    api.copilot.saveFindingResolution.mockResolvedValue({
      id: 'res-1',
      finding_key: 'fuel:11:FIND-FUEL-SPEND-SURGE',
      status: 'SNOOZED',
    });

    render(
      <MemoryRouter>
        <MorningBriefCard />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText(/Follow-up due/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/Driver explained: AC repair/)).toBeInTheDocument();

    // Open overflow menu for first item to reach Snooze / Explain
    fireEvent.click(screen.getByRole('button', { name: /More actions for Fuel Spend Increased by 65\.0%/i }));
    const triggers = screen.getAllByRole('button', { name: /Snooze or explain finding/i });
    fireEvent.click(triggers[0]);

    const noteInput = screen.getByLabelText('Resolution explanation note');
    fireEvent.change(noteInput, { target: { value: 'Verified workshop receipt' } });
    fireEvent.click(screen.getByRole('button', { name: /Snooze 7 days/i }));

    await waitFor(() => {
      expect(api.copilot.saveFindingResolution).toHaveBeenCalledWith({
        finding_key: 'fuel:11:FIND-FUEL-SPEND-SURGE',
        domain: 'fuel',
        entity_type: 'vehicle',
        entity_id: '11',
        status: 'SNOOZED',
        reason_note: 'Verified workshop receipt',
        snooze_days: 7,
      });
    });

    // Item is optimistically removed from active MorningBriefCard list
    await waitFor(() => {
      expect(screen.queryByText('Fuel Spend Increased by 65.0%')).not.toBeInTheDocument();
    });
    expect(screen.getByText('Overdue Maintenance: UP-16-AB-1234')).toBeInTheDocument();
  });

  it('groups overdue trips >7 days into collapsible Stale / Likely Unclosed section', async () => {
    const briefingWithStale = {
      ...MOCK_BRIEFING,
      items: [
        MOCK_BRIEFING.items[0],
        {
          id: 'trip:901:FIND-TRIP-ARR-DELAY-901',
          domain: 'trip',
          severity: 'critical',
          estimated_inr_impact: null,
          urgency_score: 1200,
          title: 'Arrival Delayed: TRP-OLD-901 (+1914.0h)',
          summary: 'Trip TRP-OLD-901 has been open 1914.0 hours past planned arrival.',
          entity_type: 'TRIP',
          entity_id: '901',
          citations: [],
          suggested_copilot_prompt: 'Inspect TRP-OLD-901',
          action_handoff: '/dashboard/trips/901',
        },
      ],
    };
    api.copilot.getMorningBriefing.mockResolvedValue(briefingWithStale);

    render(
      <MemoryRouter>
        <MorningBriefCard />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('Fuel Spend Increased by 65.0%')).toBeInTheDocument();
    });

    // Stale item is collapsed by default inside Stale / Likely Unclosed
    const staleToggle = screen.getByRole('button', { name: /Stale \/ Likely Unclosed/i });
    expect(staleToggle).toBeInTheDocument();
    expect(screen.queryByText('Arrival Delayed: TRP-OLD-901 (+1914.0h)')).not.toBeInTheDocument();

    // Expanding reveals it
    fireEvent.click(staleToggle);
    expect(screen.getByText('Arrival Delayed: TRP-OLD-901 (+1914.0h)')).toBeInTheDocument();
  });
});
