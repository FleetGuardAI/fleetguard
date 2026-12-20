import { useEffect, useState, type FormEvent } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { AlertCircle, CheckCircle2, KeyRound, ShieldCheck } from 'lucide-react';
import { adminInviteApi } from '../api';

interface InvitePreview {
  valid: boolean;
  full_name: string;
  email: string;
  role: 'SUPER_ADMIN' | 'EMPLOYEE';
  invitation_type: string;
  expires_at: string;
}

export default function AcceptAdminInvite() {
  const [searchParams] = useSearchParams();
  const token = searchParams.get('token') || '';

  const [checking, setChecking] = useState(true);
  const [preview, setPreview] = useState<InvitePreview | null>(null);
  const [tokenError, setTokenError] = useState<string | null>(null);

  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [completed, setCompleted] = useState<{ email: string; role: string; message: string } | null>(
    null
  );

  useEffect(() => {
    let cancelled = false;
    if (!token) {
      setChecking(false);
      setTokenError('Invitation token is missing from the link.');
      return;
    }

    adminInviteApi
      .validate(token)
      .then((res) => {
        if (!cancelled) {
          setPreview(res.data);
          setTokenError(null);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setTokenError(
            err?.response?.data?.detail ||
              'This invitation link is invalid, expired, or has already been used.'
          );
        }
      })
      .finally(() => {
        if (!cancelled) setChecking(false);
      });

    return () => {
      cancelled = true;
    };
  }, [token]);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setSubmitError(null);

    if (password.length < 10) {
      setSubmitError('Password must be at least 10 characters long.');
      return;
    }
    if (password !== confirmPassword) {
      setSubmitError('Passwords do not match.');
      return;
    }

    setSubmitting(true);
    try {
      const res = await adminInviteApi.accept({
        token,
        password,
        confirm_password: confirmPassword,
      });
      setCompleted(res.data);
    } catch (err: any) {
      setSubmitError(err?.response?.data?.detail || 'Could not activate account.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-50 px-4 py-12">
      <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-8 shadow-lg">
        <div className="mb-6 flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-emerald-600 text-white shadow-xs">
            <ShieldCheck size={22} />
          </div>
          <div>
            <h1 className="text-xl font-bold text-slate-900">The Vahan Admin Activation</h1>
            <p className="text-xs text-slate-500">Set your portal credentials to activate access</p>
          </div>
        </div>

        {checking ? (
          <div className="flex flex-col items-center justify-center py-10">
            <div className="h-8 w-8 animate-spin rounded-full border-b-2 border-emerald-600" />
            <p className="mt-3 text-sm text-slate-500">Verifying secure invitation link...</p>
          </div>
        ) : completed ? (
          <div className="space-y-4">
            <div className="flex items-start gap-3 rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-900">
              <CheckCircle2 size={20} className="mt-0.5 shrink-0 text-emerald-600" />
              <div>
                <div className="font-bold">Account Ready</div>
                <p className="mt-1 text-xs text-emerald-800">{completed.message}</p>
                <p className="mt-2 font-mono text-xs text-emerald-700">
                  {completed.email} ({completed.role})
                </p>
              </div>
            </div>
            <Link
              to="/login"
              className="flex w-full items-center justify-center rounded-xl bg-emerald-600 px-4 py-3 text-sm font-bold text-white shadow-xs hover:bg-emerald-700"
            >
              Proceed to Admin Login
            </Link>
          </div>
        ) : tokenError || !preview ? (
          <div className="space-y-4">
            <div className="flex items-start gap-3 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">
              <AlertCircle size={20} className="mt-0.5 shrink-0" />
              <div>
                <div className="font-bold">Invalid or Expired Link</div>
                <p className="mt-1 text-xs">{tokenError}</p>
              </div>
            </div>
            <Link
              to="/login"
              className="flex w-full items-center justify-center rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50"
            >
              Back to Login
            </Link>
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="space-y-4">
            <div className="rounded-xl border border-slate-100 bg-slate-50 p-4 text-xs space-y-1">
              <div className="flex justify-between">
                <span className="text-slate-500">Account Holder</span>
                <span className="font-semibold text-slate-900">{preview.full_name}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500">Email</span>
                <span className="font-mono text-slate-800">{preview.email}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500">Assigned Role</span>
                <span className="rounded bg-emerald-100 px-1.5 py-0.5 font-bold text-emerald-800">
                  {preview.role}
                </span>
              </div>
            </div>

            {submitError && (
              <div className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-medium text-red-700">
                {submitError}
              </div>
            )}

            <div>
              <label className="mb-1.5 block text-xs font-semibold text-slate-700">
                New Password (min 10 chars, upper, lower, digit, symbol)
              </label>
              <div className="relative">
                <KeyRound size={15} className="absolute left-3 top-3 text-slate-400" />
                <input
                  type="password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="w-full rounded-xl border border-slate-200 py-2.5 pl-9 pr-3 text-sm focus:border-emerald-500 focus:outline-none"
                  placeholder="Enter strong password"
                />
              </div>
            </div>

            <div>
              <label className="mb-1.5 block text-xs font-semibold text-slate-700">
                Confirm Password
              </label>
              <input
                type="password"
                required
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                className="w-full rounded-xl border border-slate-200 px-3.5 py-2.5 text-sm focus:border-emerald-500 focus:outline-none"
                placeholder="Re-enter password"
              />
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="w-full rounded-xl bg-emerald-600 py-3 text-sm font-bold text-white shadow-xs hover:bg-emerald-700 disabled:opacity-50"
            >
              {submitting ? 'Activating Account...' : 'Set Password & Activate Account'}
            </button>
          </form>
        )}
      </div>
    </div>
  );
}
