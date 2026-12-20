import { useEffect, useState } from 'react';
import { FileSpreadsheet, ShieldCheck, CheckCircle2, AlertCircle } from 'lucide-react';
import { adminSaasApi, getApiErrorMessage } from '../api';

export default function SystemSettings() {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    adminSaasApi
      .getIntegrationSettings()
      .then((res) => setData(res.data))
      .catch((err) => setError(getApiErrorMessage(err)))
      .finally(() => setLoading(false));
  }, []);

  if (loading) {
    return (
      <div className="flex h-64 items-center justify-center">
        <div className="h-8 w-8 animate-spin rounded-full border-b-2 border-emerald-600" />
      </div>
    );
  }

  const gs = data?.google_sheets || {};
  const smtp = data?.smtp || {};

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900 tracking-tight">System Settings &amp; Integrations</h1>
        <p className="mt-1 text-sm text-slate-500">
          Platform provisioning security controls, email delivery status, and Google Sheets synchronization.
        </p>
      </div>

      {error && <div className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-700">{error}</div>}

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        {/* Registration Security Control */}
        <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm space-y-4">
          <div className="flex items-center gap-2.5">
            <ShieldCheck size={20} className="text-emerald-600" />
            <h2 className="text-lg font-bold text-slate-900">Tenant Provisioning Governance</h2>
          </div>

          <div className="space-y-3 text-sm">
            <div className="flex items-center justify-between rounded-lg bg-slate-50 p-3">
              <span className="text-slate-600">Public Self-Registration (`/auth/register`)</span>
              <span
                className={`rounded-full px-2.5 py-0.5 text-xs font-bold ${
                  data?.allow_public_company_registration
                    ? 'bg-amber-100 text-amber-800'
                    : 'bg-emerald-100 text-emerald-800'
                }`}
              >
                {data?.allow_public_company_registration ? 'ENABLED (DEV)' : 'DISABLED (ENFORCED)'}
              </span>
            </div>
            <div className="flex items-center justify-between rounded-lg bg-slate-50 p-3">
              <span className="text-slate-600">Tenant Onboarding Base URL</span>
              <span className="font-mono text-xs text-slate-800">{data?.frontend_app_url || 'Not set'}</span>
            </div>
            <div className="flex items-center justify-between rounded-lg bg-slate-50 p-3">
              <span className="text-slate-600">Admin Portal Base URL</span>
              <span className="font-mono text-xs text-slate-800">{data?.admin_frontend_url || 'Not set'}</span>
            </div>
            <div className="flex items-center justify-between rounded-lg bg-slate-50 p-3">
              <span className="text-slate-600">Portal Invitation Email (SMTP)</span>
              <span
                className={`rounded-full px-2.5 py-0.5 text-xs font-bold ${
                  smtp.configured ? 'bg-emerald-100 text-emerald-800' : 'bg-amber-100 text-amber-800'
                }`}
              >
                {smtp.configured
                  ? `CONFIGURED (${smtp.host}:${smtp.port})`
                  : 'NOT CONFIGURED (MANUAL INVITE LINK)'}
              </span>
            </div>
          </div>
        </div>

        {/* Google Sheets Sync Status */}
        <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm space-y-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2.5">
              <FileSpreadsheet size={20} className="text-emerald-600" />
              <h2 className="text-lg font-bold text-slate-900">Google Sheets Sync</h2>
            </div>
            {gs.configured ? (
              <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-0.5 text-xs font-bold text-emerald-800">
                <CheckCircle2 size={13} /> Configured
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-bold text-amber-800">
                <AlertCircle size={13} /> Standby (DB Only)
              </span>
            )}
          </div>

          <div className="grid grid-cols-2 gap-3 text-xs">
            <div className="rounded-lg bg-slate-50 p-3">
              <div className="text-slate-500">Spreadsheet ID</div>
              <div className="mt-0.5 font-mono font-semibold text-slate-800">
                {gs.spreadsheet_id_masked || 'Not configured'}
              </div>
            </div>
            <div className="rounded-lg bg-slate-50 p-3">
              <div className="text-slate-500">Worksheet Tab</div>
              <div className="mt-0.5 font-semibold text-slate-800">{gs.worksheet_name || '—'}</div>
            </div>
          </div>

          <div className="grid grid-cols-4 gap-2 text-center text-xs">
            <div className="rounded-lg border border-emerald-100 bg-emerald-50/50 p-2">
              <div className="font-bold text-emerald-700">{gs.sync_counts?.SYNCED ?? 0}</div>
              <div className="text-slate-500">Synced</div>
            </div>
            <div className="rounded-lg border border-red-100 bg-red-50/50 p-2">
              <div className="font-bold text-red-700">{gs.sync_counts?.FAILED ?? 0}</div>
              <div className="text-slate-500">Failed</div>
            </div>
            <div className="rounded-lg border border-amber-100 bg-amber-50/50 p-2">
              <div className="font-bold text-amber-700">{gs.sync_counts?.PENDING ?? 0}</div>
              <div className="text-slate-500">Pending</div>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-2">
              <div className="font-bold text-slate-700">{gs.sync_counts?.DISABLED ?? 0}</div>
              <div className="text-slate-500">Standby</div>
            </div>
          </div>

          <div>
            <div className="mb-1.5 text-xs font-semibold text-slate-600">Synced Sheet Columns</div>
            <div className="flex flex-wrap gap-1.5">
              {(gs.columns || []).map((col: string) => (
                <span key={col} className="rounded bg-slate-100 px-2 py-0.5 text-[11px] text-slate-700">
                  {col}
                </span>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
