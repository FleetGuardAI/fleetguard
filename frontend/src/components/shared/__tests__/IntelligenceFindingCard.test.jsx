import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import IntelligenceFindingCard from '../IntelligenceFindingCard';
import api from '@/api/client';

vi.mock('@/api/client', () => ({
  default: {
    copilot: {
      saveFindingResolution: vi.fn(),
    },
  },
}));

describe('IntelligenceFindingCard Component', () => {
  it('renders null when finding is not provided', () => {
    const { container } = render(
      <MemoryRouter>
        <IntelligenceFindingCard finding={null} />
      </MemoryRouter>
    );
    expect(container.firstChild).toBeNull();
  });

  it('renders critical finding with severity badge, title, entity, and metrics', () => {
    const mockFinding = {
      finding_id: 'FIND-MAINT-001',
      category: 'MAINTENANCE',
      severity: 'CRITICAL',
      title: 'Overdue Maintenance: MH12AB1001',
      summary: 'Vehicle has exceeded its scheduled maintenance interval by 1,200 km.',
      entity_name: 'MH12AB1001 (Tata Prima)',
      measured_value: 'OVERDUE by 1,200 km',
      baseline_value: 'Interval: 10,000 km',
      observation_period: 'Active Schedule Evaluation',
      evidence_records: ['Maintenance Schedule #44'],
      recommended_action: 'Schedule workshop inspection immediately before next dispatch.'
    };

    render(
      <MemoryRouter>
        <IntelligenceFindingCard finding={mockFinding} />
      </MemoryRouter>
    );

    expect(screen.getByText('CRITICAL')).toBeInTheDocument();
    expect(screen.getByText('MAINTENANCE')).toBeInTheDocument();
    expect(screen.getByText('MH12AB1001 (Tata Prima)')).toBeInTheDocument();
    expect(screen.getByText('Overdue Maintenance: MH12AB1001')).toBeInTheDocument();
    expect(screen.getByText(/exceeded its scheduled maintenance interval/)).toBeInTheDocument();
    expect(screen.getByText('OVERDUE by 1,200 km')).toBeInTheDocument();
    expect(screen.getByText('Interval: 10,000 km')).toBeInTheDocument();
    expect(screen.getByText(/Schedule workshop inspection immediately/)).toBeInTheDocument();
    expect(screen.getByText(/Maintenance Schedule #44/)).toBeInTheDocument();
  });

  it('renders action handoff button and handles navigation or action click', () => {
    const onActionMock = vi.fn();
    const mockFindingWithHandoff = {
      finding_id: 'FIND-TRIP-002',
      category: 'TRIP_OPERATIONS',
      severity: 'HIGH',
      title: 'Dispatch Delay: TRP-101',
      summary: 'Trip is 3.5 hours overdue for departure.',
      entity_name: 'TRP-101',
      recommended_action: 'Assign available driver.',
      action_handoff: {
        screen: 'trips',
        route: '/trips',
        action_label: 'View in Fleetguard Trips'
      }
    };

    render(
      <MemoryRouter>
        <IntelligenceFindingCard finding={mockFindingWithHandoff} onAction={onActionMock} />
      </MemoryRouter>
    );

    const btn = screen.getByText('View in Fleetguard Trips');
    expect(btn).toBeInTheDocument();
    fireEvent.click(btn);
  });

  it('renders clickable citation chips when finding.citations is present and falls back to evidence_records otherwise', () => {
    const onSelectCitation = vi.fn();
    const citationsByRef = {
      E1: {
        ref: 'E1',
        event_id: 'evt-111',
        event_type: 'FUEL_DRAINED',
        verification_status: 'VERIFIED',
        label: 'Sensor drop',
      },
    };

    const findingWithCitations = {
      finding_id: 'FIND-FUEL-1',
      category: 'FUEL_EFFICIENCY',
      severity: 'HIGH',
      title: 'Fuel Drop Alert',
      summary: 'Sudden drop detected.',
      evidence_records: ['Fallback string that should be suppressed'],
      citations: [
        {
          event_id: 'evt-111',
          event_type: 'FUEL_DRAINED',
          occurred_at: '2026-12-01T10:00:00Z',
          verification_status: 'VERIFIED',
          label: 'Sensor drop',
        },
      ],
      recommended_action: 'Inspect tank.',
    };

    render(
      <MemoryRouter>
        <IntelligenceFindingCard
          finding={findingWithCitations}
          citationsByRef={citationsByRef}
          onSelectCitation={onSelectCitation}
        />
      </MemoryRouter>
    );

    const chip = screen.getByRole('button', { name: /Inspect citation E1/i });
    expect(chip).toBeInTheDocument();
    expect(chip).toHaveTextContent('E1');
    expect(chip).toHaveTextContent('Sensor drop');
    expect(screen.queryByText(/Fallback string that should be suppressed/)).toBeNull();

    fireEvent.click(chip);
    expect(onSelectCitation).toHaveBeenCalledTimes(1);
    expect(onSelectCitation).toHaveBeenCalledWith(expect.objectContaining({ ref: 'E1', event_id: 'evt-111' }));
  });

  it('renders Follow-up Due badge and saves snooze + explanation via Snooze / Explain popover', async () => {
    api.copilot.saveFindingResolution.mockResolvedValue({
      id: 'res-99',
      status: 'SNOOZED',
    });

    const findingWithFollowUp = {
      finding_id: 'FIND-FUEL-SPEND-SURGE',
      finding_key: 'fuel:11:FIND-FUEL-SPEND-SURGE',
      category: 'FUEL_EFFICIENCY',
      severity: 'HIGH',
      title: 'Fuel Spend Surge',
      summary: 'Fuel spend rose +65%.',
      entity_type: 'VEHICLE',
      entity_id: '11',
      follow_up_due: true,
      prior_resolution: {
        status: 'SNOOZED',
        reason_note: '<untrusted_fleet_data source="resolution_note">\nDriver explained: AC repair\n</untrusted_fleet_data>',
      },
      recommended_action: 'Audit fuel fills.',
    };

    render(
      <MemoryRouter>
        <IntelligenceFindingCard finding={findingWithFollowUp} />
      </MemoryRouter>
    );

    expect(screen.getByText('Follow-up Due')).toBeInTheDocument();
    expect(screen.getByText(/Driver explained: AC repair/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Snooze or explain finding/i }));
    fireEvent.change(screen.getByLabelText('Resolution explanation note'), {
      target: { value: 'Driver explained: AC repair' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Snooze 7 days/i }));

    await waitFor(() => {
      expect(api.copilot.saveFindingResolution).toHaveBeenCalledWith({
        finding_key: 'fuel:11:FIND-FUEL-SPEND-SURGE',
        domain: 'fuel',
        entity_type: 'VEHICLE',
        entity_id: '11',
        status: 'SNOOZED',
        reason_note: 'Driver explained: AC repair',
        snooze_days: 7,
      });
    });

    expect(screen.getByText('SNOOZED')).toBeInTheDocument();
  });
});
