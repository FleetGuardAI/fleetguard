import { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  AlertCircle,
  Building2,
  CheckCircle2,
  ClipboardList,
  Clock,
  RefreshCw,
  ShieldAlert,
  Ticket,
  Truck,
  Users as UsersIcon,
  Route as RouteIcon,
} from 'lucide-react';
import { adminDashboardApi, getApiErrorMessage } from '../api';

type DateRangeKey = '7d' | '30d' | '90d' | '1y';

function formatInr(v: number) {
  return new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 }).format(v || 0);
}

function BarSparkChart({
  title,
  subtitle,
  data,
  valueKey = 'count',
  secondaryKey,
  emptyLabel,
}: {
  title: string;
  subtitle: string;
  data: any[];
  valueKey?: string;
  secondaryKey?: string;
  emptyLabel: string;
}) {
  const maxVal = Math.max(
    1,
    ...data.map((d) => Math.max(Number(d[valueKey] || 0), secondaryKey ? Number(d[secondaryKey] || 0) : 0))
  );
  const totalSum = data.reduce(
    (acc, d) => acc + Number(d[valueKey] || 0) + (secondaryKey ? Number(d[secondaryKey] || 0) : 0),
    0
  );

  return (
    <div className="rounded-2xl border border-slate-200/90 bg-white/95 p-5 shadow-xs">
      <div className="flex items-start justify-between gap-2 mb-4">
        <div>
          <h3 className="text-sm font-bold text-slate-900">{title}</h3>
          <p className="text-xs text-slate-500">{subtitle}</p>
        </div>
        {secondaryKey && (
          <div className="flex items-center gap-3 text-[11px] font-medium text-slate-600">
            <span className="inline-flex items-center gap-1">
              <span className="h-2.5 w-2.5 rounded-xs bg-emerald-600" /> Vehicles
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="h-2.5 w-2.5 rounded-xs bg-teal-400" /> Trips
            </span>
          </div>
        )}
      </div>

      {data.length === 0 || totalSum === 0 ? (
        <div className="flex h-40 items-center justify-center rounded-xl border border-dashed border-slate-200 bg-slate-50/50 text-xs text-slate-500">
          {emptyLabel}
        </div>
      ) : (
        <div className="space-y-2">
          <div className="flex h-40 items-end gap-1.5 pt-4">
            {data.map((d, idx) => {
              const primary = Number(d[valueKey] || 0);
              const secondary = secondaryKey ? Number(d[secondaryKey] || 0) : 0;
              const h1 = Math.max(primary > 0 ? 8 : 2, Math.round((primary / maxVal) * 100));
              const h2 = secondaryKey
                ? Math.max(secondary > 0 ? 8 : 2, Math.round((secondary / maxVal) * 100))
                : 0;
              return (
                <div
                  key={`${d.label}-${idx}`}
                  className="group relative flex flex-1 items-end justify-center gap-0.5 h-full"
                  title={`${d.label}: ${primary}${secondaryKey ? ` users, ${secondary} trips` : ''}`}
                >
                  <div
                    className={`w-full max-w-[14px] rounded-t transition-all ${
                      primary > 0 ? 'bg-emerald-600 group-hover:bg-emerald-700' : 'bg-slate-200'
                    }`}
                    style={{ height: `${h1}%` }}
                  />
                  {secondaryKey && (
                    <div
                      className={`w-full max-w-[14px] rounded-t transition-all ${
                        secondary > 0 ? 'bg-teal-400 group-hover:bg-teal-500' : 'bg-slate-100'
                      }`}
                      style={{ height: `${h2}%` }}
                    />
                  )}
                </div>
              );
            })}
          </div>
          <div className="flex justify-between text-[10px] font-mono text-slate-400 border-t border-slate-100 pt-1.5">
            <span>{data[0]?.label}</span>
            <span>{data[Math.floor(data.length / 2)]?.label}</span>
            <span>{data[data.length - 1]?.label}</span>
          </div>
        </div>
      )}
    </div>
  );
}

export default function Dashboard() {
  const [range, setRange] = useState<DateRangeKey>('30d');
  const [metrics, setMetrics] = useState<any>(null);
  const [activities, setActivities] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const fetchDashboardData = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [metricsRes, activityRes] = await Promise.all([
        adminDashboardApi.getMetrics(range),
        adminDashboardApi.getRecentActivity(),
      ]);
      setMetrics(metricsRes.data);
      setActivities(Array.isArray(activityRes.data) ? activityRes.data : []);
    } catch (err) {
      setError(getApiErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [range]);

  useEffect(() => {
    void fetchDashboardData();
  }, [fetchDashboardData]);

  const platform = metrics?.platform || {};
  const charts = metrics?.charts || {};
  const statusBreakdown: any[] = charts.company_status_breakdown || [];
  const planDist: any[] = charts.subscription_distribution || [];
  const totalDistCount = Math.max(
    1,
    planDist.reduce((acc, p) => acc + Number(p.count || 0), 0)
  );
  const totalStatusCount = Math.max(
    1,
    statusBreakdown.reduce((acc, s) => acc + Number(s.count || 0), 0)
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">Platform Intelligence Dashboard</h1>
          <p className="mt-1 text-sm text-slate-500">
            Live cross-tenant fleet metrics, subscription distribution, and operational workload.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <div className="inline-flex rounded-xl border border-slate-200 bg-white p-1 shadow-xs">
            {(['7d', '30d', '90d', '1y'] as DateRangeKey[]).map((key) => (
              <button
                key={key}
                type="button"
                onClick={() => setRange(key)}
                className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                  range === key
                    ? 'bg-emerald-600 text-white shadow-xs'
                    : 'text-slate-600 hover:bg-slate-100'
                }`}
              >
                {key.toUpperCase()}
              </button>
            ))}
          </div>
          <button
            type="button"
            onClick={fetchDashboardData}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 shadow-xs hover:bg-slate-50"
          >
            <RefreshCw size={14} className={loading ? 'animate-spin' : ''} />
            Refresh
          </button>
        </div>
      </div>

      {error ? (
        <div className="rounded-2xl border border-red-200 bg-red-50 p-6 text-center">
          <AlertCircle className="mx-auto h-9 w-9 text-red-500" />
          <p className="mt-2 text-sm font-semibold text-red-800">{error}</p>
          <button
            type="button"
            onClick={fetchDashboardData}
            className="mt-4 rounded-lg bg-red-600 px-4 py-2 text-xs font-semibold text-white hover:bg-red-700"
          >
            Retry Loading Metrics
          </button>
        </div>
      ) : loading && !metrics ? (
        <div className="space-y-6 animate-pulse">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {[0, 1, 2, 3, 4, 5, 6, 7].map((i) => (
              <div key={i} className="h-28 rounded-2xl border border-slate-200 bg-white p-5">
                <div className="h-3 w-24 rounded bg-slate-200" />
                <div className="mt-4 h-7 w-16 rounded bg-emerald-100" />
              </div>
            ))}
          </div>
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
            <div className="h-60 rounded-2xl border border-slate-200 bg-white" />
            <div className="h-60 rounded-2xl border border-slate-200 bg-white" />
          </div>
        </div>
      ) : (
        <>
          {/* Primary Platform KPIs */}
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-2xl border border-emerald-200/80 bg-white p-5 shadow-xs">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold uppercase tracking-wider text-slate-500">Registered Companies</span>
                <Building2 size={18} className="text-emerald-600" />
              </div>
              <div className="mt-2 text-3xl font-extrabold text-slate-900">{platform.total_companies ?? 0}</div>
              <div className="mt-1 text-xs text-slate-500">
                <span className="font-semibold text-emerald-700">{platform.active_companies ?? 0} active</span> &bull;{' '}
                <span className="font-semibold text-red-600">{platform.suspended_companies ?? 0} suspended</span>
              </div>
            </div>

            <div className="rounded-2xl border border-slate-200/90 bg-white p-5 shadow-xs">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold uppercase tracking-wider text-slate-500">Platform Users</span>
                <UsersIcon size={18} className="text-emerald-600" />
              </div>
              <div className="mt-2 text-3xl font-extrabold text-slate-900">{platform.total_users ?? 0}</div>
              <div className="mt-1 text-xs text-slate-500">Registered fleet owners, staff &amp; drivers</div>
            </div>

            <div className="rounded-2xl border border-slate-200/90 bg-white p-5 shadow-xs">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold uppercase tracking-wider text-slate-500">Registered Vehicles</span>
                <Truck size={18} className="text-emerald-600" />
              </div>
              <div className="mt-2 text-3xl font-extrabold text-slate-900">{platform.total_vehicles ?? 0}</div>
              <div className="mt-1 text-xs text-slate-500">
                Across {platform.active_subscriptions ?? 0} active subscriptions
              </div>
            </div>

            <div className="rounded-2xl border border-slate-200/90 bg-white p-5 shadow-xs">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold uppercase tracking-wider text-slate-500">Total Trips</span>
                <RouteIcon size={18} className="text-emerald-600" />
              </div>
              <div className="mt-2 text-3xl font-extrabold text-slate-900">{platform.total_trips ?? 0}</div>
              <div className="mt-1 text-xs text-slate-500">
                Active SaaS MRR:{' '}
                <span className="font-bold text-emerald-700">₹{formatInr(platform.total_active_mrr || 0)}/mo</span>
              </div>
            </div>
          </div>

          {/* Operational Workload Strip */}
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="flex items-center gap-3.5 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs">
              <div className="rounded-xl bg-amber-50 p-2.5 text-amber-600">
                <ClipboardList size={19} />
              </div>
              <div>
                <div className="text-xs font-semibold text-slate-500">Pending Plan Requests</div>
                <div className="text-xl font-bold text-slate-900">{platform.pending_plan_requests ?? 0}</div>
              </div>
            </div>

            <div className="flex items-center gap-3.5 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs">
              <div className="rounded-xl bg-blue-50 p-2.5 text-blue-600">
                <Ticket size={19} />
              </div>
              <div>
                <div className="text-xs font-semibold text-slate-500">Open Support Tickets</div>
                <div className="text-xl font-bold text-slate-900">{metrics?.open_tickets ?? 0}</div>
              </div>
            </div>

            <div className="flex items-center gap-3.5 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs">
              <div className="rounded-xl bg-emerald-50 p-2.5 text-emerald-600">
                <Clock size={19} />
              </div>
              <div>
                <div className="text-xs font-semibold text-slate-500">Pending Document Reviews</div>
                <div className="text-xl font-bold text-slate-900">{metrics?.pending_verifications ?? 0}</div>
              </div>
            </div>

            <div className="flex items-center gap-3.5 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs">
              <div className="rounded-xl bg-rose-50 p-2.5 text-rose-600">
                <ShieldAlert size={19} />
              </div>
              <div>
                <div className="text-xs font-semibold text-slate-500">Pending Password Resets</div>
                <div className="text-xl font-bold text-slate-900">{metrics?.pending_password_resets ?? 0}</div>
              </div>
            </div>
          </div>

          {/* Real Aggregated Charts */}
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
            <BarSparkChart
              title={`Company Registrations (${range.toUpperCase()})`}
              subtitle="Genuine tenant onboarding over the selected window"
              data={charts.company_registrations || []}
              emptyLabel="No new company registrations recorded in this period."
            />
            <BarSparkChart
              title={`User & Trip Activity (${range.toUpperCase()})`}
              subtitle="New user accounts and trips created across tenants"
              data={charts.user_and_trip_trends || []}
              valueKey="users"
              secondaryKey="trips"
              emptyLabel="No user or trip activity recorded in this period."
            />
          </div>

          {/* Status Breakdown + Subscription Distribution */}
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
            <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
              <h3 className="text-sm font-bold text-slate-900">Company Lifecycle Breakdown</h3>
              <p className="text-xs text-slate-500 mb-4">Active, pending, and suspended accounts</p>
              <div className="space-y-3">
                {statusBreakdown.map((item) => {
                  const pct = Math.round((Number(item.count || 0) / totalStatusCount) * 100);
                  const barColor =
                    item.label === 'Active'
                      ? 'bg-emerald-600'
                      : item.label === 'Suspended'
                        ? 'bg-red-500'
                        : 'bg-amber-500';
                  return (
                    <div key={item.label}>
                      <div className="flex justify-between text-xs font-medium mb-1">
                        <span className="text-slate-700">{item.label}</span>
                        <span className="font-bold text-slate-900">
                          {item.count} ({pct}%)
                        </span>
                      </div>
                      <div className="h-2.5 w-full rounded-full bg-slate-100 overflow-hidden">
                        <div className={`h-full rounded-full ${barColor}`} style={{ width: `${pct}%` }} />
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>

            <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
              <h3 className="text-sm font-bold text-slate-900">Subscription Plan Distribution</h3>
              <p className="text-xs text-slate-500 mb-4">Assigned company plans in PostgreSQL</p>
              {planDist.length === 0 ? (
                <div className="py-8 text-center text-xs text-slate-500">No subscription records found.</div>
              ) : (
                <div className="space-y-3">
                  {planDist.map((item) => {
                    const pct = Math.round((Number(item.count || 0) / totalDistCount) * 100);
                    return (
                      <div key={item.plan_code}>
                        <div className="flex justify-between text-xs font-medium mb-1">
                          <span className="text-slate-700">
                            {item.plan_name}{' '}
                            <span className="font-mono text-[10px] text-slate-400">({item.plan_code})</span>
                          </span>
                          <span className="font-bold text-slate-900">
                            {item.count} ({pct}%)
                          </span>
                        </div>
                        <div className="h-2.5 w-full rounded-full bg-slate-100 overflow-hidden">
                          <div className="h-full rounded-full bg-emerald-600" style={{ width: `${pct}%` }} />
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </div>

          {/* Genuine Recent Administrative Activity */}
          <div className="rounded-2xl border border-slate-200 bg-white shadow-xs overflow-hidden">
            <div className="flex items-center justify-between border-b border-slate-100 bg-slate-50/60 px-6 py-4">
              <div className="flex items-center gap-2">
                <Activity size={17} className="text-emerald-600" />
                <h2 className="text-base font-bold text-slate-900">Recent Administrative Activity</h2>
              </div>
              <span className="text-xs text-slate-500">Live audited operations</span>
            </div>
            <div className="p-6">
              {activities.length === 0 ? (
                <div className="py-8 text-center">
                  <CheckCircle2 className="mx-auto h-10 w-10 text-slate-300" />
                  <p className="mt-2 text-sm text-slate-500">No recent audited activity found.</p>
                </div>
              ) : (
                <div className="divide-y divide-slate-100">
                  {activities.map((activity) => (
                    <div key={activity.id} className="flex items-start justify-between gap-4 py-3 first:pt-0 last:pb-0">
                      <div className="flex items-start gap-3">
                        <span
                          className={`mt-1.5 h-2 w-2 rounded-full shrink-0 ${
                            activity.status === 'DENIED' || activity.status === 'FAILURE'
                              ? 'bg-red-500'
                              : 'bg-emerald-500'
                          }`}
                        />
                        <div>
                          <p className="text-sm text-slate-800">
                            <span className="font-semibold">{activity.actor_name}</span>{' '}
                            <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] font-bold text-slate-700">
                              {activity.action}
                            </span>{' '}
                            {activity.resource_type && (
                              <span className="text-xs text-slate-500">
                                {activity.resource_type} {activity.resource_id ? `#${activity.resource_id}` : ''}
                              </span>
                            )}
                          </p>
                          <p className="mt-0.5 text-xs text-slate-400">
                            {new Date(activity.timestamp).toLocaleString()}
                          </p>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
