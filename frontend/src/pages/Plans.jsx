import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  ArrowLeft,
  ArrowRight,
  Building2,
  Calculator,
  Check,
  CheckCircle2,
  ChevronRight,
  Mail,
  MapPin,
  Minus,
  Phone,
  ShieldCheck,
  Truck,
  User,
} from 'lucide-react';
import {
  estimateSubscriptionPricing,
  getSubscriptionPlans,
  submitSubscriptionRequest,
} from '@/api/subscriptionApi';
import { normalizeSubscriptionCatalog } from '@/api/subscriptionCatalogNormalizer';
import { ErrorBoundary } from '@/components/shared/ErrorBoundary';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';

function formatInr(value) {
  const num = Number(value || 0);
  return new Intl.NumberFormat('en-IN', {
    maximumFractionDigits: 2,
    minimumFractionDigits: num % 1 === 0 ? 0 : 2,
  }).format(num);
}

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

function formatCatalogError(err) {
  if (err?.isNetworkError) {
    return 'Unable to reach the subscription service right now. Please check your connection and try again.';
  }
  const status = err?.status;
  if (status === 404 || status === 401 || status === 403 || (status && status >= 500)) {
    return 'Subscription plans are temporarily unavailable. Please try again in a moment.';
  }
  const raw = String(err?.message || '').trim();
  if (!raw || /^not found$/i.test(raw) || /^internal server error$/i.test(raw)) {
    return 'Subscription plans are temporarily unavailable. Please try again in a moment.';
  }
  return raw;
}

function PlanSkeletonCards() {
  return (
    <div data-testid="plans-loading-skeleton" className="mt-11 grid grid-cols-1 gap-6 lg:grid-cols-3">
      {[0, 1, 2].map((idx) => (
        <div
          key={idx}
          className={`flex animate-pulse flex-col justify-between rounded-[8px] p-7 ${
            idx === 1
              ? 'border-2 border-[#1C1F22] bg-[#FFFFFF] shadow-v2-card'
              : 'border border-[#E5E2DA] bg-[#FFFFFF] shadow-v2-card'
          }`}
        >
          <div>
            <div className="flex items-center justify-between">
              <div className="h-6 w-28 rounded-[6px] bg-[#ECEAE4]" />
              <div className="h-5 w-20 rounded-[5px] bg-[#F5F4F0]" />
            </div>
            <div className="mt-3 h-4 w-full rounded bg-[#ECEAE4]" />
            <div className="mt-2 h-4 w-3/4 rounded bg-[#F5F4F0]" />
            <div className="mt-6 border-b border-[#ECEAE4] pb-5">
              <div className="h-9 w-36 rounded-[6px] bg-[#ECEAE4]" />
              <div className="mt-2 h-3 w-32 rounded bg-[#F5F4F0]" />
              <div className="mt-3 h-8 w-full rounded-[6px] bg-[#F5F4F0]" />
            </div>
            <div className="mt-5 space-y-3">
              {[0, 1, 2, 3, 4, 5].map((line) => (
                <div key={line} className="flex items-center gap-2.5">
                  <div className="h-4 w-4 shrink-0 rounded-[4px] bg-[#ECEAE4]" />
                  <div className="h-3.5 w-full rounded bg-[#F5F4F0]" />
                </div>
              ))}
            </div>
          </div>
          <div className="mt-7 h-10 w-full rounded-[8px] bg-[#ECEAE4]" />
        </div>
      ))}
    </div>
  );
}

const INITIAL_FORM = {
  company_name: '',
  contact_person_name: '',
  email: '',
  phone_number: '',
  city: '',
  state: '',
  country: 'India',
  requested_vehicle_quantity: 10,
  additional_requirements: '',
};

export default function Plans() {
  return (
    <PlansBoundaryWrapper>
      <PlansContent />
    </PlansBoundaryWrapper>
  );
}

function PlansBoundaryWrapper({ children }) {
  const [resetKey, setResetKey] = useState(0);
  return (
    <ErrorBoundary
      key={resetKey}
      onReset={() => setResetKey((k) => k + 1)}
      fallback={
        <div className="min-h-screen bg-[#F5F4F0] px-4 py-16 text-[#1C1F22] font-v2">
          <div className="mx-auto max-w-lg rounded-[8px] border border-[#E5E2DA] bg-[#FFFFFF] p-8 text-center shadow-v2-card">
            <img
              src="/assets/the_vahan_logo.png"
              alt="The Vahan"
              className="mx-auto mb-5 h-auto w-[160px] object-contain select-none"
            />
            <h1 className="text-xl font-semibold text-[#1C1F22]">Plans Temporarily Unavailable</h1>
            <p className="mt-2 text-sm text-[#525860]">
              Something went wrong while displaying the subscription plans. Please try again.
            </p>
            <div className="mt-6 flex flex-wrap items-center justify-center gap-3">
              <Button
                type="button"
                onClick={() => setResetKey((k) => k + 1)}
                className="rounded-[8px] bg-[#1C1F22] text-[#F5F4F0] hover:bg-[#2C3137]"
              >
                Retry Loading Plans
              </Button>
              <Link
                to="/login"
                className="inline-flex items-center rounded-[8px] border border-[#E2DFD7] bg-[#ECEAE4] px-4 py-2 text-sm font-medium text-[#1C1F22] hover:bg-[#E4E1D9]"
              >
                Back to Sign In
              </Link>
            </div>
          </div>
        </div>
      }
    >
      {children}
    </ErrorBoundary>
  );
}

function PlansContent() {
  const [searchParams] = useSearchParams();
  const [catalog, setCatalog] = useState(null);
  const [loadingCatalog, setLoadingCatalog] = useState(true);
  const [catalogError, setCatalogError] = useState('');

  const [previewTrucks, setPreviewTrucks] = useState(15);
  const [selectedPlanCode, setSelectedPlanCode] = useState('');
  const [wizardOpen, setWizardOpen] = useState(false);
  const [step, setStep] = useState(1);

  const [form, setForm] = useState(INITIAL_FORM);
  const [fieldErrors, setFieldErrors] = useState({});
  const [serverEstimate, setServerEstimate] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState('');
  const [submittedRequest, setSubmittedRequest] = useState(null);
  const catalogAbortRef = useRef(null);
  const catalogInFlightRef = useRef(false);

  const loadCatalog = useCallback(async ({ force = false } = {}) => {
    if (catalogInFlightRef.current && !force) return;
    if (catalogAbortRef.current) {
      catalogAbortRef.current.abort();
    }
    const controller = new AbortController();
    catalogAbortRef.current = controller;
    catalogInFlightRef.current = true;
    setLoadingCatalog(true);
    setCatalogError('');
    try {
      const rawData = await getSubscriptionPlans({ signal: controller.signal });
      if (controller.signal.aborted) return;
      const data = normalizeSubscriptionCatalog(rawData);
      setCatalog(data);
      const requestedCode = (searchParams.get('plan') || '').trim().toUpperCase();
      const matched = data.plans.find((p) => p.plan_code === requestedCode);
      if (matched) {
        setSelectedPlanCode(matched.plan_code);
        setForm((prev) => ({
          ...prev,
          requested_vehicle_quantity: Math.max(1, matched.recommended_min_vehicles || prev.requested_vehicle_quantity || 10),
        }));
        setWizardOpen(true);
        setStep(1);
      }
    } catch (err) {
      if (err?.name === 'AbortError' || controller.signal.aborted) return;
      if (import.meta.env.DEV) {
        console.error('[the vahan Plans] Failed to load subscription plans:', err);
      }
      setCatalog(null);
      setCatalogError(formatCatalogError(err));
    } finally {
      if (catalogAbortRef.current === controller) {
        catalogInFlightRef.current = false;
        setLoadingCatalog(false);
      }
    }
  }, [searchParams]);

  useEffect(() => {
    loadCatalog({ force: true });
    return () => {
      if (catalogAbortRef.current) {
        catalogAbortRef.current.abort();
      }
      catalogInFlightRef.current = false;
    };
  }, [loadCatalog]);

  const plans = catalog?.plans || [];
  const comparisonSections = catalog?.comparison_sections || [];
  const featureCatalog = catalog?.feature_catalog || {};

  const selectedPlan = useMemo(
    () => plans.find((p) => p.plan_code === selectedPlanCode) || plans[1] || plans[0] || null,
    [plans, selectedPlanCode]
  );

  const localEstimate = useMemo(() => {
    if (!selectedPlan) return null;
    const qty = Math.max(1, Number(form.requested_vehicle_quantity || 1));
    const unit = Number(selectedPlan.price_per_vehicle || 0);
    const gstPct = Number(selectedPlan.gst_percent ?? 18);
    const subtotal = Math.round(unit * qty * 100) / 100;
    const gstAmount = Math.round(subtotal * gstPct) / 100;
    return {
      price_per_vehicle: unit,
      vehicle_count: qty,
      monthly_subtotal: subtotal,
      gst_percent: gstPct,
      gst_amount: gstAmount,
      total_with_gst: Math.round((subtotal + gstAmount) * 100) / 100,
    };
  }, [selectedPlan, form.requested_vehicle_quantity]);

  useEffect(() => {
    if (!wizardOpen || !selectedPlan) return;
    const qty = parseInt(form.requested_vehicle_quantity, 10);
    if (!qty || qty < 1) return;
    let active = true;
    estimateSubscriptionPricing(selectedPlan.plan_code, qty)
      .then((res) => {
        if (active) setServerEstimate(res);
      })
      .catch(() => {
        if (active) setServerEstimate(null);
      });
    return () => {
      active = false;
    };
  }, [wizardOpen, selectedPlan, form.requested_vehicle_quantity]);

  const activeEstimate = serverEstimate || localEstimate;

  const handleSelectPlan = (plan) => {
    setSelectedPlanCode(plan.plan_code);
    setForm((prev) => ({
      ...prev,
      requested_vehicle_quantity: Math.max(1, plan.recommended_min_vehicles || prev.requested_vehicle_quantity || 10),
    }));
    setWizardOpen(true);
    setStep(1);
    setSubmitError('');
    setSubmittedRequest(null);
    setFieldErrors({});
  };

  const handleSwitchPlan = (code) => {
    setSelectedPlanCode(code);
    setSubmitError('');
  };

  const validateCompanyDetails = () => {
    const errs = {};
    if (!form.company_name.trim() || form.company_name.trim().length < 2) {
      errs.company_name = 'Enter your registered company or business name.';
    }
    if (!form.contact_person_name.trim() || form.contact_person_name.trim().length < 2) {
      errs.contact_person_name = 'Enter the primary contact person name.';
    }
    if (!EMAIL_RE.test(form.email.trim())) {
      errs.email = 'Enter a valid business email address.';
    }
    const digits = form.phone_number.replace(/\D/g, '');
    if (digits.length < 10 || digits.length > 15) {
      errs.phone_number = 'Enter a valid 10 to 15 digit mobile number.';
    }
    if (!form.city.trim() || form.city.trim().length < 2) {
      errs.city = 'City is required.';
    }
    if (!form.state.trim() || form.state.trim().length < 2) {
      errs.state = 'State is required.';
    }
    if (!form.country.trim() || form.country.trim().length < 2) {
      errs.country = 'Country is required.';
    }
    const qty = Number(form.requested_vehicle_quantity);
    if (!Number.isInteger(qty) || qty < 1 || qty > 50000) {
      errs.requested_vehicle_quantity = 'Enter a positive whole number of vehicles (1–50,000).';
    }
    setFieldErrors(errs);
    return Object.keys(errs).length === 0;
  };

  const handleNextToReview = (e) => {
    e.preventDefault();
    setSubmitError('');
    if (validateCompanyDetails()) {
      setStep(3);
    }
  };

  const handleSubmitRequest = async () => {
    if (submitting || !selectedPlan) return;
    if (!validateCompanyDetails()) {
      setStep(2);
      return;
    }
    setSubmitting(true);
    setSubmitError('');
    try {
      const created = await submitSubscriptionRequest({
        plan_code: selectedPlan.plan_code,
        company_name: form.company_name.trim(),
        contact_person_name: form.contact_person_name.trim(),
        email: form.email.trim().toLowerCase(),
        phone_number: form.phone_number.trim(),
        city: form.city.trim(),
        state: form.state.trim(),
        country: form.country.trim(),
        requested_vehicle_quantity: Number(form.requested_vehicle_quantity),
        additional_requirements: form.additional_requirements.trim() || null,
      });
      setSubmittedRequest(created);
      setStep(4);
    } catch (err) {
      setSubmitError(err?.message || 'Could not submit your request. Please verify details and retry.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#F5F4F0] text-[#1C1F22] font-v2 antialiased">
      {/* Matte Graphite Top Nav */}
      <header className="sticky top-0 z-30 h-16 border-b border-white/[0.08] bg-[#1C1F22]/95 backdrop-blur-sm">
        <div className="mx-auto flex h-full max-w-7xl items-center justify-between px-4 sm:px-6 lg:px-8">
          <div className="flex items-center gap-3">
            {wizardOpen ? (
              <button
                type="button"
                onClick={() => setWizardOpen(false)}
                className="inline-flex items-center gap-1.5 rounded-[8px] border border-white/[0.18] bg-transparent px-3 py-1.5 text-xs font-medium text-[#F5F4F0] transition hover:bg-white/[0.06]"
              >
                <ArrowLeft className="h-3.5 w-3.5" />
                Compare Plans
              </button>
            ) : (
              <Link
                to="/login"
                className="inline-flex items-center gap-1.5 text-xs font-medium text-[#F5F4F0]/80 transition hover:text-[#F5F4F0]"
              >
                <ArrowLeft className="h-3.5 w-3.5" />
                Back to Sign In
              </Link>
            )}
          </div>

          <div className="flex items-center gap-3">
            <Link
              to="/"
              className="hidden sm:inline-flex items-center text-xs font-medium text-[#F5F4F0]/75 hover:text-[#F5F4F0] transition-colors"
            >
              Back to Home
            </Link>
            <Link
              to="/login"
              className="inline-flex items-center gap-1.5 rounded-[8px] bg-[#F5F4F0] px-4 py-2 text-xs font-medium text-[#1C1F22] transition hover:bg-[#EAE8E1]"
            >
              Existing Company Sign In
              <ChevronRight className="h-3.5 w-3.5" />
            </Link>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 py-10 sm:px-6 sm:py-12 lg:px-8">
        {loadingCatalog ? (
          <>
            <section className="mx-auto max-w-3xl pt-2 text-center">
              <div className="mb-6 flex justify-center sm:mb-7">
                <img
                  src="/assets/the_vahan_logo.png"
                  alt="The Vahan"
                  className="mx-auto h-auto w-[160px] object-contain select-none sm:w-[196px]"
                />
              </div>
              <h1 className="text-3xl font-semibold tracking-tight text-[#1C1F22] sm:text-5xl">
                Choose the right plan for your fleet
              </h1>
              <p className="mx-auto mt-3.5 max-w-2xl text-base text-[#525860] sm:text-lg">
                Everything you need to manage, monitor and grow your fleet.
              </p>
            </section>
            <PlanSkeletonCards />
          </>
        ) : catalogError ? (
          <>
            <section className="mx-auto max-w-3xl pt-2 text-center">
              <div className="mb-6 flex justify-center sm:mb-7">
                <img
                  src="/assets/the_vahan_logo.png"
                  alt="The Vahan"
                  className="mx-auto h-auto w-[160px] object-contain select-none sm:w-[196px]"
                />
              </div>
              <h1 className="text-3xl font-semibold tracking-tight text-[#1C1F22] sm:text-5xl">
                Choose the right plan for your fleet
              </h1>
            </section>
            <div className="mx-auto mt-10 max-w-lg rounded-[8px] border border-[#E5E2DA] bg-[#FFFFFF] p-8 text-center shadow-v2-card">
              <p className="text-base font-semibold text-[#1C1F22]">Plans Temporarily Unavailable</p>
              <p className="mt-2 text-sm text-[#525860]">{catalogError}</p>
              <Button
                type="button"
                onClick={() => loadCatalog({ force: true })}
                className="mt-5 rounded-[8px] bg-[#1C1F22] text-[#F5F4F0] hover:bg-[#2C3137]"
              >
                Retry Loading Plans
              </Button>
            </div>
          </>
        ) : plans.length === 0 ? (
          <>
            <section className="mx-auto max-w-3xl pt-2 text-center">
              <div className="mb-6 flex justify-center sm:mb-7">
                <img
                  src="/assets/the_vahan_logo.png"
                  alt="The Vahan"
                  className="mx-auto h-auto w-[160px] object-contain select-none sm:w-[196px]"
                />
              </div>
              <h1 className="text-3xl font-semibold tracking-tight text-[#1C1F22] sm:text-5xl">
                Choose the right plan for your fleet
              </h1>
            </section>
            <div className="mx-auto mt-10 max-w-lg rounded-[8px] border border-[#E5E2DA] bg-[#FFFFFF] p-8 text-center shadow-v2-card">
              <p className="text-base font-semibold text-[#1C1F22]">No Active Subscription Plans</p>
              <p className="mt-2 text-sm text-[#525860]">
                Subscription plans are currently being configured. Please refresh in a moment or contact The Vahan team.
              </p>
              <Button
                type="button"
                onClick={() => loadCatalog({ force: true })}
                className="mt-5 rounded-[8px] bg-[#1C1F22] text-[#F5F4F0] hover:bg-[#2C3137]"
              >
                Refresh Plans
              </Button>
            </div>
          </>
        ) : !wizardOpen ? (
          <>
            {/* Hero Section */}
            <section className="mx-auto max-w-3xl pt-2 text-center">
              <div className="mb-6 flex justify-center sm:mb-7">
                <img
                  src="/assets/the_vahan_logo.png"
                  alt="The Vahan"
                  className="mx-auto h-auto w-[160px] object-contain select-none sm:w-[196px]"
                />
              </div>
              <h1 className="text-3xl font-semibold tracking-tight text-[#1C1F22] sm:text-5xl">
                Choose the right plan for your fleet
              </h1>
              <p className="mx-auto mt-3.5 max-w-2xl text-base text-[#525860] sm:text-lg">
                Everything you need to manage, monitor and grow your fleet.
              </p>

              {/* Fleet Size Estimator Bar */}
              <div className="mx-auto mt-8 flex max-w-xl flex-col items-center justify-between gap-3 rounded-[8px] border border-[#E5E2DA] bg-[#FFFFFF] px-5 py-3.5 shadow-v2-card transition hover:border-[#D2CEC2] sm:flex-row">
                <div className="flex items-center gap-2 text-sm font-medium text-[#1C1F22]">
                  <Calculator className="h-4 w-4 text-[#2B4C7E]" />
                  <span>Estimate monthly cost for</span>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    aria-label="Decrease preview trucks"
                    onClick={() => setPreviewTrucks((v) => Math.max(1, v - 1))}
                    className="flex h-8 w-8 items-center justify-center rounded-[6px] border border-[#E2DFD7] bg-[#ECEAE4] text-[#1C1F22] transition hover:bg-[#E4E1D9]"
                  >
                    <Minus className="h-3.5 w-3.5" />
                  </button>
                  <input
                    type="number"
                    min={1}
                    max={5000}
                    value={previewTrucks}
                    onChange={(e) => setPreviewTrucks(Math.max(1, parseInt(e.target.value || '1', 10) || 1))}
                    className="w-20 rounded-[6px] border border-[#E2DFD7] bg-[#F5F4F0] px-2.5 py-1.5 text-center font-tabular-mono text-sm font-semibold text-[#1C1F22] focus:border-[#2B4C7E] focus:bg-white focus:outline-none"
                  />
                  <span className="text-xs font-medium text-[#525860]">trucks / mo</span>
                </div>
              </div>
              <p className="mt-2.5 text-xs text-[#6E747C]">
                All prices are per active truck per month. Applicable GST (18%) is billed separately.
              </p>
            </section>

            {/* Pricing Cards */}
            <section className="mt-11 grid grid-cols-1 gap-6 lg:grid-cols-3 lg:items-stretch">
              {plans.map((plan) => {
                const isPopular = plan.plan_code === 'GROWTH' || Boolean(plan.badge);
                const monthlyPreview = Number(plan.price_per_vehicle) * previewTrucks;
                return (
                  <div
                    key={plan.plan_code}
                    className={`relative flex flex-col justify-between rounded-[8px] bg-[#FFFFFF] p-7 transition-all duration-200 hover:-translate-y-0.5 hover:shadow-md ${
                      isPopular
                        ? 'border-2 border-[#1C1F22] shadow-v2-card lg:-translate-y-1'
                        : 'border border-[#E5E2DA] shadow-v2-card'
                    }`}
                  >
                    {plan.badge && (
                      <div className="absolute -top-3.5 left-1/2 -translate-x-1/2">
                        <span className="inline-flex items-center rounded-[5px] bg-[#1C1F22] px-3 py-1 text-xs font-medium text-[#F5F4F0] shadow-sm">
                          {plan.badge}
                        </span>
                      </div>
                    )}

                    <div>
                      <div className="flex items-center justify-between gap-2">
                        <h2 className="text-xl font-semibold text-[#1C1F22]">{plan.name}</h2>
                        <span className="rounded-[5px] border border-[#E2DFD7] bg-[#F5F4F0] px-2.5 py-0.5 font-tabular-mono text-[11px] font-medium text-[#525860]">
                          {plan.recommended_max_vehicles
                            ? `${plan.recommended_min_vehicles}–${plan.recommended_max_vehicles} trucks`
                            : `${plan.recommended_min_vehicles}+ trucks`}
                        </span>
                      </div>
                      <p className="mt-2 min-h-[40px] text-sm text-[#525860]">{plan.tagline}</p>

                      <div className="mt-5 border-b border-[#ECEAE4] pb-5">
                        <div className="flex items-baseline gap-1.5">
                          <span className="font-tabular-mono text-4xl font-semibold tracking-tight text-[#1C1F22]">
                            ₹{formatInr(plan.price_per_vehicle)}
                          </span>
                          <span className="text-sm font-medium text-[#525860]">/ truck / month</span>
                        </div>
                        <p className="mt-1 text-xs text-[#6E747C]">
                          + {plan.gst_percent}% GST applicable separately
                        </p>
                        <div className="mt-3 rounded-[6px] border border-[#E2DFD7] bg-[#F5F4F0] px-3 py-2 text-xs text-[#525860]">
                          Est. for <span className="font-tabular-mono font-semibold text-[#1C1F22]">{previewTrucks} trucks</span>:{' '}
                          <span className="font-tabular-mono font-semibold text-[#1C1F22]">₹{formatInr(monthlyPreview)}/mo</span>{' '}
                          <span className="text-[#6E747C]">(excl. GST)</span>
                        </div>
                      </div>

                      <ul className="mt-5 space-y-2.5">
                        {(plan.feature_highlights || []).map((item) => (
                          <li key={item} className="flex items-start gap-2.5 text-sm text-[#525860]">
                            <span className="mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-[4px] bg-[#166534]/[0.08] text-[#166534]">
                              <Check className="h-3 w-3" strokeWidth={2.5} />
                            </span>
                            <span>{item}</span>
                          </li>
                        ))}
                      </ul>
                    </div>

                    <div className="mt-7">
                      <Button
                        type="button"
                        onClick={() => handleSelectPlan(plan)}
                        className={`w-full justify-center rounded-[8px] py-2.5 font-medium transition-colors ${
                          isPopular
                            ? 'bg-gradient-to-b from-[#2C3137] to-[#1C1F22] text-[#F5F4F0] shadow-[inset_0_1px_0_rgba(255,255,255,0.12)] hover:from-[#343A41] hover:to-[#22262A]'
                            : 'border border-[#E2DFD7] bg-[#ECEAE4] text-[#1C1F22] hover:bg-[#E4E1D9]'
                        }`}
                      >
                        Select {plan.name}
                        <ArrowRight className="ml-1.5 h-4 w-4" />
                      </Button>
                    </div>
                  </div>
                );
              })}
            </section>

            {/* Full Comparison Matrix */}
            {comparisonSections.length > 0 && (
              <section className="mt-16 rounded-[8px] border border-[#E5E2DA] bg-[#FFFFFF] p-6 shadow-v2-card sm:p-8">
                <div className="mb-6 flex flex-col justify-between gap-2 sm:flex-row sm:items-end">
                  <div>
                    <h2 className="text-2xl font-semibold text-[#1C1F22]">Complete Plan Comparison</h2>
                    <p className="mt-1 text-sm text-[#525860]">
                      Every listed capability maps directly to implemented, live modules inside the vahan.
                    </p>
                  </div>
                  <span className="text-xs font-medium text-[#2B4C7E]">
                    Admin-controlled provisioning &bull; No self-service credit card required
                  </span>
                </div>

                <div className="overflow-x-auto">
                  <table className="w-full min-w-[640px] border-collapse text-left text-sm">
                    <thead>
                      <tr className="border-b border-[#E5E2DA]">
                        <th className="py-3 pr-4 font-semibold text-[#525860]">Capability</th>
                        {plans.map((p) => (
                          <th key={p.plan_code} className="px-4 py-3 text-center font-semibold text-[#1C1F22]">
                            <div>{p.name}</div>
                            <div className="font-tabular-mono text-xs font-medium text-[#525860]">
                              ₹{formatInr(p.price_per_vehicle)}/truck
                            </div>
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {comparisonSections.map((section) => (
                        <FragmentSection key={section.category || section.section} section={section} plans={plans} />
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>
            )}
          </>
        ) : (
          /* Multi-Step Customer Plan Selection & Request Flow */
          <section className="mx-auto max-w-3xl">
            {/* Step Progress */}
            <div className="mb-6 flex items-center justify-between rounded-[8px] border border-[#E5E2DA] bg-[#FFFFFF] px-5 py-3.5 shadow-v2-card">
              {[
                { id: 1, label: 'Plan Confirmation' },
                { id: 2, label: 'Company Details' },
                { id: 3, label: 'Pricing & Submit' },
                { id: 4, label: 'Confirmation' },
              ].map((s, idx) => {
                const active = step === s.id;
                const completed = step > s.id;
                return (
                  <div key={s.id} className="flex items-center gap-2">
                    <div
                      className={`flex h-7 w-7 items-center justify-center rounded-[6px] font-tabular-mono text-xs font-semibold ${
                        completed
                          ? 'bg-[#166534] text-[#F5F4F0]'
                          : active
                          ? 'border-2 border-[#1C1F22] bg-[#ECEAE4] text-[#1C1F22]'
                          : 'bg-[#F5F4F0] text-[#6E747C]'
                      }`}
                    >
                      {completed ? <Check className="h-3.5 w-3.5" /> : s.id}
                    </div>
                    <span
                      className={`hidden text-xs font-medium sm:inline ${
                        active || completed ? 'text-[#1C1F22]' : 'text-[#6E747C]'
                      }`}
                    >
                      {s.label}
                    </span>
                    {idx < 3 && <div className="mx-2 hidden h-px w-6 bg-[#E2DFD7] md:block" />}
                  </div>
                );
              })}
            </div>

            {step === 1 && selectedPlan && (
              <div className="rounded-[8px] border border-[#E5E2DA] bg-[#FFFFFF] p-6 shadow-v2-card sm:p-8">
                <div className="flex flex-wrap items-start justify-between gap-4 border-b border-[#ECEAE4] pb-5">
                  <div>
                    <span className="text-xs font-medium text-[#2B4C7E]">
                      Step 1 of 4
                    </span>
                    <h2 className="mt-1 text-2xl font-semibold text-[#1C1F22]">
                      Confirm Your {selectedPlan.name} Plan
                    </h2>
                    <p className="mt-1 text-sm text-[#525860]">{selectedPlan.tagline}</p>
                  </div>
                  <div className="text-right">
                    <div className="font-tabular-mono text-2xl font-semibold text-[#1C1F22]">
                      ₹{formatInr(selectedPlan.price_per_vehicle)}
                    </div>
                    <div className="text-xs text-[#6E747C]">
                      per truck / month + {selectedPlan.gst_percent}% GST
                    </div>
                  </div>
                </div>

                {/* Switch Plan inline */}
                <div className="mt-5">
                  <label className="text-xs font-medium text-[#525860]">
                    Switch Selected Plan
                  </label>
                  <div className="mt-2 grid grid-cols-1 gap-2.5 sm:grid-cols-3">
                    {plans.map((p) => (
                      <button
                        key={p.plan_code}
                        type="button"
                        onClick={() => handleSwitchPlan(p.plan_code)}
                        className={`rounded-[8px] border px-3.5 py-2.5 text-left transition ${
                          p.plan_code === selectedPlan.plan_code
                            ? 'border-[#1C1F22] bg-[#F5F4F0] ring-1 ring-[#1C1F22]'
                            : 'border-[#E5E2DA] bg-[#FFFFFF] hover:border-[#D2CEC2]'
                        }`}
                      >
                        <div className="flex items-center justify-between">
                          <span className="font-semibold text-[#1C1F22]">{p.name}</span>
                          {p.badge && (
                            <span className="rounded-[4px] bg-[#1C1F22] px-1.5 py-0.5 text-[10px] font-medium text-[#F5F4F0]">
                              Popular
                            </span>
                          )}
                        </div>
                        <div className="font-tabular-mono text-xs text-[#525860]">
                          ₹{formatInr(p.price_per_vehicle)} / truck / mo
                        </div>
                      </button>
                    ))}
                  </div>
                </div>

                {/* Vehicle Quantity & Live Estimate */}
                <div className="mt-6 grid grid-cols-1 gap-4 rounded-[8px] border border-[#E2DFD7] bg-[#ECEAE4] p-4 sm:grid-cols-2 sm:items-center">
                  <div>
                    <label
                      htmlFor="step1-vehicles"
                      className="block text-sm font-semibold text-[#1C1F22]"
                    >
                      Requested Vehicle Quantity
                    </label>
                    <p className="text-xs text-[#525860]">Active trucks you want provisioned initially.</p>
                    <input
                      id="step1-vehicles"
                      type="number"
                      min={1}
                      max={50000}
                      value={form.requested_vehicle_quantity}
                      onChange={(e) =>
                        setForm((prev) => ({
                          ...prev,
                          requested_vehicle_quantity: Math.max(1, parseInt(e.target.value || '1', 10) || 1),
                        }))
                      }
                      className="mt-2 w-36 rounded-[6px] border border-[#DFDCD4] bg-[#FFFFFF] px-3 py-2 font-tabular-mono text-sm font-semibold text-[#1C1F22] focus:border-[#2B4C7E] focus:outline-none"
                    />
                  </div>
                  <div className="rounded-[8px] border border-[#E5E2DA] bg-[#FFFFFF] p-3.5 shadow-sm">
                    <div className="text-xs text-[#6E747C]">Estimated Monthly Subscription</div>
                    <div className="mt-0.5 font-tabular-mono text-2xl font-semibold text-[#1C1F22]">
                      ₹{formatInr(activeEstimate?.monthly_subtotal)}
                      <span className="font-v2 text-xs font-normal text-[#6E747C]"> /month</span>
                    </div>
                    <div className="mt-0.5 font-tabular-mono text-xs text-[#525860]">
                      + ₹{formatInr(activeEstimate?.gst_amount)} GST ({activeEstimate?.gst_percent}%) = ₹
                      {formatInr(activeEstimate?.total_with_gst)}/mo total
                    </div>
                  </div>
                </div>

                {/* Included Features */}
                <div className="mt-6">
                  <h3 className="text-sm font-semibold text-[#1C1F22]">
                    Included in {selectedPlan.name} ({selectedPlan.feature_entitlements?.length || 0} capabilities)
                  </h3>
                  <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
                    {(selectedPlan.feature_entitlements || []).map((code) => {
                      const meta = featureCatalog[code];
                      return (
                        <div key={code} className="flex items-start gap-2 rounded-[6px] bg-[#F5F4F0] px-3 py-2 text-xs">
                          <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#166534]" />
                          <span className="font-medium text-[#1C1F22]">{meta?.label || code}</span>
                        </div>
                      );
                    })}
                  </div>
                </div>

                <div className="mt-7 flex items-center justify-between">
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => setWizardOpen(false)}
                    className="rounded-[8px] border-[#E2DFD7] bg-[#ECEAE4] text-[#1C1F22] hover:bg-[#E4E1D9]"
                  >
                    <ArrowLeft className="mr-1.5 h-4 w-4" />
                    All Plans
                  </Button>
                  <Button
                    type="button"
                    onClick={() => setStep(2)}
                    className="rounded-[8px] bg-[#1C1F22] text-[#F5F4F0] hover:bg-[#2C3137]"
                  >
                    Continue to Company Details
                    <ArrowRight className="ml-1.5 h-4 w-4" />
                  </Button>
                </div>
              </div>
            )}

            {step === 2 && selectedPlan && (
              <form
                onSubmit={handleNextToReview}
                className="rounded-[8px] border border-[#E5E2DA] bg-[#FFFFFF] p-6 shadow-v2-card sm:p-8"
              >
                <span className="text-xs font-medium text-[#2B4C7E]">
                  Step 2 of 4
                </span>
                <h2 className="mt-1 text-2xl font-semibold text-[#1C1F22]">Company &amp; Contact Details</h2>
                <p className="mt-1 text-sm text-[#525860]">
                  Our onboarding team reviews every submission and provisions your tenant workspace cleanly.
                </p>

                <div className="mt-6 grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <Input
                    label="Company / Business Name"
                    placeholder="e.g., Horizon Logistics Pvt Ltd"
                    value={form.company_name}
                    onChange={(e) => setForm((p) => ({ ...p, company_name: e.target.value }))}
                    error={fieldErrors.company_name}
                    icon={<Building2 className="h-4 w-4" />}
                    required
                  />
                  <Input
                    label="Contact Person Name"
                    placeholder="e.g., Rajesh Sharma"
                    value={form.contact_person_name}
                    onChange={(e) => setForm((p) => ({ ...p, contact_person_name: e.target.value }))}
                    error={fieldErrors.contact_person_name}
                    icon={<User className="h-4 w-4" />}
                    required
                  />
                  <Input
                    label="Business Email Address"
                    type="email"
                    placeholder="ops@company.com"
                    value={form.email}
                    onChange={(e) => setForm((p) => ({ ...p, email: e.target.value }))}
                    error={fieldErrors.email}
                    icon={<Mail className="h-4 w-4" />}
                    required
                  />
                  <Input
                    label="Mobile Number"
                    type="tel"
                    placeholder="+91 98765 43210"
                    value={form.phone_number}
                    onChange={(e) => setForm((p) => ({ ...p, phone_number: e.target.value }))}
                    error={fieldErrors.phone_number}
                    icon={<Phone className="h-4 w-4" />}
                    required
                  />
                  <Input
                    label="City"
                    placeholder="Mumbai"
                    value={form.city}
                    onChange={(e) => setForm((p) => ({ ...p, city: e.target.value }))}
                    error={fieldErrors.city}
                    icon={<MapPin className="h-4 w-4" />}
                    required
                  />
                  <Input
                    label="State"
                    placeholder="Maharashtra"
                    value={form.state}
                    onChange={(e) => setForm((p) => ({ ...p, state: e.target.value }))}
                    error={fieldErrors.state}
                    required
                  />
                  <Input
                    label="Country"
                    placeholder="India"
                    value={form.country}
                    onChange={(e) => setForm((p) => ({ ...p, country: e.target.value }))}
                    error={fieldErrors.country}
                    required
                  />
                  <Input
                    label="Number of Vehicles / Trucks"
                    type="number"
                    min={1}
                    max={50000}
                    value={form.requested_vehicle_quantity}
                    onChange={(e) =>
                      setForm((p) => ({
                        ...p,
                        requested_vehicle_quantity: e.target.value,
                      }))
                    }
                    error={fieldErrors.requested_vehicle_quantity}
                    icon={<Truck className="h-4 w-4" />}
                    required
                  />
                </div>

                <div className="mt-4">
                  <label
                    htmlFor="additional-requirements"
                    className="mb-1 block text-xs font-medium text-[#525860]"
                  >
                    Additional Requirements (optional)
                  </label>
                  <textarea
                    id="additional-requirements"
                    rows={3}
                    maxLength={2000}
                    placeholder="Share branch locations, GPS hardware setup, or timeline preferences..."
                    value={form.additional_requirements}
                    onChange={(e) => setForm((p) => ({ ...p, additional_requirements: e.target.value }))}
                    className="w-full rounded-[8px] border border-[#E2DFD7] bg-[#F5F4F0] px-3 py-2 text-sm text-[#1C1F22] focus:border-[#2B4C7E] focus:bg-white focus:outline-none"
                  />
                </div>

                <div className="mt-7 flex items-center justify-between">
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => setStep(1)}
                    className="rounded-[8px] border-[#E2DFD7] bg-[#ECEAE4] text-[#1C1F22] hover:bg-[#E4E1D9]"
                  >
                    <ArrowLeft className="mr-1.5 h-4 w-4" />
                    Back
                  </Button>
                  <Button type="submit" className="rounded-[8px] bg-[#1C1F22] text-[#F5F4F0] hover:bg-[#2C3137]">
                    Review Pricing &amp; Summary
                    <ArrowRight className="ml-1.5 h-4 w-4" />
                  </Button>
                </div>
              </form>
            )}

            {step === 3 && selectedPlan && activeEstimate && (
              <div className="rounded-[8px] border border-[#E5E2DA] bg-[#FFFFFF] p-6 shadow-v2-card sm:p-8">
                <span className="text-xs font-medium text-[#2B4C7E]">
                  Step 3 of 4
                </span>
                <h2 className="mt-1 text-2xl font-semibold text-[#1C1F22]">Pricing Calculation &amp; Review</h2>
                <p className="mt-1 text-sm text-[#525860]">
                  Confirm your fleet details and estimated monthly billing before sending your request.
                </p>

                <div className="mt-6 grid grid-cols-1 gap-5 sm:grid-cols-2">
                  <div className="rounded-[8px] border border-[#E2DFD7] bg-[#F5F4F0] p-4 text-sm">
                    <div className="text-xs font-semibold text-[#525860]">
                      Company Summary
                    </div>
                    <dl className="mt-3 space-y-1.5">
                      <div className="flex justify-between gap-2">
                        <dt className="text-[#525860]">Company</dt>
                        <dd className="font-semibold text-[#1C1F22]">{form.company_name}</dd>
                      </div>
                      <div className="flex justify-between gap-2">
                        <dt className="text-[#525860]">Contact</dt>
                        <dd className="font-medium text-[#1C1F22]">{form.contact_person_name}</dd>
                      </div>
                      <div className="flex justify-between gap-2">
                        <dt className="text-[#525860]">Email</dt>
                        <dd className="font-medium text-[#1C1F22]">{form.email}</dd>
                      </div>
                      <div className="flex justify-between gap-2">
                        <dt className="text-[#525860]">Phone</dt>
                        <dd className="font-tabular-mono font-medium text-[#1C1F22]">{form.phone_number}</dd>
                      </div>
                      <div className="flex justify-between gap-2">
                        <dt className="text-[#525860]">Location</dt>
                        <dd className="font-medium text-[#1C1F22]">
                          {form.city}, {form.state}, {form.country}
                        </dd>
                      </div>
                    </dl>
                  </div>

                  <div className="rounded-[8px] border border-[#E5E2DA] bg-[#ECEAE4] p-4 text-sm">
                    <div className="text-xs font-semibold text-[#1C1F22]">
                      Subscription Breakdown
                    </div>
                    <div className="mt-3 space-y-2">
                      <div className="flex justify-between">
                        <span className="text-[#525860]">Selected Plan</span>
                        <span className="font-semibold text-[#1C1F22]">{selectedPlan.name}</span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-[#525860]">Formula</span>
                        <span className="font-tabular-mono font-medium text-[#1C1F22]">
                          {activeEstimate.vehicle_count} trucks &times; ₹{formatInr(activeEstimate.price_per_vehicle)}
                        </span>
                      </div>
                      <div className="flex justify-between border-t border-[#DFDCD4] pt-2">
                        <span className="font-semibold text-[#1C1F22]">Monthly Subscription</span>
                        <span className="font-tabular-mono font-semibold text-[#1C1F22]">
                          ₹{formatInr(activeEstimate.monthly_subtotal)}/month
                        </span>
                      </div>
                      <div className="flex justify-between text-xs text-[#525860]">
                        <span>GST ({activeEstimate.gst_percent}% separate)</span>
                        <span className="font-tabular-mono">₹{formatInr(activeEstimate.gst_amount)}</span>
                      </div>
                      <div className="flex justify-between border-t border-[#DFDCD4] pt-2 text-base font-semibold text-[#1C1F22]">
                        <span>Total Monthly Estimate</span>
                        <span className="font-tabular-mono">₹{formatInr(activeEstimate.total_with_gst)}/mo</span>
                      </div>
                    </div>
                  </div>
                </div>

                {submitError && (
                  <div className="mt-4 rounded-[8px] border border-[#B91C1C]/30 bg-[#B91C1C]/[0.06] px-4 py-3 text-sm text-[#B91C1C]">
                    {submitError}
                  </div>
                )}

                <div className="mt-6 flex items-center gap-2 rounded-[8px] bg-[#F5F4F0] px-4 py-3 text-xs text-[#525860]">
                  <ShieldCheck className="h-4 w-4 shrink-0 text-[#166534]" />
                  <span>
                    Submitting a request reserves no automatic dashboard access or billing charge. Our Super Admin provisioning team verifies details and sends a secure account setup invitation.
                  </span>
                </div>

                <div className="mt-7 flex items-center justify-between">
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => setStep(2)}
                    disabled={submitting}
                    className="rounded-[8px] border-[#E2DFD7] bg-[#ECEAE4] text-[#1C1F22] hover:bg-[#E4E1D9]"
                  >
                    <ArrowLeft className="mr-1.5 h-4 w-4" />
                    Edit Details
                  </Button>
                  <Button
                    type="button"
                    onClick={handleSubmitRequest}
                    loading={submitting}
                    disabled={submitting}
                    className="rounded-[8px] bg-gradient-to-b from-[#2C3137] to-[#1C1F22] px-6 text-[#F5F4F0] hover:from-[#343A41] hover:to-[#22262A]"
                  >
                    Submit Subscription Request
                    <ArrowRight className="ml-1.5 h-4 w-4" />
                  </Button>
                </div>
              </div>
            )}

            {step === 4 && submittedRequest && (
              <div className="rounded-[8px] border border-[#E5E2DA] bg-[#FFFFFF] p-8 text-center shadow-v2-card">
                <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-[8px] bg-[#166534]/[0.08] text-[#166534]">
                  <CheckCircle2 className="h-8 w-8" />
                </div>
                <h2 className="mt-4 text-2xl font-semibold text-[#1C1F22]">
                  Subscription Request Submitted
                </h2>
                <p className="mx-auto mt-2 max-w-lg text-sm text-[#525860]">
                  Thank you, <span className="font-semibold text-[#1C1F22]">{submittedRequest.contact_person_name}</span>.
                  The Vahan team has received your onboarding request for{' '}
                  <span className="font-semibold text-[#1C1F22]">{submittedRequest.company_name}</span> and will review
                  and activate your company workspace shortly.
                </p>

                <div className="mx-auto mt-6 max-w-md rounded-[8px] border border-[#E2DFD7] bg-[#F5F4F0] p-4 text-left text-sm">
                  <div className="flex justify-between py-1">
                    <span className="text-[#525860]">Request Reference</span>
                    <span className="font-tabular-mono font-semibold text-[#1C1F22]">{submittedRequest.request_id}</span>
                  </div>
                  <div className="flex justify-between py-1">
                    <span className="text-[#525860]">Selected Plan</span>
                    <span className="font-semibold text-[#1C1F22]">{submittedRequest.plan_name}</span>
                  </div>
                  <div className="flex justify-between py-1">
                    <span className="text-[#525860]">Requested Vehicles</span>
                    <span className="font-tabular-mono font-semibold text-[#1C1F22]">
                      {submittedRequest.requested_vehicle_quantity} trucks
                    </span>
                  </div>
                  <div className="flex justify-between py-1">
                    <span className="text-[#525860]">Estimated Monthly Amount</span>
                    <span className="font-tabular-mono font-semibold text-[#1C1F22]">
                      ₹{formatInr(submittedRequest.estimated_monthly_amount)}/mo + GST
                    </span>
                  </div>
                  <div className="flex justify-between py-1">
                    <span className="text-[#525860]">Status</span>
                    <span className="rounded-[5px] border border-[#B45309]/30 bg-[#B45309]/[0.07] px-2 py-0.5 text-xs font-medium text-[#B45309]">
                      {submittedRequest.request_status}
                    </span>
                  </div>
                </div>

                <div className="mt-7 flex flex-wrap items-center justify-center gap-3">
                  <Link
                    to="/login"
                    className="inline-flex items-center gap-1.5 rounded-[8px] bg-[#1C1F22] px-5 py-2.5 text-sm font-medium text-[#F5F4F0] hover:bg-[#2C3137]"
                  >
                    Back to Sign In
                  </Link>
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => {
                      setWizardOpen(false);
                      setForm(INITIAL_FORM);
                      setSubmittedRequest(null);
                      setStep(1);
                    }}
                    className="rounded-[8px] border-[#E2DFD7] bg-[#ECEAE4] text-[#1C1F22] hover:bg-[#E4E1D9]"
                  >
                    Explore All Plans
                  </Button>
                </div>
              </div>
            )}
          </section>
        )}
      </main>
    </div>
  );
}

function FragmentSection({ section, plans }) {
  const safePlans = Array.isArray(plans) ? plans : [];
  const safeRows = Array.isArray(section?.features)
    ? section.features
    : Array.isArray(section?.rows)
      ? section.rows
      : [];

  return (
    <>
      <tr className="bg-[#F5F4F0]">
        <td
          colSpan={1 + safePlans.length}
          className="px-3 py-2.5 text-xs font-semibold text-[#1C1F22]"
        >
          {section?.category || section?.section || 'Capabilities'}
        </td>
      </tr>
      {safeRows.map((feat) => {
        const featCode = feat?.code || feat?.feature_code || feat?.label || 'feature';
        return (
          <tr key={featCode} className="border-b border-[#ECEAE4] hover:bg-[#F5F4F0]/60">
            <td className="py-3 pr-4">
              <div className="font-medium text-[#1C1F22]">{feat?.label || featCode}</div>
              {feat?.description && <div className="text-xs text-[#6E747C]">{feat.description}</div>}
            </td>
            {safePlans.map((p) => {
              const planCode = String(p?.plan_code || '').toUpperCase();
              const included = Boolean(
                feat?.availability?.[planCode] ??
                feat?.[planCode.toLowerCase()] ??
                feat?.[planCode]
              );
              return (
                <td key={`${featCode}-${planCode}`} className="px-4 py-3 text-center">
                  {included ? (
                    <span className="inline-flex h-6 w-6 items-center justify-center rounded-[5px] bg-[#166534]/[0.08] text-[#166534]">
                      <Check className="h-3.5 w-3.5" strokeWidth={2.5} />
                    </span>
                  ) : (
                    <span className="text-xs font-medium text-[#C5C1B7]">&mdash;</span>
                  )}
                </td>
              );
            })}
          </tr>
        );
      })}
    </>
  );
}
