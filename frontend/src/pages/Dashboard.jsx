import React, { Suspense, lazy } from 'react';
import { Routes, Route } from 'react-router-dom';
import AppLayout from '../layouts/AppLayout';
import DashboardOverview from './DashboardOverview';
import { Loader } from '@/components/ui/Loader';
import { ErrorBoundary } from '@/components/shared/ErrorBoundary';
import { PermissionGuard } from '@/components/shared/PermissionGuard';
import { FeatureGuard } from '@/components/shared/FeatureGuard';
import { SubscriptionProvider } from '@/context/SubscriptionContext';

const Reports = lazy(() => import('./reports/Reports'));
const Vehicles = lazy(() => import('./vehicles/Vehicles'));
const Drivers = lazy(() => import('./drivers/Drivers'));
const Trips = lazy(() => import('./trips/Trips'));
const Fuel = lazy(() => import('./fuel/Fuel'));
const Expenses = lazy(() => import('./expenses/Expenses'));
const Payments = lazy(() => import('./payments/Payments'));
const Maintenance = lazy(() => import('./maintenance/Maintenance'));

const Assets = lazy(() => import('./assets/Assets'));
const Documents = lazy(() => import('./documents/Documents'));
const Alerts = lazy(() => import('./alerts/Alerts'));
const Notifications = lazy(() => import('./notifications/Notifications'));
const Profile = lazy(() => import('./Profile'));
const Support = lazy(() => import('./support/Support'));
const Settings = lazy(() => import('./settings/Settings'));
const UserManagement = lazy(() => import('./admin/UserManagement'));
const RolesPermissions = lazy(() => import('./admin/RolesPermissions'));
const AuditLogs = lazy(() => import('./admin/AuditLogs'));
const OpportunityFeedPage = lazy(() => import('./opportunities/OpportunityFeedPage'));
const ChatBox = lazy(() => import('./chatbox/ChatBox'));

function RouteLoader() {
  return (
    <div className="flex items-center justify-center py-24 min-h-[400px]">
      <Loader size="lg" />
    </div>
  );
}

export default function Dashboard() {
  return (
    <ErrorBoundary title="Dashboard Navigation Error">
      <SubscriptionProvider>
        <Suspense fallback={<RouteLoader />}>
          <Routes>
            <Route element={<AppLayout />}>
              <Route index element={<PermissionGuard anyOf={['dashboard.view']}><DashboardOverview /></PermissionGuard>} />
              <Route path="chatbox" element={<PermissionGuard anyOf={['dashboard.view']}><FeatureGuard feature="operational_intelligence"><ChatBox /></FeatureGuard></PermissionGuard>} />
              <Route path="opportunities" element={<PermissionGuard anyOf={['dashboard.view', 'trips.view']}><FeatureGuard feature="operational_intelligence"><OpportunityFeedPage /></FeatureGuard></PermissionGuard>} />
              <Route path="reports" element={<PermissionGuard anyOf={['reports.view', 'reports.generate']}><FeatureGuard feature="basic_reports"><Reports /></FeatureGuard></PermissionGuard>} />
              <Route path="vehicles/*" element={<PermissionGuard anyOf={['vehicles.view']}><FeatureGuard feature="fleet_management"><Vehicles /></FeatureGuard></PermissionGuard>} />
              <Route path="drivers/*" element={<PermissionGuard anyOf={['drivers.view']}><FeatureGuard feature="driver_management"><Drivers /></FeatureGuard></PermissionGuard>} />
              <Route path="trips/*" element={<PermissionGuard anyOf={['trips.view']}><FeatureGuard feature="trip_management"><Trips /></FeatureGuard></PermissionGuard>} />
              <Route path="fuel/*" element={<PermissionGuard anyOf={['fuel.view']}><FeatureGuard feature="fuel_analytics"><Fuel /></FeatureGuard></PermissionGuard>} />
              <Route path="expenses/*" element={<PermissionGuard anyOf={['expenses.view']}><FeatureGuard feature="expense_management"><Expenses /></FeatureGuard></PermissionGuard>} />
              <Route path="payments/*" element={<PermissionGuard anyOf={['payments.view', 'vendors.view']}><FeatureGuard feature="expense_management"><Payments /></FeatureGuard></PermissionGuard>} />
              <Route path="maintenance/*" element={<PermissionGuard anyOf={['maintenance.view', 'spare_parts.view']}><FeatureGuard feature="maintenance_management"><Maintenance /></FeatureGuard></PermissionGuard>} />

              <Route path="assets/*" element={<PermissionGuard anyOf={['hardware_assets.view']}><FeatureGuard feature="gps_tracking"><Assets /></FeatureGuard></PermissionGuard>} />
              <Route path="documents/*" element={<PermissionGuard anyOf={['documents.view']}><FeatureGuard feature="document_management"><Documents /></FeatureGuard></PermissionGuard>} />
              <Route path="alerts/*" element={<PermissionGuard anyOf={['dashboard.view']}><Alerts /></PermissionGuard>} />
              <Route path="notifications/*" element={<Notifications />} />
              <Route path="profile/*" element={<Profile />} />
              <Route path="support" element={<PermissionGuard anyOf={['support.view', 'support.create', 'support.manage']}><Support /></PermissionGuard>} />
              <Route path="settings/*" element={<PermissionGuard anyOf={['company_settings.view', 'company_settings.update']}><Settings /></PermissionGuard>} />
              <Route path="admin/users/*" element={<PermissionGuard anyOf={['users.view', 'users.manage']}><FeatureGuard feature="team_management"><UserManagement /></FeatureGuard></PermissionGuard>} />
              <Route path="admin/roles/*" element={<PermissionGuard anyOf={['roles.view', 'roles.manage']}><FeatureGuard feature="team_management"><RolesPermissions /></FeatureGuard></PermissionGuard>} />
              <Route path="admin/audit/*" element={<PermissionGuard anyOf={['audit_logs.view', 'audit_logs.export']}><FeatureGuard feature="team_management"><AuditLogs /></FeatureGuard></PermissionGuard>} />
            </Route>
          </Routes>
        </Suspense>
      </SubscriptionProvider>
    </ErrorBoundary>
  );
}
