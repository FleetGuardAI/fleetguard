import { useCallback, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  Building2,
  CheckCircle2,
  Copy,
  Edit3,
  Plus,
  RefreshCw,
  Search,
  AlertTriangle,
  X,
  Link2,
} from 'lucide-react';
import {
  adminSaasApi,
  getApiErrorMessage,
  type AdminCompanySummary,
  type SubscriptionPlanItem,
} from '../api';

const SUB_STATUS_STYLES: Record<string, string> = {
  ACTIVE: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  TRIAL: 'bg-blue-50 text-blue-700 border-blue-200',
  SUSPENDED: 'bg-red-50 text-red-700 border-red-200',
  EXPIRED: 'bg-amber-50 text-amber-700 border-amber-200',
};

function formatInr(v: number) {
  return new Intl.NumberFormat('en-IN', { maximumFractionDigits: 2 }).format(v || 0);
}

const EMPTY_CREATE_FORM = {
  company_name: '',
  contact_person_name: '',
  email: '',
  mobile_number: '',
  business_address: '',
  city: '',
  state: '',
  country: 'India',
  plan_code: 'GROWTH',
  vehicle_limit: 25,
  subscription_status: 'ACTIVE',
  start_date: '',
  expiry_date: '',
  admin_notes: '',
  request_id: '',
};

export default function Companies() {
  const [searchParams, setSearchParams] = useSearchParams();
  const [companies, setCompanies] = useState<AdminCompanySummary[]>([]);
  const [plans, setPlans] = useState<SubscriptionPlanItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const [search, setSearch] = useState('');
  const [planFilter, setPlanFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');

  // Create Company Modal
  const [createOpen, setCreateOpen] = useState(false);
  const [createForm, setCreateForm] = useState(EMPTY_CREATE_FORM);
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState('');
  const [provisionResult, setProvisionResult] = useState<any>(null);

  // Company Detail / Edit Subscription Drawer
  const [detailData, setDetailData] = useState<any>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [editSub, setEditSub] = useState({
    plan_code: 'STARTER',
    vehicle_limit: 10,
    subscription_status: 'ACTIVE',
    start_date: '',
    expiry_date: '',
    clear_expiry_date: false,
    change_reason: '',
  });
  const [savingSub, setSavingSub] = useState(false);
  const [subMsg, setSubMsg] = useState('');
  const [regeneratedLink, setRegeneratedLink] = useState('');

  const fetchAll = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const params: Record<string, string> = {};
      if (search.trim()) params.q = search.trim();
      if (planFilter) params.plan_code = planFilter;
      if (statusFilter) params.subscription_status = statusFilter;

      const [compRes, plansRes] = await Promise.all([
        adminSaasApi.getCompanies(params),
        adminSaasApi.getSubscriptionPlans(),
      ]);
      setCompanies(compRes.data.items || []);
      setPlans(plansRes.data.plans || []);
    } catch (err) {
      setError(getApiErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [search, planFilter, statusFilter]);

  useEffect(() => {
    fetchAll();
  }, [fetchAll]);

  // Pre-fill Create Company modal if navigated via "Create Company From Request"
  useEffect(() => {
    const reqId = searchParams.get('fromRequest');
    if (!reqId) return;
    adminSaasApi
      .getPlanRequest(reqId)
      .then((res) => {
        const req = res.data;
        setCreateForm({
          ...EMPTY_CREATE_FORM,
          company_name: req.company_name || '',
          contact_person_name: req.contact_person_name || '',
          email: req.email || '',
          mobile_number: req.phone_number || '',
          city: req.city || '',
          state: req.state || '',
          country: req.country || 'India',
          plan_code: req.plan_code || 'GROWTH',
          vehicle_limit: req.requested_vehicle_quantity || 10,
          request_id: req.request_id,
          admin_notes: req.admin_notes || '',
        });
        setProvisionResult(null);
        setCreateError('');
        setCreateOpen(true);
      })
      .catch((err) => setError(getApiErrorMessage(err)));
  }, [searchParams]);

  const selectedPlanObj = useMemo(
    () => plans.find((p) => p.plan_code === createForm.plan_code) || plans[0],
    [plans, createForm.plan_code]
  );

  const estimatedMonthlyValue = useMemo(() => {
    const unit = Number(selectedPlanObj?.price_per_vehicle || 0);
    const limit = Math.max(1, Number(createForm.vehicle_limit || 1));
    return unit * limit;
  }, [selectedPlanObj, createForm.vehicle_limit]);

  const handleOpenCreate = () => {
    setCreateForm(EMPTY_CREATE_FORM);
    setProvisionResult(null);
    setCreateError('');
    setCreateOpen(true);
  };

  const handleCloseCreate = () => {
    setCreateOpen(false);
    if (searchParams.has('fromRequest')) {
      searchParams.delete('fromRequest');
      setSearchParams(searchParams, { replace: true });
    }
  };

  const handleCreateCompany = async (e: React.FormEvent) => {
    e.preventDefault();
    if (creating) return;
    setCreating(true);
    setCreateError('');
    try {
      const payload: Record<string, any> = {
        company_name: createForm.company_name.trim(),
        contact_person_name: createForm.contact_person_name.trim(),
        email: createForm.email.trim().toLowerCase(),
        mobile_number: createForm.mobile_number.trim(),
        business_address: createForm.business_address.trim() || null,
        city: createForm.city.trim(),
        state: createForm.state.trim(),
        country: createForm.country.trim() || 'India',
        plan_code: createForm.plan_code,
        vehicle_limit: Number(createForm.vehicle_limit),
        subscription_status: createForm.subscription_status,
        admin_notes: createForm.admin_notes.trim() || null,
        request_id: createForm.request_id.trim() || null,
      };
      if (createForm.start_date) payload.start_date = new Date(createForm.start_date).toISOString();
      if (createForm.expiry_date) payload.expiry_date = new Date(createForm.expiry_date).toISOString();

      const res = await adminSaasApi.createCompany(payload);
      setProvisionResult(res.data);
      await fetchAll();
    } catch (err) {
      setCreateError(getApiErrorMessage(err));
    } finally {
      setCreating(false);
    }
  };

  const openCompanyDetail = async (companyId: number) => {
    setDetailLoading(true);
    setSubMsg('');
    setRegeneratedLink('');
    try {
      const res = await adminSaasApi.getCompanyDetail(companyId);
      const data = res.data;
      setDetailData(data);
      const sub = data.subscription;
      setEditSub({
        plan_code: sub.plan_code || 'STARTER',
        vehicle_limit: sub.vehicle_limit || 10,
        subscription_status: sub.subscription_status || 'ACTIVE',
        start_date: sub.start_date ? sub.start_date.slice(0, 10) : '',
        expiry_date: sub.expiry_date ? sub.expiry_date.slice(0, 10) : '',
        clear_expiry_date: false,
        change_reason: '',
      });
    } catch (err) {
      setError(getApiErrorMessage(err));
    } finally {
      setDetailLoading(false);
    }
  };

  const handleSaveSubscription = async () => {
    if (!detailData || savingSub) return;
    setSavingSub(true);
    setSubMsg('');
    try {
      const payload: Record<string, any> = {
        plan_code: editSub.plan_code,
        vehicle_limit: Number(editSub.vehicle_limit),
        subscription_status: editSub.subscription_status,
        clear_expiry_date: editSub.clear_expiry_date,
        change_reason: editSub.change_reason.trim() || 'Super Admin subscription update',
      };
      if (editSub.start_date) payload.start_date = new Date(editSub.start_date).toISOString();
      if (editSub.expiry_date && !editSub.clear_expiry_date) {
        payload.expiry_date = new Date(editSub.expiry_date).toISOString();
      }
      await adminSaasApi.updateCompanySubscription(detailData.company.id, payload);
      setSubMsg('Subscription updated & audit logged.');
      await openCompanyDetail(detailData.company.id);
      await fetchAll();
    } catch (err) {
      setSubMsg(getApiErrorMessage(err));
    } finally {
      setSavingSub(false);
    }
  };

  const handleRegenerateInvite = async (companyId: number) => {
    try {
      const res = await adminSaasApi.regenerateOnboardingLink(companyId);
      setRegeneratedLink(res.data.onboarding_url);
    } catch (err) {
      setSubMsg(getApiErrorMessage(err));
    }
  };

  const copyText = (text: string) => {
    navigator.clipboard?.writeText(text);
  };

  const totalMrr = useMemo(
    () => companies.reduce((acc, c) => acc + (c.subscription_status === 'ACTIVE' || c.subscription_status === 'TRIAL' ? c.monthly_amount : 0), 0),
    [companies]
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight">Companies &amp; Subscriptions</h1>
          <p className="mt-1 text-sm text-slate-500">
            Provision tenant companies, configure custom active vehicle limits, and manage subscription lifecycles.
          </p>
        </div>
        <div className="flex items-center gap-2.5">
          <button
            onClick={fetchAll}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw size={15} />
            Refresh
          </button>
          <button
            onClick={handleOpenCreate}
            className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-emerald-700"
          >
            <Plus size={16} />
            Create Company
          </button>
        </div>
      </div>

      {/* KPI Strip */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="text-xs font-semibold uppercase text-slate-500">Total Companies</div>
          <div className="mt-1 text-2xl font-bold text-slate-900">{companies.length}</div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="text-xs font-semibold uppercase text-slate-500">Active / Trial MRR</div>
          <div className="mt-1 text-2xl font-bold text-emerald-700">₹{formatInr(totalMrr)}/mo</div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="text-xs font-semibold uppercase text-slate-500">Over-Limit Companies</div>
          <div className="mt-1 text-2xl font-bold text-amber-600">
            {companies.filter((c) => c.is_over_limit).length}
          </div>
        </div>
      </div>

      {/* Search & Filters */}
      <div className="grid grid-cols-1 gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm md:grid-cols-4">
        <div className="relative md:col-span-2">
          <Search size={16} className="absolute left-3 top-2.5 text-slate-400" />
          <input
            type="text"
            placeholder="Search company name, owner, email, phone, city..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full rounded-lg border border-slate-200 pl-9 pr-3 py-2 text-sm focus:border-emerald-500 focus:outline-none"
          />
        </div>
        <select
          value={planFilter}
          onChange={(e) => setPlanFilter(e.target.value)}
          className="rounded-lg border border-slate-200 px-3 py-2 text-sm"
        >
          <option value="">All Plans</option>
          {plans.map((p) => (
            <option key={p.plan_code} value={p.plan_code}>
              {p.name} ({p.plan_code})
            </option>
          ))}
        </select>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded-lg border border-slate-200 px-3 py-2 text-sm"
        >
          <option value="">All Statuses</option>
          <option value="ACTIVE">ACTIVE</option>
          <option value="TRIAL">TRIAL</option>
          <option value="SUSPENDED">SUSPENDED</option>
          <option value="EXPIRED">EXPIRED</option>
        </select>
      </div>

      {error && <div className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-700">{error}</div>}

      {/* Companies Table */}
      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
        {loading ? (
          <div className="flex h-48 items-center justify-center">
            <div className="h-8 w-8 animate-spin rounded-full border-b-2 border-emerald-600" />
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs font-semibold uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3">Company</th>
                  <th className="px-4 py-3">Primary Admin</th>
                  <th className="px-4 py-3">Plan</th>
                  <th className="px-4 py-3">Vehicles Usage</th>
                  <th className="px-4 py-3">Monthly Value</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3 text-right">Manage</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {companies.map((c) => (
                  <tr key={c.company_id} className="hover:bg-slate-50/70">
                    <td className="px-4 py-3.5">
                      <div className="font-semibold text-slate-900">
                        #{c.company_id} &mdash; {c.company_name}
                      </div>
                      <div className="text-xs text-slate-500">
                        {[c.city, c.state, c.country].filter(Boolean).join(', ') || 'Location not set'}
                      </div>
                    </td>
                    <td className="px-4 py-3.5">
                      <div className="font-medium text-slate-800">{c.owner_name}</div>
                      <div className="text-xs text-slate-500">{c.email || c.mobile_number}</div>
                      {c.admin_account_status && (
                        <span className="mt-0.5 inline-block rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold text-slate-600">
                          {c.admin_account_status}
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3.5">
                      <span className="rounded-md bg-emerald-50 px-2 py-0.5 text-xs font-bold text-emerald-800">
                        {c.plan_name}
                      </span>
                    </td>
                    <td className="px-4 py-3.5">
                      <div className="font-semibold text-slate-900">
                        {c.active_vehicles} / {c.vehicle_limit} active
                      </div>
                      {c.is_over_limit && (
                        <span className="mt-0.5 inline-flex items-center gap-1 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-bold text-amber-800">
                          <AlertTriangle size={10} /> Over limit
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3.5 font-semibold text-slate-900">₹{formatInr(c.monthly_amount)}/mo</td>
                    <td className="px-4 py-3.5">
                      <span
                        className={`inline-block rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${
                          SUB_STATUS_STYLES[c.subscription_status] || 'bg-slate-100 text-slate-700'
                        }`}
                      >
                        {c.subscription_status}
                      </span>
                    </td>
                    <td className="px-4 py-3.5 text-right">
                      <button
                        type="button"
                        onClick={() => openCompanyDetail(c.company_id)}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                      >
                        <Edit3 size={13} />
                        Manage
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Create Company Modal */}
      {createOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs">
          <div className="max-h-[92vh] w-full max-w-3xl overflow-y-auto rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-start justify-between border-b border-slate-100 pb-4">
              <div>
                <h2 className="text-xl font-bold text-slate-900">
                  {createForm.request_id
                    ? `Provision Company (${createForm.request_id})`
                    : 'Create & Provision New Company'}
                </h2>
                <p className="text-xs text-slate-500">
                  Creates company, initial Company Admin invitation link, subscription record, and audit entry.
                </p>
              </div>
              <button onClick={handleCloseCreate} className="rounded-lg p-1 text-slate-400 hover:bg-slate-100">
                <X size={20} />
              </button>
            </div>

            {provisionResult ? (
              <div className="mt-6 space-y-4">
                <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-5">
                  <div className="flex items-center gap-2 text-emerald-800 font-bold text-base">
                    <CheckCircle2 size={20} />
                    <span>Company #{provisionResult.company_id} Provisioned Successfully</span>
                  </div>
                  <p className="mt-1 text-sm text-emerald-900">{provisionResult.message}</p>

                  <div className="mt-4 grid grid-cols-2 gap-3 rounded-lg bg-white p-3.5 text-xs">
                    <div>
                      <span className="text-slate-500">Company:</span>{' '}
                      <span className="font-bold text-slate-900">
                        {provisionResult.company_name} (ID #{provisionResult.company_id})
                      </span>
                    </div>
                    <div>
                      <span className="text-slate-500">Subscription:</span>{' '}
                      <span className="font-bold text-slate-900">
                        {provisionResult.plan_name} &bull; {provisionResult.vehicle_limit} trucks &bull;{' '}
                        {provisionResult.subscription_status}
                      </span>
                    </div>
                    <div>
                      <span className="text-slate-500">Monthly Value:</span>{' '}
                      <span className="font-bold text-emerald-700">₹{formatInr(provisionResult.monthly_amount)}/mo</span>
                    </div>
                    <div>
                      <span className="text-slate-500">Admin Account Status:</span>{' '}
                      <span className="font-bold text-slate-900">{provisionResult.admin_account_status}</span>
                    </div>
                  </div>

                  <div className="mt-4">
                    <label className="block text-xs font-semibold text-emerald-900">
                      One-Time Onboarding Password Setup Link (Share Securely with Customer)
                    </label>
                    <div className="mt-1 flex items-center gap-2">
                      <input
                        readOnly
                        value={provisionResult.onboarding_url}
                        className="w-full rounded-lg border border-emerald-200 bg-white px-3 py-2 font-mono text-xs text-slate-800"
                      />
                      <button
                        type="button"
                        onClick={() => copyText(provisionResult.onboarding_url)}
                        className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-700"
                      >
                        <Copy size={13} /> Copy
                      </button>
                    </div>
                  </div>
                </div>

                <div className="flex justify-end">
                  <button
                    type="button"
                    onClick={handleCloseCreate}
                    className="rounded-lg bg-slate-900 px-5 py-2 text-sm font-semibold text-white"
                  >
                    Done
                  </button>
                </div>
              </div>
            ) : (
              <form onSubmit={handleCreateCompany} className="mt-5 space-y-5">
                <div>
                  <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500">Company Information</h3>
                  <div className="mt-3 grid grid-cols-1 gap-3.5 sm:grid-cols-2">
                    <div>
                      <label className="mb-1 block text-xs font-medium text-slate-700">Company Name *</label>
                      <input
                        required
                        value={createForm.company_name}
                        onChange={(e) => setCreateForm((p) => ({ ...p, company_name: e.target.value }))}
                        className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block text-xs font-medium text-slate-700">Contact Person *</label>
                      <input
                        required
                        value={createForm.contact_person_name}
                        onChange={(e) => setCreateForm((p) => ({ ...p, contact_person_name: e.target.value }))}
                        className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block text-xs font-medium text-slate-700">Company Email *</label>
                      <input
                        type="email"
                        required
                        value={createForm.email}
                        onChange={(e) => setCreateForm((p) => ({ ...p, email: e.target.value }))}
                        className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block text-xs font-medium text-slate-700">Mobile Number *</label>
                      <input
                        required
                        value={createForm.mobile_number}
                        onChange={(e) => setCreateForm((p) => ({ ...p, mobile_number: e.target.value }))}
                        className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
                      />
                    </div>
                    <div className="sm:col-span-2">
                      <label className="mb-1 block text-xs font-medium text-slate-700">Business Address</label>
                      <input
                        value={createForm.business_address}
                        onChange={(e) => setCreateForm((p) => ({ ...p, business_address: e.target.value }))}
                        className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block text-xs font-medium text-slate-700">City *</label>
                      <input
                        required
                        value={createForm.city}
                        onChange={(e) => setCreateForm((p) => ({ ...p, city: e.target.value }))}
                        className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block text-xs font-medium text-slate-700">State *</label>
                      <input
                        required
                        value={createForm.state}
                        onChange={(e) => setCreateForm((p) => ({ ...p, state: e.target.value }))}
                        className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block text-xs font-medium text-slate-700">Country *</label>
                      <input
                        required
                        value={createForm.country}
                        onChange={(e) => setCreateForm((p) => ({ ...p, country: e.target.value }))}
                        className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
                      />
                    </div>
                  </div>
                </div>

                <div className="border-t border-slate-100 pt-4">
                  <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                    Subscription Configuration
                  </h3>
                  <div className="mt-3 grid grid-cols-1 gap-3.5 sm:grid-cols-3">
                    <div>
                      <label className="mb-1 block text-xs font-medium text-slate-700">Select Plan *</label>
                      <select
                        value={createForm.plan_code}
                        onChange={(e) => setCreateForm((p) => ({ ...p, plan_code: e.target.value }))}
                        className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
                      >
                        {plans
                          .filter((p) => p.plan_code !== 'LEGACY')
                          .map((p) => (
                            <option key={p.plan_code} value={p.plan_code}>
                              {p.name} (₹{p.price_per_vehicle}/truck)
                            </option>
                          ))}
                      </select>
                    </div>
                    <div>
                      <label className="mb-1 block text-xs font-medium text-slate-700">
                        Custom Vehicle Limit *
                      </label>
                      <input
                        type="number"
                        min={1}
                        max={50000}
                        required
                        value={createForm.vehicle_limit}
                        onChange={(e) =>
                          setCreateForm((p) => ({ ...p, vehicle_limit: Math.max(1, Number(e.target.value) || 1) }))
                        }
                        className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm font-semibold"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block text-xs font-medium text-slate-700">Subscription Status</label>
                      <select
                        value={createForm.subscription_status}
                        onChange={(e) => setCreateForm((p) => ({ ...p, subscription_status: e.target.value }))}
                        className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
                      >
                        <option value="ACTIVE">ACTIVE</option>
                        <option value="TRIAL">TRIAL</option>
                        <option value="SUSPENDED">SUSPENDED</option>
                      </select>
                    </div>
                    <div>
                      <label className="mb-1 block text-xs font-medium text-slate-700">Start Date</label>
                      <input
                        type="date"
                        value={createForm.start_date}
                        onChange={(e) => setCreateForm((p) => ({ ...p, start_date: e.target.value }))}
                        className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block text-xs font-medium text-slate-700">Expiry Date (optional)</label>
                      <input
                        type="date"
                        value={createForm.expiry_date}
                        onChange={(e) => setCreateForm((p) => ({ ...p, expiry_date: e.target.value }))}
                        className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block text-xs font-medium text-slate-700">Linked Request ID</label>
                      <input
                        value={createForm.request_id}
                        onChange={(e) => setCreateForm((p) => ({ ...p, request_id: e.target.value }))}
                        placeholder="Optional REQ-..."
                        className="w-full rounded-lg border border-slate-200 px-3 py-2 font-mono text-xs"
                      />
                    </div>
                  </div>
                  <div className="mt-3">
                    <label className="mb-1 block text-xs font-medium text-slate-700">Admin Notes</label>
                    <input
                      value={createForm.admin_notes}
                      onChange={(e) => setCreateForm((p) => ({ ...p, admin_notes: e.target.value }))}
                      className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
                    />
                  </div>
                </div>

                {/* Live Summary Box */}
                <div className="rounded-xl border border-emerald-200 bg-emerald-50/70 p-4 text-sm">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <div className="text-xs font-bold uppercase text-emerald-800">Provisioning Summary</div>
                      <div className="text-slate-700">
                        {selectedPlanObj?.name} Plan &bull; Max {createForm.vehicle_limit} active vehicles &bull;{' '}
                        {createForm.subscription_status}
                      </div>
                    </div>
                    <div className="text-right">
                      <div className="text-xl font-extrabold text-emerald-800">
                        ₹{formatInr(estimatedMonthlyValue)}/month
                      </div>
                      <div className="text-[11px] text-emerald-700">+ 18% GST billed separately</div>
                    </div>
                  </div>
                </div>

                {createError && (
                  <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">{createError}</div>
                )}

                <div className="flex justify-end gap-2.5 pt-2">
                  <button
                    type="button"
                    onClick={handleCloseCreate}
                    className="rounded-lg border border-slate-200 px-4 py-2 text-sm font-medium text-slate-700"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={creating}
                    className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-5 py-2 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
                  >
                    <Building2 size={15} />
                    {creating ? 'Provisioning...' : 'Provision Company & Generate Invite'}
                  </button>
                </div>
              </form>
            )}
          </div>
        </div>
      )}

      {/* Company Detail & Subscription Management Modal */}
      {(detailData || detailLoading) && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs">
          <div className="max-h-[92vh] w-full max-w-3xl overflow-y-auto rounded-2xl bg-white p-6 shadow-2xl">
            {detailLoading && !detailData ? (
              <div className="flex h-40 items-center justify-center">
                <div className="h-8 w-8 animate-spin rounded-full border-b-2 border-emerald-600" />
              </div>
            ) : detailData ? (
              <div className="space-y-6">
                <div className="flex items-start justify-between border-b border-slate-100 pb-4">
                  <div>
                    <div className="text-xs font-bold uppercase text-emerald-700">
                      Company #{detailData.company.id}
                    </div>
                    <h2 className="text-xl font-bold text-slate-900">{detailData.company.company_name}</h2>
                    <div className="text-xs text-slate-500">
                      {detailData.company.owner_name} &bull; {detailData.company.email} &bull;{' '}
                      {detailData.company.mobile_number}
                    </div>
                  </div>
                  <button onClick={() => setDetailData(null)} className="rounded-lg p-1 text-slate-400 hover:bg-slate-100">
                    <X size={20} />
                  </button>
                </div>

                {/* Usage Snapshot */}
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <div className="rounded-xl border border-slate-200 p-3.5">
                    <div className="text-xs text-slate-500">Current Vehicle Usage</div>
                    <div className="mt-0.5 text-lg font-bold text-slate-900">
                      {detailData.subscription.active_vehicles} / {detailData.subscription.vehicle_limit} Active
                    </div>
                    {detailData.subscription.is_over_limit && (
                      <div className="text-[11px] font-semibold text-amber-700">Over limit — new activations blocked</div>
                    )}
                  </div>
                  <div className="rounded-xl border border-slate-200 p-3.5">
                    <div className="text-xs text-slate-500">Monthly Subscription Value</div>
                    <div className="mt-0.5 text-lg font-bold text-emerald-700">
                      ₹{formatInr(detailData.subscription.monthly_amount)}/mo
                    </div>
                  </div>
                  <div className="rounded-xl border border-slate-200 p-3.5">
                    <div className="text-xs text-slate-500">Onboarding Access</div>
                    <button
                      type="button"
                      onClick={() => handleRegenerateInvite(detailData.company.id)}
                      className="mt-1 inline-flex items-center gap-1 text-xs font-semibold text-emerald-700 hover:underline"
                    >
                      <Link2 size={13} /> Regenerate Setup Link
                    </button>
                  </div>
                </div>

                {regeneratedLink && (
                  <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs">
                    <div className="font-semibold text-emerald-900">Fresh Single-Use Onboarding Link:</div>
                    <div className="mt-1 flex items-center gap-2">
                      <input
                        readOnly
                        value={regeneratedLink}
                        className="w-full rounded border border-emerald-200 bg-white px-2.5 py-1.5 font-mono"
                      />
                      <button
                        type="button"
                        onClick={() => copyText(regeneratedLink)}
                        className="rounded bg-emerald-600 px-3 py-1.5 font-semibold text-white"
                      >
                        Copy
                      </button>
                    </div>
                  </div>
                )}

                {/* Edit Subscription Form */}
                <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 space-y-3">
                  <div className="text-sm font-bold text-slate-900">Edit Company Subscription</div>
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                    <div>
                      <label className="mb-1 block text-xs font-medium text-slate-700">Plan</label>
                      <select
                        value={editSub.plan_code}
                        onChange={(e) => setEditSub((p) => ({ ...p, plan_code: e.target.value }))}
                        className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm"
                      >
                        {plans.map((p) => (
                          <option key={p.plan_code} value={p.plan_code}>
                            {p.name} (₹{p.price_per_vehicle}/truck)
                          </option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label className="mb-1 block text-xs font-medium text-slate-700">Vehicle Limit</label>
                      <input
                        type="number"
                        min={1}
                        max={50000}
                        value={editSub.vehicle_limit}
                        onChange={(e) => setEditSub((p) => ({ ...p, vehicle_limit: Number(e.target.value) || 1 }))}
                        className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm font-semibold"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block text-xs font-medium text-slate-700">Status</label>
                      <select
                        value={editSub.subscription_status}
                        onChange={(e) => setEditSub((p) => ({ ...p, subscription_status: e.target.value }))}
                        className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm"
                      >
                        <option value="ACTIVE">ACTIVE</option>
                        <option value="TRIAL">TRIAL</option>
                        <option value="SUSPENDED">SUSPENDED</option>
                        <option value="EXPIRED">EXPIRED</option>
                      </select>
                    </div>
                    <div>
                      <label className="mb-1 block text-xs font-medium text-slate-700">Start Date</label>
                      <input
                        type="date"
                        value={editSub.start_date}
                        onChange={(e) => setEditSub((p) => ({ ...p, start_date: e.target.value }))}
                        className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block text-xs font-medium text-slate-700">Expiry Date</label>
                      <input
                        type="date"
                        disabled={editSub.clear_expiry_date}
                        value={editSub.expiry_date}
                        onChange={(e) => setEditSub((p) => ({ ...p, expiry_date: e.target.value }))}
                        className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm disabled:bg-slate-100"
                      />
                      <label className="mt-1 flex items-center gap-1.5 text-[11px] text-slate-600">
                        <input
                          type="checkbox"
                          checked={editSub.clear_expiry_date}
                          onChange={(e) => setEditSub((p) => ({ ...p, clear_expiry_date: e.target.checked }))}
                        />
                        No expiry (ongoing)
                      </label>
                    </div>
                    <div>
                      <label className="mb-1 block text-xs font-medium text-slate-700">Change Reason</label>
                      <input
                        placeholder="e.g., Upgraded to Growth + 15 trucks"
                        value={editSub.change_reason}
                        onChange={(e) => setEditSub((p) => ({ ...p, change_reason: e.target.value }))}
                        className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm"
                      />
                    </div>
                  </div>
                  {subMsg && <div className="text-xs font-semibold text-emerald-700">{subMsg}</div>}
                  <div className="flex justify-end">
                    <button
                      type="button"
                      onClick={handleSaveSubscription}
                      disabled={savingSub}
                      className="rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
                    >
                      {savingSub ? 'Updating...' : 'Save Subscription Changes'}
                    </button>
                  </div>
                </div>

                {/* History */}
                <div>
                  <h3 className="text-sm font-bold text-slate-900">Subscription Change History</h3>
                  <div className="mt-2 max-h-48 overflow-y-auto rounded-lg border border-slate-200">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-50 text-slate-500">
                        <tr>
                          <th className="px-3 py-2">When</th>
                          <th className="px-3 py-2">Plan</th>
                          <th className="px-3 py-2">Limit</th>
                          <th className="px-3 py-2">Status</th>
                          <th className="px-3 py-2">Reason</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {(detailData.history || []).map((h: any) => (
                          <tr key={h.id}>
                            <td className="px-3 py-2 text-slate-500">{new Date(h.created_at).toLocaleString()}</td>
                            <td className="px-3 py-2 font-semibold">
                              {h.previous_plan_code ? `${h.previous_plan_code} → ` : ''}
                              {h.new_plan_code}
                            </td>
                            <td className="px-3 py-2">
                              {h.previous_vehicle_limit != null ? `${h.previous_vehicle_limit} → ` : ''}
                              {h.new_vehicle_limit}
                            </td>
                            <td className="px-3 py-2">
                              {h.previous_status ? `${h.previous_status} → ` : ''}
                              {h.new_status}
                            </td>
                            <td className="px-3 py-2 text-slate-600">{h.change_reason || '—'}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              </div>
            ) : null}
          </div>
        </div>
      )}
    </div>
  );
}
