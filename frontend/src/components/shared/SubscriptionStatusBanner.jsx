import { AlertTriangle, Ban, Clock, LogOut } from 'lucide-react';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '@/context/AuthContext';
import { useSubscription } from '@/context/SubscriptionContext';

export function SubscriptionStatusBlockingScreen() {
  const { subscription, isSuspended, isExpired } = useSubscription();
  const { logout } = useAuth();
  const navigate = useNavigate();

  if (!isSuspended && !isExpired) return null;

  const handleSignOut = async () => {
    await logout();
    navigate('/login');
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-slate-50 via-white to-red-50/40 p-6">
      <div className="max-w-lg w-full rounded-2xl border border-red-200 bg-white p-8 shadow-xl text-center">
        <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-full bg-red-100 text-red-600">
          {isSuspended ? <Ban className="h-7 w-7" /> : <Clock className="h-7 w-7" />}
        </div>
        <h1 className="mt-4 text-2xl font-bold text-slate-900">
          {isSuspended ? 'Subscription Suspended' : 'Subscription Expired'}
        </h1>
        <p className="mt-2 text-sm text-slate-600">
          {isSuspended
            ? `Your ${subscription?.plan_name || ''} subscription for ${subscription?.company_name || 'your company'} is currently suspended. Operational dashboard access is paused until reactivated by The Vahan Super Admin team.`
            : `Your ${subscription?.plan_name || ''} subscription for ${subscription?.company_name || 'your company'} has expired. Contact The Vahan team to renew and restore access.`}
        </p>

        <div className="mt-5 rounded-xl bg-slate-50 p-4 text-xs text-slate-600 space-y-1 text-left">
          <div className="flex justify-between">
            <span>Company</span>
            <span className="font-semibold text-slate-900">{subscription?.company_name}</span>
          </div>
          <div className="flex justify-between">
            <span>Plan</span>
            <span className="font-semibold text-slate-900">{subscription?.plan_name}</span>
          </div>
          <div className="flex justify-between">
            <span>Status</span>
            <span className="font-bold text-red-600">{subscription?.effective_status}</span>
          </div>
        </div>

        <div className="mt-6 flex flex-wrap items-center justify-center gap-3">
          <Link
            to="/plans"
            className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700"
          >
            View Subscription Plans
          </Link>
          <button
            type="button"
            onClick={handleSignOut}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            <LogOut className="h-4 w-4" />
            Sign Out
          </button>
        </div>
      </div>
    </div>
  );
}

export function SubscriptionWorkspaceBanner() {
  const { subscription, isOverLimit, vehicleUsage } = useSubscription();
  if (!subscription) return null;

  const isTrial = String(subscription.effective_status).toUpperCase() === 'TRIAL';
  if (!isOverLimit && !isTrial) return null;

  return (
    <div className="mb-4 space-y-2">
      {isOverLimit && (
        <div
          data-testid="over-limit-banner"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-xs text-amber-900 shadow-xs"
        >
          <div className="flex items-center gap-2.5">
            <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" />
            <span>
              <strong>Vehicle Limit Exceeded ({vehicleUsage.active}/{vehicleUsage.limit} active):</strong>{' '}
              Existing vehicles remain visible, but adding or activating new vehicles is blocked until active count is within limit or your plan limit is upgraded.
            </span>
          </div>
          <Link
            to="/dashboard/support"
            className="rounded-lg bg-amber-600 px-3 py-1 font-semibold text-white hover:bg-amber-700"
          >
            Request Limit Upgrade
          </Link>
        </div>
      )}

      {isTrial && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-emerald-200 bg-emerald-50/80 px-4 py-2.5 text-xs text-emerald-900">
          <span>
            <strong>Trial Subscription ({subscription.plan_name}):</strong>{' '}
            {subscription.expiry_date
              ? `Active until ${new Date(subscription.expiry_date).toLocaleDateString()}.`
              : 'Active evaluation period.'}
          </span>
          <Link to="/plans" className="font-semibold text-emerald-700 hover:underline">
            Explore Plans
          </Link>
        </div>
      )}
    </div>
  );
}
