import api from './client';

/**
 * Fetch documents from the backend Document API with optional filters.
 *
 * @param {object} params
 * @param {string} [params.storage_status]
 * @param {string} [params.target_type]
 * @param {string|number} [params.target_id]
 * @param {number} [params.limit=1000]
 * @param {string} [params.search]
 * @returns {Promise<Array>}
 */
export async function getDocuments(params = {}) {
  const listParams = {
    limit: params.limit || 1000,
  };
  if (params.storage_status) listParams.storage_status = params.storage_status;
  if (params.target_type) listParams.target_type = params.target_type;
  if (params.target_id) listParams.target_id = params.target_id;

  const documents = await api.documents.list(listParams) || [];

  if (params.search) {
    const q = params.search.toLowerCase();
    return documents.filter(d =>
      (d.original_filename && d.original_filename.toLowerCase().includes(q)) ||
      (d.name && d.name.toLowerCase().includes(q)) ||
      (d.category && d.category.toLowerCase().includes(q)) ||
      (d.storage_status && d.storage_status.toLowerCase().includes(q))
    );
  }

  return documents;
}

/**
 * Fetch dynamic document categories by entity type (vehicle, driver, permit_entity).
 *
 * @param {string} [entityType]
 * @returns {Promise<object>}
 */
export async function getDocumentCategories(entityType) {
  const query = entityType ? `?entity_type=${encodeURIComponent(entityType)}` : '';
  return await api.get(`/v1/documents/categories${query}`);
}

/**
 * Fetch all corporate/branch entities for permits and licenses.
 *
 * @returns {Promise<Array>}
 */
export async function getPermitEntities() {
  return await api.get('/v1/documents/permit-entities');
}

/**
 * Create a new permit & license entity (Branch, Transport Office, Business Unit, etc.).
 *
 * @param {object} payload
 * @returns {Promise<object>}
 */
export async function createPermitEntity(payload) {
  return await api.post('/v1/documents/permit-entities', payload);
}

/**
 * Update an existing permit entity.
 *
 * @param {number|string} id
 * @param {object} payload
 * @returns {Promise<object>}
 */
export async function updatePermitEntity(id, payload) {
  return await api.put(`/v1/documents/permit-entities/${id}`, payload);
}

/**
 * Delete or archive a permit entity.
 *
 * @param {number|string} id
 * @returns {Promise<object>}
 */
export async function deletePermitEntity(id) {
  return await api.delete(`/v1/documents/permit-entities/${id}`);
}

/**
 * Verify or reject a document (Company Admin or Super Admin).
 *
 * @param {string} documentId
 * @param {string} status - 'APPROVED' or 'REJECTED'
 * @param {string} [rejectionReason] - Required when rejecting
 * @returns {Promise<object>}
 */
export async function verifyDocument(documentId, status, rejectionReason = null) {
  return await api.post(`/v1/documents/${documentId}/verify`, {
    status,
    rejection_reason: rejectionReason,
  });
}

/**
 * Upload a document via the backend Document API with progress support.
 *
 * @param {File} file - The file to upload
 * @param {object} metadata - Document metadata (name, category, expiry_date, target_id, target_type)
 * @returns {Promise<object>}
 */
export async function uploadDocument(file, metadata = {}) {
  const formData = new FormData();
  formData.append('file', file);
  
  if (metadata.name) formData.append('name', metadata.name);
  if (metadata.category) formData.append('category', metadata.category);
  if (metadata.expiry_date) formData.append('expiry_date', metadata.expiry_date);
  if (metadata.document_number) formData.append('document_number', metadata.document_number);
  if (metadata.issue_date) formData.append('issue_date', metadata.issue_date);
  if (metadata.issuing_authority) formData.append('issuing_authority', metadata.issuing_authority);
  if (metadata.is_non_expiring) formData.append('is_non_expiring', 'true');
  if (metadata.non_expiring_justification) formData.append('non_expiring_justification', metadata.non_expiring_justification);
  if (metadata.document_metadata) {
    formData.append('metadata', JSON.stringify(metadata.document_metadata));
  }
  if (metadata.target_id) formData.append('target_id', String(metadata.target_id));
  if (metadata.target_type) formData.append('target_type', metadata.target_type.toUpperCase());
  
  const rawApiUrl = (import.meta.env.VITE_API_URL || '/api').trim();
  const trimmedBase = rawApiUrl.replace(/\/+$/, '');
  const API_BASE = (trimmedBase && !trimmedBase.endsWith('/api'))
    ? `${trimmedBase}/api`
    : (trimmedBase || '/api');

  const localToken = localStorage.getItem('fleetguard_token');
  const sessionToken = sessionStorage.getItem('fleetguard_token');
  const token = localToken || sessionToken;
  const tokenType = localToken
    ? localStorage.getItem('fleetguard_token_type') || 'bearer'
    : sessionStorage.getItem('fleetguard_token_type') || 'bearer';
  
  const headers = {};
  if (token) {
    headers['Authorization'] = `${tokenType} ${token}`;
  }

  const response = await fetch(`${API_BASE}/v1/documents`, {
    method: 'POST',
    headers,
    body: formData,
  });

  if (!response.ok) {
    let errorMsg = `Upload failed with status ${response.status}`;
    try {
      const errorData = await response.json();
      errorMsg = errorData.detail || errorData.message || errorMsg;
    } catch {
      // ignore
    }
    throw new Error(errorMsg);
  }

  return await response.json();
}

/**
 * Get a document by ID.
 *
 * @param {string} documentId
 * @returns {Promise<object>}
 */
export async function getDocumentById(documentId) {
  return await api.documents.get(documentId);
}

/**
 * Delete a document by ID.
 *
 * @param {string} documentId
 * @returns {Promise<void>}
 */
export async function deleteDocument(documentId) {
  return await api.delete(`/v1/documents/${documentId}`);
}

export async function updateDocumentMetadata(documentId, payload) {
  return await api.documents.update(documentId, payload);
}

export async function getExpirySummary() {
  return await api.documents.expirySummary();
}

export async function getExpiryConfig() {
  return await api.documents.expiryConfig();
}

export async function updateExpiryConfig(payload) {
  return await api.documents.updateExpiryConfig(payload);
}

export async function triggerExpirySweep() {
  return await api.documents.sweepExpiry();
}
