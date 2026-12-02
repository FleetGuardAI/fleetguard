import { useState, useEffect } from 'react';
import { NavLink, useLocation, useNavigate } from 'react-router-dom';
import {
  LayoutDashboard, Truck, Users, Route, Fuel, Receipt, Bell, Settings,
  LogOut, CreditCard, Wrench, FileText, AlertTriangle, BarChart3, User,
  Cpu, MessageSquare, X, QrCode, Navigation, Shield
} from 'lucide-react';
import { useIsMobile } from '@/hooks/useMediaQuery';
import { cn } from '@/utils/cn';
import { getInitials } from '@/utils/formatters';
import { useLanguage } from '@/i18n/LanguageContext';
import { logout } from '@/api/authApi';
import { useAuth } from '@/context/AuthContext';

const SIDEBAR_WIDTH = 240;

const iconMap = {
  LayoutDashboard: <LayoutDashboard className="h-[18px] w-[18px]" />,
  MessageSquare: <MessageSquare className="h-[18px] w-[18px]" />,
  BarChart3: <BarChart3 className="h-[18px] w-[18px]" />,
  Truck: <Truck className="h-[18px] w-[18px]" />,
  Users: <Users className="h-[18px] w-[18px]" />,
  Cpu: <Cpu className="h-[18px] w-[18px]" />,
  Route: <Route className="h-[18px] w-[18px]" />,
  Navigation: <Navigation className="h-[18px] w-[18px]" />,
  Fuel: <Fuel className="h-[18px] w-[18px]" />,
  Receipt: <Receipt className="h-[18px] w-[18px]" />,
  CreditCard: <CreditCard className="h-[18px] w-[18px]" />,
  Wrench: <Wrench className="h-[18px] w-[18px]" />,
  FileText: <FileText className="h-[18px] w-[18px]" />,
  AlertTriangle: <AlertTriangle className="h-[18px] w-[18px]" />,
  Bell: <Bell className="h-[18px] w-[18px]" />,
  User: <User className="h-[18px] w-[18px]" />,
  Settings: <Settings className="h-[18px] w-[18px]" />,
  QrCode: <QrCode className="h-[18px] w-[18px]" />,
  Shield: <Shield className="h-[18px] w-[18px]" />,
};

const navSections = [
  {
    section: 'OVERVIEW',
    items: [
      { label: 'Dashboard', path: '/dashboard', icon: 'LayoutDashboard', permissions: ['dashboard.view'] },
      { label: 'Reports & Analytics', path: '/dashboard/reports', icon: 'BarChart3', permissions: ['reports.view', 'reports.generate'] },
    ],
  },
  {
    section: 'FLEET',
    items: [
      { label: 'Vehicles', path: '/dashboard/vehicles', icon: 'Truck', permissions: ['vehicles.view'] },
      { label: 'Drivers', path: '/dashboard/drivers', icon: 'Users', permissions: ['drivers.view'] },
      { label: 'Hardware Assets', path: '/dashboard/assets', icon: 'Cpu', permissions: ['hardware_assets.view'] },
      { label: 'Documents', path: '/dashboard/documents', icon: 'FileText', permissions: ['documents.view'] },
    ],
  },
  {
    section: 'OPERATIONS',
    items: [
      { label: 'Trips', path: '/dashboard/trips', icon: 'Route', permissions: ['trips.view'] },
      { label: 'Fuel Management', path: '/dashboard/fuel', icon: 'Fuel', permissions: ['fuel.view'] },
      { label: 'Expense Management', path: '/dashboard/expenses', icon: 'Receipt', permissions: ['expenses.view'] },
      { label: 'Payments', path: '/dashboard/payments', icon: 'CreditCard', permissions: ['payments.view', 'vendors.view'] },
      { label: 'Maintenance', path: '/dashboard/maintenance', icon: 'Wrench', permissions: ['maintenance.view', 'spare_parts.view'] },
    ],
  },
  {
    section: 'SYSTEM',
    items: [
      { label: 'System Users', path: '/dashboard/admin/users', icon: 'Users', permissions: ['users.view', 'users.manage'] },
      { label: 'Roles & Permissions', path: '/dashboard/admin/roles', icon: 'Shield', permissions: ['roles.view', 'roles.manage'] },
      { label: 'Audit Logs', path: '/dashboard/admin/audit', icon: 'FileText', permissions: ['audit_logs.view', 'audit_logs.export'] },
      { label: 'Settings', path: '/dashboard/settings', icon: 'Settings', permissions: ['company_settings.view', 'company_settings.update'] },
    ],
  },
];

export function Sidebar({ collapsed, onToggle, mobileOpen, onMobileClose }) {
  const { t } = useLanguage();
  const { user: authUser, canAny, logout: authLogout } = useAuth();
  const [user, setUser] = useState({ name: 'Team Member', role: 'User' });

  useEffect(() => {
    if (authUser) {
      setUser(authUser);
      return;
    }
    const handleUserUpdate = () => {
      try {
        const cached = (typeof localStorage !== 'undefined' && typeof localStorage?.getItem === 'function' ? localStorage.getItem('fleetguard_user') : null) ||
                       (typeof sessionStorage !== 'undefined' && typeof sessionStorage?.getItem === 'function' ? sessionStorage.getItem('fleetguard_user') : null);
        if (cached) {
          setUser(JSON.parse(cached));
        }
      } catch (err) {
        // Safe fallback in test or restricted environments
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

  const visibleSections = navSections
    .map((sec) => ({
      ...sec,
      items: sec.items.filter((item) => !item.permissions || canAny(item.permissions)),
    }))
    .filter((sec) => sec.items.length > 0);

  const sidebarContent = (
    <div className="flex flex-col h-full overflow-hidden select-none">
      {/* Logo */}
      <div className="flex items-center h-16 px-5 border-b border-border flex-shrink-0">
        <div className="flex items-center gap-2.5 w-full">
          <div className="h-8 flex items-center justify-start flex-shrink-0">
            <img src="/assets/the_vahan_logo.png" alt="the vahan Logo" className="h-full w-auto object-contain" />
          </div>
        </div>
        {isMobile && (
          <button onClick={onMobileClose} className="ml-auto p-1.5 rounded-lg hover:bg-surface-tertiary text-content-secondary" aria-label="Close navigation">
            <X className="h-5 w-5" />
          </button>
        )}
      </div>

      {/* Navigation */}
      <nav className="flex-1 overflow-y-auto py-5 px-3 space-y-6 fg-scrollbar" role="navigation" aria-label="Main navigation">
        {visibleSections.map(section => (
          <div key={section.section} className="space-y-0.5">
            <p className="px-3 mb-2 text-[10px] font-semibold uppercase tracking-[0.15em] text-content-muted">
              {t(section.section)}
            </p>
            {section.items.map(item => {
              const isActive = item.path === '/dashboard'
                ? location.pathname === '/dashboard'
                : location.pathname === item.path || location.pathname.startsWith(item.path + '/');
              return (
                <NavLink
                  key={item.path}
                  to={item.path}
                  onClick={() => isMobile && onMobileClose()}
                  className={cn(
                    'flex items-center gap-3 px-3 py-2 rounded-[10px] text-[13px] font-medium transition-all duration-200 relative group',
                    isActive
                      ? 'bg-brand-50 text-brand-600 border border-brand-200'
                      : 'text-content-secondary hover:text-content hover:bg-surface-tertiary border border-transparent'
                  )}
                  aria-current={isActive ? 'page' : undefined}
                >
                  <span className={cn(
                    'transition-colors duration-200',
                    isActive ? 'text-brand-500' : 'text-content-muted group-hover:text-content'
                  )}>
                    {iconMap[item.icon]}
                  </span>
                  <span>{t(item.label)}</span>
                </NavLink>
              );
            })}
          </div>
        ))}
      </nav>

      {/* Support & Logout Action */}
      <div className="p-4 mt-auto border-t border-border space-y-2">
        {user?.name && (
          <div className="px-2.5 py-2 rounded-xl bg-emerald-50/70 border border-emerald-100 flex items-center gap-2.5 mb-1">
            <div className="w-7 h-7 rounded-lg bg-[#0F9D58] text-white text-[11px] font-bold flex items-center justify-center flex-shrink-0">
              {getInitials(user.name)}
            </div>
            <div className="min-w-0">
              <p className="text-xs font-semibold text-slate-800 truncate">{user.name}</p>
              <p className="text-[10px] font-medium text-emerald-700 truncate">
                {user.role_name || user.role || 'Staff'}
              </p>
            </div>
          </div>
        )}
        {canAny(['support.view', 'support.create', 'support.manage']) && (
          <button
            type="button"
            onClick={() => navigate('/dashboard/support')}
            className="w-full flex items-center justify-center gap-2 py-2.5 px-4 rounded-xl bg-surface-tertiary hover:bg-brand-50 border border-border text-sm font-medium text-content-secondary hover:text-brand-600 transition-all duration-200 group"
            aria-label="Open support"
          >
            <Settings className="w-4 h-4 group-hover:rotate-45 transition-transform duration-300" />
            {t("Support")}
          </button>
        )}
        <button
          type="button"
          onClick={handleLogout}
          className="w-full flex items-center justify-center gap-2 py-2.5 px-4 rounded-xl hover:bg-red-50 text-sm font-medium text-content-secondary hover:text-red-600 transition-all duration-200 group"
          aria-label="Log out"
        >
          <LogOut className="w-4 h-4 group-hover:-translate-x-1 transition-transform duration-300" />
          {t("Log out")}
        </button>
      </div>
    </div>
  );

  // Mobile layout
  if (isMobile) {
    return (
      <>
        {mobileOpen && <div className="fixed inset-0 bg-black/40 z-40 backdrop-blur-sm" onClick={onMobileClose} aria-hidden="true" />}
        <aside
          className={cn(
            `fixed top-0 left-0 bottom-0 bg-white z-50 transition-transform duration-300 border-r border-border`,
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

  // Desktop — fixed sidebar
  return (
    <aside
      className="fixed top-0 left-0 bottom-0 bg-white border-r border-border z-30 flex flex-col shadow-card"
      style={{ width: `${SIDEBAR_WIDTH}px` }}
      role="navigation"
      aria-label="Sidebar navigation"
    >
      {sidebarContent}
    </aside>
  );
}
