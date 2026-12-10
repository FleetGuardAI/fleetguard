import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import ReceiptDraftCard from '../ReceiptDraftCard';
import MarkdownMessage from '../shared/MarkdownMessage';
import api from '@/api/client';

describe('ReceiptDraftCard Component', () => {
  beforeEach(() => {
    vi.spyOn(api.trucks, 'list').mockResolvedValue([
      { id: 12, registration_number: 'UP-16-AB-1234' },
      { id: 15, registration_number: 'DL-01-XY-9999' },
    ]);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('renders warnings, allows editing amount_inr, submits with Idempotency-Key, and locks as Logged · [E1]', async () => {
    const createSpy = vi.spyOn(api.fuel, 'createTransaction').mockResolvedValue({
      id: 88,
      operational_event_id: 'evt-uuid-1234',
      timestamp: '2026-12-10T10:00:00Z',
    });
    const onSelectCitation = vi.fn();

    const draft = {
      draft_id: 'draft-uuid-999',
      receipt_document_id: 'doc-uuid-555',
      receipt_sha256: 'a'.repeat(64),
      preview_url: 'https://example.com/receipt.png',
      vehicle_reg_raw: 'UP-16-AB-1234',
      matched_vehicle_id: 12,
      matched_vehicle_reg: 'UP-16-AB-1234',
      amount_inr: 4750,
      liters: 50,
      rate_per_liter: 95,
      occurred_at: '2026-12-10T10:00:00Z',
      pump_name: 'IndianOil Pump',
      odometer_km: 124500,
      low_confidence_fields: ['odometer_km'],
      warnings: ['Math mismatch: 50.00 L × ₹90.00 = ₹4,500.00 vs printed total ₹4,750.00.'],
      duplicate_warnings: ['Possible duplicate fill: UP-16-AB-1234 already has ₹4,752.00 logged nearby.'],
      status: 'DRAFT',
    };

    render(<ReceiptDraftCard draft={draft} onSelectCitation={onSelectCitation} />);

    // Warning chips displayed
    expect(screen.getByText(/Uncertain: odometer_km/i)).toBeInTheDocument();
    expect(screen.getByText(/Math mismatch:/i)).toBeInTheDocument();
    expect(screen.getByText(/Possible duplicate fill:/i)).toBeInTheDocument();

    // Edit amount_inr
    const amountInput = screen.getByLabelText(/Amount ₹/i);
    fireEvent.change(amountInput, { target: { value: '5000' } });
    expect(amountInput).toHaveValue(5000);

    // Click Log Fuel Expense
    fireEvent.click(screen.getByRole('button', { name: /Log Fuel Expense/i }));

    await waitFor(() => {
      expect(createSpy).toHaveBeenCalledTimes(1);
    });

    const [submittedPayload, submittedOptions] = createSpy.mock.calls[0];
    expect(submittedPayload.vehicle_id).toBe(12);
    expect(submittedPayload.quantity_liters).toBe(50);
    expect(submittedPayload.price_per_liter).toBe(100);
    expect(submittedPayload.receipt_document_id).toBe('doc-uuid-555');
    expect(submittedPayload.receipt_sha256).toBe('a'.repeat(64));
    expect(submittedOptions.headers['Idempotency-Key']).toBe('draft-uuid-999');

    // Card locks & shows green Logged · [E1] chip wired to EventEvidenceDrawer
    const loggedChip = await screen.findByRole('button', { name: /Logged · \[E1\]/i });
    expect(loggedChip).toBeInTheDocument();
    expect(amountInput).toBeDisabled();

    fireEvent.click(loggedChip);
    expect(onSelectCitation).toHaveBeenCalledWith(
      expect.objectContaining({
        ref: 'E1',
        event_id: 'evt-uuid-1234',
        event_type: 'FUEL_FILLED',
        verification_status: 'VERIFIED',
      })
    );
  });

  it('renders expenseDrafts inside MarkdownMessage', () => {
    const draft = {
      draft_id: 'draft-md-1',
      receipt_document_id: 'doc-md-1',
      receipt_sha256: 'b'.repeat(64),
      matched_vehicle_id: 12,
      matched_vehicle_reg: 'UP-16-AB-1234',
      amount_inr: 2000,
      liters: 20,
      status: 'DRAFT',
    };

    render(<MarkdownMessage content="Receipt ready:" expenseDrafts={[draft]} />);
    expect(screen.getByText('Receipt ready:')).toBeInTheDocument();
    expect(screen.getByText('Fuel Receipt Draft')).toBeInTheDocument();
  });
});
