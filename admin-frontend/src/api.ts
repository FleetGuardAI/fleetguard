import axios from 'axios';

function resolveAdminBaseUrl(): string {
  const envUrl = ((import.meta.env.VITE_API_BASE_URL || import.meta.env.VITE_API_URL) as string | undefined)?.trim();
  if (envUrl) {
    const cleaned = envUrl.replace(/\/+$/, '');
    if (cleaned.endsWith('/admin')) {
      return cleaned;
    }
    if (cleaned.endsWith('/api/v1')) {
      return `${cleaned}/admin`;
    }
    if (cleaned.endsWith('/api')) {
      return `${cleaned}/v1/admin`;
    }
    return `${cleaned}/api/v1/admin`;
  }
  return import.meta.env.PROD
    ? "https://fleetguard-hpip.onrender.com/api/v1/admin"
    : "http://localhost:8000/api/v1/admin";
}

const MUTATING_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);
let inMemoryCsrfToken: string | null = null;

export function getCookieValue(name: string): string | null {
  if (typeof document === "undefined" || !document.cookie) return null;
  const prefix = `${name}=`;
  const parts = document.cookie.split(";");
  for (let i = 0; i < parts.length; i += 1) {
    const trimmed = parts[i].trim();
    if (trimmed.startsWith(prefix)) {
      return decodeURIComponent(trimmed.slice(prefix.length));
    }
  }
  return null;
}

const api = axios.create({
  baseURL: resolveAdminBaseUrl(),
  timeout: 30000,
  withCredentials: true,
  headers: {
    "Content-Type": "application/json",
  },
});

api.interceptors.request.use((config) => {
  const method = (config.method || "GET").toUpperCase();
  if (MUTATING_METHODS.has(method)) {
    const csrfToken = getCookieValue("fg_csrf_token") || inMemoryCsrfToken;
    if (csrfToken) {
      config.headers["X-CSRF-Token"] = csrfToken;
    }
  }
  return config;
});

api.interceptors.response.use(
  (response) => {
    const headerToken = response?.headers?.["x-csrf-token"];
    if (typeof headerToken === "string" && headerToken.trim()) {
      inMemoryCsrfToken = headerToken.trim();
    }
    return response;
  },
  (error) => {
    console.error("[SUPER ADMIN API ERROR]", {
      status: error.response?.status,
      data: error.response?.data,
      url: error.config?.url,
      baseURL: error.config?.baseURL,
    });
    return Promise.reject(error);
  }
);

export function getApiErrorMessage(error: any): string {
  if (error?.response?.data) {
    const data = error.response.data;
    if (typeof data === "string") return data;
    if (data.detail) {
      if (typeof data.detail === "string") return data.detail;
      if (Array.isArray(data.detail)) {
        return data.detail.map((item: any) => {
          if (typeof item === "string") return item;
          if (item.loc) return `${item.loc.join('.')}: ${item.msg}`;
          return item.msg || item.message || JSON.stringify(item);
        }).join(", ");
      }
      if (typeof data.detail === "object" && data.detail.message) return data.detail.message;
      return JSON.stringify(data.detail);
    }
    if (data.message) {
      return typeof data.message === "string" ? data.message : JSON.stringify(data.message);
    }
    return JSON.stringify(data);
  }
  if (error?.message) {
    return error.message;
  }
  return "An unexpected error occurred.";
}

export interface SubscriptionPlanItem {
  id: number;
  plan_code: string;
  name: string;
  tagline?: string | null;
  badge?: string | null;
  price_per_vehicle: number;
  currency: string;
  gst_percent: number;
  recommended_min_vehicles: number;
  recommended_max_vehicles?: number | null;
  feature_entitlements: string[];
  feature_highlights: string[];
  display_order: number;
  is_public: boolean;
  is_active: boolean;
  company_count?: number;
}

export interface PlanRequestItem {
  id: number;
  request_id: string;
  company_name: string;
  contact_person_name: string;
  email: string;
  phone_number: string;
  city: string;
  state: string;
  country: string;
  plan_id: number;
  plan_code: string;
  plan_name?: string;
  price_per_truck: number;
  requested_vehicle_quantity: number;
  estimated_monthly_amount: number;
  gst_percent: number;
  estimated_gst_amount: number;
  estimated_total_with_gst: number;
  additional_requirements?: string | null;
  request_status: "PENDING" | "UNDER_REVIEW" | "APPROVED" | "REJECTED" | "PROVISIONED";
  created_company_id?: number | null;
  admin_notes?: string | null;
  processed_at?: string | null;
  google_sheet_sync_status: string;
  google_sheet_row_number?: number | null;
  google_sheet_sync_attempts: number;
  google_sheet_last_error?: string | null;
  google_sheet_last_synced_at?: string | null;
  created_at: string;
  updated_at: string;
}

export interface AdminCompanySummary {
  company_id: number;
  company_name: string;
  owner_name: string;
  email?: string | null;
  mobile_number: string;
  city?: string | null;
  state?: string | null;
  country?: string | null;
  company_status: string;
  plan_code: string;
  plan_name: string;
  price_per_vehicle: number;
  vehicle_limit: number;
  active_vehicles: number;
  total_vehicles: number;
  is_over_limit: boolean;
  monthly_amount: number;
  subscription_status: "ACTIVE" | "TRIAL" | "SUSPENDED" | "EXPIRED";
  start_date?: string | null;
  expiry_date?: string | null;
  admin_user_id?: number | null;
  admin_account_status?: string | null;
  created_at?: string | null;
}

export const adminSaasApi = {
  getSubscriptionPlans: () => api.get<{ plans: SubscriptionPlanItem[]; feature_catalog: Record<string, any> }>("/subscription-plans"),
  getPlanRequests: (params?: Record<string, string>) => api.get<{ total: number; items: PlanRequestItem[] }>("/plan-requests", { params }),
  getPlanRequest: (requestId: string) => api.get<PlanRequestItem>(`/plan-requests/${encodeURIComponent(requestId)}`),
  updatePlanRequestStatus: (requestId: string, payload: { request_status: string; admin_notes?: string | null }) =>
    api.patch<PlanRequestItem>(`/plan-requests/${encodeURIComponent(requestId)}`, payload),
  syncPlanRequestToSheet: (requestId: string) =>
    api.post<PlanRequestItem>(`/plan-requests/${encodeURIComponent(requestId)}/sync-sheet`),
  getCompanies: (params?: Record<string, string>) => api.get<{ total: number; items: AdminCompanySummary[] }>("/companies", { params }),
  getCompanyDetail: (companyId: number) => api.get<any>(`/companies/${companyId}`),
  createCompany: (payload: Record<string, any>) => api.post<any>("/companies", payload),
  updateCompanySubscription: (companyId: number, payload: Record<string, any>) =>
    api.patch<any>(`/companies/${companyId}/subscription`, payload),
  regenerateOnboardingLink: (companyId: number) =>
    api.post<any>(`/companies/${companyId}/regenerate-onboarding-link`),
  getIntegrationSettings: () => api.get<any>("/system-settings/integrations"),
  getUsersDirectory: () => api.get<any>("/users"),
};

export default api;
