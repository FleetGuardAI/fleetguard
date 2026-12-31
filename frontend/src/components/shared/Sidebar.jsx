import { useState, useEffect } from 'react';
import { NavLink, useLocation, useNavigate } from 'react-router-dom';
import {
  BarChart3,
  Compass,
  Cpu,
  CreditCard,
  FileText,
  Fuel,
  Home,
  LifeBuoy,
  LogOut,
  Receipt,
  Route,
  Settings,
  Shield,
  Sparkles,
  Truck,
  Users,
  Wrench,
  X,
} from 'lucide-react';
import { useIsMobile } from '@/hooks/useMediaQuery';
import { cn } from '@/utils/cn';
import { getInitials } from '@/utils/formatters';
import { BRAND_NAME } from '@/config/brand';
import { logout } from '@/api/authApi';
import { useAuth } from '@/context/AuthContext';
import { useSubscription } from '@/context/SubscriptionContext';

export const SIDEBAR_WIDTH = 236;

function HighwayMark() {
  return (
    <svg
      width="18"
      height="18"
      viewBox="0 0 24 24"
      fill="none"
      aria-hidden="true"
      className="shrink-0 text-[#F5F4F0]"
    >
      <path
        d="M8.5 4L4 20M15.5 4L20 20"
        stroke="currentColor"
        strokeWidth="1.75"
        strokeLinecap="round"
      />
      <path
        d="M12 5V8M12 11V14M12 17V20"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        opacity="0.7"
      />
    </svg>
  );
}

const NAV_SECTIONS = [
  {
    section: 'Overview',
    items: [
      {
        key: 'today',
        label: 'Today',
        path: '/dashboard',
        icon: Home,
        permissions: ['dashboard.view'],
        feature: 'owner_dashboard',
      },
      {
        key: 'copilot',
        label: 'AI Co-Pilot',
        path: '/dashboard/chatbox',
        icon: Sparkles,
        permissions: ['dashboard.view'],
        feature: 'operational_intelligence',
      },
      {
        key: 'reports',
        label: 'Reports & Analytics',
        path: '/dashboard/reports',
        icon: BarChart3,
        permissions: ['reports.view', 'reports.generate'],
        feature: 'basic_reports',
      },
    ],
  },
  {
    section: 'Fleet',
    items: [
      {
        key: 'vehicles',
        label: 'Vehicles',
        path: '/dashboard/vehicles',
        icon: Truck,
        permissions: ['vehicles.view'],
        feature: 'fleet_management',
      },
      {
        key: 'drivers',
        label: 'Drivers',
        path: '/dashboard/drivers',
        icon: Users,
        permissions: ['drivers.view'],
        feature: 'driver_management',
      },
      {
        key: 'assets',
        label: 'Hardware Assets',
        path: '/dashboard/assets',
        icon: Cpu,
        permissions: ['hardware_assets.view'],
        feature: 'gps_tracking',
      },
      {
        key: 'documents',
        label: 'Documents',
        path: '/dashboard/documents',
        icon: FileText,
        permissions: ['documents.view'],
        feature: 'document_management',
      },
    ],
  },
  {
    section: 'Operations',
    items: [
      {
        key: 'trips',
        label: 'Trips',
        path: '/dashboard/trips',
        icon: Route,
        permissions: ['trips.view'],
        feature: 'trip_management',
      },
      {
        key: 'opportunities',
        label: 'Opportunities',
        path: '/dashboard/opportunities',
        icon: Compass,
        permissions: ['dashboard.view', 'trips.view'],
        feature: 'operational_intelligence',
      },
      {
        key: 'fuel',
        label: 'Fuel Management',
        path: '/dashboard/fuel',
        icon: Fuel,
        permissions: ['fuel.view'],
        feature: 'fuel_analytics',
      },
      {
        key: 'expenses',
        label: 'Expense Management',
        path: '/dashboard/expenses',
        icon: Receipt,
        permissions: ['expenses.view'],
        feature: 'expense_management',
      },
      {
        key: 'payments',
        label: 'Payments',
        path: '/dashboard/payments',
        icon: CreditCard,
        permissions: ['payments.view', 'vendors.view'],
        feature: 'expense_management',
      },
      {
        key: 'maintenance',
        label: 'Maintenance',
        path: '/dashboard/maintenance',
        icon: Wrench,
        permissions: ['maintenance.view', 'spare_parts.view'],
        feature: 'maintenance_management',
      },
    ],
  },
  {
    section: 'System',
    items: [
      {
        key: 'users',
        label: 'System Users',
        path: '/dashboard/admin/users',
        icon: Users,
        permissions: ['users.view', 'users.manage'],
        feature: 'team_management',
      },
      {
        key: 'roles',
        label: 'Roles & Permissions',
        path: '/dashboard/admin/roles',
        icon: Shield,
        permissions: ['roles.view', 'roles.manage'],
        feature: 'team_management',
      },
      {
        key: 'audit',
        label: 'Audit Logs',
        path: '/dashboard/admin/audit',
        icon: FileText,
        permissions: ['audit_logs.view', 'audit_logs.export'],
        feature: 'team_management',
      },
      {
        key: 'settings',
        label: 'Settings',
        path: '/dashboard/settings',
        icon: Settings,
        permissions: ['company_settings.view', 'company_settings.update'],
      },
    ],
  },
];

function formatRoleLabel(user) {
  const raw = String(user?.role_name || user?.role || 'Company Owner').trim();
  const upper = raw.toUpperCase();
  if (!raw || upper === 'COMPANY_ADMIN' || upper === 'OWNER' || upper === 'COMPANY_OWNER') {
    return 'Company Owner';
  }
  return raw
    .split(/[\s_]+/)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1).toLowerCase())
    .join(' ');
}

function getDisplayName(user) {
  const candidate = user?.full_name || user?.name;
  if (candidate && String(candidate).trim()) {
    return String(candidate).trim();
  }
  if (user?.email) {
    return String(user.email).split('@')[0];
  }
  return 'Fleet Owner';
}

export function Sidebar({ collapsed, onToggle, mobileOpen, onMobileClose }) {
  const { user: authUser, canAny, logout: authLogout } = useAuth();
  const { subscription, hasFeature, vehicleUsage } = useSubscription();
  const [user, setUser] = useState({ name: 'Fleet Owner', role: 'COMPANY_ADMIN' });

  useEffect(() => {
    if (authUser) {
      setUser(authUser);
      return;
    }
    const handleUserUpdate = () => {
      try {
        const cached =
          (typeof localStorage !== 'undefined' && typeof localStorage?.getItem === 'function'
            ? localStorage.getItem('fleetguard_user')
            : null) ||
          (typeof sessionStorage !== 'undefined' && typeof sessionStorage?.getItem === 'function'
            ? sessionStorage.getItem('fleetguard_user')
            : null);
        if (cached) {
          setUser(JSON.parse(cached));
        }
      } catch {
        // Safe fallback in restricted environments
      }
    };
    handleUserUpdate();
    window.addEventListener('storage', handleUserUpdate);
    return () => window.removeEventListener('storage', handleUserUpdate);
  }, [authUser]);

  const location = useLocation();
  const navigate = useNavigate();
  const isMobile = useIsMobile();

  const handleLogout = async () => {
    await (authLogout ? authLogout() : logout());
    navigate('/login');
  };

  const visibleSections = NAV_SECTIONS.map((sec) => ({
    ...sec,
    items: sec.items.filter(
      (item) =>
        (!item.permissions || canAny(item.permissions)) &&
        (!item.feature || hasFeature(item.feature))
    ),
  })).filter((sec) => sec.items.length > 0);

  const isItemActive = (item) => {
    if (item.path === '/dashboard') {
      return location.pathname === '/dashboard' || location.pathname === '/dashboard/';
    }
    return location.pathname === item.path || location.pathname.startsWith(`${item.path}/`);
  };

  const displayName = getDisplayName(user);
  const roleLabel = formatRoleLabel(user);
  const usagePct =
    vehicleUsage?.limit > 0
      ? Math.min(100, Math.round((vehicleUsage.active / vehicleUsage.limit) * 100))
      : 0;

  const sidebarContent = (
    <div className="flex h-full flex-col overflow-hidden select-none bg-[#1C1F22] v2-graphite-sheen text-[#F5F4F0] font-v2">
      {/* Brand Header */}
      <div className="flex h-16 shrink-0 items-center justify-between px-4 border-b border-white/[0.08]">
        <button
          type="button"
          onClick={() => {
            navigate('/dashboard');
            if (isMobile) onMobileClose?.();
          }}
          className="flex items-center gap-2.5 text-left text-[#F5F4F0] hover:opacity-90 transition-opacity min-w-0"
        >
          <HighwayMark />
          <span className="text-[14px] font-semibold tracking-[-0.01em] truncate">
            {BRAND_NAME}
          </span>
        </button>
        {isMobile && (
          <button
            type="button"
            onClick={onMobileClose}
            className="p-1.5 rounded-[6px] text-[#A8ADB5] hover:bg-white/[0.06] hover:text-[#F5F4F0]"
            aria-label="Close navigation"
          >
            <X className="h-4 w-4" />
          </button>
        )}
      </div>

      {/* Scrollable 4-Group Navigation */}
      <nav
        className="flex-1 overflow-y-auto px-2.5 py-4 space-y-5 fg-scrollbar"
        role="navigation"
        aria-label="Main navigation"
      >
        {visibleSections.map((sec) => (
          <div key={sec.section} className="space-y-0.5">
            <p className="px-3 mb-1.5 text-[11px] font-medium text-white/40">
              {sec.section}
            </p>
            {sec.items.map((item) => {
              const active = isItemActive(item);
              const Icon = item.icon;
              return (
                <NavLink
                  key={item.key}
                  to={item.path}
                  onClick={() => isMobile && onMobileClose?.()}
                  aria-current={active ? 'page' : undefined}
                  className={cn(
                    'relative flex items-center gap-2.5 px-3 py-1.5 rounded-[7px] text-[13px] font-medium transition-colors',
                    active
                      ? 'bg-white/[0.09] text-[#F5F4F0]'
                      : 'text-[#A8ADB5] hover:text-[#F5F4F0] hover:bg-white/[0.04]'
                  )}
                >
                  {active && (
                    <span
                      aria-hidden="true"
                      className="absolute left-0 top-1.5 bottom-1.5 w-[3px] rounded-r bg-[#2B4C7E]"
                    />
                  )}
                  <Icon
                    className={cn(
                      'h-4 w-4 shrink-0',
                      active ? 'text-[#F5F4F0]' : 'text-[#8C929B]'
                    )}
                    strokeWidth={1.8}
                  />
                  <span className="truncate">{item.label}</span>
                </NavLink>
              );
            })}
          </div>
        ))}
      </nav>

      {/* Compact Matte Footer Widgets */}
      <div className="mt-auto border-t border-white/[0.08] p-3 space-y-2">
        {subscription && (
          <div
            data-testid="sidebar-subscription-card"
            className="rounded-[8px] border border-white/[0.08] bg-[#23272B] px-3 py-2"
          >
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11px] font-medium text-[#F5F4F0] truncate">
                {subscription.plan_name}
              </span>
              <span className="shrink-0 rounded-[4px] border border-white/[0.12] bg-white/[0.06] px-1.5 py-0.5 text-[10px] font-medium text-[#A8ADB5]">
                {subscription.effective_status}
              </span>
            </div>
            <div className="mt-1.5 flex items-center justify-between text-[11px] text-[#A8ADB5]">
              <span>Fleet limit</span>
              <span
                className={cn(
                  'font-tabular-mono font-medium',
                  vehicleUsage.isOverLimit ? 'text-[#D9A11B]' : 'text-[#F5F4F0]'
                )}
              >
                {vehicleUsage.active}/{vehicleUsage.limit}
              </span>
            </div>
            <div className="mt-1.5 h-1 w-full rounded-full bg-white/[0.10] overflow-hidden">
              <div
                className={cn(
                  'h-full rounded-full transition-all',
                  vehicleUsage.isOverLimit ? 'bg-[#D9A11B]' : 'bg-[#2B4C7E]'
                )}
                style={{ width: `${usagePct}%` }}
              />
            </div>
          </div>
        )}

        {/* Unclipped Two-Line Owner Profile */}
        <button
          type="button"
          onClick={() => {
            navigate('/dashboard/profile');
            if (isMobile) onMobileClose?.();
          }}
          className="w-full flex items-center gap-2.5 rounded-[8px] border border-white/[0.08] bg-[#23272B] px-2.5 py-2 hover:bg-white/[0.08] transition-colors text-left"
          title="View profile"
        >
          <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-[6px] bg-white/[0.12] border border-white/[0.14] text-[11px] font-semibold text-[#F5F4F0]">
            {getInitials(displayName)}
          </div>
          <div className="min-w-0 flex-1">
            <p className="text-[12px] font-medium text-[#F5F4F0] leading-tight break-words">
              {displayName}
            </p>
            <p className="text-[11px] text-[#A8ADB5] leading-tight mt-0.5 break-words">
              {roleLabel}
            </p>
          </div>
        </button>

        {/* Support & Log out Actions */}
        <div className="grid grid-cols-2 gap-1.5">
          {canAny(['support.view', 'support.create', 'support.manage']) ? (
            <button
              type="button"
              onClick={() => {
                navigate('/dashboard/support');
                if (isMobile) onMobileClose?.();
              }}
              aria-label="Open support"
              className="flex items-center justify-center gap-1.5 rounded-[7px] border border-white/[0.10] bg-[#23272B] px-2.5 py-1.5 text-[12px] font-medium text-[#D1D5DB] hover:bg-white/[0.08] hover:text-[#F5F4F0] transition-colors"
            >
              <LifeBuoy className="h-3.5 w-3.5 shrink-0" />
              <span>Support</span>
            </button>
          ) : (
            <div />
          )}

          <button
            type="button"
            onClick={handleLogout}
            aria-label="Log out"
            className="flex items-center justify-center gap-1.5 rounded-[7px] border border-white/[0.10] bg-[#23272B] px-2.5 py-1.5 text-[12px] font-medium text-[#D1D5DB] hover:bg-[#B91C1C]/20 hover:border-[#B91C1C]/40 hover:text-[#FCA5A5] transition-colors"
          >
            <LogOut className="h-3.5 w-3.5 shrink-0" />
            <span>Log out</span>
          </button>
        </div>
      </div>
    </div>
  );

  if (isMobile) {
    return (
      <>
        {mobileOpen && (
          <div
            className="fixed inset-0 bg-black/50 z-40 backdrop-blur-sm"
            onClick={onMobileClose}
            aria-hidden="true"
          />
        )}
        <aside
          className={cn(
            'fixed top-0 left-0 bottom-0 z-50 transition-transform duration-300 border-r border-white/[0.08]',
            mobileOpen ? 'translate-x-0' : '-translate-x-full'
          )}
          style={{ width: `${SIDEBAR_WIDTH}px` }}
          role="navigation"
          aria-label="Sidebar navigation"
        >
          {sidebarContent}
        </aside>
      </>
    );
  }

  return (
    <aside
      className="fixed top-0 left-0 bottom-0 z-30 flex flex-col border-r border-white/[0.08]"
      style={{ width: `${SIDEBAR_WIDTH}px` }}
      role="navigation"
      aria-label="Sidebar navigation"
    >
      {sidebarContent}
    </aside>
  );
}
