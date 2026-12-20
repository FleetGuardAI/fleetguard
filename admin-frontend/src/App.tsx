import { BrowserRouter as Router, Routes, Route, Navigate, Link } from 'react-router-dom';
import { ShieldAlert } from 'lucide-react';
import { AuthProvider, useAuth } from './AuthContext';
import Layout from './components/Layout';
import Login from './pages/Login';
import AcceptAdminInvite from './pages/AcceptAdminInvite';
import Dashboard from './pages/Dashboard';
import Companies from './pages/Companies';
import SubscriptionPlans from './pages/SubscriptionPlans';
import PlanRequests from './pages/PlanRequests';
import Reports from './pages/Reports';
import Users from './pages/Users';
import SystemSettings from './pages/SystemSettings';
import SupportTickets from './pages/SupportTickets';
import PasswordResets from './pages/PasswordResets';
import DocumentVerification from './pages/DocumentVerification';
import AuditLogs from './pages/AuditLogs';
import Profile from './pages/Profile';

import type { ReactElement } from 'react';

function ProtectedRoute({ children }: { children: ReactElement }) {
  const { isAuthenticated, isLoading } = useAuth();
  if (isLoading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-50 text-slate-600 text-sm">
        Verifying administrative session...
      </div>
    );
  }
  if (!isAuthenticated) {
    return <Navigate to="/login" replace />;
  }
  return children;
}

function RoleRoute({
  children,
  superAdminOnly = false,
  permission,
}: {
  children: ReactElement;
  superAdminOnly?: boolean;
  permission?: string;
}) {
  const { isSuperAdmin, can } = useAuth();
  const allowed = superAdminOnly ? isSuperAdmin : permission ? can(permission) : true;

  if (!allowed) {
    return (
      <div className="mx-auto mt-12 max-w-lg rounded-2xl border border-red-200 bg-white p-8 text-center shadow-sm">
        <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-red-50 text-red-600">
          <ShieldAlert size={24} />
        </div>
        <h1 className="mt-4 text-xl font-bold text-slate-900">Access Restricted</h1>
        <p className="mt-2 text-sm text-slate-600">
          This module requires <span className="font-semibold text-slate-900">SUPER_ADMIN</span> privileges. Your
          current role does not permit access to this route.
        </p>
        <Link
          to="/dashboard"
          className="mt-6 inline-flex items-center rounded-lg bg-emerald-600 px-5 py-2 text-sm font-semibold text-white hover:bg-emerald-700"
        >
          Return to Dashboard
        </Link>
      </div>
    );
  }
  return children;
}

function App() {
  return (
    <AuthProvider>
      <Router>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/accept-invite" element={<AcceptAdminInvite />} />
          <Route
            path="/"
            element={
              <ProtectedRoute>
                <Layout />
              </ProtectedRoute>
            }
          >
            <Route index element={<Navigate to="/dashboard" replace />} />
            <Route path="dashboard" element={<Dashboard />} />
            <Route
              path="companies"
              element={
                <RoleRoute permission="companies.view">
                  <Companies />
                </RoleRoute>
              }
            />
            <Route
              path="subscription-plans"
              element={
                <RoleRoute permission="subscriptions.view">
                  <SubscriptionPlans />
                </RoleRoute>
              }
            />
            <Route
              path="plan-requests"
              element={
                <RoleRoute permission="plan_requests.manage">
                  <PlanRequests />
                </RoleRoute>
              }
            />
            <Route
              path="reports"
              element={
                <RoleRoute permission="reports.view">
                  <Reports />
                </RoleRoute>
              }
            />
            <Route
              path="users"
              element={
                <RoleRoute superAdminOnly>
                  <Users />
                </RoleRoute>
              }
            />
            <Route
              path="system-settings"
              element={
                <RoleRoute superAdminOnly>
                  <SystemSettings />
                </RoleRoute>
              }
            />
            <Route
              path="tickets"
              element={
                <RoleRoute permission="support.view">
                  <SupportTickets />
                </RoleRoute>
              }
            />
            <Route
              path="password-resets"
              element={
                <RoleRoute permission="password_resets.view">
                  <PasswordResets />
                </RoleRoute>
              }
            />
            <Route
              path="documents"
              element={
                <RoleRoute permission="documents.view">
                  <DocumentVerification />
                </RoleRoute>
              }
            />
            <Route
              path="audit-logs"
              element={
                <RoleRoute superAdminOnly>
                  <AuditLogs />
                </RoleRoute>
              }
            />
            <Route path="profile" element={<Profile />} />
          </Route>
        </Routes>
      </Router>
    </AuthProvider>
  );
}

export default App;
