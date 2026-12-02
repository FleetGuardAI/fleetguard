import React, { useCallback, useEffect, useState } from 'react';
import { ShieldCheck, Download } from 'lucide-react';
import iamApi from '@/api/iamApi';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Loader } from '@/components/ui/Loader';
import { useToast } from '@/components/ui/Toast';
import { cn } from '@/utils/cn';

export default function AuditLogs() {
  const { error } = useToast();
  const [logs, setLogs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState('');
  const [resourceType, setResourceType] = useState('');

  const loadLogs = useCallback(async () => {
    setLoading(true);
    try {
      const res = await iamApi.listAuditLogs({
        action: search,
        resource_type: resourceType,
        limit: 200,
      });
      setLogs(res?.logs || []);
    } catch (e) {
      error('Load Error', e.message || 'Failed to load IAM audit trail.');
    } finally {
      setLoading(false);
    }
  }, [search, resourceType, error]);

  useEffect(() => {
    loadLogs();
  }, [loadLogs]);

  const handleExportCSV = () => {
    const header = ['Timestamp', 'Actor', 'Action', 'Resource Type', 'Resource ID', 'Result', 'IP Address'];
    const rows = logs.map((l) => [
      l.created_at || '',
      l.actor_email || 'System',
      l.action,
      l.resource_type,
      l.resource_id || '',
      l.result,
      l.ip_address || '',
    ]);
    const csv = [header, ...rows]
      .map((row) => row.map((v) => `"${String(v).replace(/"/g, '""')}"`).join(','))
      .join('\n');
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `vahan_iam_audit_${new Date().toISOString().split('T')[0]}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-6 max-w-[1440px] mx-auto">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 flex items-center gap-2">
            <ShieldCheck className="w-6 h-6 text-[#0F9D58]" />
            Access &amp; Security Audit Logs
          </h1>
          <p className="text-sm text-slate-500 mt-1">
            Immutable tenant-scoped record of authentication events, invitations, role edits, permission overrides, and session revocations.
          </p>
        </div>
        <Button variant="outline" onClick={handleExportCSV} disabled={logs.length === 0} className="gap-2">
          <Download className="w-4 h-4" />
          Export CSV
        </Button>
      </div>

      <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-sm flex flex-wrap gap-3">
        <Input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search action (e.g. INVITED, ROLE, LOCKED)..."
          className="max-w-xs"
        />
        <select
          value={resourceType}
          onChange={(e) => setResourceType(e.target.value)}
          className="rounded-xl border border-slate-200 px-3 py-2 text-sm bg-white text-slate-700"
        >
          <option value="">All Resource Types</option>
          <option value="USER">User</option>
          <option value="INVITATION">Invitation</option>
          <option value="ROLE">Role</option>
          <option value="DEPARTMENT">Department</option>
          <option value="SESSION">Session</option>
          <option value="USER_AUTH">Authentication</option>
          <option value="FLEET_INVITE">Driver QR Invite</option>
        </select>
      </div>

      <div className="bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden">
        {loading ? (
          <div className="py-16 flex justify-center"><Loader size="lg" /></div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 text-slate-500 uppercase border-b border-slate-200">
                <tr>
                  <th className="py-3 px-4">Timestamp</th>
                  <th className="py-3 px-4">Actor</th>
                  <th className="py-3 px-4">Action</th>
                  <th className="py-3 px-4">Resource</th>
                  <th className="py-3 px-4">Result</th>
                  <th className="py-3 px-4">IP Address</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {logs.map((l) => (
                  <tr key={l.id} className="hover:bg-slate-50">
                    <td className="py-3 px-4 text-slate-500 whitespace-nowrap">
                      {l.created_at ? new Date(l.created_at).toLocaleString() : '—'}
                    </td>
                    <td className="py-3 px-4 font-semibold text-slate-800">{l.actor_email || 'System'}</td>
                    <td className="py-3 px-4 font-mono font-semibold text-[#087540]">{l.action}</td>
                    <td className="py-3 px-4 text-slate-600">{l.resource_type} {l.resource_id ? `#${l.resource_id}` : ''}</td>
                    <td className="py-3 px-4">
                      <span className={cn('px-2 py-0.5 rounded font-semibold', l.result === 'FAILURE' ? 'bg-red-50 text-red-700' : 'bg-emerald-50 text-emerald-700')}>
                        {l.result}
                      </span>
                    </td>
                    <td className="py-3 px-4 font-mono text-slate-500">{l.ip_address || '—'}</td>
                  </tr>
                ))}
                {logs.length === 0 && (
                  <tr>
                    <td colSpan={6} className="py-10 text-center text-sm text-slate-500">
                      No audit events matched your filter.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
