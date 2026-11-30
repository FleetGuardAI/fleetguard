/**
 * FleetGuard — Enterprise Payments & Financial API Client
 * Connects directly to authoritative backend payment, vendor, and settlement endpoints.
 */

import api from './client';

// ─── 1. ANALYTICS & KPIS ────────────────────────────────────────────────────

/**
 * Fetch executive payment KPIs (Disbursed today/month, pending approvals, active advances, etc.)
 * @returns {Promise<object>}
 */
export async function getPaymentAnalytics() {
  return await api.get('/v1/payments/analytics');
}

// ─── 2. TRANSACTIONS & SETTLEMENTS ──────────────────────────────────────────

/**
 * Fetch paginated list of authoritative transactions with filtering.
 * @param {object} [params]
 * @returns {Promise<{total: number, items: Array, page: number, limit: number}>}
 */
export async function getTransactions(params = {}) {
  const query = new URLSearchParams();
  if (params.page) query.append('page', params.page);
  if (params.limit) query.append('limit', params.limit);
  if (params.transaction_type) query.append('transaction_type', params.transaction_type);
  if (params.recipient_type) query.append('recipient_type', params.recipient_type);
  if (params.status) query.append('status', params.status);
  if (params.payment_method) query.append('payment_method', params.payment_method);
  if (params.driver_id) query.append('driver_id', params.driver_id);
  if (params.vendor_id) query.append('vendor_id', params.vendor_id);
  if (params.search) query.append('search', params.search);

  const qs = query.toString();
  return await api.get(`/v1/payments/transactions${qs ? `?${qs}` : ''}`);
}

/**
 * Fetch a single transaction by ID with full proof documents.
 * @param {number|string} id
 * @returns {Promise<object>}
 */
export async function getTransactionById(id) {
  return await api.get(`/v1/payments/transactions/${id}`);
}

/**
 * Record and disburse a new payout or settlement transaction.
 * @param {object} data
 * @returns {Promise<object>}
 */
export async function createTransaction(data) {
  return await api.post('/v1/payments/transactions', data);
}

/**
 * Upload Proof of Payment document for a transaction.
 * @param {number|string} transactionId
 * @param {FormData|object} payload
 * @returns {Promise<object>}
 */
export async function uploadTransactionProof(transactionId, payload) {
  if (payload instanceof FormData) {
    const rawApiUrl = (import.meta.env.VITE_API_URL || '/api').trim();
    const trimmedBase = rawApiUrl.replace(/\/+$/, '');
    const API_BASE = (trimmedBase && !trimmedBase.endsWith('/api')) ? `${trimmedBase}/api` : (trimmedBase || '/api');
    const token = localStorage.getItem('fleetguard_token') || sessionStorage.getItem('fleetguard_token');
    const tokenType = localStorage.getItem('fleetguard_token_type') || sessionStorage.getItem('fleetguard_token_type') || 'bearer';

    const res = await fetch(`${API_BASE}/v1/payments/transactions/${transactionId}/proof`, {
      method: 'POST',
      headers: {
        ...(token ? { Authorization: `${tokenType} ${token}` } : {})
      },
      body: payload
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || 'Failed to upload proof document');
    }
    return await res.json();
  }

  return await api.post(`/v1/payments/transactions/${transactionId}/proof`, payload);
}

// ─── 3. APPROVAL QUEUE & PAYOUT REQUESTS ─────────────────────────────────────

/**
 * Fetch payout requests pending or completed in the approval queue.
 * @param {object} [params]
 * @returns {Promise<{total: number, items: Array, page: number, limit: number}>}
 */
export async function getPayoutRequests(params = {}) {
  const query = new URLSearchParams();
  if (params.page) query.append('page', params.page);
  if (params.limit) query.append('limit', params.limit);
  if (params.status) query.append('status', params.status);
  if (params.request_type) query.append('request_type', params.request_type);
  if (params.priority) query.append('priority', params.priority);

  const qs = query.toString();
  return await api.get(`/v1/payments/approvals${qs ? `?${qs}` : ''}`);
}

/**
 * Submit a new payout request for management approval.
 * @param {object} data
 * @returns {Promise<object>}
 */
export async function createPayoutRequest(data) {
  return await api.post('/v1/payments/payouts', data);
}

/**
 * Review, approve, or reject a payout request.
 * @param {number|string} id
 * @param {object} decisionData
 * @returns {Promise<object>}
 */
export async function reviewPayoutRequest(id, decisionData) {
  return await api.post(`/v1/payments/payouts/${id}/review`, decisionData);
}

/**
 * Shortcut approve payout request.
 * @param {number|string} id
 * @param {object} [params]
 * @returns {Promise<object>}
 */
export async function approvePayoutRequest(id, params = {}) {
  const query = new URLSearchParams();
  if (params.payment_reference) query.append('payment_reference', params.payment_reference);
  if (params.remarks) query.append('remarks', params.remarks);
  const qs = query.toString();
  return await api.post(`/v1/payments/payouts/${id}/approve${qs ? `?${qs}` : ''}`);
}

/**
 * Shortcut reject payout request.
 * @param {number|string} id
 * @param {string} [reason]
 * @returns {Promise<object>}
 */
export async function rejectPayoutRequest(id, reason = 'Rejected by manager') {
  const query = new URLSearchParams({ rejection_reason: reason });
  return await api.post(`/v1/payments/payouts/${id}/reject?${query.toString()}`);
}

// ─── 4. DRIVER ADVANCES ──────────────────────────────────────────────────────

/**
 * Fetch driver advances and remaining balance tracking.
 * @param {object} [params]
 * @returns {Promise<{total: number, items: Array, page: number, limit: number}>}
 */
export async function getDriverAdvances(params = {}) {
  const query = new URLSearchParams();
  if (params.page) query.append('page', params.page);
  if (params.limit) query.append('limit', params.limit);
  if (params.driver_id) query.append('driver_id', params.driver_id);
  if (params.status) query.append('status', params.status);

  const qs = query.toString();
  return await api.get(`/v1/payments/advances${qs ? `?${qs}` : ''}`);
}

/**
 * Issue a new cash or fuel advance to a driver.
 * @param {object} data
 * @returns {Promise<object>}
 */
export async function createDriverAdvance(data) {
  return await api.post('/v1/payments/advances', data);
}

/**
 * Settle an advance amount against approved expenses or return.
 * @param {number|string} id
 * @param {object} data
 * @returns {Promise<object>}
 */
export async function settleDriverAdvance(id, data) {
  return await api.post(`/v1/payments/advances/${id}/settle`, data);
}

// ─── 5. VENDORS & KYC ────────────────────────────────────────────────────────

/**
 * Fetch verified vendor directory.
 * @param {object} [params]
 * @returns {Promise<{total: number, items: Array, page: number, limit: number}>}
 */
export async function getVendors(params = {}) {
  const query = new URLSearchParams();
  if (params.page) query.append('page', params.page);
  if (params.limit) query.append('limit', params.limit);
  if (params.category) query.append('category', params.category);
  if (params.kyc_status) query.append('kyc_status', params.kyc_status);
  if (params.search) query.append('search', params.search);

  const qs = query.toString();
  return await api.get(`/v1/payments/vendors${qs ? `?${qs}` : ''}`);
}

/**
 * Fetch single vendor with KYC and masked bank account.
 * @param {number|string} id
 * @returns {Promise<object>}
 */
export async function getVendorById(id) {
  return await api.get(`/v1/payments/vendors/${id}`);
}

/**
 * Register a new vendor in the directory.
 * @param {object} data
 * @returns {Promise<object>}
 */
export async function createVendor(data) {
  return await api.post('/v1/payments/vendors', data);
}

/**
 * Update vendor profile or bank information.
 * @param {number|string} id
 * @param {object} data
 * @returns {Promise<object>}
 */
export async function updateVendor(id, data) {
  return await api.put(`/v1/payments/vendors/${id}`, data);
}

/**
 * Verify or reject vendor KYC documents.
 * @param {number|string} id
 * @param {object} data - { status: 'VERIFIED' | 'REJECTED', rejection_reason, notes }
 * @returns {Promise<object>}
 */
export async function verifyVendorKyc(id, data) {
  return await api.post(`/v1/payments/vendors/${id}/verify`, data);
}

// ─── 6. RECONCILIATION ───────────────────────────────────────────────────────

/**
 * Fetch reconciliation records and matched statuses.
 * @param {object} [params]
 * @returns {Promise<Array>}
 */
export async function getReconciliationRecords(params = {}) {
  const query = new URLSearchParams();
  if (params.batch_id) query.append('batch_id', params.batch_id);
  if (params.match_status) query.append('match_status', params.match_status);

  const qs = query.toString();
  return await api.get(`/v1/payments/reconciliation${qs ? `?${qs}` : ''}`);
}

/**
 * Import bank statement entries for auto-reconciliation.
 * @param {object} data - { batch_id?: string, records: Array }
 * @returns {Promise<object>}
 */
export async function importReconciliationRecords(data) {
  return await api.post('/v1/payments/reconciliation/import', data);
}

// ─── 7. BACKWARD COMPATIBILITY ───────────────────────────────────────────────

/**
 * Backward compatible helper for existing callers of getPayments.
 */
export async function getPayments(params = {}) {
  try {
    const res = await getTransactions(params);
    return res.items || [];
  } catch {
    return [];
  }
}

/**
 * Backward compatible helper for existing callers of recordPayout.
 */
export async function recordPayout(data) {
  return await createTransaction({
    transaction_type: data.type || 'VENDOR_SETTLEMENT',
    recipient_type: data.recipient_type || 'VENDOR',
    recipient_name: data.recipient_name,
    gross_amount: Number(data.amount),
    payment_method: data.method || 'UPI',
    remarks: data.description || data.notes
  });
}

/**
 * Backward compatible helper for existing callers of settlePayout.
 */
export async function settlePayout(payoutId) {
  const cleanId = String(payoutId).replace(/^PAY-/, '');
  return await approvePayoutRequest(cleanId);
}
