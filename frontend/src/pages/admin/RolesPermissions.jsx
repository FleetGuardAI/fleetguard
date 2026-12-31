import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Shield, Save, CopyPlus, Trash2, Plus } from 'lucide-react';
import iamApi from '@/api/iamApi';
import { useAuth } from '@/context/AuthContext';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Modal } from '@/components/ui/Modal';
import { Loader } from '@/components/ui/Loader';
import { useToast } from '@/components/ui/Toast';
import { SettingsSubNav } from '@/components/shared/WorkspaceSubNav';
import { cn } from '@/utils/cn';

export default function RolesPermissions() {
  const { canAny } = useAuth();
  const { success, error } = useToast();

  const [roles, setRoles] = useState([]);
  const [modulesMap, setModulesMap] = useState({});
  const [selectedRoleId, setSelectedRoleId] = useState(null);
  const [permDraft, setPermDraft] = useState(new Set());
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  const [createOpen, setCreateOpen] = useState(false);
  const [newName, setNewName] = useState('');
  const [newDesc, setNewDesc] = useState('');

  const canManage = canAny(['roles.create', 'roles.update', 'roles.manage']);

  const loadMatrix = useCallback(async () => {
    setLoading(true);
    try {
      const [rolesRes, catRes] = await Promise.all([
        iamApi.listRoles(),
        iamApi.getPermissionsCatalog(),
      ]);
      const roleList = rolesRes?.roles || [];
      setRoles(roleList);
      setModulesMap(catRes?.modules || {});
      if (roleList.length > 0) {
        const target = roleList.find((r) => r.id === selectedRoleId) || roleList[0];
        setSelectedRoleId(target.id);
        setPermDraft(new Set(target.permissions || []));
      }
    } catch (e) {
      error('Load Error', e.message || 'Failed to load permissions matrix.');
    } finally {
      setLoading(false);
    }
  }, [selectedRoleId, error]);

  useEffect(() => {
    loadMatrix();
  }, [loadMatrix]);

  const selectedRole = useMemo(
    () => roles.find((r) => r.id === selectedRoleId) || null,
    [roles, selectedRoleId]
  );

  const handleSelectRole = (role) => {
    setSelectedRoleId(role.id);
    setPermDraft(new Set(role.permissions || []));
  };

  const handleSaveMatrix = async () => {
    if (!selectedRole) return;
    setSaving(true);
    try {
      const updated = await iamApi.updateRole(selectedRole.id, {
        permission_codes: Array.from(permDraft),
      });
      setRoles((prev) => prev.map((r) => (r.id === updated.id ? updated : r)));
      success('Matrix Updated', `Permissions saved for "${selectedRole.name}".`);
    } catch (e) {
      error('Save Failed', e.message || 'Could not save role permissions.');
    } finally {
      setSaving(false);
    }
  };

  const handleCreateRole = async (e) => {
    e.preventDefault();
    if (!newName.trim()) return;
    try {
      const created = await iamApi.createRole({
        name: newName.trim(),
        description: newDesc.trim() || null,
        permission_codes: ['dashboard.view'],
      });
      setCreateOpen(false);
      setNewName('');
      setNewDesc('');
      setSelectedRoleId(created.id);
      setPermDraft(new Set(created.permissions || []));
      success('Custom Role Created', `Role "${created.name}" created.`);
      loadMatrix();
    } catch (e) {
      error('Create Failed', e.message || 'Could not create custom role.');
    }
  };

  if (loading) {
    return <div className="flex items-center justify-center py-24"><Loader size="lg" /></div>;
  }

  return (
    <div className="space-y-6 max-w-[1440px] mx-auto font-v2">
      <SettingsSubNav />
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-[#1C1F22] flex items-center gap-2">
            <Shield className="w-5 h-5 text-[#1C1F22]" />
            Roles &amp; 20-Module Permission Matrix
          </h1>
          <p className="text-sm text-[#525860] mt-1">
            Configure least-privilege access templates for Fleet, Finance, Maintenance, Compliance, and Dispatch teams.
          </p>
        </div>
        {canManage && (
          <Button onClick={() => setCreateOpen(true)} variant="primary" className="gap-2">
            <Plus className="w-4 h-4" /> Create Custom Role
          </Button>
        )}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <div className="lg:col-span-4 space-y-2.5">
          {roles.map((r) => {
            const active = r.id === selectedRoleId;
            return (
              <button
                key={r.id}
                onClick={() => handleSelectRole(r)}
                className={cn(
                  'w-full text-left p-4 rounded-[8px] border transition-all bg-white',
                  active ? 'border-zinc-900 ring-1 ring-zinc-900 shadow-sm' : 'border-zinc-200 hover:border-zinc-400'
                )}
              >
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-zinc-900">{r.name}</span>
                  <span className="text-xs px-2 py-0.5 rounded-[5px] bg-zinc-100 text-zinc-700 font-medium font-tabular-mono">
                    {r.permissions?.length || 0} perms
                  </span>
                </div>
                <p className="text-xs text-slate-500 mt-1">{r.description}</p>
              </button>
            );
          })}
        </div>

        <div className="lg:col-span-8 bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-5">
          {selectedRole && (
            <>
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-4">
                <div>
                  <h2 className="text-lg font-bold text-slate-900">{selectedRole.name}</h2>
                  <p className="text-xs text-slate-500">
                    Code: <code className="font-mono">{selectedRole.code}</code> · {selectedRole.user_count} assigned user(s)
                  </p>
                </div>
                {canManage && (
                  <div className="flex items-center gap-2">
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={async () => {
                        try {
                          const dup = await iamApi.duplicateRole(selectedRole.id);
                          setSelectedRoleId(dup.id);
                          success('Duplicated', `Created "${dup.name}".`);
                          loadMatrix();
                        } catch (e) {
                          error('Duplicate Error', e.message);
                        }
                      }}
                      className="gap-1.5"
                    >
                      <CopyPlus className="w-3.5 h-3.5" /> Duplicate
                    </Button>
                    {!selectedRole.is_system && (
                      <Button
                        size="sm"
                        variant="ghost"
                        className="text-red-600"
                        onClick={async () => {
                          try {
                            await iamApi.deleteRole(selectedRole.id);
                            setSelectedRoleId(null);
                            success('Deleted', 'Role removed.');
                            loadMatrix();
                          } catch (e) {
                            error('Delete Blocked', e.message);
                          }
                        }}
                      >
                        <Trash2 className="w-3.5 h-3.5" /> Delete
                      </Button>
                    )}
                    {selectedRole.code !== 'COMPANY_OWNER' && (
                      <Button size="sm" loading={saving} onClick={handleSaveMatrix} className="bg-zinc-900 hover:bg-zinc-800 text-white gap-1.5">
                        <Save className="w-3.5 h-3.5" /> Save Permissions
                      </Button>
                    )}
                  </div>
                )}
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
                {Object.entries(modulesMap).map(([modName, perms]) => {
                  const disabled = !canManage || selectedRole.code === 'COMPANY_OWNER';
                  const allOn = perms.every((p) => permDraft.has(p.code));
                  return (
                    <div key={modName} className="rounded-xl border border-slate-200 p-3.5 bg-slate-50/60 space-y-2">
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-bold uppercase tracking-wider text-slate-800">
                          {modName.replace('_', ' ')}
                        </span>
                        {!disabled && (
                          <button
                            type="button"
                            onClick={() => {
                              setPermDraft((prev) => {
                                const next = new Set(prev);
                                perms.forEach((p) => (allOn ? next.delete(p.code) : next.add(p.code)));
                                return next;
                              });
                            }}
                            className="text-[11px] font-medium text-zinc-900 hover:underline"
                          >
                            {allOn ? 'Clear' : 'Select All'}
                          </button>
                        )}
                      </div>
                      <div className="space-y-1">
                        {perms.map((p) => {
                          const checked = permDraft.has(p.code);
                          return (
                            <label key={p.code} className="flex items-center gap-2 text-xs text-slate-700 cursor-pointer py-0.5">
                              <input
                                type="checkbox"
                                disabled={disabled}
                                checked={checked}
                                onChange={() => {
                                  setPermDraft((prev) => {
                                    const next = new Set(prev);
                                    if (next.has(p.code)) next.delete(p.code);
                                    else next.add(p.code);
                                    return next;
                                  });
                                }}
                                className="rounded accent-zinc-900"
                              />
                              <span>{p.label}</span>
                            </label>
                          );
                        })}
                      </div>
                    </div>
                  );
                })}
              </div>
            </>
          )}
        </div>
      </div>

      <Modal open={createOpen} onClose={() => setCreateOpen(false)} title="Create Custom Role">
        <form onSubmit={handleCreateRole} className="p-6 space-y-4">
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Role Name *</label>
            <Input required value={newName} onChange={(e) => setNewName(e.target.value)} placeholder="e.g. Yard Supervisor" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Description</label>
            <Input value={newDesc} onChange={(e) => setNewDesc(e.target.value)} placeholder="Scope of responsibilities" />
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setCreateOpen(false)}>Cancel</Button>
            <Button type="submit" className="bg-zinc-900 hover:bg-zinc-800 text-white">Create</Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
