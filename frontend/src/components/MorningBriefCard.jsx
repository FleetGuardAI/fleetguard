import React, { useEffect, useState, useCallback } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  Fuel,
  FileWarning,
  MoreHorizontal,
  Route as RouteIcon,
  Sparkles,
  Wrench,
  X,
} from 'lucide-react';
import api from '@/api/client';
import { cn } from '@/utils/cn';
import CitationChip from '@/components/shared/CitationChip';
import EventEvidenceDrawer from '@/components/shared/EventEvidenceDrawer';
import FindingResolutionPopover from '@/components/shared/FindingResolutionPopover';

export function getTimeOfDayBriefingLabel(now = new Date()) {
  const hour = now.getHours();
  if (hour >= 5 && hour < 12) return 'Morning Briefing';
  if (hour >= 12 && hour < 16) return 'Afternoon Briefing';
  return 'Evening Briefing';
}

export function isStaleOverdueTrip(item) {
  if (!item || String(item.domain || '').toLowerCase() !== 'trip') {
    return false;
  }
  const haystack = `${item.title || ''} ${item.summary || ''}`;
  const hourMatches = [...haystack.matchAll(/\+?(\d+(?:\.\d+)?)\s*h(?:ours?)?\b/gi)];
  for (const m of hourMatches) {
    const hrs = Number(m[1]);
    if (Number.isFinite(hrs) && hrs > 168) {
      return true;
    }
  }
  const dayMatches = [...haystack.matchAll(/(\d+(?:\.\d+)?)\s*(?:d|days?)\b/gi)];
  for (const m of dayMatches) {
    const days = Number(m[1]);
    if (Number.isFinite(days) && days > 7) {
      return true;
    }
  }
  return false;
}

const SEVERITY_BADGE_CLASSES = {
  critical: 'bg-rose-50 text-rose-700 border-rose-200',
  high: 'bg-amber-50 text-amber-700 border-amber-200',
  medium: 'bg-sky-50 text-sky-700 border-sky-200',
};

const DOMAIN_META = {
  fuel: { label: 'Fuel', Icon: Fuel, iconClass: 'text-amber-600' },
  maintenance: { label: 'Maintenance', Icon: Wrench, iconClass: 'text-rose-600' },
  trip: { label: 'Trip', Icon: RouteIcon, iconClass: 'text-blue-600' },
  document: { label: 'Compliance', Icon: FileWarning, iconClass: 'text-purple-600' },
};

const ALLOWED_COPILOT_ENTITY_TYPES = new Set([
  'trip',
  'vehicle',
  'driver',
  'fleet',
  'expense',
]);

function getTodaySessionKey(prefix) {
  const today = new Date().toISOString().slice(0, 10);
  return `${prefix}_${today}`;
}

function buildCopilotContext(item) {
  const normalizedType = String(item?.entity_type || '').trim().toLowerCase();
  const entityType = ALLOWED_COPILOT_ENTITY_TYPES.has(normalizedType)
    ? normalizedType
    : 'fleet';
  const context = {
    screen: 'morning_briefing',
    entity_type: entityType,
  };
  if (item?.entity_id) {
    context.entity_id = String(item.entity_id);
  }
  return context;
}

function formatInr(amount) {
  if (amount == null || Number.isNaN(Number(amount)) || Number(amount) <= 0) {
    return null;
  }
  return `₹${Math.round(Number(amount)).toLocaleString('en-IN')}`;
}

export default function MorningBriefCard({
  limit = 5,
  compact = false,
  dismissible = false,
  onAskCopilot,
  onSelectCitation,
  className = '',
}) {
  const navigate = useNavigate();
  const [briefing, setBriefing] = useState(null);
  const [loading, setLoading] = useState(true);
  const [selectedCitation, setSelectedCitation] = useState(null);
  const [suppressedKeys, setSuppressedKeys] = useState(() => new Set());
  const [openMenuId, setOpenMenuId] = useState(null);
  const [staleExpanded, setStaleExpanded] = useState(false);

  const timeBriefingLabel = getTimeOfDayBriefingLabel();

  const dismissKey = getTodaySessionKey('fleetguard_morning_brief_dismissed');
  const collapseKey = getTodaySessionKey('fleetguard_morning_brief_collapsed');

  const [dismissed, setDismissed] = useState(() => {
    if (!dismissible) return false;
    try {
      return sessionStorage.getItem(dismissKey) === '1';
    } catch {
      return false;
    }
  });

  const [collapsed, setCollapsed] = useState(() => {
    if (!dismissible) return false;
    try {
      return sessionStorage.getItem(collapseKey) === '1';
    } catch {
      return false;
    }
  });

  useEffect(() => {
    let cancelled = false;
    async function loadBriefing() {
      if (typeof api?.copilot?.getMorningBriefing !== 'function') {
        setLoading(false);
        return;
      }
      setLoading(true);
      try {
        const data = await api.copilot.getMorningBriefing(limit);
        if (!cancelled && data && Array.isArray(data.items)) {
          setBriefing(data);
          setSuppressedKeys(new Set());
        }
      } catch {
        // Silently omit card on 403 (e.g. driver) or transient error without blocking dashboard
        if (!cancelled) setBriefing(null);
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    loadBriefing();
    return () => {
      cancelled = true;
    };
  }, [limit]);

  const handleToggleCollapse = useCallback(() => {
    setCollapsed((prev) => {
      const next = !prev;
      if (dismissible) {
        try {
          if (next) sessionStorage.setItem(collapseKey, '1');
          else sessionStorage.removeItem(collapseKey);
        } catch {}
      }
      return next;
    });
  }, [collapseKey, dismissible]);

  const handleDismissToday = useCallback(() => {
    setDismissed(true);
    if (dismissible) {
      try {
        sessionStorage.setItem(dismissKey, '1');
      } catch {}
    }
  }, [dismissKey, dismissible]);

  const handleAsk = useCallback(
    (item) => {
      const copilotContext = buildCopilotContext(item);
      if (onAskCopilot) {
        onAskCopilot(item, copilotContext);
        return;
      }
      navigate('/dashboard/chatbox', {
        state: {
          initialMessage: item.suggested_copilot_prompt,
          context: copilotContext,
        },
      });
    },
    [navigate, onAskCopilot]
  );

  const handleCitationClick = useCallback(
    (citation) => {
      if (onSelectCitation) {
        onSelectCitation(citation);
        return;
      }
      setSelectedCitation(citation);
    },
    [onSelectCitation]
  );

  const handleResolvedItem = useCallback((itemId, _saved, payload) => {
    if (payload?.status === 'SNOOZED' || payload?.status === 'RESOLVED') {
      setSuppressedKeys((prev) => {
        const next = new Set(prev);
        next.add(itemId);
        return next;
      });
    }
  }, []);

  if (loading || !briefing || dismissed) {
    return null;
  }

  const allItems = briefing.items || [];
  const items = allItems.filter((it) => !suppressedKeys.has(it.id));
  const activeItems = items.filter((it) => !isStaleOverdueTrip(it));
  const staleItems = items.filter((it) => isStaleOverdueTrip(it));
  const totalSuppressed = (briefing.suppressed_count || 0) + suppressedKeys.size;
  const totalInrLabel = formatInr(briefing.total_estimated_inr_at_risk);
  let runningCitationIdx = 0;

  const renderExceptionRow = (item) => {
    const domainMeta = DOMAIN_META[item.domain] || {
      label: item.domain || 'Alert',
      Icon: AlertTriangle,
      iconClass: 'text-amber-600',
    };
    const DomainIcon = domainMeta.Icon;
    const itemInr = formatInr(item.estimated_inr_impact);
    const severityKey = String(item.severity || 'medium').toLowerCase();
    const severityClass =
      SEVERITY_BADGE_CLASSES[severityKey] || SEVERITY_BADGE_CLASSES.medium;

    const normalizedCitations = (item.citations || []).map((cit) => {
      runningCitationIdx += 1;
      return {
        ...cit,
        ref: cit.ref || `E${runningCitationIdx}`,
      };
    });

    const isMenuOpen = openMenuId === item.id;
    const openLabel = item.domain === 'trip' ? 'Open Trip' : 'Open';

    return (
      <div
        key={item.id}
        className={cn(
          'rounded-xl border border-border/80 bg-surface/40 hover:bg-surface-secondary/40 transition-colors',
          compact ? 'p-2.5 space-y-1.5' : 'p-3 flex flex-col md:flex-row md:items-center md:justify-between gap-3'
        )}
      >
        <div className="space-y-1 min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <span
              className={cn(
                'text-[10px] font-bold uppercase px-2 py-0.5 rounded-full border',
                severityClass
              )}
            >
              {severityKey}
            </span>
            <span className="inline-flex items-center gap-1 text-[10px] font-medium text-content-secondary bg-white border border-border/70 px-2 py-0.5 rounded-full">
              <DomainIcon className={cn('w-3 h-3', domainMeta.iconClass)} />
              {domainMeta.label}
            </span>
            {itemInr && (
              <span className="text-[10px] font-semibold font-mono text-rose-700 bg-rose-50 border border-rose-200 px-2 py-0.5 rounded-full">
                {itemInr}
              </span>
            )}
            {item.follow_up_due && (
              <span className="text-[10px] font-bold uppercase px-2 py-0.5 rounded-full bg-purple-50 text-purple-700 border border-purple-200">
                Follow-up Due
              </span>
            )}
          </div>

          <h4 className={cn('font-semibold text-content leading-snug', compact ? 'text-xs' : 'text-[13px]')}>
            {item.title}
          </h4>
          <p className="text-xs text-content-secondary leading-relaxed">
            {item.summary}
          </p>

          {item.follow_up_due && item.prior_resolution?.reason_note && (
            <p className="text-[11px] text-purple-800 bg-purple-50/70 border border-purple-200/80 rounded-lg px-2 py-1">
              Snoozed earlier (&apos;{item.prior_resolution.reason_note}&apos;) — snooze expired and issue is still active.
            </p>
          )}

          {normalizedCitations.length > 0 && (
            <div className="flex flex-wrap items-center gap-1 pt-0.5">
              {normalizedCitations.map((cit) => (
                <CitationChip
                  key={`${item.id}-${cit.ref}-${cit.event_id}`}
                  citation={cit}
                  variant="card"
                  onClick={handleCitationClick}
                />
              ))}
            </div>
          )}
        </div>

        <div className="relative flex items-center gap-1.5 flex-shrink-0 pt-1 md:pt-0">
          <button
            type="button"
            onClick={() => handleAsk(item)}
            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-emerald-50 hover:bg-emerald-100 text-emerald-700 border border-emerald-200 text-[11px] font-medium transition-colors cursor-pointer"
          >
            <Sparkles className="w-3 h-3 text-[#16A34A]" />
            Ask Copilot
          </button>

          <button
            type="button"
            aria-label={`More actions for ${item.title}`}
            aria-expanded={isMenuOpen}
            onClick={() => setOpenMenuId(isMenuOpen ? null : item.id)}
            className="p-1.5 rounded-lg border border-border bg-white hover:bg-surface-secondary text-content-secondary hover:text-content transition-colors cursor-pointer"
          >
            <MoreHorizontal className="w-3.5 h-3.5" />
          </button>

          {isMenuOpen && (
            <div
              role="menu"
              aria-label={`Actions menu for ${item.title}`}
              className="absolute right-0 top-full mt-1.5 w-52 rounded-xl border border-border bg-white shadow-lg p-1.5 z-30 space-y-1"
            >
              <Link
                to={item.action_handoff || '/dashboard'}
                onClick={() => setOpenMenuId(null)}
                className="flex items-center justify-between px-2.5 py-1.5 rounded-lg text-[11px] font-medium text-content hover:bg-surface-secondary transition-colors"
              >
                <span>{openLabel}</span>
                <ExternalLink className="w-3 h-3 text-content-secondary" />
              </Link>
              <div className="px-0.5">
                <FindingResolutionPopover
                  findingKey={item.id}
                  domain={item.domain}
                  entityType={item.entity_type}
                  entityId={item.entity_id}
                  className="w-full"
                  onResolved={(saved, payload) => {
                    setOpenMenuId(null);
                    handleResolvedItem(item.id, saved, payload);
                  }}
                />
              </div>
            </div>
          )}
        </div>
      </div>
    );
  };

  return (
    <>
      <section
        aria-label="Live Ops Briefing"
        className={cn(
          'rounded-2xl border border-border bg-white shadow-sm overflow-visible text-left',
          compact ? 'p-3 space-y-2.5' : 'p-4 lg:p-5 space-y-3.5',
          className
        )}
      >
        {/* Header */}
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="space-y-1 min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-[#16A34A] bg-emerald-50 border border-emerald-200 px-2.5 py-0.5 rounded-full">
                <Sparkles className="w-3 h-3 text-[#16A34A]" />
                <span>{timeBriefingLabel}</span>
                <span className="text-[10px] font-medium text-emerald-700/80 normal-case tracking-normal">· Live Ops</span>
              </span>
              {totalInrLabel ? (
                <span className="inline-flex items-center gap-1 text-[11px] font-bold px-2.5 py-0.5 rounded-full bg-rose-50 text-rose-700 border border-rose-200">
                  {totalInrLabel} ₹ at risk
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 text-[11px] font-semibold px-2.5 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200">
                  {briefing.total_exceptions || 0} active
                </span>
              )}
              {totalSuppressed > 0 && (
                <span className="inline-flex items-center gap-1 text-[10px] font-medium px-2 py-0.5 rounded-full bg-slate-100 text-slate-600 border border-slate-200">
                  {totalSuppressed} snoozed/resolved
                </span>
              )}
            </div>
            <p className={cn('text-content font-medium leading-snug', compact ? 'text-xs' : 'text-sm')}>
              {briefing.headline}
            </p>
          </div>

          {dismissible && (
            <div className="flex items-center gap-1 flex-shrink-0">
              <button
                type="button"
                onClick={handleToggleCollapse}
                aria-label={collapsed ? 'Expand live ops briefing' : 'Collapse live ops briefing'}
                title={collapsed ? 'Expand' : 'Collapse'}
                className="p-1.5 rounded-lg text-content-secondary hover:text-content hover:bg-surface-secondary transition-colors cursor-pointer"
              >
                {collapsed ? <ChevronDown className="w-4 h-4" /> : <ChevronUp className="w-4 h-4" />}
              </button>
              <button
                type="button"
                onClick={handleDismissToday}
                aria-label="Dismiss briefing for today"
                title="Dismiss for today"
                className="p-1.5 rounded-lg text-content-secondary hover:text-content hover:bg-surface-secondary transition-colors cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          )}
        </div>

        {/* Ranked Exception Rows */}
        {!collapsed && (
          items.length === 0 ? (
            <div className="rounded-xl border border-emerald-200 bg-emerald-50/40 px-3 py-2.5 text-xs text-emerald-800">
              No urgent fuel, maintenance, trip, or compliance exceptions detected today.
            </div>
          ) : (
            <div className="space-y-2.5">
              {activeItems.length === 0 && staleItems.length > 0 && (
                <p className="text-xs text-content-secondary px-1">
                  No recent active delays — {staleItems.length} older overdue trip{staleItems.length > 1 ? 's' : ''} grouped below.
                </p>
              )}

              {activeItems.map(renderExceptionRow)}

              {staleItems.length > 0 && (
                <div className="rounded-xl border border-border/70 bg-surface-secondary/30 overflow-visible">
                  <button
                    type="button"
                    onClick={() => setStaleExpanded((prev) => !prev)}
                    aria-expanded={staleExpanded}
                    className="w-full flex items-center justify-between px-3 py-2 text-left text-xs font-semibold text-content-secondary hover:text-content transition-colors cursor-pointer"
                  >
                    <span className="inline-flex items-center gap-2">
                      <span>Stale / Likely Unclosed</span>
                      <span className="text-[10px] font-mono px-1.5 py-0.5 rounded-full bg-white border border-border text-content-secondary">
                        {staleItems.length}
                      </span>
                    </span>
                    {staleExpanded ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
                  </button>
                  {staleExpanded && (
                    <div className="p-2 pt-0 space-y-2">
                      {staleItems.map(renderExceptionRow)}
                    </div>
                  )}
                </div>
              )}
            </div>
          )
        )}
      </section>

      {!onSelectCitation && (
        <EventEvidenceDrawer
          citation={selectedCitation}
          onClose={() => setSelectedCitation(null)}
        />
      )}
    </>
  );
}
