import React from 'react';
import { NavLink, useLocation, useInRouterContext } from 'react-router-dom';
import { useAuth } from '@/context/AuthContext';
import { useSubscription } from '@/context/SubscriptionContext';
import { cn } from '@/utils/cn';

function SubNavBar(props) {
  const inRouter = useInRouterContext();
  if (!inRouter) return null;
  return <SubNavBarInner {...props} />;
}

function SubNavBarInner({ items, activeMatch }) {
  const { canAny } = useAuth();
  const { hasFeature, subscription, vehicleUsage } = useSubscription();
  const location = useLocation();

  const visibleItems = items.filter(
    (item) =>
      (!item.permissions || canAny(item.permissions)) &&
      (!item.feature || hasFeature(item.feature))
  );

  if (visibleItems.length === 0) return null;

  return (
    <div className="mb-5 flex flex-wrap items-center justify-between gap-3 border-b border-[#E5E2DA] pb-3 font-v2">
      <nav
        aria-label="Section navigation"
        className="inline-flex flex-wrap items-center gap-1 rounded-[8px] border border-[#E2DFD7] bg-[#ECEAE4] p-1"
      >
        {visibleItems.map((item) => {
          const isActive = activeMatch
            ? activeMatch(item, location)
            : location.pathname === item.to || location.pathname.startsWith(`${item.to}/`);
          return (
            <NavLink
              key={item.key}
              to={item.to}
              className={cn(
                'px-3 py-1.5 text-[12px] font-medium rounded-[6px] transition-colors whitespace-nowrap',
                isActive
                  ? 'bg-[#FFFFFF] text-[#1C1F22] shadow-sm'
                  : 'text-[#525860] hover:text-[#1C1F22]'
              )}
            >
              {item.label}
            </NavLink>
          );
        })}
      </nav>

      {subscription && (
        <div
          data-testid="workspace-subscription-pill"
          className="hidden sm:inline-flex items-center gap-2 rounded-[5px] border border-[#E2DFD7] bg-[#FFFFFF] px-2.5 py-1 text-[11px] text-[#525860]"
        >
          <span className="font-medium text-[#1C1F22]">{subscription.plan_name}</span>
          <span aria-hidden="true">·</span>
          <span className="font-tabular-mono">
            {vehicleUsage.active}/{vehicleUsage.limit} trucks
          </span>
        </div>
      )}
    </div>
  );
}

export function FleetSubNav() {
  const items = [
    { key: 'live-gps', label: 'Live GPS', to: '/dashboard/vehicles?view=live', permissions: ['vehicles.view'], feature: 'gps_tracking' },
    { key: 'vehicles', label: 'Vehicles', to: '/dashboard/vehicles', permissions: ['vehicles.view'], feature: 'fleet_management' },
    { key: 'maintenance', label: 'Maintenance & tyres', to: '/dashboard/maintenance', permissions: ['maintenance.view', 'spare_parts.view'], feature: 'maintenance_management' },
    { key: 'assets', label: 'Hardware assets', to: '/dashboard/assets', permissions: ['hardware_assets.view'], feature: 'gps_tracking' },
    { key: 'documents', label: 'Documents', to: '/dashboard/documents', permissions: ['documents.view'], feature: 'document_management' },
    { key: 'alerts', label: 'Alerts', to: '/dashboard/alerts', permissions: ['dashboard.view'] },
    { key: 'opportunities', label: 'Opportunities', to: '/dashboard/opportunities', permissions: ['dashboard.view', 'trips.view'], feature: 'operational_intelligence' },
  ];

  const activeMatch = (item, location) => {
    const isLiveQuery = new URLSearchParams(location.search).get('view') === 'live';
    if (item.key === 'live-gps') {
      return location.pathname === '/dashboard/vehicles' && isLiveQuery;
    }
    if (item.key === 'vehicles') {
      return location.pathname.startsWith('/dashboard/vehicles') && !isLiveQuery;
    }
    return location.pathname === item.to || location.pathname.startsWith(`${item.to}/`);
  };

  return <SubNavBar items={items} activeMatch={activeMatch} />;
}

export function KhataSubNav() {
  const items = [
    { key: 'fuel', label: 'Fuel & audits', to: '/dashboard/fuel', permissions: ['fuel.view'], feature: 'fuel_analytics' },
    { key: 'expenses', label: 'Expenses & OCR', to: '/dashboard/expenses', permissions: ['expenses.view'], feature: 'expense_management' },
    { key: 'payments', label: 'Payments & khata', to: '/dashboard/payments', permissions: ['payments.view', 'vendors.view'], feature: 'expense_management' },
  ];
  return <SubNavBar items={items} />;
}

export function SettingsSubNav() {
  const items = [
    { key: 'settings', label: 'Company & rules', to: '/dashboard/settings', permissions: ['company_settings.view', 'company_settings.update'] },
    { key: 'users', label: 'System users', to: '/dashboard/admin/users', permissions: ['users.view', 'users.manage'], feature: 'team_management' },
    { key: 'roles', label: 'Roles & permissions', to: '/dashboard/admin/roles', permissions: ['roles.view', 'roles.manage'], feature: 'team_management' },
    { key: 'audit', label: 'Audit logs', to: '/dashboard/admin/audit', permissions: ['audit_logs.view', 'audit_logs.export'], feature: 'team_management' },
    { key: 'support', label: 'Support', to: '/dashboard/support', permissions: ['support.view', 'support.create', 'support.manage'] },
    { key: 'profile', label: 'Profile', to: '/dashboard/profile' },
  ];
  return <SubNavBar items={items} />;
}
