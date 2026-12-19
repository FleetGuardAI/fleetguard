import { useEffect, useState } from 'react';
import { Check, Layers } from 'lucide-react';
import { adminSaasApi, getApiErrorMessage, type SubscriptionPlanItem } from '../api';

export default function SubscriptionPlans() {
  const [plans, setPlans] = useState<SubscriptionPlanItem[]>([]);
  const [catalog, setCatalog] = useState<Record<string, any>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    adminSaasApi
      .getSubscriptionPlans()
      .then((res) => {
        setPlans(res.data.plans || []);
        setCatalog(res.data.feature_catalog || {});
      })
      .catch((err) => setError(getApiErrorMessage(err)))
      .finally(() => setLoading(false));
  }, []);

  if (loading) {
    return (
      <div className="flex h-64 items-center justify-center">
        <div className="h-8 w-8 animate-spin rounded-full border-b-2 border-emerald-600" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900 tracking-tight">Subscription Plans</h1>
        <p className="mt-1 text-sm text-slate-500">
          Centralized plan definitions, per-truck pricing, active tenant distribution, and feature entitlements.
        </p>
      </div>

      {error && <div className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-700">{error}</div>}

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        {plans.map((p) => (
          <div key={p.plan_code} className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
            <div className="flex items-start justify-between">
              <div>
                <div className="flex items-center gap-2">
                  <Layers size={18} className="text-emerald-600" />
                  <h2 className="text-lg font-bold text-slate-900">{p.name}</h2>
                  <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-xs text-slate-700">
                    {p.plan_code}
                  </span>
                  {p.badge && (
                    <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-[11px] font-bold text-emerald-700">
                      {p.badge}
                    </span>
                  )}
                  {!p.is_public && (
                    <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-800">
                      Grandfathered / Internal
                    </span>
                  )}
                </div>
                <p className="mt-1 text-sm text-slate-500">{p.tagline}</p>
              </div>
              <div className="text-right">
                <div className="text-2xl font-bold text-slate-900">₹{p.price_per_vehicle}</div>
                <div className="text-xs text-slate-500">/truck/mo (+{p.gst_percent}% GST)</div>
                <div className="mt-1 text-xs font-semibold text-emerald-700">
                  {p.company_count ?? 0} companies
                </div>
              </div>
            </div>

            <div className="mt-5 border-t border-slate-100 pt-4">
              <div className="mb-2 text-xs font-bold uppercase tracking-wider text-slate-400">
                Enabled Entitlements ({p.feature_entitlements.length})
              </div>
              <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                {p.feature_entitlements.map((code) => (
                  <div key={code} className="flex items-center gap-2 text-xs text-slate-700">
                    <Check size={13} className="text-emerald-600 shrink-0" />
                    <span>{catalog[code]?.label || code}</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
