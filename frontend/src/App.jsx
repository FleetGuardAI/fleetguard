import React from 'react';
import { Routes, Route, Navigate } from 'react-router-dom';
import { AuthProvider } from './context/AuthContext';
import LandingPage from './pages/LandingPage';
import Login from './pages/Login';
import Plans from './pages/Plans';
import ForgotPassword from './pages/ForgotPassword';
import Dashboard from './pages/Dashboard';
import AcceptInvite from './pages/AcceptInvite';

import Downloads from './pages/Downloads';
import DriverOtpBridge from './pages/DriverOtpBridge';
import PublicTripTrack from './pages/trips/PublicTripTrack';

/**
 * the vahan Application Root
 * Routes:
 *   /                → Marketing landing page
 *   /login           → Authentication page
 *   /plans           → Public SaaS plan selector & onboarding request flow
 *   /forgot-password → Password reset request/reset page
 *   /accept-invite   → Cryptographic invitation & QR staff onboarding
 *   /downloads       → Downloads page for mobile apps
 *   /dashboard       → Owner & Staff RBAC Protected BI Dashboard
 *   /dashboard/*     → Dashboard sub-routes
 */
export default function App() {
  return (
    <AuthProvider>
      <Routes>
        <Route path="/" element={<LandingPage />} />
        <Route path="/login" element={<Login />} />
        <Route path="/plans" element={<Plans />} />
        <Route path="/request-plan" element={<Plans />} />
        <Route path="/register" element={<Navigate to="/plans" replace />} />
        <Route path="/forgot-password" element={<ForgotPassword />} />
        <Route path="/accept-invite" element={<AcceptInvite />} />
        <Route path="/downloads" element={<Downloads />} />

        <Route path="/bridge/driver-otp" element={<DriverOtpBridge />} />
        <Route path="/track/:token" element={<PublicTripTrack />} />
        <Route path="/dashboard/*" element={<Dashboard />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </AuthProvider>
  );
}
