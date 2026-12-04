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

const PALETTE = ['#0F9D58', '#087540', '#2563EB', '#D97706', '#7C3AED', '#0D9488', '#DC2626', '#64748B'];

export function formatINR(val) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return '—';
  const n = Number(val);
  return `₹${n.toLocaleString('en-IN', { maximumFractionDigits: 2 })}`;
}

function ChartTooltip({ active, payload, label, currency = false, unit = '' }) {
  if (!active || !payload || payload.length === 0) return null;
  return (
    <div className="bg-white/95 backdrop-blur-sm border border-slate-200 rounded-xl shadow-lg p-3 text-xs space-y-1">
      {label && <div className="font-bold text-slate-900 border-b border-slate-100 pb-1">{label}</div>}
      {payload.map((entry, idx) => (
        <div key={`${entry.name}-${idx}`} className="flex items-center justify-between gap-4">
          <span className="flex items-center gap-1.5 text-slate-600">
            <span className="w-2.5 h-2.5 rounded-full" style={{ backgroundColor: entry.color || PALETTE[idx % PALETTE.length] }} />
            {entry.name}
          </span>
          <span className="font-bold text-slate-900 tabular-nums">
            {currency
              ? formatINR(entry.value)
              : `${entry.value ?? '—'}${unit ? ` ${unit}` : ''}`}
          </span>
        </div>
      ))}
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
  height = 280,
  children,
}) {
  return (
    <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm flex flex-col">
      <div className="flex items-start justify-between gap-3 mb-4">
        <div>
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
        <div className="flex-1 flex flex-col items-center justify-center py-8 text-center text-slate-400" style={{ minHeight: height }}>
          <BarChart3 className="w-8 h-8 mb-2 opacity-50" />
          <p className="text-xs font-medium text-slate-500 max-w-xs">{emptyMessage}</p>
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
        <YAxis tick={{ fontSize: 11, fill: '#64748B' }} tickFormatter={(v) => `₹${Math.round(v / 1000)}k`} />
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
        <YAxis tick={{ fontSize: 11, fill: '#64748B' }} tickFormatter={(v) => `₹${Math.round(v / 1000)}k`} />
        <Tooltip content={<ChartTooltip currency />} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Bar dataKey="revenue" name="Revenue" fill="#0F9D58" radius={[4, 4, 0, 0]} />
        <Bar dataKey="expenditure" name="Expenses" fill="#F59E0B" radius={[4, 4, 0, 0]} />
        <Bar dataKey="profit" name="Net Profit" fill="#2563EB" radius={[4, 4, 0, 0]} />
      </BarChart>
    </AnalyticsChartCard>
  );
}

export function FleetUtilizationChart({ data = [], periodLabel, loading, error, onRetry }) {
  const valid = (data || []).filter((d) => d.utilization_pct !== null && d.utilization_pct !== undefined);
  return (
    <AnalyticsChartCard
      title="Fleet Utilization Trend (%)"
      subtitle="Percentage of active fleet vehicles dispatched per period"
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
        <YAxis tick={{ fontSize: 11, fill: '#64748B' }} />
        <Tooltip content={<ChartTooltip unit="trips" />} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Bar dataKey="completed_trips" stackId="a" name="Completed" fill="#0F9D58" />
        <Bar dataKey="cancelled_trips" stackId="a" name="Cancelled" fill="#DC2626" radius={[4, 4, 0, 0]} />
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
        <YAxis tick={{ fontSize: 11, fill: '#64748B' }} tickFormatter={(v) => `₹${Math.round(v / 1000)}k`} />
        <Tooltip content={<ChartTooltip currency />} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Bar dataKey="received" name="Money Received" fill="#0F9D58" radius={[4, 4, 0, 0]} />
        <Bar dataKey="paid" name="Payments Made" fill="#2563EB" radius={[4, 4, 0, 0]} />
      </BarChart>
    </AnalyticsChartCard>
  );
}

export function ExpenseDistributionChart({ data = [], periodLabel, loading, error, onRetry }) {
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
          cy="50%"
          innerRadius={58}
          outerRadius={95}
          paddingAngle={3}
        >
          {data.map((_, idx) => (
            <Cell key={idx} fill={PALETTE[idx % PALETTE.length]} />
          ))}
        </Pie>
        <Tooltip content={<ChartTooltip currency />} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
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
        <YAxis tick={{ fontSize: 11, fill: '#64748B' }} tickFormatter={(v) => `₹${Math.round(v / 1000)}k`} />
        <Tooltip content={<ChartTooltip currency />} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Bar dataKey="revenue" name="Revenue" fill="#0F9D58" radius={[4, 4, 0, 0]} />
        <Bar dataKey="total_expense" name="Expense" fill="#F59E0B" radius={[4, 4, 0, 0]} />
        <Bar dataKey="profit" name="Net Profit" fill="#2563EB" radius={[4, 4, 0, 0]} />
      </BarChart>
    </AnalyticsChartCard>
  );
}

export function DriverLeaderboardChart({ data = [], periodLabel, loading, error, onRetry }) {
  const scored = (data || []).filter((d) => d.performance_score !== null && d.performance_score !== undefined).slice(0, 10);
  return (
    <AnalyticsChartCard
      title="Driver Performance Score Comparison"
      subtitle="Weighted score computed solely from verified trips, OTD, fuel & telemetry"
      periodLabel={periodLabel}
      loading={loading}
      error={error}
      onRetry={onRetry}
      empty={scored.length === 0}
      emptyMessage="Assign and complete trips with OTD/fuel data to generate real driver performance scores."
    >
      <BarChart data={scored}>
        <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
        <XAxis dataKey="name" tick={{ fontSize: 11, fill: '#64748B' }} />
        <YAxis domain={[0, 100]} tick={{ fontSize: 11, fill: '#64748B' }} />
        <Tooltip content={<ChartTooltip unit="pts" />} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Bar dataKey="performance_score" name="Performance Score" fill="#087540" radius={[4, 4, 0, 0]} />
      </BarChart>
    </AnalyticsChartCard>
  );
}

export function MaintenanceCostTrendChart({ data = [], periodLabel, loading, error, onRetry }) {
  return (
    <AnalyticsChartCard
      title="Maintenance Expenditure Trend"
      subtitle="Preventive scheduled service vs unscheduled breakdown repair cost"
      periodLabel={periodLabel}
      loading={loading}
      error={error}
      onRetry={onRetry}
      empty={!data || data.length === 0}
    >
      <BarChart data={data}>
        <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
        <XAxis dataKey="period" tick={{ fontSize: 11, fill: '#64748B' }} />
        <YAxis tick={{ fontSize: 11, fill: '#64748B' }} tickFormatter={(v) => `₹${Math.round(v / 1000)}k`} />
        <Tooltip content={<ChartTooltip currency />} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Bar dataKey="scheduled" stackId="m" name="Scheduled" fill="#0F9D58" />
        <Bar dataKey="breakdown" stackId="m" name="Breakdown" fill="#DC2626" radius={[4, 4, 0, 0]} />
      </BarChart>
    </AnalyticsChartCard>
  );
}

export function RouteProfitabilityChart({ data = [], periodLabel, loading, error, onRetry }) {
  return (
    <AnalyticsChartCard
      title="Route Corridor Profitability"
      subtitle="Top routes by revenue, operating cost & net margin"
      periodLabel={periodLabel}
      loading={loading}
      error={error}
      onRetry={onRetry}
      empty={!data || data.length === 0}
    >
      <BarChart data={(data || []).slice(0, 8)}>
        <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
        <XAxis dataKey="route" tick={{ fontSize: 10, fill: '#64748B' }} />
        <YAxis tick={{ fontSize: 11, fill: '#64748B' }} tickFormatter={(v) => `₹${Math.round(v / 1000)}k`} />
        <Tooltip content={<ChartTooltip currency />} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Bar dataKey="revenue" name="Revenue" fill="#0F9D58" radius={[4, 4, 0, 0]} />
        <Bar dataKey="profit" name="Net Profit" fill="#0D9488" radius={[4, 4, 0, 0]} />
      </BarChart>
    </AnalyticsChartCard>
  );
}
