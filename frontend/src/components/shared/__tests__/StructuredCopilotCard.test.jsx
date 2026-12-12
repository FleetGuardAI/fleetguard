import React from 'react';
import { render, screen, fireEvent } from '@testing-library/react';
import { describe, it, expect, vi } from 'vitest';
import StructuredCopilotCard from '../StructuredCopilotCard';

describe('StructuredCopilotCard Component', () => {
  const sampleMetadata = {
    entity_summary: {
      entity_kind: 'trip',
      trip_id: 205,
      trip_business_id: 'TRP-205',
      vehicle_reg: 'UK-07-XX-1234',
      route: 'Dehradun → Delhi',
      driver_name: 'Ramesh Yadav',
      status: 'DELAYED',
    },
    actions: [
      {
        type: 'draft_whatsapp',
        label: 'WhatsApp Driver',
        recipient_name: 'Ramesh Yadav',
        vehicle_reg: 'UK-07-XX-1234',
        trip_business_id: 'TRP-205',
        message_text: 'Hi Ramesh, please share GPS status for UK-07-XX-1234.',
      },
      {
        type: 'open_trip_modal',
        label: 'Open Trip',
        trip_id: 205,
        trip_business_id: 'TRP-205',
        route: '/dashboard/trips/205',
      },
    ],
  };

  const citationsByRef = {
    E1: {
      ref: 'E1',
      event_id: 'ev-205-1',
      event_type: 'TRIP_STARTED',
      verification_status: 'VERIFIED',
      label: 'Trip Started',
    },
  };

  it('renders entity strip, 1 verdict line, up to 3 bullets with inline citations, and bottom actions', () => {
    const onSelectCitation = vi.fn();
    const onOpenTrip = vi.fn();
    const content = [
      '**TRP-205 on UK-07-XX-1234 is running 3h behind schedule.**',
      '- Departed Dehradun 2h late [E1]',
      '- Last GPS ping was 45m ago near Roorkee',
      '- No diesel receipt uploaded for today yet',
      '- Extra fourth detail line hidden behind toggle',
    ].join('\n');

    render(
      <StructuredCopilotCard
        content={content}
        metadata={sampleMetadata}
        citationsByRef={citationsByRef}
        onSelectCitation={onSelectCitation}
        onOpenTrip={onOpenTrip}
      />
    );

    expect(screen.getByText('TRP-205')).toBeInTheDocument();
    expect(screen.getByText('UK-07-XX-1234')).toBeInTheDocument();
    expect(screen.getByText('Dehradun → Delhi')).toBeInTheDocument();
    expect(screen.getByText('Ramesh Yadav')).toBeInTheDocument();
    expect(screen.getByText('DELAYED')).toBeInTheDocument();

    expect(screen.getByText(/running 3h behind schedule/i)).toBeInTheDocument();
    expect(screen.getByText(/Last GPS ping was 45m ago near Roorkee/i)).toBeInTheDocument();
    expect(screen.queryByText(/Extra fourth detail line/i)).not.toBeInTheDocument();

    // Citation chip works inline
    fireEvent.click(screen.getByRole('button', { name: /Inspect citation E1/i }));
    expect(onSelectCitation).toHaveBeenCalledWith(expect.objectContaining({ ref: 'E1' }));

    // Bottom action strip triggers Open Trip
    fireEvent.click(screen.getByRole('button', { name: /Open Trip/i }));
    expect(onOpenTrip).toHaveBeenCalledTimes(1);

    // Expanding shows full note
    fireEvent.click(screen.getByRole('button', { name: /Show full note/i }));
    expect(screen.getByText(/Extra fourth detail line/i)).toBeInTheDocument();
  });

  it('returns null when message metadata has no trip, vehicle, or driver entity', () => {
    const { container } = render(
      <StructuredCopilotCard content="General knowledge reply." metadata={{}} />
    );
    expect(container.firstChild).toBeNull();
  });
});
