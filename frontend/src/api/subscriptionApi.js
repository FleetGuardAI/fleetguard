/**
 * the vahan Subscription Catalog, Request Submission & Entitlements API
 */

import api, { API_BASE, ApiError } from './client';
import { normalizeSubscriptionCatalog } from './subscriptionCatalogNormalizer';

async function publicFetch(path, options = {}) {
  const timeoutMs = options.timeoutMs ?? 20000;
  const controller = new AbortController();
  const externalSignal = options.signal;

  const onExternalAbort = () => controller.abort();
  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort();
    } else {
      externalSignal.addEventListener('abort', onExternalAbort, { once: true });
    }
  }

  const timer = setTimeout(() => controller.abort(), timeoutMs);
  let response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...options,
      signal: controller.signal,
      headers: {
        'Content-Type': 'application/json',
        ...(options.headers || {}),
      },
    });
  } catch (err) {
    if (err?.name === 'AbortError' && !externalSignal?.aborted) {
      throw new ApiError('Request timed out while loading plans. Please try again.', {
        status: 408,
        isNetworkError: true,
      });
    }
    throw err;
  } finally {
    clearTimeout(timer);
    if (externalSignal) {
      externalSignal.removeEventListener('abort', onExternalAbort);
    }
  }

  if (!response.ok) {
    const errorData = await response.json().catch(() => ({ detail: response.statusText }));
    let message = 'Request failed. Please try again.';
    if (typeof errorData?.detail === 'string') {
      message = errorData.detail;
    } else if (Array.isArray(errorData?.detail)) {
      message = errorData.detail
        .map((item) => item?.msg || item?.message || String(item))
        .join('; ');
    } else if (errorData?.detail?.message) {
      message = errorData.detail.message;
    } else if (errorData?.message) {
      message = errorData.message;
    }
    throw new ApiError(message, {
      status: response.status,
      statusText: response.statusText,
      data: errorData,
      detail: errorData?.detail,
    });
  }

  return response.json();
}

export async function getSubscriptionPlans(options = {}) {
  const data = await publicFetch('/v1/subscriptions/plans', { method: 'GET', ...options });
  return normalizeSubscriptionCatalog(data);
}

export async function estimateSubscriptionPricing(planCode, vehicleCount) {
  const data = await publicFetch('/v1/subscriptions/estimate', {
    method: 'POST',
    body: JSON.stringify({
      plan_code: planCode,
      vehicle_count: Number(vehicleCount),
    }),
  });
  if (!data || typeof data !== 'object' || Array.isArray(data)) {
    throw new ApiError('Invalid pricing estimate received from server.', { status: 502, data });
  }
  return data;
}

export async function submitSubscriptionRequest(payload) {
  const data = await publicFetch('/v1/subscriptions/requests', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  if (!data || typeof data !== 'object' || Array.isArray(data)) {
    throw new ApiError('Invalid submission response received from server.', { status: 502, data });
  }
  return data;
}

export function getMySubscription() {
  return api.get('/v1/subscriptions/me');
}
