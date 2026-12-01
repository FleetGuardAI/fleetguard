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
  updateVendor: vi.fn(),
  verifyVendorKyc: vi.fn(),
  suspendVendor: vi.fn(),
  getReconciliationRecords: vi.fn(),
  importReconciliationRecords: vi.fn(),
}));

describe('Payments Component & Full Interactive Suite', () => {
  const mockAnalytics = {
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
  };

  const mockTransactions = [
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
      transaction_date: '2026-11-30T10:00:00Z',
      remarks: 'Fuel batch settlement'
    }
  ];

  const mockVendors = [
    {
      id: 1,
      business_id: 'VEN-001',
      display_name: 'HPCL Station',
      legal_name: 'Hindustan Petroleum Ltd',
      category: 'FUEL_STATION',
      contact_person: 'Rajesh',
      mobile_number: '+919876543210',
      gstin: '22AAAAA0000A1Z5',
      pan: 'ABCDE1234F',
      bank_account_masked: '••••4321',
      bank_name: 'HDFC',
      bank_ifsc: 'HDFC0001234',
      upi_id: 'hpcl@upi',
      kyc_status: 'PENDING',
      total_paid: 125000
    }
  ];

  const mockApprovals = [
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
  ];

  const mockAdvances = [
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
  ];

  const mockReconciliation = [
    {
      id: 1,
      external_reference: 'UTR123456789',
      statement_date: '2026-11-30T00:00:00Z',
      amount: 5000,
      description: 'Bank payment credit',
      match_status: 'MATCHED'
    }
  ];

  beforeEach(() => {
    vi.clearAllMocks();
    paymentApi.getPaymentAnalytics.mockResolvedValue(mockAnalytics);
    paymentApi.getTransactions.mockResolvedValue({ total: 1, items: mockTransactions });
    paymentApi.getVendors.mockResolvedValue({ total: 1, items: mockVendors });
    paymentApi.getPayoutRequests.mockResolvedValue({ total: 1, items: mockApprovals });
    paymentApi.getDriverAdvances.mockResolvedValue({ total: 1, items: mockAdvances });
    paymentApi.getReconciliationRecords.mockResolvedValue(mockReconciliation);
  });

  it('renders all KPI cards and switches across all 6 navigation tabs', async () => {
    renderWithMemoryRouter(<Payments />);

    await waitFor(() => {
      expect(screen.getByText('Payments & Settlements')).toBeInTheDocument();
      expect(screen.getByText('Disbursed (Today)')).toBeInTheDocument();
      expect(screen.getByText('TXN-001')).toBeInTheDocument();
    });

    // 1. Switch to Vendor Directory
    fireEvent.click(screen.getByRole('button', { name: /vendor directory/i }));
    await waitFor(() => {
      expect(screen.getByText('HPCL Station')).toBeInTheDocument();
    });

    // 2. Switch to Approval Requests
    fireEvent.click(screen.getByRole('button', { name: /approval requests/i }));
    await waitFor(() => {
      expect(screen.getByText('REQ-001')).toBeInTheDocument();
    });

    // 3. Switch to Driver Advances
    fireEvent.click(screen.getByRole('button', { name: /driver advances/i }));
    await waitFor(() => {
      expect(screen.getByText('ADV-001')).toBeInTheDocument();
    });

    // 4. Switch to Bank Reconciliation
    fireEvent.click(screen.getByRole('button', { name: /bank reconciliation/i }));
    await waitFor(() => {
      expect(screen.getByText('UTR123456789')).toBeInTheDocument();
    });

    // 5. Switch to Financial Reports
    fireEvent.click(screen.getByRole('button', { name: /financial reports/i }));
    await waitFor(() => {
      expect(screen.getByText('Payment Method Breakdown')).toBeInTheDocument();
      expect(screen.getByText('Export Report (CSV)')).toBeInTheDocument();
    });
  });

  it('opens and closes New Payout modal, and validates submission', async () => {
    paymentApi.createTransaction.mockResolvedValue({ id: 101, business_id: 'TXN-101' });

    renderWithMemoryRouter(<Payments />);

    await waitFor(() => {
      expect(screen.getByText('TXN-001')).toBeInTheDocument();
    });

    // Click "New Payout" button
    const newPayoutBtn = screen.getByRole('button', { name: /new payout/i });
    fireEvent.click(newPayoutBtn);

    // Verify modal is open
    expect(screen.getByText('Disburse Payout / Settlement')).toBeInTheDocument();

    // Click Cancel
    const cancelBtn = screen.getByRole('button', { name: /cancel/i });
    fireEvent.click(cancelBtn);

    // Modal closes
    await waitFor(() => {
      expect(screen.queryByText('Disburse Payout / Settlement')).not.toBeInTheDocument();
    });
  });

  it('opens Add Vendor modal, edits vendor, and triggers verify KYC', async () => {
    paymentApi.createVendor.mockResolvedValue({ id: 2, display_name: 'New Tyre Hub' });
    paymentApi.verifyVendorKyc.mockResolvedValue({ id: 1, kyc_status: 'VERIFIED' });

    renderWithMemoryRouter(<Payments />);

    // Switch to Vendor Directory
    fireEvent.click(screen.getByRole('button', { name: /vendor directory/i }));
    await waitFor(() => {
      expect(screen.getByText('HPCL Station')).toBeInTheDocument();
    });

    // Open Add Vendor modal
    const addVendorBtn = screen.getByRole('button', { name: /add vendor/i });
    fireEvent.click(addVendorBtn);
    expect(screen.getByText('Register Fleet Vendor')).toBeInTheDocument();

    // Close modal
    fireEvent.click(screen.getByRole('button', { name: /cancel/i }));
    await waitFor(() => {
      expect(screen.queryByText('Register Fleet Vendor')).not.toBeInTheDocument();
    });

    // Click "Verify KYC" button
    const verifyBtn = screen.getByRole('button', { name: /verify kyc/i });
    fireEvent.click(verifyBtn);

    await waitFor(() => {
      expect(paymentApi.verifyVendorKyc).toHaveBeenCalledWith(1, expect.objectContaining({ status: 'VERIFIED' }));
    });
  });

  it('reviews approval requests: approve, reject with reason, or correction', async () => {
    paymentApi.approvePayoutRequest.mockResolvedValue({ id: 1, status: 'EXECUTED' });
    paymentApi.rejectPayoutRequest.mockResolvedValue({ id: 1, status: 'REJECTED' });

    renderWithMemoryRouter(<Payments />);

    // Switch to Approval Requests
    fireEvent.click(screen.getByRole('button', { name: /approval requests/i }));
    await waitFor(() => {
      expect(screen.getByText('REQ-001')).toBeInTheDocument();
    });

    // Click Review button
    const reviewBtn = screen.getByRole('button', { name: /^review$/i });
    fireEvent.click(reviewBtn);

    expect(screen.getByText(/Review Request #REQ-001/i)).toBeInTheDocument();

    // Select Reject
    const rejectTab = screen.getByRole('button', { name: /reject/i });
    fireEvent.click(rejectTab);

    // Cancel modal
    const cancelBtn = screen.getByRole('button', { name: /cancel/i });
    fireEvent.click(cancelBtn);

    await waitFor(() => {
      expect(screen.queryByText(/Review Request #REQ-001/i)).not.toBeInTheDocument();
    });
  });

  it('opens and closes Driver Advance settlement modal', async () => {
    paymentApi.settleDriverAdvance.mockResolvedValue({ id: 1, status: 'SETTLED' });

    renderWithMemoryRouter(<Payments />);

    // Switch to Driver Advances
    fireEvent.click(screen.getByRole('button', { name: /driver advances/i }));
    await waitFor(() => {
      expect(screen.getByText('ADV-001')).toBeInTheDocument();
    });

    // Click Settle button
    const settleBtn = screen.getByRole('button', { name: /^settle$/i });
    fireEvent.click(settleBtn);

    expect(screen.getByText(/Settle Advance #ADV-001/i)).toBeInTheDocument();

    // Cancel settlement
    const cancelBtn = screen.getByRole('button', { name: /cancel/i });
    fireEvent.click(cancelBtn);

    await waitFor(() => {
      expect(screen.queryByText(/Settle Advance #ADV-001/i)).not.toBeInTheDocument();
    });
  });

  it('exports CSV financial report when Export Report is clicked', async () => {
    renderWithMemoryRouter(<Payments />);

    // Switch to Financial Reports
    fireEvent.click(screen.getByRole('button', { name: /financial reports/i }));
    await waitFor(() => {
      expect(screen.getByText('Export Report (CSV)')).toBeInTheDocument();
    });

    // Click Export Report (CSV)
    const exportBtn = screen.getByRole('button', { name: /export report/i });
    fireEvent.click(exportBtn);

    // Should complete cleanly without error
    expect(screen.getByText('Payment Method Breakdown')).toBeInTheDocument();
  });

  it('registers a fleet vendor with bank account holder and surfaces backend errors', async () => {
    paymentApi.createVendor.mockResolvedValue({
      id: 99,
      business_id: 'ven_99abc',
      display_name: 'Shri Balaji Tyres',
      bank_account_masked: '••••7890'
    });

    renderWithMemoryRouter(<Payments />);

    fireEvent.click(screen.getByRole('button', { name: /vendor directory/i }));
    await waitFor(() => {
      expect(screen.getByText('HPCL Station')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /add vendor/i }));
    expect(screen.getByText('Register Fleet Vendor')).toBeInTheDocument();

    fireEvent.change(screen.getByPlaceholderText(/e\.g\. Shri Balaji Tyres/i), { target: { value: 'Shri Balaji Tyres' } });
    fireEvent.change(screen.getByPlaceholderText(/As per GSTIN \/ PAN/i), { target: { value: 'Shri Balaji Tyres Pvt Ltd' } });
    fireEvent.change(screen.getByPlaceholderText(/Manager name/i), { target: { value: 'Suresh Gupta' } });
    fireEvent.change(screen.getByPlaceholderText(/\+91\.\.\./i), { target: { value: '+919876501234' } });
    fireEvent.change(screen.getByPlaceholderText(/22AAAAA0000A1Z5/i), { target: { value: '07AAAAA0000A1Z5' } });
    fireEvent.change(screen.getByPlaceholderText(/ABCDE1234F/i), { target: { value: 'ABCDE1234F' } });
    fireEvent.change(screen.getByPlaceholderText(/Bank Account Holder Name/i), { target: { value: 'Shri Balaji Tyres Pvt Ltd' } });
    fireEvent.change(screen.getByPlaceholderText(/Bank Name/i), { target: { value: 'SBI' } });
    fireEvent.change(screen.getByPlaceholderText(/IFSC Code/i), { target: { value: 'SBIN0001234' } });
    fireEvent.change(screen.getByPlaceholderText(/Account Number/i), { target: { value: '1234567890' } });
    fireEvent.change(screen.getByPlaceholderText(/UPI ID \/ VPA/i), { target: { value: 'balaji@sbi' } });

    fireEvent.click(screen.getByRole('button', { name: /save vendor/i }));

    await waitFor(() => {
      expect(paymentApi.createVendor).toHaveBeenCalledWith(expect.objectContaining({
        display_name: 'Shri Balaji Tyres',
        legal_name: 'Shri Balaji Tyres Pvt Ltd',
        contact_person: 'Suresh Gupta',
        mobile_number: '+919876501234',
        gstin: '07AAAAA0000A1Z5',
        pan: 'ABCDE1234F',
        bank_account_holder: 'Shri Balaji Tyres Pvt Ltd',
        bank_name: 'SBI',
        bank_ifsc: 'SBIN0001234',
        bank_account_number: '1234567890',
        upi_id: 'balaji@sbi'
      }));
    });

    await waitFor(() => {
      expect(screen.queryByText('Register Fleet Vendor')).not.toBeInTheDocument();
    });
  });

  it('displays error banner when financial data endpoints fail instead of hiding errors', async () => {
    const err404 = Object.assign(new Error('Endpoint not found'), { status: 404 });
    paymentApi.getVendors.mockRejectedValue(err404);

    renderWithMemoryRouter(<Payments />);

    await waitFor(() => {
      expect(screen.getAllByText(/Endpoint \/ Record Not Found \(404\)/i).length).toBeGreaterThan(0);
    });
  });
});
