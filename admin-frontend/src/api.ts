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

export default api;
