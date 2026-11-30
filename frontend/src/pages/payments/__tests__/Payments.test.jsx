import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { renderWithMemoryRouter, screen, waitFor, fireEvent } from '../../../utils/test-utils';
import Payments from '../Payments';
import * as paymentApi from '@/api/paymentApi';

vi.mock('@/api/paymentApi', () => ({
  getPaymentAnalytics: vi.fn(),
  getTransactions: vi.fn(),
  getTransactionById: vi.fn(),
  createTransaction: vi.fn(),
  uploadTransactionProof: vi.fn(),
  getPayoutRequests: vi.fn(),
  createPayoutRequest: vi.fn(),
  reviewPayoutRequest: vi.fn(),
  approvePayoutRequest: vi.fn(),
  rejectPayoutRequest: vi.fn(),
  getDriverAdvances: vi.fn(),
  createDriverAdvance: vi.fn(),
  settleDriverAdvance: vi.fn(),
  getVendors: vi.fn(),
  createVendor: vi.fn(),
  verifyVendorKyc: vi.fn(),
  getReconciliationRecords: vi.fn(),
  importReconciliationRecords: vi.fn(),
}));

describe('Payments Component & Safe Data Rendering', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders Payments dashboard without crashing on empty data and validates empty states', async () => {
    paymentApi.getPaymentAnalytics.mockResolvedValue({
      disbursed_today: 0,
      disbursed_this_month: 0,
      pending_approvals_count: 0,
      pending_approvals_amount: 0,
      active_advances_count: 0,
      active_advances_amount: 0,
      verified_vendors_count: 0,
      total_vendors_count: 0,
      total_outstanding_amount: 0,
      method_distribution: {},
      category_distribution: {},
      recent_trends: []
    });
    paymentApi.getTransactions.mockResolvedValue({ items: [], total: 0 });
    paymentApi.getVendors.mockResolvedValue({ items: [], total: 0 });
    paymentApi.getPayoutRequests.mockResolvedValue({ items: [], total: 0 });
    paymentApi.getDriverAdvances.mockResolvedValue({ items: [], total: 0 });
    paymentApi.getReconciliationRecords.mockResolvedValue([]);

    renderWithMemoryRouter(<Payments />);

    expect(screen.getByText('Payments & Settlements')).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText('Disbursed (Today)')).toBeInTheDocument();
      expect(screen.getByText('No Financial Transactions Found')).toBeInTheDocument();
    });
  });

  it('renders Payments with real populated data across all tabs without throwing React Error #31', async () => {
    paymentApi.getPaymentAnalytics.mockResolvedValue({
      disbursed_today: 15400.5,
      disbursed_this_month: 98000,
      pending_approvals_count: 1,
      pending_approvals_amount: 12000,
      active_advances_count: 1,
      active_advances_amount: 15000,
      verified_vendors_count: 4,
      total_vendors_count: 5,
      total_outstanding_amount: 27000,
      method_distribution: { UPI: 50000, NEFT: 48000 },
      category_distribution: { FUEL_PAYMENT: 60000, VENDOR_SETTLEMENT: 38000 },
      recent_trends: [{ date: '2026-11-30', amount: 15400, count: 2 }]
    });

    paymentApi.getTransactions.mockResolvedValue({
      total: 1,
      items: [
        {
          id: 1,
          business_id: 'TXN-001',
          company_id: 1,
          transaction_type: 'VENDOR_SETTLEMENT',
          recipient_type: 'VENDOR',
          recipient_name: 'Indian Oil Corp',
          gross_amount: 5000,
          deductions: 0,
          adjustments: 0,
          net_amount: 5000,
          currency: 'INR',
          payment_method: 'UPI',
          payment_reference: 'UPI9876543210',
          status: 'COMPLETED',
          proof_status: 'VERIFIED',
          reconciliation_status: 'MATCHED',
          transaction_date: '2026-11-30T10:00:00Z'
        }
      ]
    });

    paymentApi.getVendors.mockResolvedValue({
      total: 1,
      items: [
        {
          id: 1,
          business_id: 'VEN-001',
          display_name: 'HPCL Station',
          legal_name: 'Hindustan Petroleum Ltd',
          category: 'FUEL_STATION',
          contact_person: 'Rajesh',
          mobile_number: '+919876543210',
          bank_account_masked: '••••4321',
          bank_name: 'HDFC',
          kyc_status: 'VERIFIED',
          total_paid: 125000
        }
      ]
    });

    paymentApi.getPayoutRequests.mockResolvedValue({
      total: 1,
      items: [
        {
          id: 1,
          business_id: 'REQ-001',
          request_type: 'DRIVER_ADVANCE',
          recipient_type: 'DRIVER',
          recipient_name: 'Ramesh Singh',
          amount: 3000,
          priority: 'HIGH',
          status: 'PENDING',
          requested_at: '2026-11-30T09:00:00Z'
        }
      ]
    });

    paymentApi.getDriverAdvances.mockResolvedValue({
      total: 1,
      items: [
        {
          id: 1,
          business_id: 'ADV-001',
          driver_id: 10,
          driver_name: 'Ramesh Singh',
          driver_phone: '+919988776655',
          purpose: 'TRIP_EXPENSES',
          amount: 5000,
          disbursed_amount: 5000,
          settled_amount: 2000,
          remaining_balance: 3000,
          status: 'PARTIALLY_SETTLED',
          created_at: '2026-11-29T12:00:00Z'
        }
      ]
    });

    paymentApi.getReconciliationRecords.mockResolvedValue([
      {
        id: 1,
        external_reference: 'UTR123456789',
        statement_date: '2026-11-30T00:00:00Z',
        amount: 5000,
        description: 'Bank payment credit',
        match_status: 'MATCHED'
      }
    ]);

    renderWithMemoryRouter(<Payments />);

    // 1. Transactions Tab
    await waitFor(() => {
      expect(screen.getByText('TXN-001')).toBeInTheDocument();
      expect(screen.getByText('Indian Oil Corp')).toBeInTheDocument();
    });

    // 2. Switch to Vendor Directory Tab
    const vendorTab = screen.getByRole('button', { name: /vendor directory/i });
    fireEvent.click(vendorTab);
    await waitFor(() => {
      expect(screen.getByText('HPCL Station')).toBeInTheDocument();
    });

    // 3. Switch to Approvals Tab
    const approvalTab = screen.getByRole('button', { name: /approval requests/i });
    fireEvent.click(approvalTab);
    await waitFor(() => {
      expect(screen.getByText('REQ-001')).toBeInTheDocument();
    });

    // 4. Switch to Driver Advances Tab
    const advanceTab = screen.getByRole('button', { name: /driver advances/i });
    fireEvent.click(advanceTab);
    await waitFor(() => {
      expect(screen.getByText('ADV-001')).toBeInTheDocument();
    });

    // 5. Switch to Reconciliation Tab
    const recTab = screen.getByRole('button', { name: /bank reconciliation/i });
    fireEvent.click(recTab);
    await waitFor(() => {
      expect(screen.getByText('UTR123456789')).toBeInTheDocument();
    });

    // 6. Switch to Reports Tab
    const reportsTab = screen.getByRole('button', { name: /financial reports/i });
    fireEvent.click(reportsTab);
    await waitFor(() => {
      expect(screen.getByText('Payment Method Breakdown')).toBeInTheDocument();
      expect(screen.getByText('Category Distribution')).toBeInTheDocument();
    });
  });

  it('handles nested objects in API responses gracefully without crashing', async () => {
    paymentApi.getPaymentAnalytics.mockResolvedValue({
      disbursed_today: 1000,
      disbursed_this_month: 2000,
      pending_approvals_count: 0,
      pending_approvals_amount: 0,
      active_advances_count: 0,
      active_advances_amount: 0,
      verified_vendors_count: 0,
      total_vendors_count: 0,
      total_outstanding_amount: 0,
      method_distribution: {},
      category_distribution: {},
      recent_trends: []
    });

    // Even if an API returned objects for status or recipient
    paymentApi.getTransactions.mockResolvedValue({
      items: [
        {
          id: 99,
          business_id: 'TXN-OBJ-TEST',
          transaction_type: 'OTHER_PAYMENT',
          recipient_type: 'VENDOR',
          recipient_name: { label: 'Object Recipient' },
          net_amount: 1500,
          payment_method: 'UPI',
          status: { value: 'COMPLETED', label: 'Completed' },
          proof_status: 'NOT_REQUIRED',
          transaction_date: '2026-11-30T10:00:00Z'
        }
      ]
    });
    paymentApi.getVendors.mockResolvedValue({ items: [] });
    paymentApi.getPayoutRequests.mockResolvedValue({ items: [] });
    paymentApi.getDriverAdvances.mockResolvedValue({ items: [] });
    paymentApi.getReconciliationRecords.mockResolvedValue([]);

    renderWithMemoryRouter(<Payments />);

    await waitFor(() => {
      expect(screen.getByText('TXN-OBJ-TEST')).toBeInTheDocument();
      expect(screen.getByText('Object Recipient')).toBeInTheDocument();
    });
  });
});
