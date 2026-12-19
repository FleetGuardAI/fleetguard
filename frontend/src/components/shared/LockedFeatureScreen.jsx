import { Link } from 'react-router-dom';
import { ArrowRight, Check, Lock, ShieldCheck } from 'lucide-react';
import { useSubscription } from '@/context/SubscriptionContext';

const PLAN_PRICING = {
  STARTER: { name: 'Starter', price: 299 },
  GROWTH: { name: 'Growth', price: 599 },
  PRO: { name: 'Pro', price: 899 },
};

const FEATURE_LABELS = {
  gps_tracking: {
    title: 'GPS Tracking',
    summary: 'Upgrade your subscription to Growth or Pro to access live vehicle tracking, hardware telematics, and fleet map visibility.',
    requiredPlan: 'GROWTH',
    benefits: [
      'Real-time live vehicle location map',
      'GPS hardware device diagnostics & provider sync',
      'Manual & telematics location audit logs',
    ],
  },
  route_history: {
    title: 'Route History & Playback',
    summary: 'Upgrade to Growth or Pro for chronological trip playback, corridor route calculation, and consignee tracking links.',
    requiredPlan: 'GROWTH',
    benefits: [
      'Chronological breadcrumb route playback',
      'Stop & speed-gap analytics',
      'Shareable live trip tracking links',
    ],
  },
  fuel_analytics: {
    title: 'Fuel & Mileage Analytics',
    summary: 'Upgrade to Growth or Pro to unlock mileage trends, financial fuel exposure summaries, and anomaly alerts.',
    requiredPlan: 'GROWTH',
    benefits: [
      'Vehicle-wise fuel efficiency benchmarks',
      'Drop & abnormal consumption alerts',
      'Cost-per-km trend breakdowns',
    ],
  },
  maintenance_management: {
    title: 'Maintenance & Tyre Management',
    summary: 'Upgrade to Growth or Pro for preventive maintenance schedules, breakdown tickets, spare parts inventory, and tyre lifecycle.',
    requiredPlan: 'GROWTH',
    benefits: [
      'Preventive service reminders & job cards',
      'Breakdown ticketing & workshop tracking',
      'Spare parts stock & tyre rotation logs',
    ],
  },
  advanced_reports: {
    title: 'Advanced Financial & Fleet Reports',
    summary: 'Upgrade to Growth or Pro to export financial P&L statements, cashflow reports, compliance scorecards, and Excel/PDF reports.',
    requiredPlan: 'GROWTH',
    benefits: [
      'Financial P&L, cashflow & profitability reports',
      'PDF, Excel (XLSX) & CSV exports',
      'Compliance & document expiry analytics',
    ],
  },
  team_management: {
    title: 'Role-Based Access & Team Management',
    summary: 'Upgrade to Growth or Pro to invite team members, manage custom RBAC roles, and inspect detailed security audit logs.',
    requiredPlan: 'GROWTH',
    benefits: [
      'Custom roles & granular permission overrides',
      'Staff invitation links & QR onboarding',
      'Tenant security & action audit logs',
    ],
  },
  custom_reports: {
    title: 'Custom Report Builder & Schedules',
    summary: 'Upgrade to Pro to create saved custom report templates, historical snapshots, and automated scheduled reports.',
    requiredPlan: 'PRO',
    benefits: [
      'Saved custom report views & metrics',
      'Automated daily/weekly/monthly schedules',
      'Historical generated report archive',
    ],
  },
  multi_branch: {
    title: 'Multi-Branch & Department Structure',
    summary: 'Upgrade to Pro to organize operations across multiple branches, regional hubs, and departments.',
    requiredPlan: 'PRO',
    benefits: [
      'Department & regional branch management',
      'Hierarchical team scoping',
    ],
  },
  operational_intelligence: {
    title: 'Trip Intelligence & AI Copilot',
    summary: 'Upgrade to Pro to unlock pre-trip profitability evaluation, live risk intelligence, Morning Brief, and AI Copilot.',
    requiredPlan: 'PRO',
    benefits: [
      'Pre-trip TAKE/REVIEW/AVOID margin evaluation',
      'Automated fleet opportunity & anomaly engine',
      'AI Copilot conversational fleet assistant',
    ],
  },
  third_party_integrations: {
    title: 'Telematics Webhooks & ULIP Compliance',
    summary: 'Upgrade to Pro for external hardware telemetry DLQ/replay pipelines and ULIP Vahan/Sarathi/FASTag checks.',
    requiredPlan: 'PRO',
    benefits: [
      'Telemetry DLQ inspection & deterministic replay',
      'ULIP Vahan RC & FASTag toll reconciliation',
    ],
  },
};

export function LockedFeatureScreen({ featureCode, compact = false }) {
  const { subscription } = useSubscription();
  const metaFromApi = subscription?.all_features?.[featureCode];
  const staticMeta = FEATURE_LABELS[featureCode] || {};

  const title = metaFromApi?.label || staticMeta.title || featureCode.replace(/_/g, ' ');
  const reqPlanCode = (metaFromApi?.min_plan || staticMeta.requiredPlan || 'GROWTH').toUpperCase();
  const reqPlanInfo = PLAN_PRICING[reqPlanCode] || PLAN_PRICING.GROWTH;
  const summary =
    staticMeta.summary ||
    metaFromApi?.description ||
    `Upgrade your subscription to ${reqPlanInfo.name} or Pro to unlock ${title}.`;
  const benefits = staticMeta.benefits || [metaFromApi?.description].filter(Boolean);

  return (
    <div
      data-testid={`locked-feature-${featureCode}`}
      className={`rounded-2xl border border-emerald-200/80 bg-gradient-to-br from-white via-emerald-50/40 to-teal-50/50 shadow-sm ${
        compact ? 'p-5' : 'mx-auto my-6 max-w-2xl p-8'
      }`}
    >
      <div className="flex items-start gap-4">
        <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-emerald-100 text-emerald-700">
          <Lock className="h-6 w-6" />
        </div>
        <div className="flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-full bg-emerald-600 px-2.5 py-0.5 text-[11px] font-bold uppercase tracking-wider text-white">
              {reqPlanInfo.name} Plan Feature
            </span>
            {subscription?.plan_name && (
              <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-semibold text-slate-600">
                Current: {subscription.plan_name}
              </span>
            )}
          </div>
          <h2 className="mt-2 text-xl font-bold text-slate-900">Unlock {title}</h2>
          <p className="mt-1.5 text-sm text-slate-600">{summary}</p>

          {benefits.length > 0 && (
            <ul className="mt-4 space-y-1.5">
              {benefits.map((b) => (
                <li key={b} className="flex items-center gap-2 text-xs font-medium text-slate-700">
                  <Check className="h-3.5 w-3.5 shrink-0 text-emerald-600" />
                  <span>{b}</span>
                </li>
              ))}
            </ul>
          )}

          <div className="mt-5 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-emerald-100 bg-white/90 px-4 py-3">
            <div className="flex items-center gap-2 text-xs text-slate-700">
              <ShieldCheck className="h-4 w-4 text-emerald-600" />
              <span>
                Starting at <strong className="text-slate-900">₹{reqPlanInfo.price}/truck/month</strong> (+ GST)
              </span>
            </div>
            <div className="flex items-center gap-2.5">
              <Link
                to={`/plans?plan=${reqPlanCode}`}
                className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-200 bg-white px-3 py-1.5 text-xs font-semibold text-emerald-700 hover:bg-emerald-50"
              >
                Compare Plans
              </Link>
              <Link
                to="/dashboard/support"
                className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
              >
                Contact the vahan Team
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

export default LockedFeatureScreen;
