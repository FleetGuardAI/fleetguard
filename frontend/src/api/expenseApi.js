import api from './client';

/**
 * Normalizes backend Expense Domain model to standard frontend structure.
 * Robust to casing variations and nulls.
 * 
 * @param {object} expense - ExpenseResponse from backend
 * @returns {object}
 */
export function normalizeExpense(expense) {
  if (!expense) return null;

  const rawCat = expense.category ? expense.category.toUpperCase() : 'MISCELLANEOUS';
  const rawStatus = expense.status ? expense.status.toUpperCase() : 'SUBMITTED';
  const rawPayStatus = expense.payment_status ? expense.payment_status.toUpperCase() : 'UNPAID';
  const rawVerifyStatus = expense.verification_status ? expense.verification_status.toUpperCase() : 'UNVERIFIED';

  const plate = expense.vehicle_plate || (expense.vehicle_id ? `Vehicle #${expense.vehicle_id}` : 'Unassigned');
  const driver = expense.driver_name || (expense.driver_id ? `Driver #${expense.driver_id}` : 'Unassigned');

  return {
    id: expense.id,
    business_id: expense.business_id || `EXP-${expense.id}`,
    company_id: expense.company_id,
    vehicle_id: expense.vehicle_id || null,
    driver_id: expense.driver_id || null,
    trip_id: expense.trip_id || null,
    maintenance_id: expense.maintenance_id || null,

    // Presentation values
    truck_plate: plate,
    vehicle_plate: plate,
    driver_name: driver,
    vendor: expense.vendor_name || null,
    vendor_name: expense.vendor_name || null,

    // Core categorization & amounts
    category: rawCat,
    title: expense.title || expense.description || `${rawCat} Claim`,
    description: expense.description || '',
    amount: Number(expense.amount || 0),
    approved_amount: expense.approved_amount !== null && expense.approved_amount !== undefined
      ? Number(expense.approved_amount)
      : Number(expense.amount || 0),
    currency: expense.currency || 'INR',

    // Workflow & lifecycle statuses
    status: rawStatus,
    payment_status: rawPayStatus,
    verification_status: rawVerifyStatus,

    // Dates
    date: expense.expense_date || expense.created_at || null,
    expense_date: expense.expense_date || expense.created_at || null,
    created_at: expense.created_at || null,
    updated_at: expense.updated_at || null,
    paid_at: expense.paid_at || null,

    // Receipts & references
    receipt_reference: expense.receipt_reference || null,
    receipt_url: expense.receipt_url || expense.receipt_reference || null,
    receiptUrl: expense.receipt_url || expense.receipt_reference || null,

    // Reviewer & Payment audit trail
    submitted_by: expense.submitted_by || null,
    reviewed_by: expense.reviewed_by || null,
    reviewed_at: expense.reviewed_at || null,
    reviewer_notes: expense.reviewer_notes || expense.rejection_reason || null,
    rejection_reason: expense.rejection_reason || expense.reviewer_notes || null,
    payment_reference: expense.payment_reference || null,
    paid_by: expense.paid_by || null,

    // Metadata
    expense_metadata: expense.expense_metadata || {},
    ocr_data: expense.ocr_data || null,
  };
}

/**
 * Fetch all expenses from backend with filtering and search.
 * 
 * @param {object} params - { status, category, search, vehicle_id, driver_id, start_date, end_date, limit, offset }
 * @returns {Promise<Array>}
 */
export async function getExpenses(params = {}) {
  const queryParams = {};
  if (params.status && params.status !== 'all' && params.status !== 'ALL') {
    queryParams.status = params.status.toUpperCase();
  }
  if (params.category && params.category !== 'all' && params.category !== 'ALL') {
    queryParams.category = params.category.toUpperCase();
  }
  if (params.payment_status && params.payment_status !== 'all' && params.payment_status !== 'ALL') {
    queryParams.payment_status = params.payment_status.toUpperCase();
  }
  if (params.search) {
    queryParams.search = params.search;
  }
  if (params.vehicle_id) {
    queryParams.vehicle_id = params.vehicle_id;
  }
  if (params.driver_id) {
    queryParams.driver_id = params.driver_id;
  }
  if (params.start_date) {
    queryParams.start_date = params.start_date;
  }
  if (params.end_date) {
    queryParams.end_date = params.end_date;
  }
  if (params.limit) {
    queryParams.limit = params.limit;
  }
  if (params.offset !== undefined) {
    queryParams.offset = params.offset;
  }

  let raw = [];
  try {
    raw = await api.expenses.list(queryParams) || [];
  } catch (err) {
    console.warn('[expenseApi] Failed to fetch expenses from search endpoint:', err);
    // Fallback to legacy tickets if needed
    try {
      const tickets = await api.tickets.list(queryParams) || [];
      return tickets.map(t => ({
        id: t.id,
        business_id: `TCK-${t.id}`,
        category: (t.issue_type || 'MISCELLANEOUS').toUpperCase(),
        title: t.description || 'Expense Claim',
        amount: Number(t.amount || 0),
        status: (t.status || 'SUBMITTED').toUpperCase(),
        payment_status: 'UNPAID',
        verification_status: 'UNVERIFIED',
        date: t.created_at,
        truck_plate: t.truck_plate || (t.vehicle_id ? `Vehicle #${t.vehicle_id}` : 'Unassigned'),
        driver_name: t.driver_name || (t.driver_id ? `Driver #${t.driver_id}` : 'Unassigned'),
        receipt_url: t.receipt_url || null,
      }));
    } catch {
      return [];
    }
  }

  const normalized = Array.isArray(raw) ? raw.map(normalizeExpense) : [];

  // Client-side category matching safety check (case-insensitive)
  if (params.category && params.category !== 'all' && params.category !== 'ALL') {
    const targetCat = params.category.toUpperCase();
    return normalized.filter(e => e.category === targetCat);
  }

  return normalized;
}

/**
 * Get single expense details by ID.
 */
export async function getExpenseById(id) {
  const data = await api.expenses.get(id);
  return normalizeExpense(data);
}

/**
 * Get comprehensive expense analytics and KPI metrics.
 */
export async function getExpenseAnalytics(params = {}) {
  try {
    return await api.expenses.analytics(params);
  } catch (err) {
    console.warn('[expenseApi] Failed to fetch expense analytics:', err);
    return null;
  }
}

/**
 * Get available expense categories from backend.
 */
export async function getExpenseCategories() {
  try {
    return await api.expenses.categories();
  } catch {
    return ['FUEL', 'MAINTENANCE', 'TOLL', 'PARKING', 'FOOD', 'ACCOMMODATION', 'FINE', 'MISCELLANEOUS'];
  }
}

/**
 * Create a new expense claim.
 */
export async function createExpense(data) {
  const payload = {
    title: data.title || `${data.category || 'Expense'} Claim`,
    category: (data.category || 'MISCELLANEOUS').toUpperCase(),
    amount: Number(data.amount || 0),
    description: data.description || data.title || '',
    expense_date: data.expense_date || data.date || new Date().toISOString(),
    vehicle_id: data.vehicle_id ? Number(data.vehicle_id) : (data.truck_id ? Number(data.truck_id) : null),
    driver_id: data.driver_id ? Number(data.driver_id) : null,
    trip_id: data.trip_id ? Number(data.trip_id) : null,
    vendor_name: data.vendor_name || data.vendor || null,
    receipt_reference: data.receipt_reference || data.receipt_url || null,
    receipt_url: data.receipt_url || data.receipt_reference || null,
    expense_metadata: data.expense_metadata || {},
  };

  const response = await api.expenses.create(payload);
  return normalizeExpense(response);
}

/**
 * Update an existing expense claim.
 */
export async function updateExpense(id, data) {
  const response = await api.expenses.update(id, data);
  return normalizeExpense(response);
}

/**
 * Approve an expense claim with optional partial approved amount and reviewer notes.
 */
export async function approveExpense(id, approvedAmount = null, reviewerNotes = '') {
  const payload = {};
  if (approvedAmount !== null && approvedAmount !== undefined) {
    payload.approved_amount = Number(approvedAmount);
  }
  if (reviewerNotes && reviewerNotes.trim()) {
    payload.reviewer_notes = reviewerNotes.trim();
  }

  const response = await api.expenses.approve(id, payload);
  return normalizeExpense(response);
}

/**
 * Reject an expense claim with a mandatory reason.
 */
export async function rejectExpense(id, rejectionReason) {
  if (!rejectionReason || !rejectionReason.trim()) {
    throw new Error('A rejection reason is required to reject an expense claim.');
  }

  const payload = {
    rejection_reason: rejectionReason.trim(),
  };

  const response = await api.expenses.reject(id, payload);
  return normalizeExpense(response);
}

/**
 * Request correction from driver / submitter.
 */
export async function requestExpenseCorrection(id, correctionNotes) {
  if (!correctionNotes || !correctionNotes.trim()) {
    throw new Error('Correction notes are required to request changes from submitter.');
  }

  const payload = {
    correction_notes: correctionNotes.trim(),
  };

  const response = await api.expenses.requestCorrection(id, payload);
  return normalizeExpense(response);
}

/**
 * Record a payment for an approved expense claim.
 */
export async function recordExpensePayment(id, paymentData = {}) {
  const payload = {
    payment_reference: paymentData.payment_reference || `PAY-${Date.now()}`,
    payment_status: paymentData.payment_status || 'PAID',
    payment_method: paymentData.payment_method || 'BANK_TRANSFER',
    payment_notes: paymentData.payment_notes || '',
  };

  const response = await api.expenses.pay(id, payload);
  return normalizeExpense(response);
}

/**
 * Cancel an expense claim.
 */
export async function cancelExpense(id, cancellationReason = '') {
  const payload = {
    cancellation_reason: cancellationReason || 'Cancelled by user',
  };
  const response = await api.expenses.cancel(id, payload);
  return normalizeExpense(response);
}

/**
 * Get audit trail history for an expense.
 */
export async function getExpenseHistory(id) {
  return await api.expenses.history(id);
}

/**
 * Upload receipt image/document directly.
 */
export async function uploadExpenseReceipt(file) {
  const formData = new FormData();
  formData.append('file', file);
  return await api.expenses.uploadReceipt(formData);
}

/**
 * Upload receipt image for AI OCR analysis.
 */
export async function uploadExpenseReceiptOCR(file) {
  const formData = new FormData();
  formData.append('file', file);

  const localToken = localStorage.getItem('fleetguard_token');
  const sessionToken = sessionStorage.getItem('fleetguard_token');
  const token = localToken || sessionToken;
  const tokenType = localToken
    ? localStorage.getItem('fleetguard_token_type') || 'bearer'
    : sessionStorage.getItem('fleetguard_token_type') || 'bearer';

  const rawApiUrl = (import.meta.env.VITE_API_URL || '/api').trim();
  const trimmedBase = rawApiUrl.replace(/\/+$/, '');
  const API_BASE = (trimmedBase && !trimmedBase.endsWith('/api'))
    ? `${trimmedBase}/api`
    : (trimmedBase || '/api');

  const headers = {};
  if (token) {
    headers['Authorization'] = `${tokenType} ${token}`;
  }

  const response = await fetch(`${API_BASE}/v1/driver-app/expenses/ocr`, {
    method: 'POST',
    body: formData,
    headers,
  });

  if (!response.ok) {
    const errorText = await response.text();
    throw new Error(`Failed to process receipt: ${response.status} ${errorText}`);
  }

  return response.json();
}
