import React, { useState } from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import CitationChip from '../CitationChip';
import EventEvidenceDrawer, { clearEventEvidenceCache } from '../EventEvidenceDrawer';
import api from '@/api/client';

vi.mock('@/api/client', () => ({
  default: {
    events: {
      get: vi.fn(),
      getEvidence: vi.fn(),
    },
  },
}));

function Harness({ citation }) {
  const [selected, setSelected] = useState(null);
  return (
    <div>
      <CitationChip citation={citation} variant="inline" onClick={setSelected} />
      <EventEvidenceDrawer citation={selected} onClose={() => setSelected(null)} />
    </div>
  );
}

describe('EventEvidenceDrawer & CitationChip Flow', () => {
  const sampleCitation = {
    ref: 'E1',
    event_id: '11111111-2222-3333-4444-555555555555',
    event_type: 'FUEL_FILLED',
    occurred_at: '2026-12-01T10:00:00Z',
    verification_status: 'VERIFIED',
    label: 'Diesel refill',
  };

  beforeEach(() => {
    vi.clearAllMocks();
    clearEventEvidenceCache();
  });

  it('opens drawer on chip click, fetches event once (cached on reopen), and closes on Escape', async () => {
    api.events.get.mockResolvedValue({
      id: sampleCitation.event_id,
      event_type: 'FUEL_FILLED',
      entity_type: 'VEHICLE',
      entity_id: 'MH12AB1001',
      occurred_at: '2026-12-01T10:00:00Z',
      recorded_at: '2026-12-01T10:01:00Z',
      capture_method: 'MANUAL_ENTRY',
      verification_status: 'VERIFIED',
      created_by: 'user-42',
      payload: { liters: 65, cost_inr: 5850 },
    });
    api.events.getEvidence.mockResolvedValue([
      {
        id: 'evd-1',
        event_id: sampleCitation.event_id,
        evidence_type: 'RECEIPT_DOCUMENT',
        source: 'ocr_engine',
        status: 'COMPLETED',
        summary: 'Verified pump receipt',
        created_at: '2026-12-01T10:02:00Z',
      },
    ]);

    render(<Harness citation={sampleCitation} />);

    // Initially closed
    expect(screen.queryByRole('dialog')).toBeNull();

    // Open via citation chip click
    const chip = screen.getByRole('button', { name: /Inspect citation E1/i });
    fireEvent.click(chip);

    expect(screen.getByRole('dialog')).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByText('VEHICLE / MH12AB1001')).toBeInTheDocument();
    });

    expect(api.events.get).toHaveBeenCalledTimes(1);
    expect(api.events.get).toHaveBeenCalledWith(sampleCitation.event_id);
    expect(api.events.getEvidence).toHaveBeenCalledTimes(1);
    expect(screen.getByText('Verified pump receipt')).toBeInTheDocument();
    expect(screen.getByText('65')).toBeInTheDocument();

    // Toggle raw JSON
    fireEvent.click(screen.getByText('Show raw JSON'));
    expect(screen.getByText(/"cost_inr": 5850/)).toBeInTheDocument();

    // Close on Escape
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).toBeNull();

    // Reopen: served from in-memory Map cache without extra API call
    fireEvent.click(chip);
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText('VEHICLE / MH12AB1001')).toBeInTheDocument();
    });
    expect(api.events.get).toHaveBeenCalledTimes(1);
    expect(api.events.getEvidence).toHaveBeenCalledTimes(1);
  });
});
