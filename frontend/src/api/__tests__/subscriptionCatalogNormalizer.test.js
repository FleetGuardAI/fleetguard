import { describe, expect, it } from 'vitest';
import { normalizeSubscriptionCatalog } from '../subscriptionCatalogNormalizer';

describe('normalizeSubscriptionCatalog', () => {
  it('normalizes live FastAPI /v1/subscriptions/plans comparison_sections rows schema', () => {
    const livePayload = {
      plans: [
        {
          id: 1,
          plan_code: 'STARTER',
          name: 'Starter',
          tagline: 'Small fleet tier',
          badge: null,
          price_per_vehicle: 299.0,
          currency: 'INR',
          gst_percent: 18.0,
          recommended_min_vehicles: 1,
          recommended_max_vehicles: 15,
          feature_entitlements: ['owner_dashboard'],
          feature_highlights: ['Owner web & mobile operational dashboard'],
          display_order: 1,
          is_public: true,
          is_active: true,
        },
        {
          id: 2,
          plan_code: 'GROWTH',
          name: 'Growth',
          tagline: 'Growing fleet tier',
          badge: 'Most Popular',
          price_per_vehicle: 599.0,
          currency: 'INR',
          gst_percent: 18.0,
          recommended_min_vehicles: 5,
          recommended_max_vehicles: 50,
          feature_entitlements: ['owner_dashboard', 'gps_tracking'],
          feature_highlights: ['Live GPS tracking'],
          display_order: 2,
          is_public: true,
          is_active: true,
        },
        {
          id: 3,
          plan_code: 'PRO',
          name: 'Pro',
          tagline: 'Enterprise tier',
          badge: 'Enterprise Intelligence',
          price_per_vehicle: 899.0,
          currency: 'INR',
          gst_percent: 18.0,
          recommended_min_vehicles: 15,
          recommended_max_vehicles: null,
          feature_entitlements: ['owner_dashboard', 'gps_tracking', 'operational_intelligence'],
          feature_highlights: ['Trip Intelligence engine'],
          display_order: 3,
          is_public: true,
          is_active: true,
        },
      ],
      comparison_sections: [
        {
          section: 'Core Fleet & Dispatch',
          rows: [
            {
              feature_code: 'owner_dashboard',
              label: 'Owner Dashboard & Operational Alerts',
              starter: true,
              growth: true,
              pro: true,
            },
          ],
        },
        {
          section: 'Tracking, Fuel & Fleet Health',
          rows: [
            {
              feature_code: 'gps_tracking',
              label: 'Live GPS Tracking & Vehicle Location Map',
              starter: false,
              growth: true,
              pro: true,
            },
          ],
        },
      ],
      feature_catalog: {
        owner_dashboard: {
          code: 'owner_dashboard',
          label: 'Owner Dashboard & Alerts',
          description: 'Operational overview and active trip KPIs.',
        },
      },
    };

    const normalized = normalizeSubscriptionCatalog(livePayload);
    expect(normalized.plans).toHaveLength(3);
    expect(normalized.comparison_sections).toHaveLength(2);
    expect(normalized.comparison_sections[0].category).toBe('Core Fleet & Dispatch');
    expect(normalized.comparison_sections[0].features[0]).toEqual({
      code: 'owner_dashboard',
      label: 'Owner Dashboard & Operational Alerts',
      description: 'Operational overview and active trip KPIs.',
      availability: { STARTER: true, GROWTH: true, PRO: true },
    });
    expect(normalized.comparison_sections[1].features[0].availability).toEqual({
      STARTER: false,
      GROWTH: true,
      PRO: true,
    });
  });

  it('rejects null or non-array plans payloads cleanly', () => {
    expect(() => normalizeSubscriptionCatalog(null)).toThrow(/invalid/i);
    expect(() => normalizeSubscriptionCatalog({})).toThrow(/invalid/i);
    expect(() => normalizeSubscriptionCatalog({ plans: 'bad' })).toThrow(/invalid/i);
  });
});
