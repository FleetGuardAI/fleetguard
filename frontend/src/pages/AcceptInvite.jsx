import React, { useEffect, useState } from 'react';
import { useNavigate, useSearchParams, Link } from 'react-router-dom';
import { ShieldCheck, CheckCircle2, AlertCircle, Lock, Building2, UserCheck, ArrowRight } from 'lucide-react';
import iamApi from '@/api/iamApi';
import { persistSessionToken } from '@/api/authApi';
import { useAuth } from '@/context/AuthContext';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Loader } from '@/components/ui/Loader';

export default function AcceptInvite() {
  const [searchParams] = useSearchParams();
  const rawToken = searchParams.get('token') || '';
  const rawQrToken = searchParams.get('qr_token') || '';
  const activeToken = rawToken || rawQrToken;
  const isQr = Boolean(!rawToken && rawQrToken);

  const navigate = useNavigate();
  const { refreshUser } = useAuth();

  const [loading, setLoading] = useState(true);
  const [preview, setPreview] = useState(null);
  const [previewError, setPreviewError] = useState('');

  const [fullName, setFullName] = useState('');
  const [phoneNumber, setPhoneNumber] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState('');

  useEffect(() => {
    let mounted = true;
    async function load() {
      if (!activeToken) {
        setPreviewError('Missing invitation token. Please use the full link provided by your administrator.');
        setLoading(false);
        return;
      }
      try {
        const res = await iamApi.previewInvitation(activeToken, isQr);
        if (!mounted) return;
        setPreview(res);
        setFullName(res.full_name || '');
      } catch (err) {
        if (!mounted) return;
        setPreviewError(err.message || 'Invitation link is invalid or expired.');
      } finally {
        if (mounted) setLoading(false);
      }
    }
    load();
    return () => { mounted = false; };
  }, [activeToken, isQr]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setSubmitError('');

    if (password.length < 8) {
      setSubmitError('Password must be at least 8 characters long.');
      return;
    }
    if (password !== confirmPassword) {
      setSubmitError('Passwords do not match.');
      return;
    }

    setSubmitting(true);
    try {
      const tokenResp = isQr
        ? await iamApi.verifyStaffQr({ qr_token: activeToken, password })
        : await iamApi.acceptInvitation({
            token: activeToken,
            password,
            full_name: fullName.trim() || undefined,
            phone_number: phoneNumber.trim() || undefined,
          });

      persistSessionToken(tokenResp.access_token, tokenResp.token_type || 'bearer', true);
      await refreshUser();
      navigate('/dashboard', { replace: true });
    } catch (err) {
      setSubmitError(err.message || 'Could not complete onboarding. The invitation may have expired or already been used.');
    } finally {
      setSubmitting(false);
    }
  };

  if (loading) {
    return (
      <div className="min-h-screen bg-gradient-to-br from-white via-emerald-50/40 to-emerald-100/30 flex items-center justify-center p-6">
        <Loader size="lg" />
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-gradient-to-br from-white via-emerald-50/40 to-emerald-100/30 flex items-center justify-center p-4 sm:p-6">
      <div className="max-w-md w-full bg-white/95 backdrop-blur-xl rounded-2xl border border-emerald-100 shadow-xl overflow-hidden">
        <div className="bg-gradient-to-r from-[#087540] to-[#0F9D58] px-6 py-6 text-white">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-white/15 backdrop-blur flex items-center justify-center">
              <ShieldCheck className="w-6 h-6 text-white" />
            </div>
            <div>
              <p className="text-xs uppercase tracking-wider text-emerald-100 font-semibold">VAHAN Team Onboarding</p>
              <h1 className="text-xl font-bold">Activate Your Account</h1>
            </div>
          </div>
        </div>

        <div className="p-6">
          {previewError || !preview || !preview.valid ? (
            <div className="text-center space-y-4 py-4">
              <div className="w-14 h-14 rounded-2xl bg-red-50 text-red-600 flex items-center justify-center mx-auto">
                <AlertCircle className="w-7 h-7" />
              </div>
              <h2 className="text-lg font-bold text-slate-900">Invitation Unavailable</h2>
              <p className="text-sm text-slate-600">
                {previewError || `This invitation is ${preview?.status?.toLowerCase() || 'no longer active'}. Request a fresh link or QR code from your Company Owner.`}
              </p>
              <Link to="/login">
                <Button className="w-full mt-2 bg-[#0F9D58] hover:bg-[#087540] text-white">
                  Return to Sign In
                </Button>
              </Link>
            </div>
          ) : (
            <form onSubmit={handleSubmit} className="space-y-4">
              <div className="rounded-xl bg-emerald-50/80 border border-emerald-200/80 p-4 space-y-2">
                <div className="flex items-center justify-between text-xs text-emerald-900">
                  <span className="inline-flex items-center gap-1.5 font-semibold">
                    <Building2 className="w-3.5 h-3.5 text-[#0F9D58]" />
                    {preview.company_name}
                  </span>
                  <span className="px-2 py-0.5 rounded-full bg-white text-[#087540] font-semibold border border-emerald-200">
                    Single-Use Invite
                  </span>
                </div>
                <div className="flex flex-wrap gap-2 pt-1">
                  {preview.role_name && (
                    <span className="inline-flex items-center gap-1 text-xs font-medium bg-white px-2.5 py-1 rounded-lg border border-emerald-100 text-slate-800">
                      <UserCheck className="w-3.5 h-3.5 text-[#0F9D58]" />
                      Role: <strong>{preview.role_name}</strong>
                    </span>
                  )}
                  {preview.department_name && (
                    <span className="text-xs font-medium bg-white px-2.5 py-1 rounded-lg border border-emerald-100 text-slate-700">
                      Dept: {preview.department_name}
                    </span>
                  )}
                </div>
                <p className="text-xs text-slate-600">Invited Email: <span className="font-medium text-slate-800">{preview.email}</span></p>
              </div>

              {submitError && (
                <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 font-medium">
                  {submitError}
                </div>
              )}

              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Full Name</label>
                <Input
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="Your full name"
                  required
                />
              </div>

              {!isQr && (
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    Mobile Number (optional confirmation)
                  </label>
                  <Input
                    value={phoneNumber}
                    onChange={(e) => setPhoneNumber(e.target.value)}
                    placeholder="Leave blank to keep invited mobile"
                  />
                </div>
              )}

              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Create Password</label>
                <div className="relative">
                  <Input
                    type="password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="Minimum 8 characters"
                    required
                    minLength={8}
                  />
                  <Lock className="w-4 h-4 text-slate-400 absolute right-3 top-2.5 pointer-events-none" />
                </div>
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Confirm Password</label>
                <Input
                  type="password"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder="Re-enter your password"
                  required
                  minLength={8}
                />
              </div>

              <Button
                type="submit"
                disabled={submitting}
                className="w-full bg-[#0F9D58] hover:bg-[#087540] text-white py-2.5 font-semibold gap-2"
              >
                {submitting ? 'Activating Account...' : (
                  <>
                    <CheckCircle2 className="w-4 h-4" />
                    Activate &amp; Open Dashboard
                    <ArrowRight className="w-4 h-4" />
                  </>
                )}
              </Button>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
