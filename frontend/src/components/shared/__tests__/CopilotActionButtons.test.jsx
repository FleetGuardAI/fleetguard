import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import CopilotActionButtons from '../CopilotActionButtons';
import api from '@/api/client';

describe('CopilotActionButtons Component', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  const sampleActions = [
    {
      type: 'draft_whatsapp',
      label: 'WhatsApp Ramesh Yadav',
      recipient_name: 'Ramesh Yadav',
      vehicle_reg: 'UK-07-XX-1234',
      trip_business_id: 'TRP-205',
      message_text: 'Hi Ramesh, please share a GPS update for UK-07-XX-1234 (TRP-205).',
    },
    {
      type: 'open_trip_modal',
      label: 'Open TRP-205',
      trip_id: 205,
      trip_business_id: 'TRP-205',
      route: '/dashboard/trips/205',
    },
    {
      type: 'snooze_exception',
      label: 'Snooze 7d',
      finding_key: 'trip:205:FIND-TRIP-ARR-DELAY-205',
      domain: 'trip',
      entity_type: 'TRIP',
      entity_id: '205',
      snooze_days: 7,
    },
  ];

  it('renders null when actions array is empty', () => {
    const { container } = render(<CopilotActionButtons actions={[]} />);
    expect(container.firstChild).toBeNull();
  });

  it('opens an editable WhatsApp draft card with wa.me link on click', () => {
    render(<CopilotActionButtons actions={sampleActions} />);

    const waBtn = screen.getByRole('button', { name: /WhatsApp Ramesh Yadav/i });
    fireEvent.click(waBtn);

    const textarea = screen.getByLabelText('WhatsApp draft text');
    expect(textarea).toHaveValue(
      'Hi Ramesh, please share a GPS update for UK-07-XX-1234 (TRP-205).'
    );

    fireEvent.change(textarea, { target: { value: 'Hi Ramesh, call dispatch ASAP' } });

    const waLink = screen.getByRole('link', { name: /Send on WhatsApp/i });
    expect(waLink).toHaveAttribute(
      'href',
      'https://wa.me/?text=Hi%20Ramesh%2C%20call%20dispatch%20ASAP'
    );
    expect(waLink).toHaveAttribute('target', '_blank');
  });

  it('triggers onOpenTrip when clicking open_trip_modal action button', () => {
    const onOpenTrip = vi.fn();
    render(<CopilotActionButtons actions={sampleActions} onOpenTrip={onOpenTrip} />);

    fireEvent.click(screen.getByRole('button', { name: /Open TRP-205/i }));
    expect(onOpenTrip).toHaveBeenCalledTimes(1);
    expect(onOpenTrip.mock.calls[0][0]).toMatchObject({
      type: 'open_trip_modal',
      trip_id: 205,
      route: '/dashboard/trips/205',
    });
  });

  it('calls saveFindingResolution with SNOOZED and updates button state on snooze click', async () => {
    const saveSpy = vi
      .spyOn(api.copilot, 'saveFindingResolution')
      .mockResolvedValue({ status: 'SNOOZED', snooze_days: 7 });

    render(<CopilotActionButtons actions={sampleActions} />);

    const snoozeBtn = screen.getByRole('button', { name: /Snooze 7d/i });
    fireEvent.click(snoozeBtn);

    await waitFor(() => {
      expect(saveSpy).toHaveBeenCalledWith({
        finding_key: 'trip:205:FIND-TRIP-ARR-DELAY-205',
        domain: 'trip',
        entity_type: 'TRIP',
        entity_id: '205',
        status: 'SNOOZED',
        snooze_days: 7,
      });
    });

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Snoozed 7d/i })).toBeDisabled();
    });
  });

  it('auto-renders inline WhatsApp draft card with visible Send button when whatsappDrafts is provided', () => {
    render(
      <CopilotActionButtons
        whatsappDrafts={[
          {
            recipient_name: 'Ramesh Yadav',
            vehicle_reg: 'UK-07-XX-1234',
            message_text: 'Please send photo',
          },
        ]}
      />
    );

    const textarea = screen.getByLabelText('WhatsApp draft text');
    expect(textarea).toHaveValue('Please send photo');

    const waLink = screen.getByRole('link', { name: /Send on WhatsApp/i });
    expect(waLink).toHaveAttribute(
      'href',
      'https://wa.me/?text=Please%20send%20photo'
    );
    expect(waLink).toHaveAttribute('target', '_blank');

    fireEvent.click(waLink);
    expect(screen.getByRole('link', { name: /Sent on WhatsApp/i })).toBeInTheDocument();
  });
});
