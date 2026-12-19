import React from 'react';
import { fireEvent, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { renderWithMemoryRouter } from '../utils/test-utils';
import Plans from './Plans';
import * as subscriptionApi from '@/api/subscriptionApi';

vi.mock('@/api/subscriptionApi', () => ({
  getSubscriptionPlans: vi.fn(),
  estimateSubscriptionPricing: vi.fn(),
  submitSubscriptionRequest: vi.fn(),
  getMySubscription: vi.fn().mockResolvedValue(null),
}));

const MOCK_CATALOG = {
  plans: [
    {
      id: 1,
      plan_code: 'STARTER',
      name: 'Starter',
      tagline: 'For small fleet operators',
      badge: null,
      price_per_vehicle: 299,
      currency: 'INR',
      gst_percent: 18,
      recommended_min_vehicles: 1,
      recommended_max_vehicles: 15,
      feature_entitlements: ['owner_dashboard', 'fleet_management', 'trip_management', 'basic_reports'],
      feature_highlights: ['Owner dashboard', 'Digital document management'],
      display_order: 1,
      is_public: true,
      is_active: true,
    },
    {
      id: 2,
      plan_code: 'GROWTH',
      name: 'Growth',
      tagline: 'For growing fleets',
      badge: 'Most Popular',
      price_per_vehicle: 599,
      currency: 'INR',
      gst_percent: 18,
      recommended_min_vehicles: 10,
      recommended_max_vehicles: 50,
      feature_entitlements: ['owner_dashboard', 'fleet_management', 'gps_tracking', 'maintenance_management'],
      feature_highlights: ['Live GPS tracking', 'Maintenance management'],
      display_order: 2,
      is_public: true,
      is_active: true,
    },
    {
      id: 3,
      plan_code: 'PRO',
      name: 'Pro',
      tagline: 'Enterprise fleet intelligence',
      badge: null,
      price_per_vehicle: 899,
      currency: 'INR',
      gst_percent: 18,
      recommended_min_vehicles: 25,
      recommended_max_vehicles: null,
      feature_entitlements: ['owner_dashboard', 'fleet_management', 'gps_tracking', 'operational_intelligence'],
      feature_highlights: ['Custom report views', 'Priority support'],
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
          label: 'Owner Dashboard & Alerts',
          starter: true,
          growth: true,
          pro: true,
        },
        {
          feature_code: 'gps_tracking',
          label: 'Live GPS Tracking & Monitoring',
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
      min_plan: 'STARTER',
      description: 'Operational overview KPIs',
    },
    gps_tracking: {
      code: 'gps_tracking',
      label: 'Live GPS Tracking & Monitoring',
      min_plan: 'GROWTH',
      description: 'Real-time vehicle tracking',
    },
  },
};

describe('Plans & Multi-Step Subscription Request Flow', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    subscriptionApi.getSubscriptionPlans.mockResolvedValue(MOCK_CATALOG);
    subscriptionApi.estimateSubscriptionPricing.mockImplementation(async (code, qty) => {
      const unit = code === 'PRO' ? 899 : code === 'GROWTH' ? 599 : 299;
      const subtotal = unit * qty;
      const gst = Math.round(subtotal * 0.18 * 100) / 100;
      return {
        plan_code: code,
        plan_name: code,
        price_per_vehicle: unit,
        vehicle_count: qty,
        monthly_subtotal: subtotal,
        gst_percent: 18,
        gst_amount: gst,
        total_with_gst: subtotal + gst,
        currency: 'INR',
      };
    });
  });

  it('renders centralized plans with Most Popular Growth and zero WhatsApp copy', async () => {
    renderWithMemoryRouter(<Plans />, { initialEntries: ['/plans'] });

    await waitFor(() => {
      expect(screen.getByText('Choose the right plan for your fleet')).toBeInTheDocument();
    });

    expect(
      screen.getByText('Everything you need to manage, monitor and grow your fleet.')
    ).toBeInTheDocument();

    const logo = screen.getByRole('img', { name: 'The Vahan' });
    expect(logo).toHaveAttribute('src', '/assets/the_vahan_logo.png');
    expect(logo).toHaveAttribute('alt', 'The Vahan');
    expect(logo.className).toContain('object-contain');
    expect(logo.className).toContain('h-auto');
    expect(logo.className).toContain('w-[160px]');
    expect(logo.className).toContain('sm:w-[196px]');

    expect(screen.getByText('₹299')).toBeInTheDocument();
    expect(screen.getByText('₹599')).toBeInTheDocument();
    expect(screen.getByText('₹899')).toBeInTheDocument();
    expect(screen.getByText('Most Popular')).toBeInTheDocument();
    expect(screen.getByText('Core Fleet & Dispatch')).toBeInTheDocument();
    expect(screen.getByText('Owner Dashboard & Alerts')).toBeInTheDocument();
    expect(screen.getByText('Live GPS Tracking & Monitoring')).toBeInTheDocument();
    expect(document.body.textContent.toLowerCase()).not.toContain('whatsapp');
  });

  it('completes 4-step plan selection and submits subscription request', async () => {
    subscriptionApi.submitSubscriptionRequest.mockResolvedValue({
      request_id: 'REQ-20261219-TEST01',
      company_name: 'Horizon Transport',
      contact_person_name: 'Vikram Singh',
      plan_name: 'Growth',
      requested_vehicle_quantity: 20,
      estimated_monthly_amount: 11980,
      request_status: 'PENDING',
    });

    renderWithMemoryRouter(<Plans />, { initialEntries: ['/plans'] });

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Select Growth/i })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Select Growth/i }));
    expect(screen.getByText(/Confirm Your Growth Plan/i)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/Requested Vehicle Quantity/i), { target: { value: '20' } });
    fireEvent.click(screen.getByRole('button', { name: /Continue to Company Details/i }));

    fireEvent.change(screen.getByLabelText(/Company \/ Business Name/i), { target: { value: 'Horizon Transport' } });
    fireEvent.change(screen.getByLabelText(/Contact Person Name/i), { target: { value: 'Vikram Singh' } });
    fireEvent.change(screen.getByLabelText(/Business Email Address/i), { target: { value: 'vikram@horizon.in' } });
    fireEvent.change(screen.getByLabelText(/Mobile Number/i), { target: { value: '9876543210' } });
    fireEvent.change(screen.getByLabelText(/City/i), { target: { value: 'Jaipur' } });
    fireEvent.change(screen.getByLabelText(/State/i), { target: { value: 'Rajasthan' } });

    fireEvent.click(screen.getByRole('button', { name: /Review Pricing/i }));

    await waitFor(() => {
      expect(screen.getByText(/₹11,980\/month/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Submit Subscription Request/i }));

    await waitFor(() => {
      expect(subscriptionApi.submitSubscriptionRequest).toHaveBeenCalledWith(
        expect.objectContaining({
          plan_code: 'GROWTH',
          company_name: 'Horizon Transport',
          requested_vehicle_quantity: 20,
        })
      );
      expect(screen.getByText('Subscription Request Submitted')).toBeInTheDocument();
      expect(screen.getByText('REQ-20261219-TEST01')).toBeInTheDocument();
    });
  });

  it('shows skeleton cards while loading, handles empty plans, and hides raw 404 Not Found error with Retry', async () => {
    let resolvePending;
    subscriptionApi.getSubscriptionPlans.mockImplementationOnce(
      () => new Promise((resolve) => { resolvePending = resolve; })
    );

    renderWithMemoryRouter(<Plans />, { initialEntries: ['/plans'] });
    expect(screen.getByTestId('plans-loading-skeleton')).toBeInTheDocument();

    resolvePending({ plans: [], comparison_sections: [], feature_catalog: {} });
    await waitFor(() => {
      expect(screen.getByText('No Active Subscription Plans')).toBeInTheDocument();
    });

    const err404 = Object.assign(new Error('Not Found'), { status: 404 });
    subscriptionApi.getSubscriptionPlans.mockRejectedValueOnce(err404);
    fireEvent.click(screen.getByRole('button', { name: /Refresh Plans/i }));

    await waitFor(() => {
      expect(screen.getByText('Plans Temporarily Unavailable')).toBeInTheDocument();
    });
    expect(screen.queryByText(/^Not Found$/i)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Retry Loading Plans/i })).toBeInTheDocument();
  });

  it('does not call /auth/me or /auth/refresh when an unauthenticated visitor opens /plans', async () => {
    localStorage.clear();
    sessionStorage.clear();
    window.history.pushState({}, 'Plans', '/plans');
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue({
      ok: true,
      status: 200,
      headers: { get: () => null },
      json: async () => MOCK_CATALOG,
    });

    renderWithMemoryRouter(<Plans />, { initialEntries: ['/plans'] });
    await waitFor(() => {
      expect(screen.getByText('Choose the right plan for your fleet')).toBeInTheDocument();
    });

    const authCalls = fetchSpy.mock.calls.filter(([url]) =>
      String(url).includes('/auth/me') || String(url).includes('/auth/refresh')
    );
    expect(authCalls).toHaveLength(0);
    fetchSpy.mockRestore();
    window.history.pushState({}, '', '/');
  });

  it('handles partial catalog data under StrictMode without crashing when optional arrays are missing or null', async () => {
    subscriptionApi.getSubscriptionPlans.mockResolvedValue({
      plans: [
        {
          id: 1,
          plan_code: 'STARTER',
          name: 'Starter',
          price_per_vehicle: 299,
          feature_highlights: null,
          feature_entitlements: undefined,
        },
        {
          id: 2,
          plan_code: 'GROWTH',
          name: 'Growth',
          badge: 'Most Popular',
          price_per_vehicle: 599,
        },
      ],
      comparison_sections: null,
      feature_catalog: null,
    });

    renderWithMemoryRouter(
      <React.StrictMode>
        <Plans />
      </React.StrictMode>,
      { initialEntries: ['/plans'] }
    );

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Starter' })).toBeInTheDocument();
      expect(screen.getByRole('heading', { name: 'Growth' })).toBeInTheDocument();
    });
    expect(screen.queryByText('Complete Plan Comparison')).not.toBeInTheDocument();
  });

  it('handles malformed catalog responses cleanly and recovers on Retry without white screen', async () => {
    subscriptionApi.getSubscriptionPlans.mockResolvedValueOnce({ plans: null });

    renderWithMemoryRouter(<Plans />, { initialEntries: ['/plans'] });

    await waitFor(() => {
      expect(screen.getByText('Plans Temporarily Unavailable')).toBeInTheDocument();
    });

    subscriptionApi.getSubscriptionPlans.mockResolvedValueOnce(MOCK_CATALOG);
    fireEvent.click(screen.getByRole('button', { name: /Retry Loading Plans/i }));

    await waitFor(() => {
      expect(screen.getByText('₹599')).toBeInTheDocument();
      expect(screen.getByText('Core Fleet & Dispatch')).toBeInTheDocument();
    });
  });

  it('navigates from Login Explore Plans link and renders plans without crashing', async () => {
    const LoginModule = await import('./Login');
    const Login = LoginModule.default;
    const { Routes, Route } = await import('react-router-dom');

    renderWithMemoryRouter(
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="/plans" element={<Plans />} />
      </Routes>,
      { initialEntries: ['/login'] }
    );

    const exploreLink = screen.getByRole('link', { name: /Explore Plans/i });
    expect(exploreLink).toHaveAttribute('href', '/plans');
    fireEvent.click(exploreLink);

    await waitFor(() => {
      expect(screen.getByText('Choose the right plan for your fleet')).toBeInTheDocument();
      expect(screen.getByText('₹299')).toBeInTheDocument();
      expect(screen.getByText('₹599')).toBeInTheDocument();
      expect(screen.getByText('₹899')).toBeInTheDocument();
      expect(screen.getByText('Core Fleet & Dispatch')).toBeInTheDocument();
    });
  });
});
