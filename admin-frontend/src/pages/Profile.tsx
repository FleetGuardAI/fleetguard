import { KeyRound, Mail, ShieldCheck, UserCircle2 } from 'lucide-react';
import { useAuth } from '../AuthContext';

export default function Profile() {
  const { user, roleName, isSuperAdmin, permissions } = useAuth();

  if (!user) {
    return null;
  }

  const isActive = user.is_active ?? (user.account_status ? user.account_status === 'ACTIVE' : true);

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">Account &amp; Access Profile</h1>
        <p className="mt-1 text-sm text-slate-500">
          Your administrative identity, assigned portal role, and backend-enforced permission set.
        </p>
      </div>

      <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-100 pb-5">
          <div className="flex items-center gap-4">
            <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-emerald-50 text-emerald-700">
              <UserCircle2 size={32} />
            </div>
            <div>
              <div className="text-xl font-bold text-slate-900">{user.full_name}</div>
              <div className="mt-0.5 flex items-center gap-1.5 text-sm text-slate-500">
                <Mail size={14} />
                {user.email}
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-bold ${
                isSuperAdmin
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                  : 'border-slate-200 bg-slate-100 text-slate-700'
              }`}
            >
              <ShieldCheck size={14} />
              {roleName}
            </span>
            <span
              className={`rounded-full px-2.5 py-1 text-xs font-semibold ${
                isActive
                  ? 'bg-emerald-50 text-emerald-700'
                  : 'bg-red-50 text-red-700'
              }`}
            >
              {user.account_status || (isActive ? 'ACTIVE' : 'INACTIVE')}
            </span>
          </div>
        </div>

        <div className="mt-5 grid grid-cols-1 gap-4 text-sm sm:grid-cols-3">
          <div className="rounded-xl border border-slate-100 bg-slate-50/70 p-4">
            <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">Admin ID</div>
            <div className="mt-1 font-mono font-bold text-slate-800">#{user.id}</div>
          </div>
          <div className="rounded-xl border border-slate-100 bg-slate-50/70 p-4">
            <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">Role Scope</div>
            <div className="mt-1 font-semibold text-slate-800">
              {isSuperAdmin ? 'Full Platform Control' : 'Operational Employee Scope'}
            </div>
          </div>
          <div className="rounded-xl border border-slate-100 bg-slate-50/70 p-4">
            <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">Last Login</div>
            <div className="mt-1 font-medium text-slate-800">
              {user.last_login ? new Date(user.last_login).toLocaleString() : 'Active session'}
            </div>
          </div>
        </div>
      </div>

      <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
        <div className="flex items-center gap-2">
          <KeyRound size={18} className="text-emerald-600" />
          <h2 className="text-base font-bold text-slate-900">
            Granted Backend Permissions ({permissions.length})
          </h2>
        </div>
        <p className="mt-1 text-xs text-slate-500">
          Permissions are resolved and enforced server-side on every API endpoint.
        </p>

        {permissions.length === 0 ? (
          <div className="mt-4 rounded-xl bg-slate-50 p-4 text-sm text-slate-500">
            No explicit permissions attached to this session.
          </div>
        ) : (
          <div className="mt-4 flex flex-wrap gap-2">
            {permissions.map((perm) => (
              <span
                key={perm}
                className="rounded-lg border border-emerald-100 bg-emerald-50/60 px-2.5 py-1 font-mono text-xs font-semibold text-emerald-800"
              >
                {perm}
              </span>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
