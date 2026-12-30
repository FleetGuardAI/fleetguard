import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Clock,
  Copy,
  Download,
  Eye,
  FileText,
  Filter,
  GitCommitHorizontal,
  Lock,
  Pause,
  Play,
  RefreshCw,
  Search,
  Shield,
  ShieldAlert,
  ShieldCheck,
  Smartphone,
  Terminal,
  UserCheck,
  Users,
  XCircle,
} from 'lucide-react';
import auditApi from '@/api/auditApi';
import { useAuth } from '@/context/AuthContext';
import { useOwnerWebSocket } from '@/hooks/useOwnerWebSocket';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Loader } from '@/components/ui/Loader';
import { Modal } from '@/components/ui/Modal';
import { useToast } from '@/components/ui/Toast';
import { SettingsSubNav } from '@/components/shared/WorkspaceSubNav';
import { cn } from '@/utils/cn';

const CATEGORY_META = {
  AUTH_SECURITY: { label: 'Auth & Security', badge: 'bg-indigo-50 text-indigo-700 border-indigo-200' },
  USER_MANAGEMENT: { label: 'User Management', badge: 'bg-sky-50 text-sky-700 border-sky-200' },
  ROLES_PERMISSIONS: { label: 'Roles & RBAC', badge: 'bg-purple-50 text-purple-700 border-purple-200' },
  FLEET_OPERATIONS: { label: 'Fleet Ops', badge: 'bg-emerald-50 text-emerald-700 border-emerald-200' },
  TRIP_MANAGEMENT: { label: 'Trip Ops', badge: 'bg-teal-50 text-teal-700 border-teal-200' },
  FINANCIAL: { label: 'Financial', badge: 'bg-amber-50 text-amber-800 border-amber-200' },
  DOCUMENTS_COMPLIANCE: { label: 'Compliance & Docs', badge: 'bg-cyan-50 text-cyan-800 border-cyan-200' },
  MAINTENANCE_HARDWARE: { label: 'Maintenance & GPS', badge: 'bg-orange-50 text-orange-800 border-orange-200' },
  COMPANY_SETTINGS: { label: 'Settings & Governance', badge: 'bg-slate-100 text-slate-700 border-slate-300' },
};

const SOURCE_LABELS = {
  OWNER_WEB: 'Web Dashboard',
  OWNER_APP: 'Owner App',
  DRIVER_APP: 'Driver App',
  BACKEND_API: 'Backend API',
  SYSTEM_AUTOMATION: 'System Automation',
  SUPER_ADMIN_CONSOLE: 'Platform Admin',
};

const RESULT_BADGES = {
  SUCCESS: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  FAILURE: 'bg-red-50 text-red-700 border-red-200',
  DENIED: 'bg-rose-100 text-rose-800 border-rose-300',
};

const SEVERITY_BADGES = {
  INFORMATIONAL: 'bg-slate-100 text-slate-700 border-slate-200',
  INFO: 'bg-slate-100 text-slate-700 border-slate-200',
  LOW: 'bg-sky-50 text-sky-700 border-sky-200',
  MEDIUM: 'bg-amber-50 text-amber-800 border-amber-200',
  HIGH: 'bg-orange-100 text-orange-800 border-orange-300',
  CRITICAL: 'bg-red-100 text-red-800 border-red-300',
};

const ALERT_STATUS_BADGES = {
  OPEN: 'bg-red-50 text-red-700 border-red-200',
  INVESTIGATING: 'bg-amber-50 text-amber-800 border-amber-200',
  RESOLVED: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  DISMISSED: 'bg-slate-100 text-slate-600 border-slate-200',
};

const DATE_PRESETS = [
  { id: '', label: 'All Time' },
  { id: 'today', label: 'Today' },
  { id: '24h', label: 'Last 24h' },
  { id: '7d', label: 'Last 7d' },
  { id: '30d', label: 'Last 30d' },
  { id: 'custom', label: 'Custom' },
];

const INITIAL_FILTERS = {
  search: '',
  category: '',
  actor_user_id: '',
  actor_identity_type: '',
  source_app: '',
  resource_type: '',
  result: '',
  date_preset: '',
  date_from: '',
  date_to: '',
};

function formatDateTime(iso) {
  if (!iso) return '—';
  try {
    return new Date(iso).toLocaleString(undefined, {
      year: 'numeric',
      month: 'short',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    });
  } catch {
    return String(iso);
  }
}

function getDiffEntries(prevObj, nextObj) {
  const prev = (prevObj && typeof prevObj === 'object' && !Array.isArray(prevObj)) ? prevObj : {};
  const next = (nextObj && typeof nextObj === 'object' && !Array.isArray(nextObj)) ? nextObj : {};
  const keys = Array.from(new Set([...Object.keys(prev), ...Object.keys(next)]));
  return keys.map((key) => ({
    key,
    prev: prev[key],
    next: next[key],
    changed: JSON.stringify(prev[key]) !== JSON.stringify(next[key]),
  }));
}

function formatJsonValue(v) {
  if (v === undefined) return '—';
  if (v === null) return 'null';
  if (typeof v === 'object') return JSON.stringify(v, null, 2);
  return String(v);
}

function classifyApiError(e, fallbackMessage) {
  const status = e?.status ?? (e?.isNetworkError ? 0 : 500);
  if (status === 404) {
    return {
      status: 404,
      kind: 'NOT_FOUND',
      title: 'Audit Service Endpoint Unavailable (404)',
      message: e?.message || 'The requested audit endpoint was not found on the backend.',
    };
  }
  if (status === 401) {
    return {
      status: 401,
      kind: 'UNAUTHORIZED',
      title: 'Session Expired (401)',
      message: e?.message || 'Please log in again to inspect company audit logs.',
    };
  }
  if (status === 403) {
    return {
      status: 403,
      kind: 'FORBIDDEN',
      title: 'Access Restricted (403)',
      message: e?.message || 'You do not hold audit_logs.view permission for this organization.',
    };
  }
  return {
    status: status || 0,
    kind: 'UNAVAILABLE',
    title: status >= 500 ? `Backend Server Error (${status})` : 'Backend Service Unavailable',
    message: e?.message || fallbackMessage || 'Unable to connect to the audit backend service.',
  };
}

function AuditApiErrorCard({ err, onRetry }) {
  if (!err) return null;
  const isAuth = err.kind === 'FORBIDDEN' || err.kind === 'UNAUTHORIZED';
  return (
    <div className={cn(
      'py-12 px-6 text-center rounded-2xl border',
      isAuth ? 'bg-rose-50/40 border-rose-200' : 'bg-amber-50/40 border-amber-200'
    )}>
      {isAuth ? (
        <ShieldAlert className="w-10 h-10 text-rose-600 mx-auto mb-2" />
      ) : (
        <AlertTriangle className="w-10 h-10 text-amber-600 mx-auto mb-2" />
      )}
      <p className="text-sm font-bold text-slate-900">{err.title}</p>
      <p className="text-xs text-slate-600 mt-1 max-w-md mx-auto">{err.message}</p>
      {onRetry && err.kind !== 'FORBIDDEN' && (
        <Button variant="outline" size="sm" onClick={onRetry} className="mt-3 gap-1.5">
          <RefreshCw className="w-3.5 h-3.5" />
          Retry Request
        </Button>
      )}
    </div>
  );
}

export default function AuditLogs() {
  const [searchParams, setSearchParams] = useSearchParams();
  const { can, canAny } = useAuth();
  const { success, error, info } = useToast();
  const toastRef = useRef({ success, error, info });
  toastRef.current = { success, error, info };

  const canExport = can('audit_logs.export');
  const canManageSecurity = canAny(['company_settings.update', 'users.manage_status']);

  const [activeTab, setActiveTab] = useState(searchParams.get('tab') || 'directory');
  const [filters, setFilters] = useState(() => ({
    search: searchParams.get('search') || '',
    category: searchParams.get('category') || '',
    actor_user_id: searchParams.get('actor_user_id') || '',
    actor_identity_type: searchParams.get('actor_identity_type') || '',
    source_app: searchParams.get('source_app') || '',
    resource_type: searchParams.get('resource_type') || '',
    result: searchParams.get('result') || '',
    date_preset: searchParams.get('date_preset') || '',
    date_from: searchParams.get('date_from') || '',
    date_to: searchParams.get('date_to') || '',
  }));
  const [searchInput, setSearchInput] = useState(filters.search);
  const [page, setPage] = useState(Number(searchParams.get('page')) || 1);
  const [pageSize, setPageSize] = useState(25);

  const [kpis, setKpis] = useState(null);
  const [facets, setFacets] = useState({ categories: [], source_apps: [], resource_types: [], identity_types: [], results: [], actors: [] });
  const [logs, setLogs] = useState([]);
  const [totalLogs, setTotalLogs] = useState(0);
  const [totalPages, setTotalPages] = useState(1);

  const [loadingLogs, setLoadingLogs] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [summaryError, setSummaryError] = useState(null);
  const [exportingFormat, setExportingFormat] = useState(null);

  // Live Timeline state
  const [liveStreaming, setLiveStreaming] = useState(true);
  const [timelineEvents, setTimelineEvents] = useState([]);
  const [loadingTimeline, setLoadingTimeline] = useState(false);
  const [timelineError, setTimelineError] = useState(null);

  // Security Alerts state
  const [alerts, setAlerts] = useState([]);
  const [alertFilterStatus, setAlertFilterStatus] = useState('');
  const [alertFilterSeverity, setAlertFilterSeverity] = useState('');
  const [loadingAlerts, setLoadingAlerts] = useState(false);
  const [alertsError, setAlertsError] = useState(null);
  const [triageTarget, setTriageTarget] = useState(null);

  // In-flight request cancellation refs
  const summaryAbortRef = useRef(null);
  const directoryAbortRef = useRef(null);
  const timelineAbortRef = useRef(null);
  const alertsAbortRef = useRef(null);
  const inspectAbortRef = useRef(null);
  const [triageStatus, setTriageStatus] = useState('RESOLVED');
  const [triageNotes, setTriageNotes] = useState('');
  const [savingTriage, setSavingTriage] = useState(false);

  // Integrity & Governance state
  const [integrityReport, setIntegrityReport] = useState(null);
  const [verifyingIntegrity, setVerifyingIntegrity] = useState(false);
  const [policyForm, setPolicyForm] = useState({
    hot_retention_days: 365,
    archive_retention_days: 2555,
    auto_archive_enabled: true,
    brute_force_threshold: 5,
    forbidden_burst_threshold: 5,
    window_minutes: 15,
  });
  const [savingPolicy, setSavingPolicy] = useState(false);

  // Detail & Investigation Drawer/Modal state
  const [inspectOpen, setInspectOpen] = useState(false);
  const [inspectTab, setInspectTab] = useState('overview');
  const [inspectLoading, setInspectLoading] = useState(false);
  const [inspectData, setInspectData] = useState(null);

  // Debounce search input -> filters.search
  useEffect(() => {
    const t = setTimeout(() => {
      setFilters((prev) => {
        if (prev.search === searchInput) return prev;
        setPage(1);
        return { ...prev, search: searchInput };
      });
    }, 300);
    return () => clearTimeout(t);
  }, [searchInput]);

  // Persist active filters & tab in URL search params (guarded to avoid render loops)
  const currentQs = searchParams.toString();
  useEffect(() => {
    const next = new URLSearchParams();
    if (activeTab !== 'directory') next.set('tab', activeTab);
    if (page > 1) next.set('page', String(page));
    Object.entries(filters).forEach(([k, v]) => {
      if (v) next.set(k, v);
    });
    if (next.toString() !== currentQs) {
      setSearchParams(next, { replace: true });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTab, filters, page, currentQs]);

  const hasActiveFilters = useMemo(
    () => Object.values(filters).some((v) => Boolean(v)),
    [filters]
  );

  const loadHeaderSummary = useCallback(async () => {
    summaryAbortRef.current?.abort();
    const controller = new AbortController();
    summaryAbortRef.current = controller;
    setSummaryError(null);
    try {
      const [kpiRes, facetRes] = await Promise.all([
        auditApi.getKpis({ signal: controller.signal }),
        auditApi.getFacets({ signal: controller.signal }),
      ]);
      if (controller.signal.aborted) return;
      setKpis(kpiRes);
      if (facetRes) setFacets(facetRes);
    } catch (e) {
      if (e?.name === 'AbortError') return;
      setSummaryError(classifyApiError(e, 'Failed to load audit statistics and filters.'));
    }
  }, []);

  const loadDirectory = useCallback(async () => {
    directoryAbortRef.current?.abort();
    const controller = new AbortController();
    directoryAbortRef.current = controller;
    setLoadingLogs(true);
    setLoadError(null);
    try {
      const res = await auditApi.listLogs(
        {
          ...filters,
          page,
          page_size: pageSize,
        },
        { signal: controller.signal }
      );
      if (controller.signal.aborted) return;
      setLogs(res?.logs || res?.items || []);
      setTotalLogs(res?.total ?? (res?.logs?.length || 0));
      setTotalPages(res?.total_pages ?? 1);
    } catch (e) {
      if (e?.name === 'AbortError') return;
      setLoadError(classifyApiError(e, 'Failed to load audit events.'));
    } finally {
      if (!controller.signal.aborted) {
        setLoadingLogs(false);
      }
    }
  }, [filters, page, pageSize]);

  const loadTimeline = useCallback(async () => {
    timelineAbortRef.current?.abort();
    const controller = new AbortController();
    timelineAbortRef.current = controller;
    setLoadingTimeline(true);
    setTimelineError(null);
    try {
      const res = await auditApi.getTimeline(
        {
          category: filters.category,
          source_app: filters.source_app,
          result: filters.result,
          limit: 80,
        },
        { signal: controller.signal }
      );
      if (controller.signal.aborted) return;
      setTimelineEvents(res?.events || []);
    } catch (e) {
      if (e?.name === 'AbortError') return;
      const errInfo = classifyApiError(e, 'Could not load activity timeline.');
      setTimelineError(errInfo);
      toastRef.current.error('Timeline Error', errInfo.message);
    } finally {
      if (!controller.signal.aborted) {
        setLoadingTimeline(false);
      }
    }
  }, [filters.category, filters.source_app, filters.result]);

  const loadAlerts = useCallback(async () => {
    alertsAbortRef.current?.abort();
    const controller = new AbortController();
    alertsAbortRef.current = controller;
    setLoadingAlerts(true);
    setAlertsError(null);
    try {
      const res = await auditApi.listSecurityAlerts(
        {
          status: alertFilterStatus,
          severity: alertFilterSeverity,
        },
        { signal: controller.signal }
      );
      if (controller.signal.aborted) return;
      setAlerts(res?.alerts || []);
    } catch (e) {
      if (e?.name === 'AbortError') return;
      const errInfo = classifyApiError(e, 'Could not load security monitoring alerts.');
      setAlertsError(errInfo);
      toastRef.current.error('Alerts Error', errInfo.message);
    } finally {
      if (!controller.signal.aborted) {
        setLoadingAlerts(false);
      }
    }
  }, [alertFilterStatus, alertFilterSeverity]);

  useEffect(() => () => {
    summaryAbortRef.current?.abort();
    directoryAbortRef.current?.abort();
    timelineAbortRef.current?.abort();
    alertsAbortRef.current?.abort();
    inspectAbortRef.current?.abort();
  }, []);

  const loadGovernance = useCallback(async () => {
    try {
      const polRes = await auditApi.getPolicy();
      if (polRes?.policy) {
        setPolicyForm({
          hot_retention_days: polRes.policy.hot_retention_days ?? 365,
          archive_retention_days: polRes.policy.archive_retention_days ?? 2555,
          auto_archive_enabled: Boolean(polRes.policy.auto_archive_enabled ?? true),
          brute_force_threshold: polRes.policy.brute_force_threshold ?? 5,
          forbidden_burst_threshold: polRes.policy.forbidden_burst_threshold ?? 5,
          window_minutes: polRes.policy.window_minutes ?? 15,
        });
      }
    } catch {
      // silent
    }
  }, []);

  useEffect(() => {
    loadHeaderSummary();
  }, [loadHeaderSummary]);

  useEffect(() => {
    loadDirectory();
  }, [loadDirectory]);

  useEffect(() => {
    if (activeTab === 'timeline') loadTimeline();
    if (activeTab === 'security') loadAlerts();
    if (activeTab === 'integrity') loadGovernance();
  }, [activeTab, loadTimeline, loadAlerts, loadGovernance]);

  // Real-time WebSocket stream for live Audit Trail updates
  const handleWsEvent = useCallback((msg) => {
    if (!liveStreaming || !msg || msg.type !== 'audit_event_created' || !msg.data) return;
    const ev = msg.data;
    setTimelineEvents((prev) => {
      if (prev.some((x) => x.id === ev.id)) return prev;
      return [ev, ...prev].slice(0, 120);
    });
    if (page === 1 && !hasActiveFilters) {
      setLogs((prev) => {
        if (prev.some((x) => x.id === ev.id)) return prev;
        return [ev, ...prev].slice(0, pageSize);
      });
      setTotalLogs((n) => n + 1);
    }
    setKpis((prev) => prev ? {
      ...prev,
      total_events_today: (prev.total_events_today || 0) + 1,
      successful_events_today: ev.result === 'SUCCESS' ? (prev.successful_events_today || 0) + 1 : prev.successful_events_today,
      failed_actions_today: (ev.result === 'FAILURE' || ev.result === 'DENIED') ? (prev.failed_actions_today || 0) + 1 : prev.failed_actions_today,
      security_events_today: (ev.category === 'AUTH_SECURITY' || ev.result === 'DENIED') ? (prev.security_events_today || 0) + 1 : prev.security_events_today,
    } : prev);
  }, [liveStreaming, page, hasActiveFilters, pageSize]);

  useOwnerWebSocket(
    handleWsEvent,
    liveStreaming && loadError?.status !== 401 && loadError?.status !== 403
  );

  const openInspector = async (eventId) => {
    inspectAbortRef.current?.abort();
    const controller = new AbortController();
    inspectAbortRef.current = controller;
    setInspectOpen(true);
    setInspectTab('overview');
    setInspectLoading(true);
    try {
      const res = await auditApi.getLogDetail(eventId, { signal: controller.signal });
      if (!controller.signal.aborted) {
        setInspectData(res);
      }
    } catch (e) {
      if (e?.name === 'AbortError') return;
      error('Inspection Failed', e?.message || 'Unable to load full event details.');
      setInspectOpen(false);
    } finally {
      if (!controller.signal.aborted) {
        setInspectLoading(false);
      }
    }
  };

  const handleCopy = async (label, value) => {
    if (!value) return;
    try {
      await navigator.clipboard.writeText(String(value));
      info('Copied', `${label} copied to clipboard.`);
    } catch {
      error('Clipboard Error', 'Could not copy to clipboard.');
    }
  };

  const handleExport = async (format) => {
    if (!canExport) {
      error('Permission Denied', 'You do not hold audit_logs.export permission.');
      return;
    }
    setExportingFormat(format);
    try {
      const { blob, filename } = await auditApi.downloadExport(format, filters);
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      success('Export Complete', `Downloaded ${filename} (audit record created).`);
      loadHeaderSummary();
    } catch (e) {
      error('Export Failed', e?.message || `Failed to export ${format.toUpperCase()} report.`);
    } finally {
      setExportingFormat(null);
    }
  };

  const handleVerifyIntegrity = async () => {
    setVerifyingIntegrity(true);
    try {
      const rep = await auditApi.verifyIntegrity(1000);
      setIntegrityReport(rep);
      if (rep.status === 'VERIFIED' || rep.status === 'VERIFIED_WITH_LEGACY') {
        success('Integrity Verified', `Verified ${rep.valid_count} chained audit records cleanly.`);
      } else if (rep.status === 'TAMPER_DETECTED') {
        error('Tamper Alert', `Detected ${rep.broken_links?.length || 0} broken chain link(s)!`);
      } else {
        info('Integrity Check', `Chain status: ${rep.status}`);
      }
      loadHeaderSummary();
    } catch (e) {
      error('Verification Error', e?.message || 'Failed to verify audit chain integrity.');
    } finally {
      setVerifyingIntegrity(false);
    }
  };

  const handleSaveTriage = async (e) => {
    e.preventDefault();
    if (!triageTarget) return;
    setSavingTriage(true);
    try {
      await auditApi.updateSecurityAlertStatus(triageTarget.id, {
        status: triageStatus,
        resolution_notes: triageNotes,
      });
      success('Alert Updated', `Security alert marked as ${triageStatus}.`);
      setTriageTarget(null);
      setTriageNotes('');
      await Promise.all([loadAlerts(), loadHeaderSummary()]);
    } catch (err) {
      error('Update Failed', err?.message || 'Could not update security alert.');
    } finally {
      setSavingTriage(false);
    }
  };

  const handleSavePolicy = async (e) => {
    e.preventDefault();
    setSavingPolicy(true);
    try {
      await auditApi.updatePolicy({
        hot_retention_days: Number(policyForm.hot_retention_days),
        archive_retention_days: Number(policyForm.archive_retention_days),
        auto_archive_enabled: Boolean(policyForm.auto_archive_enabled),
        brute_force_threshold: Number(policyForm.brute_force_threshold),
        forbidden_burst_threshold: Number(policyForm.forbidden_burst_threshold),
        window_minutes: Number(policyForm.window_minutes),
      });
      success('Governance Updated', 'Retention and security detection thresholds saved.');
      loadHeaderSummary();
    } catch (err) {
      error('Save Failed', err?.message || 'Could not save governance policy.');
    } finally {
      setSavingPolicy(false);
    }
  };

  const updateFilter = (key, val) => {
    setPage(1);
    setFilters((prev) => ({ ...prev, [key]: val }));
  };

  const clearAllFilters = () => {
    setSearchInput('');
    setPage(1);
    setFilters(INITIAL_FILTERS);
  };

  // KPI cards backed strictly by live backend metrics
  const kpiCards = [
    {
      id: 'total',
      label: 'Total Events Today',
      value: kpis?.total_events_today ?? 0,
      sub: kpis?.total_events_delta_pct != null
        ? `${kpis.total_events_delta_pct >= 0 ? '+' : ''}${kpis.total_events_delta_pct}% vs yesterday`
        : `${kpis?.total_events_all_time ?? 0} total stored`,
      icon: Activity,
      tone: 'text-[#087540] bg-emerald-50 border-emerald-200',
      onClick: () => { clearAllFilters(); updateFilter('date_preset', 'today'); setActiveTab('directory'); },
    },
    {
      id: 'success',
      label: 'Successful Activities',
      value: kpis?.successful_events_today ?? 0,
      sub: 'Verified outcomes today',
      icon: CheckCircle2,
      tone: 'text-emerald-700 bg-emerald-50 border-emerald-200',
      onClick: () => { setFilters({ ...INITIAL_FILTERS, date_preset: 'today', result: 'SUCCESS' }); setActiveTab('directory'); },
    },
    {
      id: 'failed',
      label: 'Failed / Denied Actions',
      value: kpis?.failed_actions_today ?? 0,
      sub: 'Auth errors & 403 denials',
      icon: XCircle,
      tone: (kpis?.failed_actions_today ?? 0) > 0 ? 'text-rose-700 bg-rose-50 border-rose-200' : 'text-slate-600 bg-slate-50 border-slate-200',
      onClick: () => { setFilters({ ...INITIAL_FILTERS, date_preset: 'today', result: 'DENIED' }); setActiveTab('directory'); },
    },
    {
      id: 'security',
      label: 'Security Events',
      value: kpis?.security_events_today ?? 0,
      sub: 'Access, lockouts & alerts',
      icon: Shield,
      tone: 'text-indigo-700 bg-indigo-50 border-indigo-200',
      onClick: () => { setFilters({ ...INITIAL_FILTERS, date_preset: 'today', category: 'AUTH_SECURITY' }); setActiveTab('directory'); },
    },
    {
      id: 'auth',
      label: 'Authentication Events',
      value: kpis?.authentication_events_today ?? 0,
      sub: 'Logins, OTP & sessions',
      icon: Lock,
      tone: 'text-sky-700 bg-sky-50 border-sky-200',
      onClick: () => { setFilters({ ...INITIAL_FILTERS, date_preset: 'today', category: 'AUTH_SECURITY' }); setActiveTab('directory'); },
    },
    {
      id: 'admin',
      label: 'Admin Changes',
      value: kpis?.administrative_changes_today ?? 0,
      sub: 'Users, roles & settings',
      icon: UserCheck,
      tone: 'text-purple-700 bg-purple-50 border-purple-200',
      onClick: () => { setFilters({ ...INITIAL_FILTERS, date_preset: 'today', category: 'ROLES_PERMISSIONS' }); setActiveTab('directory'); },
    },
    {
      id: 'actors',
      label: 'Active Users Today',
      value: kpis?.active_users_today ?? 0,
      sub: 'Distinct authenticated actors',
      icon: Users,
      tone: 'text-teal-700 bg-teal-50 border-teal-200',
      onClick: () => setActiveTab('timeline'),
    },
    {
      id: 'alerts',
      label: 'Open Security Alerts',
      value: kpis?.suspicious_activities_open ?? 0,
      sub: kpis?.high_critical_alerts_open > 0 ? `${kpis.high_critical_alerts_open} high/critical` : 'No unreviewed threats',
      icon: ShieldAlert,
      tone: (kpis?.suspicious_activities_open ?? 0) > 0 ? 'text-amber-800 bg-amber-50 border-amber-300' : 'text-[#087540] bg-emerald-50 border-emerald-200',
      onClick: () => setActiveTab('security'),
    },
  ];

  // Access denied full view if API returned 403
  if (loadError && loadError.status === 403) {
    return (
      <div className="max-w-3xl mx-auto mt-10 bg-white rounded-2xl border border-rose-200 p-8 text-center shadow-sm">
        <ShieldAlert className="w-12 h-12 text-rose-600 mx-auto mb-3" />
        <h2 className="text-xl font-bold text-slate-900">Access Restricted</h2>
        <p className="text-sm text-slate-600 mt-2">{loadError.message}</p>
      </div>
    );
  }

  return (
    <div className="space-y-6 max-w-[1520px] mx-auto pb-12 font-v2">
      <SettingsSubNav />
      {/* Header */}
      <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4 bg-[#FFFFFF] rounded-[8px] border border-[#E5E2DA] p-5 shadow-v2-card">
        <div>
          <div className="flex items-center gap-2.5 flex-wrap">
            <ShieldCheck className="w-5 h-5 text-[#1C1F22]" />
            <h1 className="text-2xl font-semibold text-[#1C1F22] tracking-tight">
              Audit Logs &amp; Security Center
            </h1>
            <span
              className={cn(
                'inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-[5px] text-xs font-medium border',
                liveStreaming
                  ? 'bg-[#166534]/[0.07] text-[#166534] border-[#166534]/25'
                  : 'bg-[#ECEAE4] text-[#525860] border-[#E2DFD7]'
              )}
            >
              <span className={cn('w-2 h-2 rounded-full', liveStreaming ? 'bg-[#166534] animate-pulse' : 'bg-[#6E747C]')} />
              {liveStreaming ? 'Live Stream Active' : 'Stream Paused'}
            </span>
          </div>
          <p className="text-sm text-slate-500 mt-1">
            Tamper-evident, hash-chained enterprise audit trail across Web Dashboard, Owner App, Driver App &amp; System processes.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <Button
            variant="outline"
            size="sm"
            onClick={() => setLiveStreaming((s) => !s)}
            className="gap-1.5"
            title="Toggle real-time WebSocket stream"
          >
            {liveStreaming ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
            {liveStreaming ? 'Pause Stream' : 'Resume Stream'}
          </Button>

          <Button
            variant="outline"
            size="sm"
            onClick={() => { loadHeaderSummary(); loadDirectory(); if (activeTab === 'security') loadAlerts(); }}
            className="gap-1.5"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Refresh
          </Button>

          <Button
            variant="outline"
            size="sm"
            onClick={() => { setActiveTab('integrity'); handleVerifyIntegrity(); }}
            disabled={verifyingIntegrity}
            className="gap-1.5 border-emerald-200 text-[#087540] hover:bg-emerald-50"
          >
            <GitCommitHorizontal className="w-3.5 h-3.5" />
            {verifyingIntegrity ? 'Verifying...' : 'Verify Integrity'}
          </Button>

          {canExport && (
            <>
              <Button
                variant="outline"
                size="sm"
                onClick={() => handleExport('csv')}
                disabled={exportingFormat !== null}
                className="gap-1.5"
              >
                <Download className="w-3.5 h-3.5" />
                {exportingFormat === 'csv' ? 'Exporting CSV...' : 'Export CSV'}
              </Button>
              <Button
                size="sm"
                onClick={() => handleExport('pdf')}
                disabled={exportingFormat !== null}
                className="gap-1.5 bg-[#0F9D58] hover:bg-[#087540] text-white"
              >
                <FileText className="w-3.5 h-3.5" />
                {exportingFormat === 'pdf' ? 'Generating PDF...' : 'Export PDF'}
              </Button>
            </>
          )}
        </div>
      </div>

      {summaryError && !loadError && (
        <AuditApiErrorCard err={summaryError} onRetry={loadHeaderSummary} />
      )}

      {/* 8 Real-Time KPI Summary Cards */}
      <div className="grid grid-cols-2 sm:grid-cols-4 xl:grid-cols-8 gap-3">
        {kpiCards.map((card) => {
          const Icon = card.icon;
          return (
            <button
              key={card.id}
              type="button"
              onClick={card.onClick}
              className="text-left bg-white rounded-2xl border border-slate-200 p-3.5 shadow-sm hover:border-[#0F9D58]/50 hover:shadow transition-all flex flex-col justify-between"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 line-clamp-1">
                  {card.label}
                </span>
                <span className={cn('p-1.5 rounded-lg border shrink-0', card.tone)}>
                  <Icon className="w-3.5 h-3.5" />
                </span>
              </div>
              <div className="mt-2">
                <div className="text-2xl font-bold text-slate-900 tabular-nums">{card.value}</div>
                <div className="text-[11px] text-slate-500 mt-0.5 truncate">{card.sub}</div>
              </div>
            </button>
          );
        })}
      </div>

      {/* Sub-Navigation Tabs */}
      <div className="flex items-center gap-1 bg-white p-1.5 rounded-2xl border border-slate-200 shadow-sm overflow-x-auto">
        {[
          { id: 'directory', label: 'Audit Trail Directory', icon: Terminal, count: totalLogs },
          { id: 'timeline', label: 'Live Activity Timeline', icon: Clock },
          { id: 'security', label: 'Security Monitoring', icon: ShieldAlert, count: kpis?.suspicious_activities_open ?? 0, highlight: (kpis?.suspicious_activities_open ?? 0) > 0 },
          { id: 'integrity', label: 'Integrity & Governance', icon: ShieldCheck },
        ].map((tab) => {
          const Icon = tab.icon;
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={cn(
                'flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold whitespace-nowrap transition-all',
                active
                  ? 'bg-[#087540] text-white shadow-sm'
                  : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
              )}
            >
              <Icon className="w-4 h-4" />
              <span>{tab.label}</span>
              {tab.count !== undefined && (
                <span
                  className={cn(
                    'px-2 py-0.5 rounded-full text-xs font-bold',
                    active
                      ? 'bg-white/20 text-white'
                      : tab.highlight
                        ? 'bg-rose-100 text-rose-700'
                        : 'bg-slate-100 text-slate-600'
                  )}
                >
                  {tab.count}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* TAB 1: AUDIT TRAIL DIRECTORY */}
      {activeTab === 'directory' && (
        <div className="space-y-4">
          {/* Multi-Facet Filter Bar */}
          <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-sm space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-1.5">
                {DATE_PRESETS.map((p) => (
                  <button
                    key={p.id || 'all'}
                    type="button"
                    onClick={() => updateFilter('date_preset', p.id)}
                    className={cn(
                      'px-3 py-1.5 rounded-xl text-xs font-semibold border transition-colors',
                      filters.date_preset === p.id
                        ? 'bg-[#0F9D58] text-white border-[#0F9D58]'
                        : 'bg-slate-50 text-slate-600 border-slate-200 hover:bg-slate-100'
                    )}
                  >
                    {p.label}
                  </button>
                ))}
              </div>

              {hasActiveFilters && (
                <button
                  type="button"
                  onClick={clearAllFilters}
                  className="text-xs font-semibold text-rose-600 hover:text-rose-700 flex items-center gap-1"
                >
                  <Filter className="w-3.5 h-3.5" />
                  Clear All Filters
                </button>
              )}
            </div>

            {filters.date_preset === 'custom' && (
              <div className="flex flex-wrap items-center gap-3 pt-1">
                <div className="flex items-center gap-2 text-xs text-slate-600">
                  <span>From:</span>
                  <input
                    type="date"
                    aria-label="Date From"
                    value={filters.date_from}
                    onChange={(e) => updateFilter('date_from', e.target.value)}
                    className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs bg-white text-slate-800"
                  />
                </div>
                <div className="flex items-center gap-2 text-xs text-slate-600">
                  <span>To:</span>
                  <input
                    type="date"
                    aria-label="Date To"
                    value={filters.date_to}
                    onChange={(e) => updateFilter('date_to', e.target.value)}
                    className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs bg-white text-slate-800"
                  />
                </div>
              </div>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-7 gap-2.5">
              <div className="relative xl:col-span-2">
                <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                <Input
                  aria-label="Search audit events"
                  value={searchInput}
                  onChange={(e) => setSearchInput(e.target.value)}
                  placeholder="Search action, actor, resource, IP, request ID..."
                  className="pl-9 text-xs"
                />
              </div>

              <select
                aria-label="Filter by category"
                value={filters.category}
                onChange={(e) => updateFilter('category', e.target.value)}
                className="rounded-xl border border-slate-200 px-3 py-2 text-xs bg-white text-slate-700"
              >
                <option value="">All Categories</option>
                {Object.entries(CATEGORY_META).map(([k, m]) => (
                  <option key={k} value={k}>{m.label}</option>
                ))}
              </select>

              <select
                aria-label="Filter by result"
                value={filters.result}
                onChange={(e) => updateFilter('result', e.target.value)}
                className="rounded-xl border border-slate-200 px-3 py-2 text-xs bg-white text-slate-700"
              >
                <option value="">All Results</option>
                <option value="SUCCESS">SUCCESS</option>
                <option value="FAILURE">FAILURE</option>
                <option value="DENIED">DENIED (403)</option>
              </select>

              <select
                aria-label="Filter by source app"
                value={filters.source_app}
                onChange={(e) => updateFilter('source_app', e.target.value)}
                className="rounded-xl border border-slate-200 px-3 py-2 text-xs bg-white text-slate-700"
              >
                <option value="">All Applications</option>
                {Object.entries(SOURCE_LABELS).map(([k, lbl]) => (
                  <option key={k} value={k}>{lbl}</option>
                ))}
              </select>

              <select
                aria-label="Filter by identity type"
                value={filters.actor_identity_type}
                onChange={(e) => updateFilter('actor_identity_type', e.target.value)}
                className="rounded-xl border border-slate-200 px-3 py-2 text-xs bg-white text-slate-700"
              >
                <option value="">All Identity Types</option>
                <option value="OWNER">Owner</option>
                <option value="EMPLOYEE">Employee</option>
                <option value="DRIVER">Driver</option>
                <option value="SYSTEM">System</option>
              </select>

              <select
                aria-label="Filter by resource type"
                value={filters.resource_type}
                onChange={(e) => updateFilter('resource_type', e.target.value)}
                className="rounded-xl border border-slate-200 px-3 py-2 text-xs bg-white text-slate-700"
              >
                <option value="">All Resource Types</option>
                {(facets.resource_types || []).map((rt) => (
                  <option key={rt} value={rt}>{rt}</option>
                ))}
              </select>
            </div>

            {(facets.actors || []).length > 0 && (
              <div className="flex items-center gap-2">
                <span className="text-xs font-medium text-slate-500">Actor:</span>
                <select
                  aria-label="Filter by actor user"
                  value={filters.actor_user_id}
                  onChange={(e) => updateFilter('actor_user_id', e.target.value)}
                  className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs bg-white text-slate-700 max-w-xs"
                >
                  <option value="">All Users</option>
                  {facets.actors.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name} ({a.identity_type})
                    </option>
                  ))}
                </select>
              </div>
            )}
          </div>

          {/* Audit Events Table */}
          <div className="bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden">
            {loadError ? (
              <AuditApiErrorCard err={loadError} onRetry={loadDirectory} />
            ) : loadingLogs ? (
              <div className="py-16 flex flex-col items-center gap-2">
                <Loader size="lg" />
                <span className="text-xs text-slate-500">Loading verified company audit events...</span>
              </div>
            ) : logs.length === 0 ? (
              <div className="py-14 px-6 text-center">
                <ShieldCheck className="w-10 h-10 text-slate-300 mx-auto mb-2" />
                <p className="text-sm font-semibold text-slate-800">
                  {hasActiveFilters ? 'No audit events matched your active filters.' : 'No audit events recorded yet.'}
                </p>
                <p className="text-xs text-slate-500 mt-1">
                  {hasActiveFilters
                    ? 'Try widening your date preset or clearing one or more filter facets.'
                    : 'Security, IAM, fleet, trip, and financial activities will appear here automatically.'}
                </p>
                {hasActiveFilters && (
                  <Button variant="outline" size="sm" onClick={clearAllFilters} className="mt-3">
                    Clear All Filters
                  </Button>
                )}
              </div>
            ) : (
              <>
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-slate-50 text-slate-500 uppercase border-b border-slate-200">
                      <tr>
                        <th className="py-3 px-4">Timestamp</th>
                        <th className="py-3 px-3">Actor</th>
                        <th className="py-3 px-3">Identity</th>
                        <th className="py-3 px-3">Category</th>
                        <th className="py-3 px-3">Action</th>
                        <th className="py-3 px-3">Target Resource</th>
                        <th className="py-3 px-3">Source App</th>
                        <th className="py-3 px-3">IP / Request ID</th>
                        <th className="py-3 px-3">Result</th>
                        <th className="py-3 px-4 text-right">Inspect</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {logs.map((l) => {
                        const catMeta = CATEGORY_META[l.category] || {
                          label: l.category || 'General',
                          badge: 'bg-slate-100 text-slate-700 border-slate-200',
                        };
                        return (
                          <tr
                            key={l.id}
                            onClick={() => openInspector(l.id)}
                            className="hover:bg-emerald-50/40 cursor-pointer transition-colors"
                          >
                            <td className="py-3 px-4 text-slate-600 whitespace-nowrap font-mono text-[11px]">
                              {formatDateTime(l.created_at)}
                            </td>
                            <td className="py-3 px-3">
                              <div className="font-semibold text-slate-900 truncate max-w-[160px]">
                                {l.actor_name || l.actor_email || 'System'}
                              </div>
                              {l.actor_email && l.actor_name !== l.actor_email && (
                                <div className="text-[11px] text-slate-500 truncate max-w-[160px]">{l.actor_email}</div>
                              )}
                            </td>
                            <td className="py-3 px-3 whitespace-nowrap">
                              <span className="px-2 py-0.5 rounded-md bg-slate-100 text-slate-700 font-semibold text-[11px]">
                                {l.actor_identity_type || 'EMPLOYEE'}
                              </span>
                            </td>
                            <td className="py-3 px-3 whitespace-nowrap">
                              <span className={cn('px-2 py-0.5 rounded-md border font-semibold text-[11px]', catMeta.badge)}>
                                {catMeta.label}
                              </span>
                            </td>
                            <td className="py-3 px-3">
                              <div className="font-semibold text-slate-900 max-w-[230px] truncate">
                                {l.action_label || l.action}
                              </div>
                              <div className="font-mono text-[10px] text-[#087540]">{l.action}</div>
                            </td>
                            <td className="py-3 px-3">
                              <div className="font-medium text-slate-800 whitespace-nowrap">
                                {l.resource_type} {l.resource_id ? `#${l.resource_id}` : ''}
                              </div>
                              {l.resource_name && (
                                <div className="text-[11px] text-slate-500 truncate max-w-[150px]">{l.resource_name}</div>
                              )}
                            </td>
                            <td className="py-3 px-3 whitespace-nowrap text-slate-600">
                              <span className="inline-flex items-center gap-1">
                                <Smartphone className="w-3 h-3 text-slate-400" />
                                {SOURCE_LABELS[l.source_app] || l.source_app || 'Web Dashboard'}
                              </span>
                            </td>
                            <td className="py-3 px-3 font-mono text-[11px] text-slate-500">
                              <div>{l.ip_address || '—'}</div>
                              {l.request_id && (
                                <div className="text-[10px] text-slate-400">{l.request_id}</div>
                              )}
                            </td>
                            <td className="py-3 px-3 whitespace-nowrap">
                              <span className={cn('px-2 py-0.5 rounded-md border font-bold text-[11px]', RESULT_BADGES[l.result] || RESULT_BADGES.SUCCESS)}>
                                {l.result}
                              </span>
                            </td>
                            <td className="py-3 px-4 text-right whitespace-nowrap">
                              <Button
                                type="button"
                                variant="outline"
                                size="sm"
                                onClick={(e) => { e.stopPropagation(); openInspector(l.id); }}
                                className="h-7 px-2.5 text-xs gap-1"
                              >
                                <Eye className="w-3 h-3" />
                                Details
                              </Button>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>

                {/* Pagination Bar */}
                <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 px-4 py-3 border-t border-slate-200 bg-slate-50/70 text-xs text-slate-600">
                  <div>
                    Showing page <span className="font-semibold text-slate-900">{page}</span> of{' '}
                    <span className="font-semibold text-slate-900">{totalPages}</span> ({totalLogs} total events)
                  </div>
                  <div className="flex items-center gap-2">
                    <select
                      aria-label="Rows per page"
                      value={pageSize}
                      onChange={(e) => { setPageSize(Number(e.target.value)); setPage(1); }}
                      className="rounded-lg border border-slate-200 px-2 py-1 text-xs bg-white"
                    >
                      {[10, 25, 50, 100].map((sz) => (
                        <option key={sz} value={sz}>{sz} / page</option>
                      ))}
                    </select>
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={page <= 1}
                      onClick={() => setPage((p) => Math.max(1, p - 1))}
                    >
                      Previous
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={page >= totalPages}
                      onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                    >
                      Next
                    </Button>
                  </div>
                </div>
              </>
            )}
          </div>
        </div>
      )}

      {/* TAB 2: LIVE ACTIVITY TIMELINE */}
      {activeTab === 'timeline' && (
        <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-base font-bold text-slate-900">Chronological Security &amp; Operations Timeline</h2>
              <p className="text-xs text-slate-500">
                Real-time ordered stream across Owner Web, Mobile Apps, RBAC decisions, and background automation.
              </p>
            </div>
            <Button variant="outline" size="sm" onClick={loadTimeline} disabled={loadingTimeline} className="gap-1.5">
              <RefreshCw className={cn('w-3.5 h-3.5', loadingTimeline && 'animate-spin')} />
              Sync Timeline
            </Button>
          </div>

          {timelineError ? (
            <AuditApiErrorCard err={timelineError} onRetry={loadTimeline} />
          ) : loadingTimeline && timelineEvents.length === 0 ? (
            <div className="py-12 flex justify-center"><Loader size="lg" /></div>
          ) : timelineEvents.length === 0 ? (
            <div className="py-12 text-center text-sm text-slate-500">No timeline events recorded yet.</div>
          ) : (
            <div className="relative pl-6 border-l-2 border-emerald-200 space-y-4">
              {timelineEvents.map((ev) => {
                const catMeta = CATEGORY_META[ev.category] || { label: ev.category, badge: 'bg-slate-100 text-slate-700' };
                return (
                  <div
                    key={ev.id}
                    onClick={() => openInspector(ev.id)}
                    className="relative bg-slate-50/70 hover:bg-emerald-50/40 rounded-xl border border-slate-200 p-3.5 cursor-pointer transition-colors"
                  >
                    <span
                      className={cn(
                        'w-3 h-3 rounded-full absolute -left-[31px] top-4 border-2 border-white',
                        ev.result === 'DENIED' || ev.result === 'FAILURE' ? 'bg-rose-500' : 'bg-[#0F9D58]'
                      )}
                    />
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className={cn('px-2 py-0.5 rounded text-[11px] font-semibold border', catMeta.badge)}>
                          {catMeta.label}
                        </span>
                        <span className="text-sm font-bold text-slate-900">{ev.action_label || ev.action}</span>
                        <span className={cn('px-2 py-0.5 rounded text-[10px] font-bold border', RESULT_BADGES[ev.result] || RESULT_BADGES.SUCCESS)}>
                          {ev.result}
                        </span>
                      </div>
                      <span className="font-mono text-[11px] text-slate-500">{formatDateTime(ev.created_at)}</span>
                    </div>
                    <div className="mt-1.5 text-xs text-slate-600 flex flex-wrap items-center gap-x-4 gap-y-1">
                      <span>Actor: <b>{ev.actor_name || ev.actor_email || 'System'}</b> ({ev.actor_identity_type || 'SYSTEM'})</span>
                      <span>Resource: <b>{ev.resource_type}{ev.resource_id ? ` #${ev.resource_id}` : ''}</b></span>
                      <span>App: <b>{SOURCE_LABELS[ev.source_app] || ev.source_app}</b></span>
                      {ev.ip_address && <span className="font-mono">IP: {ev.ip_address}</span>}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* TAB 3: SECURITY MONITORING & ANOMALY ALERTS */}
      {activeTab === 'security' && (
        <div className="space-y-4">
          <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-sm flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-base font-bold text-slate-900">Automated Threat &amp; Anomaly Detections</h2>
              <p className="text-xs text-slate-500">
                Generated strictly from verified audit thresholds (brute-force attempts, repeated 403s, driver intrusions, cross-tenant probes).
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <select
                aria-label="Filter alerts by status"
                value={alertFilterStatus}
                onChange={(e) => setAlertFilterStatus(e.target.value)}
                className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs bg-white"
              >
                <option value="">All Statuses</option>
                <option value="OPEN">OPEN</option>
                <option value="INVESTIGATING">INVESTIGATING</option>
                <option value="RESOLVED">RESOLVED</option>
                <option value="DISMISSED">DISMISSED</option>
              </select>
              <select
                aria-label="Filter alerts by severity"
                value={alertFilterSeverity}
                onChange={(e) => setAlertFilterSeverity(e.target.value)}
                className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs bg-white"
              >
                <option value="">All Severities</option>
                <option value="CRITICAL">CRITICAL</option>
                <option value="HIGH">HIGH</option>
                <option value="MEDIUM">MEDIUM</option>
                <option value="LOW">LOW</option>
              </select>
            </div>
          </div>

          <div className="space-y-3">
            {alertsError ? (
              <AuditApiErrorCard err={alertsError} onRetry={loadAlerts} />
            ) : loadingAlerts ? (
              <div className="py-12 flex justify-center bg-white rounded-2xl border border-slate-200"><Loader size="lg" /></div>
            ) : alerts.length === 0 ? (
              <div className="py-12 text-center bg-white rounded-2xl border border-slate-200">
                <CheckCircle2 className="w-10 h-10 text-[#0F9D58] mx-auto mb-2" />
                <p className="text-sm font-semibold text-slate-900">No active security alerts matched your filter.</p>
                <p className="text-xs text-slate-500 mt-1">All monitored authentication, RBAC, and tenant boundaries are clear.</p>
              </div>
            ) : (
              alerts.map((alert) => (
                <div key={alert.id} className="bg-white rounded-2xl border border-slate-200 p-4 shadow-sm flex flex-col md:flex-row md:items-center justify-between gap-4">
                  <div className="space-y-1.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className={cn('px-2 py-0.5 rounded-md border text-[11px] font-bold', SEVERITY_BADGES[alert.severity] || SEVERITY_BADGES.MEDIUM)}>
                        {alert.severity}
                      </span>
                      <span className={cn('px-2 py-0.5 rounded-md border text-[11px] font-bold', ALERT_STATUS_BADGES[alert.status] || ALERT_STATUS_BADGES.OPEN)}>
                        {alert.status}
                      </span>
                      <span className="font-mono text-[11px] text-slate-500">{alert.rule_code}</span>
                      <span className="text-xs font-semibold text-slate-700">· {alert.occurrence_count} occurrence(s)</span>
                    </div>
                    <h3 className="text-sm font-bold text-slate-900">{alert.title}</h3>
                    <p className="text-xs text-slate-600">{alert.description}</p>
                    <div className="text-[11px] text-slate-500 flex flex-wrap gap-x-4 gap-y-1 pt-1">
                      <span>Actor: <b>{alert.actor_name || alert.actor_email || 'Unknown'}</b></span>
                      {alert.ip_address && <span className="font-mono">IP: {alert.ip_address}</span>}
                      <span>Last Seen: {formatDateTime(alert.last_seen_at)}</span>
                      {alert.resolution_notes && <span>Notes: <i>{alert.resolution_notes}</i></span>}
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-2 shrink-0">
                    {(alert.related_event_ids || []).length > 0 && (
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => openInspector(alert.related_event_ids[0])}
                        className="gap-1.5"
                      >
                        <Eye className="w-3.5 h-3.5" />
                        Inspect Event
                      </Button>
                    )}
                    {canManageSecurity && (
                      <Button
                        size="sm"
                        onClick={() => {
                          setTriageTarget(alert);
                          setTriageStatus(alert.status === 'OPEN' ? 'INVESTIGATING' : 'RESOLVED');
                          setTriageNotes(alert.resolution_notes || '');
                        }}
                        className="bg-[#0F9D58] hover:bg-[#087540] text-white"
                      >
                        Review / Triage
                      </Button>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      )}

      {/* TAB 4: INTEGRITY & GOVERNANCE */}
      {activeTab === 'integrity' && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          {/* Tamper-Evident Hash Chain Verification */}
          <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-4">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2 className="text-base font-bold text-slate-900 flex items-center gap-2">
                  <GitCommitHorizontal className="w-5 h-5 text-[#0F9D58]" />
                  Tamper-Evident SHA-256 Hash Chain
                </h2>
                <p className="text-xs text-slate-500 mt-1">
                  Every audit entry chains cryptographically from its predecessor (`prev_hash` → `event_hash`) to detect unauthorized database edits.
                </p>
              </div>
              <Button
                size="sm"
                onClick={handleVerifyIntegrity}
                disabled={verifyingIntegrity}
                className="bg-[#0F9D58] hover:bg-[#087540] text-white shrink-0"
              >
                {verifyingIntegrity ? 'Verifying...' : 'Run Verification'}
              </Button>
            </div>

            {integrityReport ? (
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 space-y-3">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-slate-600">Verification Status</span>
                  <span
                    className={cn(
                      'px-2.5 py-0.5 rounded-full text-xs font-bold border',
                      integrityReport.status === 'TAMPER_DETECTED'
                        ? 'bg-red-100 text-red-800 border-red-300'
                        : 'bg-emerald-100 text-[#087540] border-emerald-300'
                    )}
                  >
                    {integrityReport.status}
                  </span>
                </div>
                <div className="grid grid-cols-3 gap-3 text-center">
                  <div className="bg-white rounded-xl p-2.5 border border-slate-200">
                    <div className="text-lg font-bold text-slate-900">{integrityReport.checked_count}</div>
                    <div className="text-[11px] text-slate-500">Checked Events</div>
                  </div>
                  <div className="bg-white rounded-xl p-2.5 border border-slate-200">
                    <div className="text-lg font-bold text-[#087540]">{integrityReport.valid_count}</div>
                    <div className="text-[11px] text-slate-500">Hash Verified</div>
                  </div>
                  <div className="bg-white rounded-xl p-2.5 border border-slate-200">
                    <div className={cn('text-lg font-bold', (integrityReport.broken_links?.length || 0) > 0 ? 'text-rose-700' : 'text-slate-900')}>
                      {integrityReport.broken_links?.length || 0}
                    </div>
                    <div className="text-[11px] text-slate-500">Broken Links</div>
                  </div>
                </div>
                {integrityReport.latest_hash && (
                  <div className="text-[11px] font-mono text-slate-600 break-all bg-white p-2.5 rounded-lg border border-slate-200">
                    Latest Chain Head: {integrityReport.latest_hash}
                  </div>
                )}
              </div>
            ) : (
              <div className="rounded-xl border border-dashed border-slate-300 p-6 text-center text-xs text-slate-500">
                Click <b>Run Verification</b> to recompute and validate the tenant cryptographic hash chain.
              </div>
            )}
          </div>

          {/* Retention & Anomaly Threshold Governance */}
          <form onSubmit={handleSavePolicy} className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-4">
            <div>
              <h2 className="text-base font-bold text-slate-900">Retention &amp; Security Detection Policy</h2>
              <p className="text-xs text-slate-500 mt-1">
                Configure immutable archival periods and automatic security anomaly thresholds.
              </p>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Active Retention (Days)</label>
                <Input
                  type="number"
                  min={30}
                  max={3650}
                  disabled={!canManageSecurity}
                  value={policyForm.hot_retention_days}
                  onChange={(e) => setPolicyForm((p) => ({ ...p, hot_retention_days: e.target.value }))}
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Archive Retention (Days)</label>
                <Input
                  type="number"
                  min={90}
                  max={3650}
                  disabled={!canManageSecurity}
                  value={policyForm.archive_retention_days}
                  onChange={(e) => setPolicyForm((p) => ({ ...p, archive_retention_days: e.target.value }))}
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Brute-Force Threshold</label>
                <Input
                  type="number"
                  min={2}
                  max={50}
                  disabled={!canManageSecurity}
                  value={policyForm.brute_force_threshold}
                  onChange={(e) => setPolicyForm((p) => ({ ...p, brute_force_threshold: e.target.value }))}
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Forbidden Burst Threshold</label>
                <Input
                  type="number"
                  min={2}
                  max={50}
                  disabled={!canManageSecurity}
                  value={policyForm.forbidden_burst_threshold}
                  onChange={(e) => setPolicyForm((p) => ({ ...p, forbidden_burst_threshold: e.target.value }))}
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Detection Window (Minutes)</label>
                <Input
                  type="number"
                  min={1}
                  max={240}
                  disabled={!canManageSecurity}
                  value={policyForm.window_minutes}
                  onChange={(e) => setPolicyForm((p) => ({ ...p, window_minutes: e.target.value }))}
                />
              </div>
              <div className="flex items-end pb-2">
                <label className="flex items-center gap-2 text-xs font-semibold text-slate-700 cursor-pointer">
                  <input
                    type="checkbox"
                    disabled={!canManageSecurity}
                    checked={policyForm.auto_archive_enabled}
                    onChange={(e) => setPolicyForm((p) => ({ ...p, auto_archive_enabled: e.target.checked }))}
                    className="rounded border-slate-300 text-[#0F9D58]"
                  />
                  Auto-archive immutable logs after active window
                </label>
              </div>
            </div>

            {canManageSecurity && (
              <div className="flex justify-end pt-2">
                <Button
                  type="submit"
                  disabled={savingPolicy}
                  className="bg-[#0F9D58] hover:bg-[#087540] text-white"
                >
                  {savingPolicy ? 'Saving Policy...' : 'Save Governance Policy'}
                </Button>
              </div>
            )}
          </form>
        </div>
      )}

      {/* Event Detail Inspector & Investigation Modal */}
      <Modal
        open={inspectOpen}
        onClose={() => setInspectOpen(false)}
        size="xl"
        title={inspectData?.event ? inspectData.event.action_label : 'Audit Event Inspector'}
        description={inspectData?.event ? `${inspectData.event.action} · ${formatDateTime(inspectData.event.created_at)}` : 'Loading event telemetry...'}
      >
        {inspectLoading || !inspectData?.event ? (
          <div className="py-12 flex justify-center"><Loader size="lg" /></div>
        ) : (
          <div className="space-y-4">
            {/* Inspector Inner Tabs */}
            <div className="flex items-center gap-2 border-b border-slate-200 pb-2">
              {[
                { id: 'overview', label: 'Overview & Changes' },
                { id: 'technical', label: 'Technical & Hash Chain' },
                { id: 'investigate', label: 'Investigate Related' },
              ].map((t) => (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setInspectTab(t.id)}
                  className={cn(
                    'px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors',
                    inspectTab === t.id ? 'bg-[#087540] text-white' : 'text-slate-600 hover:bg-slate-100'
                  )}
                >
                  {t.label}
                </button>
              ))}
            </div>

            {inspectTab === 'overview' && (
              <div className="space-y-4">
                <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
                  <div className="bg-slate-50 rounded-xl p-3 border border-slate-200 space-y-1">
                    <div className="text-[11px] font-bold uppercase text-slate-500">Actor Information</div>
                    <div className="font-bold text-slate-900">{inspectData.event.actor_name || 'System'}</div>
                    <div className="text-slate-600">{inspectData.event.actor_email || 'No email/phone'}</div>
                    <div className="text-slate-500">
                      {inspectData.event.actor_identity_type} · {inspectData.event.actor_role || 'Role N/A'}
                      {inspectData.event.actor_department ? ` · ${inspectData.event.actor_department}` : ''}
                    </div>
                  </div>
                  <div className="bg-slate-50 rounded-xl p-3 border border-slate-200 space-y-1">
                    <div className="text-[11px] font-bold uppercase text-slate-500">Target Resource</div>
                    <div className="font-bold text-slate-900">
                      {inspectData.event.resource_type} {inspectData.event.resource_id ? `#${inspectData.event.resource_id}` : ''}
                    </div>
                    <div className="text-slate-600">{inspectData.event.resource_name || '—'}</div>
                    {inspectData.event.resource_id && (
                      <button
                        type="button"
                        onClick={() => handleCopy('Resource ID', inspectData.event.resource_id)}
                        className="inline-flex items-center gap-1 text-[11px] text-[#087540] font-semibold"
                      >
                        <Copy className="w-3 h-3" /> Copy ID
                      </button>
                    )}
                  </div>
                  <div className="bg-slate-50 rounded-xl p-3 border border-slate-200 space-y-1">
                    <div className="text-[11px] font-bold uppercase text-slate-500">Outcome &amp; Source</div>
                    <div className="flex items-center gap-2">
                      <span className={cn('px-2 py-0.5 rounded border font-bold text-[11px]', RESULT_BADGES[inspectData.event.result] || RESULT_BADGES.SUCCESS)}>
                        {inspectData.event.result}
                      </span>
                      <span className={cn('px-2 py-0.5 rounded border font-bold text-[11px]', SEVERITY_BADGES[inspectData.event.severity] || SEVERITY_BADGES.INFO)}>
                        {inspectData.event.severity || 'INFO'}
                      </span>
                    </div>
                    <div className="text-slate-600">{SOURCE_LABELS[inspectData.event.source_app] || inspectData.event.source_app}</div>
                    {inspectData.event.failure_reason && (
                      <div className="text-rose-700 font-medium">{inspectData.event.failure_reason}</div>
                    )}
                  </div>
                </div>

                {/* Change Diff Viewer */}
                <div className="rounded-xl border border-slate-200 overflow-hidden">
                  <div className="bg-slate-50 px-3.5 py-2 border-b border-slate-200 text-xs font-bold text-slate-700">
                    Change History (Before / After Diff)
                  </div>
                  {(() => {
                    const entries = getDiffEntries(inspectData.event.previous_value, inspectData.event.new_value);
                    if (entries.length === 0) {
                      return <div className="p-4 text-xs text-slate-500">No field-level state changes recorded for this event.</div>;
                    }
                    return (
                      <table className="w-full text-xs text-left">
                        <thead className="bg-slate-50/70 text-slate-500 border-b border-slate-200">
                          <tr>
                            <th className="py-2 px-3">Field</th>
                            <th className="py-2 px-3">Previous Value</th>
                            <th className="py-2 px-3">New Value</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {entries.map((entry) => (
                            <tr key={entry.key} className={entry.changed ? 'bg-amber-50/30' : ''}>
                              <td className="py-2 px-3 font-mono font-semibold text-slate-700">{entry.key}</td>
                              <td className="py-2 px-3 font-mono text-rose-700 whitespace-pre-wrap break-all">{formatJsonValue(entry.prev)}</td>
                              <td className="py-2 px-3 font-mono text-[#087540] whitespace-pre-wrap break-all">{formatJsonValue(entry.next)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    );
                  })()}
                </div>
              </div>
            )}

            {inspectTab === 'technical' && (
              <div className="space-y-3 text-xs">
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  <div className="bg-slate-50 rounded-xl p-3 border border-slate-200 space-y-1.5">
                    <div><span className="text-slate-500">Event UUID:</span> <span className="font-mono text-slate-900">{inspectData.event.event_uuid || inspectData.event.id}</span></div>
                    <div className="flex items-center gap-2">
                      <span className="text-slate-500">Request ID:</span>
                      <span className="font-mono text-slate-900">{inspectData.event.request_id || '—'}</span>
                      {inspectData.event.request_id && (
                        <button type="button" onClick={() => handleCopy('Request ID', inspectData.event.request_id)} className="text-[#087540]">
                          <Copy className="w-3 h-3" />
                        </button>
                      )}
                    </div>
                    <div><span className="text-slate-500">Endpoint:</span> <span className="font-mono">{inspectData.event.http_method || ''} {inspectData.event.endpoint || '—'}</span></div>
                  </div>
                  <div className="bg-slate-50 rounded-xl p-3 border border-slate-200 space-y-1.5">
                    <div><span className="text-slate-500">IP Address:</span> <span className="font-mono">{inspectData.event.ip_address || '—'}</span></div>
                    <div><span className="text-slate-500">Device:</span> <span>{inspectData.event.device_info || '—'}</span></div>
                    <div className="truncate"><span className="text-slate-500">User Agent:</span> <span className="font-mono text-[11px]">{inspectData.event.user_agent || '—'}</span></div>
                  </div>
                </div>

                <div className="bg-slate-50 rounded-xl p-3 border border-slate-200 space-y-1.5 font-mono text-[11px] break-all">
                  <div><span className="text-slate-500">Prev Hash: </span>{inspectData.event.prev_hash || 'GENESIS'}</div>
                  <div className="flex items-center justify-between gap-2">
                    <span><span className="text-slate-500">Event Hash: </span>{inspectData.event.event_hash || '—'}</span>
                    {inspectData.event.event_hash && (
                      <button type="button" onClick={() => handleCopy('Event Hash', inspectData.event.event_hash)} className="text-[#087540] shrink-0">
                        <Copy className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </div>
                </div>

                {inspectData.event.metadata && (
                  <div className="bg-slate-900 text-slate-100 rounded-xl p-3 font-mono text-[11px] overflow-x-auto">
                    <pre>{JSON.stringify(inspectData.event.metadata, null, 2)}</pre>
                  </div>
                )}
              </div>
            )}

            {inspectTab === 'investigate' && (
              <div className="space-y-4 max-h-[420px] overflow-y-auto pr-1">
                {[
                  { title: 'Correlated by Request ID', items: inspectData.related_by_request_id || [] },
                  { title: 'Resource Modification History', items: inspectData.resource_history || [] },
                  { title: 'Same Actor Recent Events', items: inspectData.actor_recent_events || [] },
                  { title: 'Nearby Activity (+/- 5 min)', items: inspectData.nearby_time_window || [] },
                ].map((section) => (
                  <div key={section.title} className="space-y-1.5">
                    <div className="text-xs font-bold text-slate-700 uppercase tracking-wide">{section.title} ({section.items.length})</div>
                    {section.items.length === 0 ? (
                      <div className="text-xs text-slate-400 italic">No related events in this group.</div>
                    ) : (
                      <div className="space-y-1.5">
                        {section.items.map((rel) => (
                          <button
                            key={rel.id}
                            type="button"
                            onClick={() => openInspector(rel.id)}
                            className="w-full text-left flex items-center justify-between gap-3 p-2.5 rounded-xl border border-slate-200 hover:border-[#0F9D58] hover:bg-emerald-50/30 text-xs"
                          >
                            <div>
                              <span className="font-semibold text-slate-900">{rel.action_label || rel.action}</span>
                              <span className="text-slate-500 ml-2">{rel.resource_type} {rel.resource_id ? `#${rel.resource_id}` : ''}</span>
                            </div>
                            <div className="flex items-center gap-2 shrink-0">
                              <span className={cn('px-1.5 py-0.5 rounded text-[10px] font-bold border', RESULT_BADGES[rel.result] || RESULT_BADGES.SUCCESS)}>
                                {rel.result}
                              </span>
                              <span className="font-mono text-[11px] text-slate-500">{formatDateTime(rel.created_at)}</span>
                            </div>
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </Modal>

      {/* Security Alert Triage Modal */}
      <Modal
        open={Boolean(triageTarget)}
        onClose={() => setTriageTarget(null)}
        title="Review Security Alert"
        description={triageTarget?.title}
      >
        <form onSubmit={handleSaveTriage} className="space-y-4">
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Alert Status</label>
            <select
              value={triageStatus}
              onChange={(e) => setTriageStatus(e.target.value)}
              className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm bg-white"
            >
              <option value="OPEN">OPEN</option>
              <option value="INVESTIGATING">INVESTIGATING</option>
              <option value="RESOLVED">RESOLVED</option>
              <option value="DISMISSED">DISMISSED</option>
            </select>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Investigation &amp; Resolution Notes</label>
            <textarea
              rows={3}
              value={triageNotes}
              onChange={(e) => setTriageNotes(e.target.value)}
              placeholder="Document investigation findings or remediation action..."
              className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm"
            />
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setTriageTarget(null)}>Cancel</Button>
            <Button type="submit" disabled={savingTriage} className="bg-[#0F9D58] hover:bg-[#087540] text-white">
              {savingTriage ? 'Saving...' : 'Save Review'}
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
