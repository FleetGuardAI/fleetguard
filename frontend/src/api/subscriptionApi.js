/**
 * the vahan Subscription Catalog, Request Submission & Entitlements API
 */

import api, { API_BASE, ApiError } from './client';

async function publicFetch(path, options = {}) {
  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...(options.headers || {}),
    },
  });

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

export function getSubscriptionPlans() {
  return publicFetch('/v1/subscriptions/plans', { method: 'GET' });
}

export function estimateSubscriptionPricing(planCode, vehicleCount) {
  return publicFetch('/v1/subscriptions/estimate', {
    method: 'POST',
    body: JSON.stringify({
      plan_code: planCode,
      vehicle_count: Number(vehicleCount),
    }),
  });
}

export function submitSubscriptionRequest(payload) {
  return publicFetch('/v1/subscriptions/requests', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function getMySubscription() {
  return api.get('/v1/subscriptions/me');
}
