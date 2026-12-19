import { ApiError } from './client';

function normalizePlan(rawPlan) {
  if (!rawPlan || typeof rawPlan !== 'object' || Array.isArray(rawPlan)) {
    return null;
  }
  const planCode = typeof rawPlan.plan_code === 'string' ? rawPlan.plan_code.trim().toUpperCase() : '';
  const name = typeof rawPlan.name === 'string' ? rawPlan.name.trim() : '';
  const pricePerVehicle = Number(rawPlan.price_per_vehicle);

  if (!planCode || !name || !Number.isFinite(pricePerVehicle) || pricePerVehicle < 0) {
    return null;
  }

  const rawHighlights = Array.isArray(rawPlan.feature_highlights)
    ? rawPlan.feature_highlights
    : Array.isArray(rawPlan.features)
      ? rawPlan.features
      : [];
  const rawEntitlements = Array.isArray(rawPlan.feature_entitlements)
    ? rawPlan.feature_entitlements
    : [];

  return {
    id: rawPlan.id ?? planCode,
    plan_code: planCode,
    name,
    tagline: typeof rawPlan.tagline === 'string' ? rawPlan.tagline : '',
    badge: typeof rawPlan.badge === 'string' && rawPlan.badge.trim() ? rawPlan.badge.trim() : null,
    price_per_vehicle: pricePerVehicle,
    currency: typeof rawPlan.currency === 'string' && rawPlan.currency.trim() ? rawPlan.currency.trim() : 'INR',
    gst_percent: Number.isFinite(Number(rawPlan.gst_percent)) ? Number(rawPlan.gst_percent) : 18,
    recommended_min_vehicles:
      Number.isFinite(Number(rawPlan.recommended_min_vehicles)) && Number(rawPlan.recommended_min_vehicles) >= 1
        ? Number(rawPlan.recommended_min_vehicles)
        : 1,
    recommended_max_vehicles:
      rawPlan.recommended_max_vehicles != null && Number.isFinite(Number(rawPlan.recommended_max_vehicles))
        ? Number(rawPlan.recommended_max_vehicles)
        : null,
    feature_entitlements: rawEntitlements
      .filter((item) => typeof item === 'string' && item.trim())
      .map((item) => item.trim()),
    feature_highlights: rawHighlights
      .filter((item) => typeof item === 'string' && item.trim())
      .map((item) => item.trim()),
    display_order: Number.isFinite(Number(rawPlan.display_order)) ? Number(rawPlan.display_order) : 99,
    is_public: rawPlan.is_public !== false,
    is_active: rawPlan.is_active !== false,
  };
}

function normalizeComparisonRow(rawRow, plans, featureCatalog) {
  if (!rawRow || typeof rawRow !== 'object' || Array.isArray(rawRow)) {
    return null;
  }
  const code = String(rawRow.feature_code || rawRow.code || '').trim();
  const meta =
    code && featureCatalog[code] && typeof featureCatalog[code] === 'object'
      ? featureCatalog[code]
      : null;
  const label = String(rawRow.label || meta?.label || code).trim();
  if (!code && !label) {
    return null;
  }

  const availability = {};
  if (rawRow.availability && typeof rawRow.availability === 'object' && !Array.isArray(rawRow.availability)) {
    for (const [key, val] of Object.entries(rawRow.availability)) {
      availability[String(key).trim().toUpperCase()] = Boolean(val);
    }
  }

  for (const plan of plans) {
    const planCode = plan.plan_code;
    if (planCode in availability) continue;
    const lowerCode = planCode.toLowerCase();
    if (lowerCode in rawRow) {
      availability[planCode] = Boolean(rawRow[lowerCode]);
    } else if (planCode in rawRow) {
      availability[planCode] = Boolean(rawRow[planCode]);
    } else {
      availability[planCode] = plan.feature_entitlements.includes(code);
    }
  }

  const description =
    typeof rawRow.description === 'string' && rawRow.description.trim()
      ? rawRow.description.trim()
      : typeof meta?.description === 'string' && meta.description.trim()
        ? meta.description.trim()
        : '';

  return {
    code: code || label,
    label,
    description,
    availability,
  };
}

export function normalizeSubscriptionCatalog(raw) {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw) || !Array.isArray(raw.plans)) {
    throw new ApiError('Subscription plans catalog payload is invalid.', {
      status: 502,
      data: raw,
    });
  }

  const plans = raw.plans.map(normalizePlan).filter(Boolean);
  if (raw.plans.length > 0 && plans.length === 0) {
    throw new ApiError('Subscription plans catalog contained no valid plan entries.', {
      status: 502,
      data: raw,
    });
  }

  const featureCatalog =
    raw.feature_catalog && typeof raw.feature_catalog === 'object' && !Array.isArray(raw.feature_catalog)
      ? raw.feature_catalog
      : {};

  const rawSections = Array.isArray(raw.comparison_sections) ? raw.comparison_sections : [];
  const comparisonSections = rawSections
    .map((sec) => {
      if (!sec || typeof sec !== 'object' || Array.isArray(sec)) return null;
      const category = String(sec.section || sec.category || '').trim() || 'Capabilities';
      const sourceRows = Array.isArray(sec.rows)
        ? sec.rows
        : Array.isArray(sec.features)
          ? sec.features
          : [];
      const features = sourceRows
        .map((row) => normalizeComparisonRow(row, plans, featureCatalog))
        .filter(Boolean);
      return features.length > 0 ? { category, features } : null;
    })
    .filter(Boolean);

  return {
    plans,
    comparison_sections: comparisonSections,
    feature_catalog: featureCatalog,
  };
}
