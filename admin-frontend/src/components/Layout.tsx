import { useState } from 'react';
import { Link, Outlet, useLocation } from 'react-router-dom';
import { useAuth } from '../AuthContext';
import {
  LayoutDashboard,
  Building2,
  Layers,
  ClipboardList,
  BarChart3,
  Users,
  Settings,
  Ticket,
  KeyRound,
  FileCheck,
  Activity,
  UserCircle2,
  LogOut,
  Menu,
  X,
  ShieldCheck,
} from 'lucide-react';

interface NavItem {
  name: string;
  path: string;
  icon: any;
  superAdminOnly?: boolean;
  permission?: string;
}

export default function Layout() {
  const { user, roleName, isSuperAdmin, can, logout } = useAuth();
  const location = useLocation();
  const [mobileOpen, setMobileOpen] = useState(false);

  const platformNavItems: NavItem[] = [
    { name: 'Dashboard', path: '/dashboard', icon: LayoutDashboard, permission: 'dashboard.view' },
    { name: 'Companies', path: '/companies', icon: Building2, permission: 'companies.view' },
    { name: 'Subscription Plans', path: '/subscription-plans', icon: Layers, permission: 'subscriptions.view' },
    { name: 'Plan Requests', path: '/plan-requests', icon: ClipboardList, permission: 'plan_requests.manage' },
    { name: 'Reports', path: '/reports', icon: BarChart3, permission: 'reports.view' },
  ];

  const opsNavItems: NavItem[] = [
    { name: 'Support Tickets', path: '/tickets', icon: Ticket, permission: 'support.view' },
    { name: 'Password Resets', path: '/password-resets', icon: KeyRound, permission: 'password_resets.view' },
    { name: 'Document Verification', path: '/documents', icon: FileCheck, permission: 'documents.view' },
  ];

  const adminSecurityNavItems: NavItem[] = [
    { name: 'User Management', path: '/users', icon: Users, superAdminOnly: true },
    { name: 'Audit Trail', path: '/audit-logs', icon: Activity, superAdminOnly: true },
    { name: 'System Settings', path: '/system-settings', icon: Settings, superAdminOnly: true },
  ];

  const filterNav = (items: NavItem[]) =>
    items.filter((item) => {
      if (item.superAdminOnly) return isSuperAdmin;
      if (item.permission) return can(item.permission);
      return true;
    });

  const renderNavSection = (title: string, items: NavItem[]) => {
    const visible = filterNav(items);
    if (visible.length === 0) return null;
    return (
      <div>
        <p className="mb-2 px-3 text-[10px] font-bold uppercase tracking-widest text-slate-400">
          {title}
        </p>
        <div className="space-y-1">
          {visible.map((item) => {
            const isActive = location.pathname.startsWith(item.path);
            const Icon = item.icon;
            return (
              <Link
                key={item.path}
                to={item.path}
                onClick={() => setMobileOpen(false)}
                className={`flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition-all ${
                  isActive
                    ? 'border border-emerald-200 bg-emerald-50 text-emerald-800 shadow-xs'
                    : 'border border-transparent text-slate-600 hover:bg-slate-100/80 hover:text-slate-900'
                }`}
              >
                <Icon size={17} className={isActive ? 'text-emerald-600' : 'text-slate-400'} />
                <span>{item.name}</span>
              </Link>
            );
          })}
        </div>
      </div>
    );
  };

  const sidebarContent = (
    <div className="flex h-full flex-col bg-white border-r border-slate-200/90">
      <div className="flex h-16 flex-shrink-0 items-center justify-between border-b border-slate-100 px-5">
        <Link to="/dashboard" className="flex items-center gap-2.5">
          <img src="/assets/the_vahan_logo.png" alt="The Vahan" className="h-8 w-auto object-contain" />
        </Link>
        <button
          type="button"
          onClick={() => setMobileOpen(false)}
          className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 lg:hidden"
        >
          <X size={18} />
        </button>
      </div>

      <nav className="flex-1 space-y-5 overflow-y-auto px-3 py-5">
        {renderNavSection('Platform & SaaS', platformNavItems)}
        {renderNavSection('Operations', opsNavItems)}
        {renderNavSection('Security & Governance', adminSecurityNavItems)}
      </nav>

      <div className="border-t border-slate-100 p-3 space-y-1.5">
        <Link
          to="/profile"
          onClick={() => setMobileOpen(false)}
          className={`flex items-center gap-3 rounded-xl px-3 py-2 text-sm transition ${
            location.pathname.startsWith('/profile')
              ? 'bg-emerald-50 text-emerald-800 font-semibold'
              : 'text-slate-700 hover:bg-slate-100'
          }`}
        >
          <UserCircle2 size={18} className="text-emerald-600 shrink-0" />
          <div className="min-w-0 flex-1">
            <div className="truncate text-xs font-semibold text-slate-900">{user?.full_name || 'Admin'}</div>
            <div className="truncate text-[11px] text-slate-500">{user?.email}</div>
          </div>
        </Link>
        <button
          type="button"
          onClick={logout}
          className="flex w-full items-center gap-3 rounded-xl px-3 py-2 text-sm font-medium text-slate-600 transition hover:bg-red-50 hover:text-red-700"
        >
          <LogOut size={17} />
          <span>Sign Out</span>
        </button>
      </div>
    </div>
  );

  return (
    <div className="flex h-screen bg-gradient-to-br from-slate-50 via-white to-emerald-50/30">
      {/* Desktop Sidebar */}
      <aside className="hidden w-64 shrink-0 lg:block shadow-xs">{sidebarContent}</aside>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-xs" onClick={() => setMobileOpen(false)} />
          <aside className="relative z-10 w-64 max-w-[82vw] h-full shadow-2xl">{sidebarContent}</aside>
        </div>
      )}

      {/* Main Content */}
      <div className="flex flex-1 flex-col min-w-0 overflow-hidden">
        <header className="flex h-16 shrink-0 items-center justify-between border-b border-slate-200/80 bg-white/85 px-4 backdrop-blur-md sm:px-8">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="rounded-lg border border-slate-200 p-2 text-slate-600 hover:bg-slate-50 lg:hidden"
              aria-label="Open menu"
            >
              <Menu size={18} />
            </button>
            <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              The Vahan Control Center
            </div>
          </div>
          <div className="flex items-center gap-3">
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-bold ${
                isSuperAdmin
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                  : 'border-slate-200 bg-slate-100 text-slate-700'
              }`}
            >
              <ShieldCheck size={13} className={isSuperAdmin ? 'text-emerald-600' : 'text-slate-500'} />
              {roleName || 'ADMIN'}
            </span>
          </div>
        </header>

        <main className="flex-1 overflow-auto">
          <div className="mx-auto max-w-7xl p-5 sm:p-8">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  );
}
