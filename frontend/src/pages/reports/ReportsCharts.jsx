import React from 'react';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { AlertTriangle, BarChart3, RefreshCw } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { Loader } from '@/components/ui/Loader';

const PALETTE = ['#0F9D58', '#2563EB', '#F59E0B', '#7C3AED', '#0D9488', '#EC4899', '#DC2626', '#64748B'];
const EXPENSE_PALETTE = ['#2563EB', '#F59E0B', '#7C3AED', '#0D9488', '#EC4899', '#EF4444', '#0F9D58', '#64748B'];
const BAR_CURSOR = { fill: 'rgba(15, 23, 42, 0.04)' };

export function formatINR(val) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return '—';
  const n = Number(val);
  return `₹${n.toLocaleString('en-IN', { maximumFractionDigits: 2 })}`;
}

function formatAxisINR(v) {
  const n = Number(v || 0);
  if (n === 0) return '₹0';
  if (Math.abs(n) < 1000) return `₹${Math.round(n)}`;
  const k = n / 1000;
  const formatted = Math.abs(n) < 10000 && Math.round(k * 10) % 10 !== 0 ? k.toFixed(1) : Math.round(k);
  return `₹${formatted}k`;
}

function ChartTooltip({ active, payload, label, currency = false, unit = '', totalForPct = null }) {
  if (!active || !payload || payload.length === 0) return null;
  const firstRow = payload[0]?.payload;
  const rawRoutes = Array.isArray(firstRow?.raw_routes) ? firstRow.raw_routes : [];
  return (
    <div className="bg-white/95 backdrop-blur-sm border border-slate-200 rounded-xl shadow-lg p-3 text-xs space-y-1 max-w-xs">
      {label && <div className="font-bold text-slate-900 border-b border-slate-100 pb-1">{label}</div>}
      {rawRoutes.length > 0 && rawRoutes.some((rr) => rr !== label) && (
        <div className="text-[10px] text-slate-500 pb-1 border-b border-slate-100 space-y-0.5">
          {rawRoutes.slice(0, 3).map((rr) => (
            <div key={rr} className="truncate">{rr}</div>
          ))}
        </div>
      )}
      {payload.map((entry, idx) => {
        const numVal = Number(entry.value || 0);
        const pct = totalForPct && totalForPct > 0 ? ((numVal / totalForPct) * 100).toFixed(1) : null;
        return (
          <div key={`${entry.name}-${idx}`} className="flex items-center justify-between gap-4">
            <span className="flex items-center gap-1.5 text-slate-600">
              <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ backgroundColor: entry.color || PALETTE[idx % PALETTE.length] }} />
              {entry.name}
            </span>
            <span className="font-bold text-slate-900 tabular-nums">
              {currency
                ? formatINR(entry.value)
                : `${entry.value ?? '—'}${unit ? ` ${unit}` : ''}`}
              {pct !== null ? ` (${pct}%)` : ''}
            </span>
          </div>
        );
      })}
    </div>
  );
}

export function AnalyticsChartCard({
  title,
  subtitle,
  periodLabel,
  loading = false,
  error = null,
  onRetry,
  empty = false,
  emptyMessage = 'No recorded data available for the selected filters.',
  emptyAction = null,
  height = 280,
  emptyHeight = null,
  children,
}) {
  const effectiveEmptyHeight = emptyHeight ?? height;
  return (
    <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm flex flex-col min-w-0">
      <div className="flex items-start justify-between gap-3 mb-4">
        <div className="min-w-0">
          <h3 className="text-sm font-bold text-slate-900">{title}</h3>
          {subtitle && <p className="text-xs text-slate-500 mt-0.5">{subtitle}</p>}
        </div>
        {periodLabel && (
          <span className="px-2.5 py-0.5 rounded-full bg-emerald-50 text-[#087540] border border-emerald-200 text-[11px] font-semibold shrink-0">
            {periodLabel}
          </span>
        )}
      </div>

      {error ? (
        <div className="flex-1 flex flex-col items-center justify-center py-8 text-center">
          <AlertTriangle className="w-8 h-8 text-amber-500 mb-2" />
          <p className="text-xs font-semibold text-slate-800">{error.message || 'Chart failed to load.'}</p>
          {onRetry && (
            <Button variant="outline" size="sm" onClick={onRetry} className="mt-2 gap-1 text-xs">
              <RefreshCw className="w-3 h-3" /> Retry
            </Button>
          )}
        </div>
      ) : loading ? (
        <div className="flex-1 flex items-center justify-center" style={{ minHeight: height }}>
          <Loader size="md" />
        </div>
      ) : empty ? (
        <div className="flex-1 flex flex-col items-center justify-center py-6 text-center text-slate-400" style={{ minHeight: effectiveEmptyHeight }}>
          <BarChart3 className="w-7 h-7 mb-2 opacity-50" />
          <p className="text-xs font-medium text-slate-500 max-w-xs">{emptyMessage}</p>
          {emptyAction && <div className="mt-3">{emptyAction}</div>}
        </div>
      ) : (
        <div style={{ width: '100%', height }}>
          <ResponsiveContainer width="100%" height="100%">
            {children}
          </ResponsiveContainer>
        </div>
      )}
    </div>
  );
}

export function RevenueVsExpenditureChart({ data = [], periodLabel, loading, error, onRetry }) {
  return (
    <AnalyticsChartCard
      title="Revenue vs Expenditure Trend"
      subtitle="Recognized completed trip revenue against approved & unlinked operating costs"
      periodLabel={periodLabel}
      loading={loading}
      error={error}
      onRetry={onRetry}
      empty={!data || data.length === 0}
    >
      <AreaChart data={data}>
        <defs>
          <linearGradient id="revFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="5%" stopColor="#0F9D58" stopOpacity={0.25} />
            <stop offset="95%" stopColor="#0F9D58" stopOpacity={0.0} />
          </linearGradient>
          <linearGradient id="expFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="5%" stopColor="#D97706" stopOpacity={0.2} />
            <stop offset="95%" stopColor="#D97706" stopOpacity={0.0} />
          </linearGradient>
        </defs>
        <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
        <XAxis dataKey="period" tick={{ fontSize: 11, fill: '#64748B' }} />
        <YAxis tick={{ fontSize: 11, fill: '#64748B' }} tickFormatter={formatAxisINR} />
        <Tooltip content={<ChartTooltip currency />} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Area type="monotone" dataKey="revenue" name="Revenue (INR)" stroke="#0F9D58" strokeWidth={2.5} fill="url(#revFill)" />
        <Area type="monotone" dataKey="expenditure" name="Expenditure (INR)" stroke="#D97706" strokeWidth={2} fill="url(#expFill)" />
      </AreaChart>
    </AnalyticsChartCard>
  );
}

export function MonthlyProfitLossChart({ data = [], periodLabel, loading, error, onRetry }) {
  return (
    <AnalyticsChartCard
      title="Profit & Loss Performance"
      subtitle="Period-by-period realized revenue, expenditure, and net operating profit"
      periodLabel={periodLabel}
      loading={loading}
      error={error}
      onRetry={onRetry}
      empty={!data || data.length === 0}
    >
      <BarChart data={data}>
        <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
        <XAxis dataKey="period" tick={{ fontSize: 11, fill: '#64748B' }} />
        <YAxis tick={{ fontSize: 11, fill: '#64748B' }} tickFormatter={formatAxisINR} />
        <Tooltip content={<ChartTooltip currency />} cursor={BAR_CURSOR} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Bar dataKey="revenue" name="Revenue" fill="#0F9D58" radius={[4, 4, 0, 0]} maxBarSize={44} />
        <Bar dataKey="expenditure" name="Expenses" fill="#F59E0B" radius={[4, 4, 0, 0]} maxBarSize={44} />
        <Bar dataKey="profit" name="Net Profit" fill="#2563EB" radius={[4, 4, 0, 0]} maxBarSize={44} />
      </BarChart>
    </AnalyticsChartCard>
  );
}

export function FleetUtilizationChart({ data = [], periodLabel, loading, error, onRetry, definition }) {
  const valid = (data || []).filter((d) => d.utilization_pct !== null && d.utilization_pct !== undefined);
  return (
    <AnalyticsChartCard
      title="Fleet Utilization Trend (%)"
      subtitle={definition || 'Active vehicle-days divided by total available vehicle-days per period'}
      periodLabel={periodLabel}
      loading={loading}
      error={error}
      onRetry={onRetry}
      empty={valid.length === 0}
    >
      <AreaChart data={valid}>
        <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
        <XAxis dataKey="period" tick={{ fontSize: 11, fill: '#64748B' }} />
        <YAxis domain={[0, 100]} tick={{ fontSize: 11, fill: '#64748B' }} unit="%" />
        <Tooltip content={<ChartTooltip unit="%" />} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Area type="monotone" dataKey="utilization_pct" name="Utilization" stroke="#087540" fill="#DCFCE7" strokeWidth={2.5} />
      </AreaChart>
    </AnalyticsChartCard>
  );
}

export function FuelMileageTrendChart({ data = [], periodLabel, loading, error, onRetry }) {
  const valid = (data || []).filter((d) => d.fuel_mileage_kmpl !== null && d.fuel_mileage_kmpl !== undefined);
  return (
    <AnalyticsChartCard
      title="Fuel Mileage Trend (km/L)"
      subtitle="Computed from valid completed trip distances divided by verified fuel liters"
      periodLabel={periodLabel}
      loading={loading}
      error={error}
      onRetry={onRetry}
      empty={valid.length === 0}
      emptyMessage="Both completed trip distance and fuel fill records are needed to plot verified km/L."
    >
      <LineChart data={valid}>
        <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
        <XAxis dataKey="period" tick={{ fontSize: 11, fill: '#64748B' }} />
        <YAxis tick={{ fontSize: 11, fill: '#64748B' }} unit=" km/L" />
        <Tooltip content={<ChartTooltip unit="km/L" />} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Line type="monotone" dataKey="fuel_mileage_kmpl" name="Verified Mileage" stroke="#0F9D58" strokeWidth={2.5} dot={{ r: 4 }} />
      </LineChart>
    </AnalyticsChartCard>
  );
}

export function TripCompletionTrendChart({ data = [], periodLabel, loading, error, onRetry }) {
  return (
    <AnalyticsChartCard
      title="Trip Completion & Cancellation Trend"
      subtitle="Completed vs cancelled trip counts across periods"
      periodLabel={periodLabel}
      loading={loading}
      error={error}
      onRetry={onRetry}
      empty={!data || data.length === 0}
    >
      <BarChart data={data}>
        <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
        <XAxis dataKey="period" tick={{ fontSize: 11, fill: '#64748B' }} />
        <YAxis tick={{ fontSize: 11, fill: '#64748B' }} allowDecimals={false} />
        <Tooltip content={<ChartTooltip unit="trips" />} cursor={BAR_CURSOR} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Bar dataKey="completed_trips" stackId="a" name="Completed" fill="#0F9D58" maxBarSize={44} />
        <Bar dataKey="cancelled_trips" stackId="a" name="Cancelled" fill="#DC2626" radius={[4, 4, 0, 0]} maxBarSize={44} />
      </BarChart>
    </AnalyticsChartCard>
  );
}

export function CashFlowTrendChart({ data = [], periodLabel, loading, error, onRetry }) {
  return (
    <AnalyticsChartCard
      title="Cash Flow Trend (Inflows vs Outflows)"
      subtitle="Only confirmed COMPLETED payment transactions included"
      periodLabel={periodLabel}
      loading={loading}
      error={error}
      onRetry={onRetry}
      empty={!data || data.length === 0}
    >
      <BarChart data={data}>
        <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
        <XAxis dataKey="period" tick={{ fontSize: 11, fill: '#64748B' }} />
        <YAxis domain={[0, 'auto']} tick={{ fontSize: 11, fill: '#64748B' }} tickFormatter={formatAxisINR} />
        <Tooltip content={<ChartTooltip currency />} cursor={BAR_CURSOR} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Bar dataKey="received" name="Money Received" fill="#0F9D58" radius={[4, 4, 0, 0]} maxBarSize={44} />
        <Bar dataKey="paid" name="Payments Made" fill="#2563EB" radius={[4, 4, 0, 0]} maxBarSize={44} />
      </BarChart>
    </AnalyticsChartCard>
  );
}

export function ExpenseDistributionChart({ data = [], periodLabel, loading, error, onRetry }) {
  const totalAmount = (data || []).reduce((acc, item) => acc + Number(item.amount || 0), 0);
  return (
    <AnalyticsChartCard
      title="Expense Category Distribution"
      subtitle="Recognized expenditure share by expense group"
      periodLabel={periodLabel}
      loading={loading}
      error={error}
      onRetry={onRetry}
      empty={!data || data.length === 0}
    >
      <PieChart>
        <Pie
          data={data}
          dataKey="amount"
          nameKey="category"
          cx="50%"
          cy="44%"
          innerRadius={56}
          outerRadius={86}
          paddingAngle={3}
        >
          {data.map((_, idx) => (
            <Cell key={idx} fill={EXPENSE_PALETTE[idx % EXPENSE_PALETTE.length]} />
          ))}
        </Pie>
        <text x="50%" y="41%" textAnchor="middle" dominantBaseline="central" className="fill-slate-400 text-[10px] font-semibold">
          TOTAL
        </text>
        <text x="50%" y="48%" textAnchor="middle" dominantBaseline="central" className="fill-slate-900 text-sm font-extrabold">
          {formatINR(totalAmount)}
        </text>
        <Tooltip content={<ChartTooltip currency totalForPct={totalAmount} />} />
        <Legend
          wrapperStyle={{ fontSize: 11 }}
          formatter={(value, entry) => {
            const amt = Number(entry?.payload?.amount || 0);
            const pct = totalAmount > 0 ? ((amt / totalAmount) * 100).toFixed(1) : '0.0';
            return `${value}: ${formatINR(amt)} (${pct}%)`;
          }}
        />
      </PieChart>
    </AnalyticsChartCard>
  );
}

export function VehicleComparisonChart({ data = [], periodLabel, loading, error, onRetry }) {
  return (
    <AnalyticsChartCard
      title="Vehicle Profitability Comparison"
      subtitle="Top vehicles by realized revenue, expense, and net profit"
      periodLabel={periodLabel}
      loading={loading}
      error={error}
      onRetry={onRetry}
      empty={!data || data.length === 0}
    >
      <BarChart data={(data || []).slice(0, 10)}>
        <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
        <XAxis dataKey="registration_number" tick={{ fontSize: 11, fill: '#64748B' }} />
        <YAxis tick={{ fontSize: 11, fill: '#64748B' }} tickFormatter={formatAxisINR} />
        <Tooltip content={<ChartTooltip currency />} cursor={BAR_CURSOR} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Bar dataKey="revenue" name="Revenue" fill="#0F9D58" radius={[4, 4, 0, 0]} maxBarSize={44} />
        <Bar dataKey="total_expense" name="Expense" fill="#F59E0B" radius={[4, 4, 0, 0]} maxBarSize={44} />
        <Bar dataKey="profit" name="Net Profit" fill="#2563EB" radius={[4, 4, 0, 0]} maxBarSize={44} />
      </BarChart>
    </AnalyticsChartCard>
  );
}

export function DriverLeaderboardChart({ data = [], periodLabel, loading, error, onRetry }) {
  const scored = (data || [])
    .filter((d) => d.status !== 'unranked' && d.performance_score !== null && d.performance_score !== undefined)
    .slice(0, 10);
  return (
    <AnalyticsChartCard
      title="Driver Performance Score Comparison"
      subtitle="Weighted score computed solely from verified trips, OTD, fuel & telemetry"
      periodLabel={periodLabel}
      loading={loading}
      error={error}
      onRetry={onRetry}
      empty={scored.length === 0}
      emptyMessage="Complete at least 1 trip with verified operational metrics to rank drivers."
    >
      <BarChart data={scored}>
        <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
        <XAxis dataKey="name" tick={{ fontSize: 11, fill: '#64748B' }} />
        <YAxis domain={[0, 100]} tick={{ fontSize: 11, fill: '#64748B' }} />
        <Tooltip content={<ChartTooltip unit="pts" />} cursor={BAR_CURSOR} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Bar dataKey="performance_score" name="Performance Score" fill="#087540" radius={[4, 4, 0, 0]} maxBarSize={44} />
      </BarChart>
    </AnalyticsChartCard>
  );
}

export function MaintenanceCostTrendChart({ data = [], periodLabel, loading, error, onRetry, emptyAction = null }) {
  return (
    <AnalyticsChartCard
      title="Maintenance Expenditure Trend"
      subtitle="Preventive scheduled service vs unscheduled breakdown repair cost"
      periodLabel={periodLabel}
      loading={loading}
      error={error}
      onRetry={onRetry}
      empty={!data || data.length === 0}
      emptyMessage="No completed maintenance or breakdown service records in this window."
      emptyAction={emptyAction}
      emptyHeight={150}
    >
      <BarChart data={data}>
        <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
        <XAxis dataKey="period" tick={{ fontSize: 11, fill: '#64748B' }} />
        <YAxis tick={{ fontSize: 11, fill: '#64748B' }} tickFormatter={formatAxisINR} />
        <Tooltip content={<ChartTooltip currency />} cursor={BAR_CURSOR} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Bar dataKey="scheduled" stackId="m" name="Scheduled" fill="#0F9D58" maxBarSize={44} />
        <Bar dataKey="breakdown" stackId="m" name="Breakdown" fill="#DC2626" radius={[4, 4, 0, 0]} maxBarSize={44} />
      </BarChart>
    </AnalyticsChartCard>
  );
}

export function RouteProfitabilityChart({ data = [], periodLabel, loading, error, onRetry }) {
  return (
    <AnalyticsChartCard
      title="Route Corridor Profitability"
      subtitle="Top normalized corridors by revenue & net margin (hover for full addresses)"
      periodLabel={periodLabel}
      loading={loading}
      error={error}
      onRetry={onRetry}
      empty={!data || data.length === 0}
    >
      <BarChart data={(data || []).slice(0, 8)}>
        <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
        <XAxis dataKey="route" tick={{ fontSize: 10, fill: '#64748B' }} />
        <YAxis tick={{ fontSize: 11, fill: '#64748B' }} tickFormatter={formatAxisINR} />
        <Tooltip content={<ChartTooltip currency />} cursor={BAR_CURSOR} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Bar dataKey="revenue" name="Revenue" fill="#0F9D58" radius={[4, 4, 0, 0]} maxBarSize={44} />
        <Bar dataKey="profit" name="Net Profit" fill="#0D9488" radius={[4, 4, 0, 0]} maxBarSize={44} />
      </BarChart>
    </AnalyticsChartCard>
  );
}
