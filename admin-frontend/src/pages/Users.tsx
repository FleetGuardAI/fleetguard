import { useEffect, useState } from 'react';
import { ShieldCheck, Building2 } from 'lucide-react';
import { adminSaasApi, getApiErrorMessage } from '../api';

export default function Users() {
  const [adminUsers, setAdminUsers] = useState<any[]>([]);
  const [companyAdmins, setCompanyAdmins] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    adminSaasApi
      .getUsersDirectory()
      .then((res) => {
        setAdminUsers(res.data.admin_users || []);
        setCompanyAdmins(res.data.company_admins || []);
      })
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

  return (
    <div className="space-y-8">
      <div>
        <h1 className="text-2xl font-bold text-slate-900 tracking-tight">Users &amp; Company Administrators</h1>
        <p className="mt-1 text-sm text-slate-500">
          Directory of internal Super Admin portal operators and provisioned customer Company Admin accounts.
        </p>
      </div>

      {error && <div className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-700">{error}</div>}

      <div className="rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden">
        <div className="flex items-center gap-2 border-b border-slate-100 bg-slate-50 px-5 py-3.5">
          <ShieldCheck size={17} className="text-emerald-600" />
          <h2 className="text-sm font-bold text-slate-800">Internal Admin Portal Users ({adminUsers.length})</h2>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-100 text-xs uppercase text-slate-500">
              <tr>
                <th className="px-4 py-3">Name</th>
                <th className="px-4 py-3">Email</th>
                <th className="px-4 py-3">Role</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Last Login</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {adminUsers.map((u) => (
                <tr key={u.id}>
                  <td className="px-4 py-3 font-semibold text-slate-900">{u.full_name}</td>
                  <td className="px-4 py-3 text-slate-600">{u.email}</td>
                  <td className="px-4 py-3">
                    <span className="rounded bg-slate-100 px-2 py-0.5 text-xs font-bold text-slate-800">
                      {u.role}
                    </span>
                  </td>
                  <td className="px-4 py-3">
                    <span
                      className={`rounded-full px-2 py-0.5 text-xs font-semibold ${
                        u.is_active ? 'bg-emerald-50 text-emerald-700' : 'bg-red-50 text-red-700'
                      }`}
                    >
                      {u.is_active ? 'ACTIVE' : 'INACTIVE'}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-500">
                    {u.last_login ? new Date(u.last_login).toLocaleString() : 'Never'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden">
        <div className="flex items-center gap-2 border-b border-slate-100 bg-slate-50 px-5 py-3.5">
          <Building2 size={17} className="text-emerald-600" />
          <h2 className="text-sm font-bold text-slate-800">Company Administrators ({companyAdmins.length})</h2>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-100 text-xs uppercase text-slate-500">
              <tr>
                <th className="px-4 py-3">Company</th>
                <th className="px-4 py-3">Admin Name</th>
                <th className="px-4 py-3">Contact</th>
                <th className="px-4 py-3">Role</th>
                <th className="px-4 py-3">Account Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {companyAdmins.map((u) => (
                <tr key={u.id}>
                  <td className="px-4 py-3 font-medium text-slate-900">
                    #{u.company_id} &mdash; {u.company_name}
                  </td>
                  <td className="px-4 py-3 font-semibold text-slate-800">{u.full_name}</td>
                  <td className="px-4 py-3 text-xs text-slate-600">
                    <div>{u.email || '—'}</div>
                    <div>{u.mobile_number}</div>
                  </td>
                  <td className="px-4 py-3 text-xs font-semibold text-slate-700">{u.role}</td>
                  <td className="px-4 py-3">
                    <span
                      className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                        u.account_status === 'PENDING_INVITATION'
                          ? 'bg-amber-50 text-amber-700'
                          : u.is_active
                          ? 'bg-emerald-50 text-emerald-700'
                          : 'bg-red-50 text-red-700'
                      }`}
                    >
                      {u.account_status || (u.is_active ? 'ACTIVE' : 'INACTIVE')}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
