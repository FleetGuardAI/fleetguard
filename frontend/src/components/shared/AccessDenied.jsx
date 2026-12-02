import React from 'react';
import { useNavigate } from 'react-router-dom';
import { ShieldAlert, ArrowLeft, Lock } from 'lucide-react';
import { Button } from '@/components/ui/Button';

export default function AccessDenied({
  title = 'Access Restricted',
  message = 'You do not have the required permissions to view this module. Contact your Company Owner or Administrator to request access.',
  requiredPermissions = [],
}) {
  const navigate = useNavigate();

  return (
    <div className="min-h-[60vh] flex items-center justify-center p-6">
      <div className="max-w-lg w-full bg-white border border-emerald-100 rounded-2xl shadow-sm p-8 text-center space-y-5">
        <div className="w-16 h-16 rounded-2xl bg-emerald-50 border border-emerald-200 text-emerald-700 flex items-center justify-center mx-auto">
          <ShieldAlert className="w-8 h-8" />
        </div>
        <div className="space-y-2">
          <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-semibold bg-amber-50 text-amber-800 border border-amber-200">
            <Lock className="w-3.5 h-3.5" /> HTTP 403 — Least-Privilege Policy
          </span>
          <h2 className="text-2xl font-bold text-slate-900">{title}</h2>
          <p className="text-sm text-slate-600 leading-relaxed">{message}</p>
        </div>
        {requiredPermissions.length > 0 && (
          <div className="bg-slate-50 border border-slate-200 rounded-xl p-3 text-left">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 mb-1.5">
              Required Permission(s)
            </p>
            <div className="flex flex-wrap gap-1.5">
              {requiredPermissions.map((perm) => (
                <code
                  key={perm}
                  className="text-xs px-2 py-0.5 rounded bg-white border border-slate-200 text-emerald-800 font-mono"
                >
                  {perm}
                </code>
              ))}
            </div>
          </div>
        )}
        <div className="flex items-center justify-center gap-3 pt-2">
          <Button variant="secondary" onClick={() => navigate(-1)} className="gap-2">
            <ArrowLeft className="w-4 h-4" />
            Go Back
          </Button>
          <Button onClick={() => navigate('/dashboard')}>
            Return to Dashboard
          </Button>
        </div>
      </div>
    </div>
  );
}
