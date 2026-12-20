import { useCallback, useEffect, useState } from 'react';
import {
  AlertCircle,
  BarChart3,
  Building2,
  Download,
  RefreshCw,
  Route,
  Truck,
  Users,
} from 'lucide-react';
import { adminReportsApi } from '../api';

interface PlanBreakdownItem {
  plan_code: string;
  plan_name: string;
  companies: number;
  mrr: number;
}

interface TopFleetItem {
  company_id: number;
  company_name: string;
  city?: string | null;
  state?: string | null;
  status: string;
  vehicle_count: number;
}

interface ReportsOverview {
  window_days: number;
  summary: {
    total_companies: number;
    new_companies_in_window: number;
    active_companies: number;
    suspended_companies: number;
    total_users: number;
    total_vehicles: number;
    active_vehicles: number;
    total_trips: number;
    trips_in_window: number;
    estimated_total_mrr: number;
  };
  plan_breakdown: PlanBreakdownItem[];
  request_funnel: Record<string, number>;
  support_summary: Record<string, number>;
  top_fleets: TopFleetItem[];
}

function formatInr(value: number): string {
  return Number(value || 0).toLocaleString('en-IN');
}

export default function Reports() {
  const [days, setDays] = useState<number>(30);
  const [data, setData] = useState<ReportsOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);

  const loadReports = useCallback(async (windowDays: number) => {
    setLoading(true);
    setError(null);
    try {
      const res = await adminReportsApi.getOverview(windowDays);
      setData(res.data);
    } catch (err: any) {
      setError(err?.response?.data?.detail || 'Failed to load platform analytics and reports.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadReports(days);
  }, [days, loadReports]);

  const handleExportCsv = async () => {
    setExporting(true);
    try {
      const res = await adminReportsApi.exportCsv();
      const blob = new Blob([res.data], { type: 'text/csv;charset=utf-8;' });
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'vahan-platform-companies-report.csv';
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      window.URL.revokeObjectURL(url);
    } catch (err: any) {
      setError(err?.response?.data?.detail || 'Failed to export CSV report.');
    } finally {
      setExporting(false);
    }
  };

  const s = data?.summary;
  const maxFleetVehicles = Math.max(
    1,
    ...(data?.top_fleets || []).map((f) => Number(f.vehicle_count || 0))
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">
            Platform Reports &amp; Analytics
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            Live multi-tenant fleet utilization, subscription mix, and operational volumes across all registered companies.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <div className="inline-flex rounded-xl border border-slate-200 bg-white p-1 shadow-xs">
            {[7, 30, 90, 365].map((opt) => (
              <button
                key={opt}
                type="button"
                onClick={() => setDays(opt)}
                className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors ${
                  days === opt
                    ? 'bg-emerald-600 text-white'
                    : 'text-slate-600 hover:bg-slate-50'
                }`}
              >
                {opt === 365 ? '1 Year' : `${opt}D`}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={() => loadReports(days)}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            <RefreshCw size={14} className={loading ? 'animate-spin' : ''} />
            Refresh
          </button>

          <button
            type="button"
            onClick={handleExportCsv}
            disabled={exporting || loading}
            className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white shadow-xs hover:bg-emerald-700 disabled:opacity-50"
          >
            <Download size={14} />
            {exporting ? 'Exporting...' : 'Export Companies CSV'}
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-center justify-between gap-4 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          <div className="flex items-center gap-2">
            <AlertCircle size={16} className="shrink-0" />
            <span>{error}</span>
          </div>
          <button
            type="button"
            onClick={() => loadReports(days)}
            className="rounded-lg border border-red-200 bg-white px-3 py-1 text-xs font-semibold text-red-700 hover:bg-red-100"
          >
            Retry
          </button>
        </div>
      )}

      {loading ? (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {[1, 2, 3, 4].map((idx) => (
            <div key={idx} className="h-28 animate-pulse rounded-2xl border border-slate-200 bg-white p-5" />
          ))}
        </div>
      ) : data && s ? (
        <>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                  Registered Companies
                </span>
                <Building2 size={18} className="text-emerald-600" />
              </div>
              <div className="mt-2 text-3xl font-extrabold text-slate-900">
                {formatInr(s.total_companies)}
              </div>
              <div className="mt-1 text-xs text-slate-500">
                {s.active_companies} active &bull; {s.suspended_companies} suspended &bull; +{s.new_companies_in_window} in {days}d
              </div>
            </div>

            <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                  Fleet Vehicles
                </span>
                <Truck size={18} className="text-emerald-600" />
              </div>
              <div className="mt-2 text-3xl font-extrabold text-slate-900">
                {formatInr(s.total_vehicles)}
              </div>
              <div className="mt-1 text-xs text-slate-500">
                {formatInr(s.active_vehicles)} currently active across tenants
              </div>
            </div>

            <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                  Platform Users &amp; Trips
                </span>
                <Route size={18} className="text-emerald-600" />
              </div>
              <div className="mt-2 text-3xl font-extrabold text-slate-900">
                {formatInr(s.total_trips)}
              </div>
              <div className="mt-1 text-xs text-slate-500">
                {formatInr(s.trips_in_window)} trips in {days}d &bull; {formatInr(s.total_users)} tenant users
              </div>
            </div>

            <div className="rounded-2xl border border-emerald-200 bg-emerald-50/40 p-5 shadow-xs">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold uppercase tracking-wider text-emerald-700">
                  Estimated Active MRR
                </span>
                <BarChart3 size={18} className="text-emerald-600" />
              </div>
              <div className="mt-2 text-3xl font-extrabold text-emerald-900">
                ₹{formatInr(s.estimated_total_mrr)}
              </div>
              <div className="mt-1 text-xs text-emerald-700">
                Computed directly from active company subscriptions
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            {/* Subscription Plan Mix */}
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
              <h2 className="text-base font-bold text-slate-900">Subscription Plan Mix</h2>
              <p className="mt-0.5 text-xs text-slate-500">
                Company distribution and monthly recurring revenue by assigned plan.
              </p>

              {data.plan_breakdown.length === 0 ? (
                <div className="py-10 text-center text-sm text-slate-400">
                  No active subscription assignments found.
                </div>
              ) : (
                <div className="mt-5 space-y-4">
                  {data.plan_breakdown.map((plan) => (
                    <div
                      key={plan.plan_code}
                      className="flex items-center justify-between rounded-xl border border-slate-100 bg-slate-50/70 px-4 py-3"
                    >
                      <div>
                        <div className="text-sm font-bold text-slate-900">
                          {plan.plan_name}{' '}
                          <span className="ml-1 rounded bg-slate-200 px-1.5 py-0.5 font-mono text-[10px] text-slate-700">
                            {plan.plan_code}
                          </span>
                        </div>
                        <div className="text-xs text-slate-500">
                          {formatInr(plan.companies)} companies
                        </div>
                      </div>
                      <div className="text-right">
                        <div className="text-sm font-bold text-emerald-700">
                          ₹{formatInr(plan.mrr)}/mo
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* Lead & Support Funnels */}
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs space-y-6">
              <div>
                <h2 className="text-base font-bold text-slate-900">Subscription Request Funnel</h2>
                <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-3">
                  {Object.keys(data.request_funnel || {}).length === 0 ? (
                    <div className="col-span-full py-4 text-sm text-slate-400">
                      No subscription requests recorded yet.
                    </div>
                  ) : (
                    Object.entries(data.request_funnel).map(([statusKey, count]) => (
                      <div
                        key={statusKey}
                        className="rounded-xl border border-slate-100 bg-slate-50 px-3.5 py-2.5"
                      >
                        <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                          {statusKey.replace('_', ' ')}
                        </div>
                        <div className="mt-1 text-xl font-bold text-slate-900">{count}</div>
                      </div>
                    ))
                  )}
                </div>
              </div>

              <div className="border-t border-slate-100 pt-5">
                <h3 className="text-sm font-bold text-slate-900">Support Tickets by Status</h3>
                <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
                  {Object.keys(data.support_summary || {}).length === 0 ? (
                    <div className="col-span-full py-2 text-sm text-slate-400">
                      No support tickets found.
                    </div>
                  ) : (
                    Object.entries(data.support_summary).map(([st, cnt]) => (
                      <div
                        key={st}
                        className="rounded-xl border border-slate-100 bg-slate-50 px-3 py-2"
                      >
                        <div className="text-[10px] font-semibold uppercase text-slate-400">
                          {st.replace('_', ' ')}
                        </div>
                        <div className="mt-0.5 text-lg font-bold text-slate-800">{cnt}</div>
                      </div>
                    ))
                  )}
                </div>
              </div>
            </div>
          </div>

          {/* Top Fleets */}
          <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-base font-bold text-slate-900">Top Fleet Operators by Vehicle Count</h2>
                <p className="mt-0.5 text-xs text-slate-500">
                  Real vehicle counts aggregated per company from the production fleet registry.
                </p>
              </div>
              <Users size={18} className="text-slate-400" />
            </div>

            {data.top_fleets.length === 0 ? (
              <div className="py-10 text-center text-sm text-slate-400">
                No companies with registered vehicles yet.
              </div>
            ) : (
              <div className="mt-5 space-y-3">
                {data.top_fleets.map((fleet) => {
                  const pct = Math.max(4, Math.round((fleet.vehicle_count / maxFleetVehicles) * 100));
                  return (
                    <div key={fleet.company_id} className="space-y-1">
                      <div className="flex items-center justify-between text-xs">
                        <div className="font-semibold text-slate-800">
                          {fleet.company_name}
                          {fleet.city || fleet.state ? (
                            <span className="ml-2 font-normal text-slate-400">
                              {[fleet.city, fleet.state].filter(Boolean).join(', ')}
                            </span>
                          ) : null}
                        </div>
                        <div className="flex items-center gap-2">
                          <span
                            className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                              fleet.status === 'ACTIVE'
                                ? 'bg-emerald-50 text-emerald-700'
                                : 'bg-amber-50 text-amber-700'
                            }`}
                          >
                            {fleet.status}
                          </span>
                          <span className="font-bold text-slate-900">{fleet.vehicle_count} vehicles</span>
                        </div>
                      </div>
                      <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100">
                        <div
                          className="h-full rounded-full bg-emerald-500 transition-all"
                          style={{ width: `${pct}%` }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </>
      ) : null}
    </div>
  );
}
