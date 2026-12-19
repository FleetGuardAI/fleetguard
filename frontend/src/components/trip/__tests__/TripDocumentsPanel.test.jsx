import React from 'react';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { ToastProvider } from '@/components/ui/Toast';
import TripDocumentsPanel from '../TripDocumentsPanel';
import * as tripApi from '@/api/tripApi';

vi.mock('@/context/AuthContext', () => ({
  useAuth: () => ({ user: { id: 1, role: 'COMPANY_ADMIN', company_id: 31 } }),
}));

vi.mock('@/api/documentApi', () => ({
  getDocumentVersions: vi.fn().mockResolvedValue([]),
  replaceDocument: vi.fn(),
  deleteDocument: vi.fn(),
  fetchDocumentPreviewBlob: vi.fn(),
  downloadDocumentFile: vi.fn(),
}));

describe('TripDocumentsPanel runtime stability', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('does NOT infinite-loop or spam toasts on API timeout/error and recovers on single Retry', async () => {
    const spy = vi
      .spyOn(tripApi, 'getTripDocuments')
      .mockRejectedValueOnce(new Error('Request timed out while waiting for the server. Please try again.'))
      .mockResolvedValueOnce({
        trip_id: 86,
        trip_business_id: 'TRP-CFB2AC69',
        lr_number: null,
        documents: [],
        groups: {},
        availability: [
          { key: 'LR', label: 'Lorry Receipt (LR)', group: 'DISPATCH', status: 'PENDING', count: 0, can_generate: true, template_type: 'LORRY_RECEIPT' },
        ],
        supported_templates: [{ template_type: 'LORRY_RECEIPT', label: 'Lorry Receipt (LR)' }],
      });

    render(
      <ToastProvider>
        <TripDocumentsPanel trip={{ id: 86, trip_id: 'TRP-CFB2AC69' }} />
      </ToastProvider>
    );

    await waitFor(() => {
      expect(screen.getByText(/Failed to Load Trip Documents/i)).toBeInTheDocument();
    });

    // Wait briefly to confirm zero runaway retries fire
    await new Promise((r) => setTimeout(r, 120));
    expect(spy).toHaveBeenCalledTimes(1);
    expect(screen.queryAllByText(/Documents Load Failed/i)).toHaveLength(0);

    // Click single controlled Retry button -> loads cleanly
    fireEvent.click(screen.getByRole('button', { name: /Retry/i }));
    await waitFor(() => {
      expect(screen.getByText(/No documents attached to this trip yet/i)).toBeInTheDocument();
    });
    expect(spy).toHaveBeenCalledTimes(2);
  });

  it('aborts in-flight document request when switching trip_id', async () => {
    const signals = [];
    vi.spyOn(tripApi, 'getTripDocuments').mockImplementation((tripId, _params, options) => {
      if (options?.signal) signals.push(options.signal);
      return new Promise(() => {}); // stays pending
    });

    const { rerender } = render(
      <ToastProvider>
        <TripDocumentsPanel trip={{ id: 86, trip_id: 'TRP-86' }} />
      </ToastProvider>
    );

    await waitFor(() => expect(signals).toHaveLength(1));
    expect(signals[0].aborted).toBe(false);

    rerender(
      <ToastProvider>
        <TripDocumentsPanel trip={{ id: 87, trip_id: 'TRP-87' }} />
      </ToastProvider>
    );

    await waitFor(() => expect(signals).toHaveLength(2));
    expect(signals[0].aborted).toBe(true);
    expect(signals[1].aborted).toBe(false);
  });
});
