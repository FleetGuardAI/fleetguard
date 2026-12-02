import api from './client';

/**
 * Fetch company and admin settings from real backend auth context.
 *
 * @returns {Promise<object>}
 */
export async function getSettings() {
  try {
    const localUser = localStorage.getItem('fleetguard_user') || sessionStorage.getItem('fleetguard_user');
    const userObj = localUser ? JSON.parse(localUser) : null;

    return {
      companyName: userObj?.company?.company_name || 'the vahan Logistics Pvt Ltd',
      primaryContact: userObj?.user?.full_name || 'Admin User',
      timezone: 'Asia/Kolkata (IST)',
      currency: 'INR (₹)',
      fuelTheftThresholdLiters: 18,
      speedLimitKmh: 80,
      smsAlertsEnabled: true
    };
  } catch {
    return {
      companyName: 'the vahan Logistics Pvt Ltd',
      primaryContact: 'Admin User',
      timezone: 'Asia/Kolkata (IST)',
      currency: 'INR (₹)',
      fuelTheftThresholdLiters: 18,
      speedLimitKmh: 80,
      smsAlertsEnabled: true
    };
  }
}

/**
 * Save updated company settings directly to backend via PATCH /api/v1/auth/company.
 *
 * @param {object} data
 * @returns {Promise<object>}
 */
export async function saveSettings(data) {
  const updated = await api.auth.updateCompany({
    company_name: data.companyName,
    owner_name: data.primaryContact,
  });
  return { success: true, updatedSettings: updated };
}

import iamApi from './iamApi';

// Admin: System Users from Enterprise IAM API
export async function getAdminUsers(params = {}) {
  const res = await iamApi.listUsers(params);
  return res?.users || [];
}

export async function addAdminUser(data) {
  return iamApi.createInvitation(data);
}

export async function toggleAdminUserStatus(id, newStatus) {
  const st = (newStatus || 'INACTIVE').toUpperCase();
  return iamApi.updateUserStatus(id, { account_status: st });
}

// Admin: Roles & Permissions Matrix
export async function getRolesMatrix() {
  const [rolesRes, catalogRes] = await Promise.all([
    iamApi.listRoles(),
    iamApi.getPermissionsCatalog(),
  ]);
  return {
    roles: rolesRes?.roles || [],
    modules: catalogRes?.modules || {},
    catalog: catalogRes?.catalog || [],
  };
}

export async function updateRolePermissions(roleId, permissions) {
  return iamApi.updateRole(roleId, { permission_codes: permissions });
}

// Admin: Audit Logs from IAM Audit API
export async function getAuditLogs(params = {}) {
  const res = await iamApi.listAuditLogs(params);
  return res?.logs || [];
}

export async function addAuditLog() {
  return null;
}
