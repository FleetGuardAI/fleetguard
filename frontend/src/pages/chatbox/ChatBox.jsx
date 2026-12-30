import React, { useState, useRef, useEffect, useCallback, useMemo } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { motion, AnimatePresence } from 'framer-motion';
import {
  Paperclip, Mic, Send, Sparkles, MessageSquare, Plus, Trash2,
  Clock, Calendar, CheckCircle2, Truck, MapPin, User,
  X, AlertTriangle, Loader2, Square, Zap, Search, Pencil, Check,
  Copy, RotateCcw, PanelLeftClose, PanelLeftOpen, ArrowDown,
  Menu, HeartPulse, Fuel, Receipt, Navigation,
} from 'lucide-react';
import { cn } from '@/utils/cn';
import { useLanguage } from '@/i18n/LanguageContext';
import api from '@/api/client';
import MarkdownMessage from '@/components/shared/MarkdownMessage';
import IntelligenceFindingCard from '@/components/shared/IntelligenceFindingCard';
import CopilotActionButtons from '@/components/shared/CopilotActionButtons';
import StructuredCopilotCard, { resolveCardEntity } from '@/components/shared/StructuredCopilotCard';
import EventEvidenceDrawer from '@/components/shared/EventEvidenceDrawer';
import {
  useCopilotConversation,
  stripInternalContextPrefixes,
} from '@/hooks/useCopilotConversation';
import { useVoiceRecorder } from '@/hooks/useVoiceRecorder';

const STARTER_CARDS = [
  {
    id: 'fleet-health',
    title: 'Fleet Health Overview',
    subtitle: 'Trucks active, idle & priority alerts',
    prompt: 'Show me the fleet health overview with active trucks, idle vehicles, and priority alerts',
    icon: HeartPulse,
    accent: 'text-emerald-600 bg-emerald-50 border-emerald-200/70',
  },
  {
    id: 'fuel-spikes',
    title: 'Check Fuel Spend Spikes',
    subtitle: 'Duplicate slips & diesel theft flags',
    prompt: 'Check fuel spend spikes, duplicate receipts, and diesel anomalies across the fleet',
    icon: Fuel,
    accent: 'text-rose-600 bg-rose-50 border-rose-200/70',
  },
  {
    id: 'todays-delays',
    title: "Summarize Today's Delays",
    subtitle: 'Late trips & GPS signal dropouts',
    prompt: "Summarize today's delayed trips and vehicles with GPS signal dropouts",
    icon: Navigation,
    accent: 'text-amber-600 bg-amber-50 border-amber-200/70',
  },
  {
    id: 'pending-settlements',
    title: 'Pending Settlements & Approvals',
    subtitle: 'Driver khata & expense bills awaiting action',
    prompt: 'List pending trip settlements, fuel approvals, and driver khata items awaiting action',
    icon: Receipt,
    accent: 'text-blue-600 bg-blue-50 border-blue-200/70',
  },
];

const QUICK_PROMPTS = [
  { label: 'Where are my trucks?', prompt: 'Where are all my active trucks right now?' },
  { label: 'Flagged fuel bills', prompt: 'Show flagged fuel bills and suspicious diesel receipts this month' },
  { label: 'Schedule a trip', prompt: 'Help me schedule a new trip with an available truck and driver' },
  { label: 'Maintenance due', prompt: 'Which vehicles have overdue or upcoming maintenance?' },
  { label: 'Unclosed stale trips', prompt: 'List overdue or stale unclosed trips needing closure' },
];

const TOOL_LABELS = {
  get_fleet_health: 'Checking fleet health',
  get_fleet_anomalies: 'Scanning fuel & trip anomalies',
  get_vehicle_location: 'Locating trucks via GPS',
  get_driver_availability: 'Checking driver availability',
  get_trips: 'Reviewing active trips',
  get_fuel_expenses: 'Auditing diesel expenses',
  get_pending_approvals: 'Checking pending approvals',
};

function formatToolLabel(toolName) {
  if (!toolName) return 'Fleet Intelligence';
  if (TOOL_LABELS[toolName]) return TOOL_LABELS[toolName];
  return String(toolName)
    .replace(/^get_/, '')
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

function formatMessageTime(ts) {
  if (!ts) return '';
  const d = ts instanceof Date ? ts : new Date(ts);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

function formatRelativeTime(dateStr) {
  if (!dateStr) return '';
  const d = new Date(dateStr);
  if (Number.isNaN(d.getTime())) return '';
  const now = new Date();
  const diffMs = now - d;
  const diffSec = Math.floor(diffMs / 1000);
  const diffMin = Math.floor(diffSec / 60);
  const diffHour = Math.floor(diffMin / 60);
  const diffDay = Math.floor(diffHour / 24);

  if (diffSec < 60) return 'Just now';
  if (diffMin < 60) return `${diffMin}m ago`;
  if (diffHour < 24) return `${diffHour}h ago`;
  if (diffDay === 1) return 'Yesterday';
  if (diffDay < 7) return `${diffDay}d ago`;
  return d.toLocaleDateString([], { month: 'short', day: 'numeric' });
}

function groupConversationsByRecency(conversations) {
  const now = new Date();
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const startOfYesterday = startOfToday - 24 * 60 * 60 * 1000;
  const startOfLast7Days = startOfToday - 7 * 24 * 60 * 60 * 1000;

  const buckets = {
    Today: [],
    Yesterday: [],
    'Previous 7 Days': [],
    Older: [],
  };

  for (const conv of conversations) {
    const rawDate = conv.updated_at || conv.created_at;
    const t = rawDate ? new Date(rawDate).getTime() : startOfToday;
    if (Number.isNaN(t) || t >= startOfToday) {
      buckets.Today.push(conv);
    } else if (t >= startOfYesterday) {
      buckets.Yesterday.push(conv);
    } else if (t >= startOfLast7Days) {
      buckets['Previous 7 Days'].push(conv);
    } else {
      buckets.Older.push(conv);
    }
  }

  return Object.entries(buckets)
    .filter(([, items]) => items.length > 0)
    .map(([label, items]) => ({ label, items }));
}

function formatContextChipLabel(ctx) {
  if (!ctx || typeof ctx !== 'object') return '';
  if (ctx.label) return ctx.label;

  const entityType = ctx.entity_type
    ? String(ctx.entity_type).replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase())
    : '';
  const entityCode =
    ctx.entity_code ||
    ctx.business_id ||
    ctx.registration_number ||
    ctx.license_plate ||
    ctx.title ||
    (ctx.entity_id ? `#${ctx.entity_id}` : '');
  const route =
    ctx.route ||
    (ctx.origin && ctx.destination ? `${ctx.origin} → ${ctx.destination}` : '');

  if (entityType || entityCode) {
    return `Viewing ${[entityType, entityCode].filter(Boolean).join(' ')}${route ? ` · ${route}` : ''}`;
  }
  if (ctx.summary) return ctx.summary;
  if (ctx.screen) return `Context: ${ctx.screen}`;
  return 'Screen context attached';
}

// ── Message Bubble ──
function ChatMessageBubble({
  message,
  streamStatus,
  isTyping,
  onAction,
  onRetry,
  onSelectCitation,
  onOpenTrip,
}) {
  const [copied, setCopied] = useState(false);

  const isUser = message.role === 'user';
  const metadata = message.metadata || {};
  const proposals = metadata.proposals || [];
  const locations = metadata.locations || [];
  const drivers = metadata.drivers || [];
  const verifiedTrip = metadata.verified_trip;
  const findings = metadata.intelligence_findings || [];
  const citations = metadata.citations || [];
  const expenseDrafts = metadata.expense_drafts || [];
  const whatsappDrafts = metadata.whatsapp_drafts || [];
  const actions = metadata.actions || [];
  const toolsUsed = Array.isArray(metadata.tools_used) ? metadata.tools_used : [];

  const citationsByRef = useMemo(() => {
    const map = {};
    for (const cit of citations) {
      if (cit?.ref) map[cit.ref] = cit;
    }
    return map;
  }, [citations]);

  const rawTextContent = typeof message.content === 'object' ? message.content?.text : message.content;
  const visibleUserText = useMemo(
    () => (isUser ? stripInternalContextPrefixes(rawTextContent || '') : ''),
    [isUser, rawTextContent]
  );

  const hasEntityCard = !isUser && Boolean(resolveCardEntity(metadata));
  const hasStructuredCards =
    hasEntityCard ||
    locations.length > 0 ||
    proposals.length > 0 ||
    drivers.length > 0 ||
    findings.length > 0 ||
    expenseDrafts.length > 0 ||
    whatsappDrafts.length > 0 ||
    actions.length > 0 ||
    Boolean(verifiedTrip);

  const isErrorCard =
    !isUser &&
    (Boolean(message.isError) ||
      (typeof rawTextContent === 'string' && rawTextContent.startsWith('Error:') && !hasStructuredCards));

  const cleanErrorText = isErrorCard
    ? String(rawTextContent || 'Something went wrong while generating a response.').replace(/^Error:\s*/i, '')
    : '';

  const timestampLabel = formatMessageTime(message.timestamp);

  const handleCopy = async () => {
    if (!rawTextContent) return;
    try {
      await navigator.clipboard.writeText(rawTextContent);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard API unavailable in non-HTTPS test context
    }
  };

  if (isErrorCard) {
    return (
      <motion.div
        initial={{ opacity: 0, y: 8 }}
        animate={{ opacity: 1, y: 0 }}
        className="flex gap-3 max-w-[90%]"
      >
        <div className="w-8 h-8 rounded-full bg-red-50 border border-red-200 flex items-center justify-center flex-shrink-0 mt-0.5">
          <AlertTriangle className="w-4 h-4 text-red-600" />
        </div>
        <div className="space-y-1.5 flex-1">
          <div
            data-testid="copilot-error-card"
            className="rounded-2xl rounded-bl-sm border border-red-200 bg-red-50/90 px-4 py-3 text-red-900 shadow-2xs space-y-2.5"
          >
            <div className="flex items-start justify-between gap-3">
              <div className="space-y-0.5">
                <p className="text-xs font-semibold text-red-800">Could not complete request</p>
                <p className="text-xs text-red-700 leading-relaxed">{cleanErrorText}</p>
              </div>
              {onRetry && (
                <button
                  type="button"
                  onClick={() => onRetry(message)}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-white border border-red-200 hover:bg-red-100/60 text-xs font-semibold text-red-700 transition-colors flex-shrink-0 cursor-pointer shadow-2xs"
                >
                  <RotateCcw className="w-3.5 h-3.5" />
                  <span>Retry</span>
                </button>
              )}
            </div>
          </div>
          {timestampLabel && (
            <span className="text-[10px] text-slate-400 pl-1 block">{timestampLabel}</span>
          )}
        </div>
      </motion.div>
    );
  }

  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.18 }}
      className={cn(
        'group flex gap-3',
        isUser ? 'ml-auto flex-row-reverse max-w-[82%]' : 'max-w-[92%]'
      )}
    >
      {/* Assistant Avatar */}
      {!isUser && (
        <div className="w-8 h-8 rounded-full bg-emerald-50 border border-emerald-200/80 flex items-center justify-center flex-shrink-0 mt-0.5 shadow-2xs">
          <Sparkles className="w-4 h-4 text-[#16A34A]" />
        </div>
      )}

      <div className={cn('space-y-1 min-w-0', isUser ? 'items-end flex flex-col' : 'flex-1')}>
        <div
          className={cn(
            'px-4 py-3 rounded-2xl border space-y-2.5 max-w-full',
            isUser
              ? 'bg-emerald-50/90 border-emerald-200/80 text-slate-900 rounded-br-sm shadow-2xs'
              : 'bg-white border-slate-200/90 text-slate-800 rounded-bl-sm shadow-xs'
          )}
        >
          {/* Live or Completed Tool Status Pill */}
          {!isUser && message.isStreaming && isTyping && streamStatus && (
            <div
              data-testid="tool-status-live"
              className="inline-flex items-center gap-2 px-2.5 py-1 rounded-full bg-emerald-50 border border-emerald-200 text-[11px] font-medium text-emerald-700"
            >
              <span className="relative flex h-2 w-2">
                <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75" />
                <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-500" />
              </span>
              <Loader2 className="w-3 h-3 animate-spin text-emerald-600" />
              <span>{streamStatus}</span>
            </div>
          )}

          {!isUser && !message.isStreaming && toolsUsed.length > 0 && (
            <div
              data-testid="tool-status-completed"
              className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-slate-50 border border-slate-200/80 text-[11px] font-medium text-slate-500"
            >
              <CheckCircle2 className="w-3 h-3 text-[#16A34A]" />
              <span>
                {toolsUsed.length === 1
                  ? formatToolLabel(toolsUsed[0])
                  : `Checked ${toolsUsed.length} fleet tools`}
              </span>
            </div>
          )}

          {/* Message Body */}
          {isUser ? (
            visibleUserText && (
              <div className="text-sm leading-relaxed whitespace-pre-wrap text-slate-900">
                {visibleUserText}
              </div>
            )
          ) : hasEntityCard ? (
            <>
              <StructuredCopilotCard
                content={rawTextContent}
                metadata={metadata}
                citationsByRef={citationsByRef}
                onSelectCitation={onSelectCitation}
                onOpenTrip={onOpenTrip}
              />
              {expenseDrafts.length > 0 && (
                <MarkdownMessage
                  content=""
                  suppressTables
                  citationsByRef={citationsByRef}
                  expenseDrafts={expenseDrafts}
                  onSelectCitation={onSelectCitation}
                />
              )}
            </>
          ) : (
            (rawTextContent || expenseDrafts.length > 0) && (
              <MarkdownMessage
                content={rawTextContent}
                suppressTables={hasStructuredCards}
                citationsByRef={citationsByRef}
                expenseDrafts={expenseDrafts}
                onSelectCitation={onSelectCitation}
              />
            )
          )}

          {/* Streaming cursor if empty text started */}
          {!isUser && message.isStreaming && !rawTextContent && !streamStatus && (
            <div className="flex items-center gap-1.5 py-0.5">
              <div className="fg-typing-dot" />
              <div className="fg-typing-dot" />
              <div className="fg-typing-dot" />
            </div>
          )}

          {/* ── Interactive GPS Location Cards ── */}
          {!hasEntityCard && locations.length > 0 && (
            <div className="space-y-2 pt-1">
              {locations.map((loc, idx) => (
                <div
                  key={idx}
                  className="p-3 rounded-xl border border-slate-200/80 bg-slate-50/40 text-content"
                >
                  <div className="flex items-center justify-between gap-2 mb-1.5">
                    <div className="flex items-center gap-1.5">
                      <Truck className="w-4 h-4 text-[#16A34A]" />
                      <span className="text-xs font-bold font-mono text-content">{loc.registration_number}</span>
                      {loc.make_model && (
                        <span className="text-[11px] text-content-secondary">({loc.make_model})</span>
                      )}
                    </div>
                    <span
                      className={cn(
                        'text-[10px] font-semibold px-2 py-0.5 rounded-full border flex items-center gap-1',
                        loc.freshness === 'FRESH'
                          ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                          : loc.freshness === 'STALE'
                          ? 'bg-amber-50 text-amber-700 border-amber-200'
                          : loc.freshness === 'VERY_STALE'
                          ? 'bg-rose-50 text-rose-700 border-rose-200'
                          : loc.freshness === 'FUTURE_TIMESTAMP'
                          ? 'bg-purple-50 text-purple-700 border-purple-200'
                          : 'bg-slate-100 text-slate-600 border-slate-200'
                      )}
                    >
                      <span
                        className={cn(
                          'w-1.5 h-1.5 rounded-full',
                          loc.freshness === 'FRESH'
                            ? 'bg-emerald-500 animate-pulse'
                            : loc.freshness === 'STALE'
                            ? 'bg-amber-500'
                            : loc.freshness === 'VERY_STALE'
                            ? 'bg-rose-500'
                            : loc.freshness === 'FUTURE_TIMESTAMP'
                            ? 'bg-purple-500'
                            : 'bg-slate-400'
                        )}
                      />
                      {loc.freshness_label ||
                        (loc.freshness === 'FRESH'
                          ? 'Live GPS'
                          : loc.freshness === 'STALE'
                          ? 'Last-Known (Stale)'
                          : loc.freshness === 'VERY_STALE'
                          ? 'Last-Known (Very Stale)'
                          : loc.freshness === 'FUTURE_TIMESTAMP'
                          ? 'Invalid Timestamp'
                          : 'Unavailable')}
                    </span>
                  </div>

                  {loc.has_location ? (
                    <div className="space-y-1.5 text-xs text-content-secondary">
                      <div className="flex items-center gap-1.5 text-content">
                        <MapPin
                          className={cn(
                            'w-3.5 h-3.5 flex-shrink-0',
                            loc.freshness === 'FRESH' ? 'text-emerald-500' : 'text-amber-500'
                          )}
                        />
                        <span className="text-[11px] font-medium text-content-secondary">
                          {loc.freshness === 'FRESH' ? 'Current Position:' : 'Last-Known Position:'}
                        </span>
                        <span className="font-mono text-[11px] font-medium">
                          {loc.latitude?.toFixed(4)}, {loc.longitude?.toFixed(4)}
                        </span>
                      </div>
                      {loc.timestamp && (
                        <div className="flex items-center gap-1.5 text-[11px]">
                          <Clock className="w-3 h-3 text-content-muted" />
                          <span>
                            Recorded:{' '}
                            {loc.freshness === 'FRESH'
                              ? new Date(loc.timestamp).toLocaleTimeString([], {
                                  hour: '2-digit',
                                  minute: '2-digit',
                                  second: '2-digit',
                                })
                              : `${new Date(loc.timestamp).toLocaleDateString([], {
                                  month: 'short',
                                  day: 'numeric',
                                })} at ${new Date(loc.timestamp).toLocaleTimeString([], {
                                  hour: '2-digit',
                                  minute: '2-digit',
                                })}`}{' '}
                            ({loc.source})
                          </span>
                        </div>
                      )}
                      {loc.assigned_driver && (
                        <div className="flex items-center gap-1.5 text-[11px]">
                          <User className="w-3 h-3 text-content-muted" />
                          <span>Driver: {loc.assigned_driver}</span>
                        </div>
                      )}
                      {loc.freshness === 'VERY_STALE' && (
                        <div className="flex items-center gap-1.5 text-[11px] text-rose-700 bg-rose-50/80 px-2.5 py-1 rounded-lg border border-rose-200/60 mt-1">
                          <AlertTriangle className="w-3.5 h-3.5 flex-shrink-0 text-rose-600" />
                          <span>
                            Device inactive or offline. Displaying last-known historical position from{' '}
                            {loc.age_seconds ? `${Math.round(loc.age_seconds / 3600)}h ago` : 'past records'}.
                          </span>
                        </div>
                      )}
                      {loc.freshness === 'STALE' && (
                        <div className="flex items-center gap-1.5 text-[11px] text-amber-700 bg-amber-50/80 px-2.5 py-1 rounded-lg border border-amber-200/60 mt-1">
                          <AlertTriangle className="w-3.5 h-3.5 flex-shrink-0 text-amber-600" />
                          <span>
                            Last-known position. Telemetry delayed (
                            {loc.age_seconds ? `${Math.round(loc.age_seconds / 60)} min ago` : 'stale'}).
                          </span>
                        </div>
                      )}
                    </div>
                  ) : (
                    <p className="text-xs text-content-muted italic">
                      {loc.message || 'Location Unavailable: No GPS telemetry recorded for this vehicle.'}
                    </p>
                  )}
                </div>
              ))}
            </div>
          )}

          {/* ── Structured Driver Availability Cards ── */}
          {!hasEntityCard && drivers.length > 0 && (
            <div className="space-y-2 pt-1">
              {drivers.map((drv, idx) => (
                <div key={idx} className="p-3 rounded-xl border border-slate-200/80 bg-slate-50/40 text-content">
                  <div className="flex items-center justify-between gap-2 mb-1">
                    <div className="flex items-center gap-1.5">
                      <User className="w-4 h-4 text-[#16A34A]" />
                      <span className="text-xs font-bold text-content">{drv.name}</span>
                      {drv.employee_id && (
                        <span className="text-[10px] font-mono text-content-secondary">({drv.employee_id})</span>
                      )}
                    </div>
                    <span
                      className={cn(
                        'text-[10px] font-semibold px-2 py-0.5 rounded-full border flex items-center gap-1',
                        drv.is_available
                          ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                          : drv.availability_status === 'BUSY_ON_TRIP'
                          ? 'bg-amber-50 text-amber-700 border-amber-200'
                          : 'bg-slate-100 text-slate-600 border-slate-200'
                      )}
                    >
                      <span
                        className={cn(
                          'w-1.5 h-1.5 rounded-full',
                          drv.is_available
                            ? 'bg-emerald-500'
                            : drv.availability_status === 'BUSY_ON_TRIP'
                            ? 'bg-amber-500'
                            : 'bg-slate-400'
                        )}
                      />
                      {drv.is_available
                        ? 'Available'
                        : drv.availability_status === 'BUSY_ON_TRIP'
                        ? 'On Trip'
                        : 'Inactive'}
                    </span>
                  </div>
                  {drv.active_trip && (
                    <div className="text-[11px] text-content-secondary flex items-center gap-1.5 mt-1">
                      <Truck className="w-3.5 h-3.5 text-amber-500 flex-shrink-0" />
                      <span>
                        Active Route:{' '}
                        <strong className="font-mono text-content">{drv.active_trip.business_id}</strong> (
                        {drv.active_trip.route})
                      </span>
                    </div>
                  )}
                  {drv.phone_number && (
                    <div className="text-[11px] text-content-secondary mt-0.5">
                      Contact: <span className="font-mono">{drv.phone_number}</span>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}

          {/* ── Structured Trip Proposal Cards ── */}
          {proposals.map((prop, idx) => (
            <div
              key={idx}
              className="p-3.5 rounded-xl border border-emerald-200 bg-emerald-50/40 text-content space-y-2.5 mt-2"
            >
              <div className="flex items-center justify-between pb-2 border-b border-emerald-100">
                <span className="text-xs font-semibold text-emerald-700 uppercase tracking-wider flex items-center gap-1.5">
                  <Calendar className="w-3.5 h-3.5 text-emerald-600" /> Trip Proposal
                </span>
                <span className="text-[10px] font-mono bg-emerald-100 text-emerald-800 px-2 py-0.5 rounded font-bold">
                  {prop.proposal_id}
                </span>
              </div>
              <div className="grid grid-cols-2 gap-2 text-xs">
                <div>
                  <span className="text-[10px] text-content-secondary uppercase block">Route</span>
                  <span className="font-medium text-content">
                    {prop.summary?.origin} → {prop.summary?.destination}
                  </span>
                </div>
                <div>
                  <span className="text-[10px] text-content-secondary uppercase block">Vehicle</span>
                  <span className="font-medium text-content">{prop.summary?.vehicle}</span>
                </div>
                <div>
                  <span className="text-[10px] text-content-secondary uppercase block">Driver</span>
                  <span className="font-medium text-content">{prop.summary?.driver || 'Unassigned'}</span>
                </div>
                <div>
                  <span className="text-[10px] text-content-secondary uppercase block">Departure</span>
                  <span className="font-medium text-content">
                    {prop.summary?.planned_departure
                      ? new Date(prop.summary.planned_departure).toLocaleString()
                      : 'Pending'}
                  </span>
                </div>
              </div>
            </div>
          ))}

          {/* ── Verified Action State ── */}
          {verifiedTrip && (
            <div className="p-3.5 rounded-xl border border-emerald-300 bg-emerald-50/50 text-content space-y-1.5 mt-2">
              <div className="flex items-center gap-2 text-emerald-800 font-semibold text-xs">
                <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                Verified Database Trip Scheduled: {verifiedTrip.business_id}
              </div>
              <div className="text-xs text-emerald-950/80 space-y-0.5">
                <p>
                  <span className="font-medium">Route:</span> {verifiedTrip.origin} → {verifiedTrip.destination}
                </p>
                <p>
                  <span className="font-medium">Vehicle:</span> {verifiedTrip.vehicle}
                </p>
                <p>
                  <span className="font-medium">Status:</span>{' '}
                  <span className="font-mono bg-emerald-100 text-emerald-800 px-1.5 py-0.5 rounded text-[10px] font-bold">
                    {verifiedTrip.operational_status}
                  </span>
                </p>
              </div>
            </div>
          )}

          {/* ── Evidence-Grounded Fleet Intelligence Findings ── */}
          {!hasEntityCard && findings.length > 0 && (
            <div className="space-y-2 pt-1">
              {findings.map((f, idx) => (
                <IntelligenceFindingCard
                  key={f.finding_id || idx}
                  finding={f}
                  citationsByRef={citationsByRef}
                  onSelectCitation={onSelectCitation}
                  onAction={(fnd) => onAction && onAction(`Inspect ${fnd.title}`)}
                />
              ))}
            </div>
          )}

          {/* ── One-Click Structured Owner Actions ── */}
          {!isUser && !hasEntityCard && (actions.length > 0 || whatsappDrafts.length > 0) && (
            <CopilotActionButtons
              actions={actions}
              whatsappDrafts={whatsappDrafts}
              onOpenTrip={onOpenTrip}
            />
          )}
        </div>

        {/* Footer row: subtle timestamp + assistant hover actions */}
        <div
          className={cn(
            'flex items-center gap-3 px-1 text-[11px] text-slate-400',
            isUser ? 'justify-end' : 'justify-between'
          )}
        >
          {timestampLabel && <span>{timestampLabel}</span>}

          {!isUser && !message.isStreaming && (
            <div className="flex items-center gap-1 opacity-0 group-hover:opacity-100 focus-within:opacity-100 transition-opacity">
              {rawTextContent && (
                <button
                  type="button"
                  onClick={handleCopy}
                  aria-label={copied ? 'Copied response' : 'Copy response'}
                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md hover:bg-slate-100 text-slate-500 hover:text-slate-700 transition-colors cursor-pointer"
                >
                  {copied ? (
                    <>
                      <Check className="w-3 h-3 text-[#16A34A]" />
                      <span className="text-[#16A34A] font-medium">Copied</span>
                    </>
                  ) : (
                    <>
                      <Copy className="w-3 h-3" />
                      <span>Copy</span>
                    </>
                  )}
                </button>
              )}
              {onRetry && (
                <button
                  type="button"
                  onClick={() => onRetry(message)}
                  aria-label="Retry response"
                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md hover:bg-slate-100 text-slate-500 hover:text-slate-700 transition-colors cursor-pointer"
                >
                  <RotateCcw className="w-3 h-3" />
                  <span>Retry</span>
                </button>
              )}
            </div>
          )}
        </div>
      </div>
    </motion.div>
  );
}

// ── Typing Indicator (pre-token stage before assistant bubble appears) ──
function TypingIndicator({ status }) {
  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      className="flex gap-3 max-w-[85%]"
    >
      <div className="w-8 h-8 rounded-full bg-emerald-50 border border-emerald-200/80 flex items-center justify-center flex-shrink-0 mt-0.5">
        <Sparkles className="w-4 h-4 text-[#16A34A]" />
      </div>
      <div className="px-4 py-3 rounded-2xl rounded-bl-sm bg-white border border-slate-200 shadow-xs flex items-center gap-2.5">
        {status ? (
          <div
            data-testid="tool-status-live"
            className="inline-flex items-center gap-2 text-xs text-emerald-700 font-medium"
          >
            <span className="relative flex h-2 w-2">
              <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75" />
              <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-500" />
            </span>
            <Loader2 className="w-3.5 h-3.5 animate-spin text-[#16A34A] flex-shrink-0" />
            <span>{status}</span>
          </div>
        ) : (
          <div className="flex items-center gap-1.5 py-0.5">
            <div className="fg-typing-dot" />
            <div className="fg-typing-dot" />
            <div className="fg-typing-dot" />
          </div>
        )}
      </div>
    </motion.div>
  );
}

// ── Main Two-Pane Co-Pilot Workspace ──
export default function ChatBox() {
  const { t } = useLanguage();
  const location = useLocation();
  const navigate = useNavigate();

  const [input, setInput] = useState('');
  const [desktopSidebarOpen, setDesktopSidebarOpen] = useState(true);
  const [mobileDrawerOpen, setMobileDrawerOpen] = useState(false);
  const [historySearch, setHistorySearch] = useState('');

  // Inline rename state (sidebar row or top header)
  const [editingConvId, setEditingConvId] = useState(null);
  const [editingTitle, setEditingTitle] = useState('');
  const [isRenaming, setIsRenaming] = useState(false);
  const [headerEditing, setHeaderEditing] = useState(false);
  const [headerTitleDraft, setHeaderTitleDraft] = useState('');

  // Confirmation dialogs
  const [convToDelete, setConvToDelete] = useState(null);
  const [showClearConfirm, setShowClearConfirm] = useState(false);

  // Evidence drawer, quick prompts, voice, attachment & context chip
  const [selectedCitation, setSelectedCitation] = useState(null);
  const [autoSendVoice, setAutoSendVoice] = useState(false);
  const [quickPromptsOpen, setQuickPromptsOpen] = useState(false);
  const [pendingAttachment, setPendingAttachment] = useState(null);
  const [contextDismissed, setContextDismissed] = useState(false);
  const [showScrollBottom, setShowScrollBottom] = useState(false);

  const {
    conversations,
    activeConversationId,
    messages,
    isLoading,
    isLoadingHistory,
    isTyping,
    isUploadingReceipt,
    streamStatus,
    selectConversation,
    startNewChat,
    sendMessage,
    retryMessage,
    renameConversation,
    uploadReceipt,
    stopStreaming,
    deleteConversation,
    clearAllConversations,
  } = useCopilotConversation();

  const messagesScrollRef = useRef(null);
  const messagesEndRef = useRef(null);
  const inputRef = useRef(null);
  const receiptInputRef = useRef(null);
  const quickMenuRef = useRef(null);

  const canRename =
    typeof renameConversation === 'function' &&
    typeof api?.copilot?.updateConversationTitle === 'function';

  // Route or state context
  const routeContext = useMemo(() => {
    if (location.state?.context) return location.state.context;
    const vehicleMatch = (location.pathname || '').match(/\/(?:trucks|vehicles)\/(\d+)/i);
    if (vehicleMatch) {
      return { screen: location.pathname, entity_type: 'vehicle', entity_id: vehicleMatch[1] };
    }
    const tripMatch = (location.pathname || '').match(/\/trips\/([a-zA-Z0-9_-]+)/i);
    if (tripMatch) {
      return { screen: location.pathname, entity_type: 'trip', entity_id: tripMatch[1] };
    }
    return null;
  }, [location.pathname, location.state]);

  useEffect(() => {
    setContextDismissed(false);
  }, [routeContext]);

  const activeContext = contextDismissed ? null : routeContext;
  const contextChipLabel = useMemo(() => formatContextChipLabel(activeContext), [activeContext]);

  const activeConversation = useMemo(
    () => conversations.find((c) => c.id === activeConversationId) || null,
    [conversations, activeConversationId]
  );

  // Clean preview URL if pendingAttachment unmounts/changes
  useEffect(() => {
    return () => {
      if (pendingAttachment?.previewUrl) {
        URL.revokeObjectURL(pendingAttachment.previewUrl);
      }
    };
  }, [pendingAttachment]);

  // Close quick prompts popover on outside click
  useEffect(() => {
    if (!quickPromptsOpen) return undefined;
    const onDown = (e) => {
      if (quickMenuRef.current && !quickMenuRef.current.contains(e.target)) {
        setQuickPromptsOpen(false);
      }
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [quickPromptsOpen]);

  // Auto-resize textarea
  const adjustTextareaHeight = useCallback(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  }, []);

  useEffect(() => {
    adjustTextareaHeight();
  }, [input, adjustTextareaHeight]);

  // Handle attachment selection (shows preview chip; Send triggers extraction)
  const handleReceiptSelect = useCallback((e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    const isImage = Boolean(file.type && file.type.startsWith('image/'));
    const previewUrl =
      isImage && typeof URL?.createObjectURL === 'function' ? URL.createObjectURL(file) : null;
    setPendingAttachment({ file, name: file.name || 'receipt', previewUrl, isImage });
    inputRef.current?.focus();
  }, []);

  const clearPendingAttachment = useCallback(() => {
    setPendingAttachment(null);
  }, []);

  const handleSend = useCallback(
    async (text, contextOverride = null) => {
      const attachmentToSend = !text ? pendingAttachment : null;
      const messageText = (text ?? input).trim();

      if (!messageText && !attachmentToSend) return;

      const ctx = contextOverride ?? activeContext;
      if (!text) {
        setInput('');
        if (inputRef.current) {
          inputRef.current.style.height = 'auto';
        }
      }

      if (attachmentToSend) {
        setPendingAttachment(null);
        await uploadReceipt(attachmentToSend.file, ctx);
        if (messageText) {
          await sendMessage(messageText, ctx);
        }
        return;
      }

      await sendMessage(messageText, ctx);
    },
    [activeContext, input, pendingAttachment, sendMessage, uploadReceipt]
  );

  const {
    isRecording,
    isTranscribing,
    elapsedSec,
    error: voiceError,
    clearError: clearVoiceError,
    startRecording,
    stopRecording,
  } = useVoiceRecorder({
    onTranscript: (transcript) => {
      if (!transcript) return;
      if (autoSendVoice) {
        handleSend(transcript, activeContext);
      } else {
        setInput((prev) => (prev.trim() ? `${prev.trim()} ${transcript}` : transcript));
        inputRef.current?.focus();
      }
    },
  });

  const handleToggleVoice = useCallback(() => {
    clearVoiceError();
    if (isRecording) {
      stopRecording();
    } else {
      startRecording();
    }
  }, [clearVoiceError, isRecording, startRecording, stopRecording]);

  // Handle initial navigation state: conversationId, initialMessage, or openRecent
  const navHandledRef = useRef('');
  useEffect(() => {
    const state = location.state;
    if (!state) return;

    const sig = JSON.stringify({
      convId: state.conversationId || null,
      msg: state.initialMessage || null,
      openRecent: Boolean(state.openRecent),
    });
    if (navHandledRef.current === sig) return;
    navHandledRef.current = sig;

    if (state.openRecent) {
      setMobileDrawerOpen(true);
    }
    if (state.conversationId) {
      selectConversation(state.conversationId);
      window.history.replaceState({}, document.title);
    } else if (state.initialMessage) {
      handleSend(state.initialMessage, state.context || null);
      window.history.replaceState({}, document.title);
    }
  }, [location.state, handleSend, selectConversation]);

  // Scroll tracking & auto-scroll
  const handleMessagesScroll = useCallback(() => {
    const el = messagesScrollRef.current;
    if (!el) return;
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    setShowScrollBottom(distanceFromBottom > 120);
  }, []);

  const scrollToBottom = useCallback(() => {
    messagesEndRef.current?.scrollIntoView?.({ behavior: 'smooth' });
    setShowScrollBottom(false);
  }, []);

  useEffect(() => {
    scrollToBottom();
  }, [messages.length, isTyping, scrollToBottom]);

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  // Filtered and grouped conversations
  const filteredConversations = useMemo(() => {
    const q = historySearch.trim().toLowerCase();
    if (!q) return conversations;
    return conversations.filter((c) => {
      const title = String(c.title || 'Untitled Conversation').toLowerCase();
      const preview = String(c.last_message_preview || '').toLowerCase();
      return title.includes(q) || preview.includes(q);
    });
  }, [conversations, historySearch]);

  const groupedConversations = useMemo(
    () => groupConversationsByRecency(filteredConversations),
    [filteredConversations]
  );

  // Rename handlers
  const beginInlineRename = (conv, e) => {
    e?.stopPropagation();
    if (!canRename) return;
    setEditingConvId(conv.id);
    setEditingTitle(conv.title || 'Untitled Conversation');
  };

  const commitInlineRename = async (convId) => {
    const clean = editingTitle.trim();
    if (!clean) {
      setEditingConvId(null);
      return;
    }
    setIsRenaming(true);
    try {
      await renameConversation(convId, clean);
    } catch {
      // Keep UI safe
    } finally {
      setIsRenaming(false);
      setEditingConvId(null);
    }
  };

  const beginHeaderRename = () => {
    if (!activeConversation || !canRename) return;
    setHeaderTitleDraft(activeConversation.title || 'Untitled Conversation');
    setHeaderEditing(true);
  };

  const commitHeaderRename = async () => {
    if (!activeConversationId) {
      setHeaderEditing(false);
      return;
    }
    const clean = headerTitleDraft.trim();
    if (clean && clean !== activeConversation?.title) {
      setIsRenaming(true);
      try {
        await renameConversation(activeConversationId, clean);
      } catch {
        // Keep UI safe
      } finally {
        setIsRenaming(false);
      }
    }
    setHeaderEditing(false);
  };

  const handleDeleteConfirm = async () => {
    if (!convToDelete) return;
    try {
      await deleteConversation(convToDelete.id);
    } catch (err) {
      console.error(err);
    } finally {
      setConvToDelete(null);
    }
  };

  const handleClearAllConfirm = async () => {
    try {
      await clearAllConversations();
    } catch (err) {
      console.error(err);
    } finally {
      setShowClearConfirm(false);
    }
  };

  const renderConversationSidebarContent = (isMobileDrawer = false) => (
    <div className="flex flex-col h-full bg-white">
      {/* Top: + New Chat & optional mobile close */}
      <div className="p-3 border-b border-slate-200 space-y-2.5">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => {
              startNewChat();
              if (isMobileDrawer) setMobileDrawerOpen(false);
              inputRef.current?.focus();
            }}
            className="flex-1 inline-flex items-center justify-center gap-2 px-3 py-2.5 rounded-[8px] bg-[#1C1F22] hover:bg-[#2C3137] text-[#F5F4F0] text-xs font-medium shadow-xs transition-colors cursor-pointer whitespace-nowrap"
          >
            <Plus className="w-4 h-4" />
            <span>New Chat</span>
          </button>
          {isMobileDrawer && (
            <button
              type="button"
              onClick={() => setMobileDrawerOpen(false)}
              aria-label="Close Conversations Sidebar"
              className="p-2 rounded-xl border border-slate-200 text-slate-500 hover:bg-slate-50 hover:text-slate-700 transition-colors cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          )}
        </div>

        {/* Search Conversations */}
        <div className="relative">
          <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            type="text"
            value={historySearch}
            onChange={(e) => setHistorySearch(e.target.value)}
            placeholder="Search conversations..."
            aria-label="Search conversations"
            className="w-full pl-8 pr-7 py-1.5 rounded-[7px] bg-[#F5F4F0] border border-[#E2DFD7] text-xs text-[#1C1F22] placeholder:text-[#6E747C] focus:outline-none focus:border-[#1C1F22] focus:bg-[#FFFFFF] transition-colors"
          />
          {historySearch && (
            <button
              type="button"
              onClick={() => setHistorySearch('')}
              aria-label="Clear search"
              className="absolute right-2 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600 cursor-pointer"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          )}
        </div>
      </div>

      {/* Scrollable Conversation List */}
      <div className="flex-1 overflow-y-auto fg-scrollbar p-2.5 space-y-4">
        {isLoadingHistory && conversations.length === 0 ? (
          <div data-testid="sidebar-loading-skeleton" className="space-y-2 p-1">
            {[1, 2, 3, 4].map((n) => (
              <div key={n} className="h-9 rounded-xl bg-slate-100 animate-pulse" />
            ))}
          </div>
        ) : groupedConversations.length === 0 ? (
          <div className="text-center py-10 px-3 text-slate-400 text-xs space-y-1.5">
            <MessageSquare className="w-6 h-6 mx-auto opacity-30" />
            <p className="font-medium text-slate-500">
              {historySearch ? 'No matching conversations' : 'No conversations yet'}
            </p>
            <p className="text-[11px] leading-relaxed">
              {historySearch
                ? 'Try a different keyword or start a new chat.'
                : 'Your Fleet Ops conversations appear here automatically.'}
            </p>
          </div>
        ) : (
          groupedConversations.map((group) => (
            <div key={group.label} className="space-y-1">
              <div className="px-2 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                {group.label}
              </div>
              {group.items.map((conv) => {
                const isActive = conv.id === activeConversationId;
                const isEditing = editingConvId === conv.id;

                return (
                  <div
                    key={conv.id}
                    onClick={() => {
                      if (isEditing) return;
                      selectConversation(conv.id);
                      if (isMobileDrawer) setMobileDrawerOpen(false);
                    }}
                    className={cn(
                      'group relative flex items-center justify-between gap-1.5 rounded-xl px-2.5 py-2 text-xs transition-all cursor-pointer border',
                      isActive
                        ? 'bg-emerald-50 border-emerald-200 text-emerald-950 font-medium shadow-2xs'
                        : 'border-transparent hover:bg-slate-50 text-slate-700'
                    )}
                  >
                    {isEditing ? (
                      <div
                        className="flex items-center gap-1 w-full"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <input
                          type="text"
                          value={editingTitle}
                          onChange={(e) => setEditingTitle(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter') commitInlineRename(conv.id);
                            if (e.key === 'Escape') setEditingConvId(null);
                          }}
                          autoFocus
                          aria-label="Rename conversation title"
                          className="flex-1 min-w-0 px-2 py-1 rounded-md border border-emerald-300 bg-white text-xs text-slate-900 focus:outline-none"
                        />
                        <button
                          type="button"
                          disabled={isRenaming}
                          onClick={() => commitInlineRename(conv.id)}
                          aria-label="Save title"
                          className="p-1 rounded-md text-[#16A34A] hover:bg-emerald-100 cursor-pointer"
                        >
                          <Check className="w-3.5 h-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => setEditingConvId(null)}
                          aria-label="Cancel rename"
                          className="p-1 rounded-md text-slate-400 hover:bg-slate-200 cursor-pointer"
                        >
                          <X className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    ) : (
                      <>
                        <div className="flex items-center gap-2 min-w-0 flex-1">
                          <MessageSquare
                            className={cn(
                              'w-3.5 h-3.5 flex-shrink-0',
                              isActive ? 'text-[#16A34A]' : 'text-slate-400'
                            )}
                          />
                          <div className="min-w-0 flex-1">
                            <p className="truncate leading-snug">
                              {conv.title || 'Untitled Conversation'}
                            </p>
                            <p className="text-[10px] text-slate-400 truncate">
                              {formatRelativeTime(conv.updated_at || conv.created_at)}
                            </p>
                          </div>
                        </div>

                        <div className="flex items-center gap-0.5 opacity-0 group-hover:opacity-100 focus-within:opacity-100 transition-opacity flex-shrink-0">
                          <button
                            type="button"
                            disabled={!canRename}
                            onClick={(e) => beginInlineRename(conv, e)}
                            aria-label={`Rename ${conv.title || 'conversation'}`}
                            title={canRename ? 'Rename conversation' : 'Rename unavailable'}
                            className="p-1 rounded-md text-slate-400 hover:text-slate-700 hover:bg-white disabled:opacity-30 cursor-pointer"
                          >
                            <Pencil className="w-3 h-3" />
                          </button>
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              setConvToDelete(conv);
                            }}
                            aria-label={`Delete ${conv.title || 'conversation'}`}
                            title="Delete conversation"
                            className="p-1 rounded-md text-slate-400 hover:text-red-600 hover:bg-red-50 cursor-pointer"
                          >
                            <Trash2 className="w-3 h-3" />
                          </button>
                        </div>
                      </>
                    )}
                  </div>
                );
              })}
            </div>
          ))
        )}
      </div>

      {/* Sidebar Footer: Clear all option when threads exist */}
      {conversations.length > 0 && (
        <div className="p-2.5 border-t border-[#E5E2DA] flex items-center justify-between text-[11px] text-[#6E747C]">
          <span>
            {conversations.length} {conversations.length === 1 ? 'chat' : 'chats'}
          </span>
          <button
            type="button"
            onClick={() => setShowClearConfirm(true)}
            className="text-slate-500 hover:text-red-600 transition-colors cursor-pointer"
          >
            Clear all
          </button>
        </div>
      )}
    </div>
  );

  const isEmpty = messages.length === 0;

  return (
    <div
      data-testid="copilot-workspace"
      className="relative flex h-[calc(100vh-112px)] lg:h-[calc(100vh-128px)] min-h-[500px] w-full overflow-hidden rounded-[8px] border border-[#E5E2DA] bg-[#FFFFFF] shadow-v2-card font-v2"
    >
      {/* ═══════════ DESKTOP LEFT PANE (260px collapsible) ═══════════ */}
      {desktopSidebarOpen && (
        <aside
          aria-label="Conversation Sidebar"
          data-testid="copilot-desktop-sidebar"
          className="hidden md:flex w-[260px] flex-shrink-0 flex-col border-r border-[#E5E2DA] bg-[#FFFFFF] h-full overflow-hidden"
        >
          {renderConversationSidebarContent(false)}
        </aside>
      )}

      {/* ═══════════ MOBILE SLIDE-OVER CONVERSATION DRAWER ═══════════ */}
      <AnimatePresence>
        {mobileDrawerOpen && (
          <>
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              onClick={() => setMobileDrawerOpen(false)}
              className="fixed inset-0 z-40 bg-black/25 backdrop-blur-[1px] md:hidden"
            />
            <motion.aside
              initial={{ x: -280 }}
              animate={{ x: 0 }}
              exit={{ x: -280 }}
              transition={{ type: 'spring', stiffness: 320, damping: 32 }}
              aria-label="Mobile Conversation Drawer"
              className="fixed inset-y-0 left-0 z-50 w-[260px] max-w-[85vw] bg-white border-r border-slate-200 shadow-2xl md:hidden"
            >
              {renderConversationSidebarContent(true)}
            </motion.aside>
          </>
        )}
      </AnimatePresence>

      {/* ═══════════ RIGHT PANE (MAIN CHAT STAGE) ═══════════ */}
      <div className="flex-1 flex flex-col min-w-0 h-full bg-[#F5F4F0]/55">
        {/* Slim 56px Top Header */}
        <header className="h-14 flex-shrink-0 px-4 border-b border-[#E5E2DA] bg-[#FFFFFF] flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            {/* Desktop sidebar toggle */}
            <button
              type="button"
              onClick={() => setDesktopSidebarOpen((prev) => !prev)}
              aria-label={desktopSidebarOpen ? 'Collapse sidebar' : 'Expand sidebar'}
              title={desktopSidebarOpen ? 'Hide conversations' : 'Show conversations'}
              className="hidden md:inline-flex p-1.5 rounded-lg text-slate-500 hover:text-slate-800 hover:bg-slate-100 transition-colors cursor-pointer flex-shrink-0"
            >
              {desktopSidebarOpen ? (
                <PanelLeftClose className="w-4 h-4" />
              ) : (
                <PanelLeftOpen className="w-4 h-4" />
              )}
            </button>

            {/* Mobile drawer toggle */}
            <button
              type="button"
              onClick={() => setMobileDrawerOpen(true)}
              aria-label="Open conversations"
              className="md:hidden inline-flex p-1.5 rounded-lg text-slate-500 hover:text-slate-800 hover:bg-slate-100 transition-colors cursor-pointer flex-shrink-0"
            >
              <Menu className="w-4 h-4" />
            </button>

            {/* Active Conversation Title (inline editable) */}
            {headerEditing ? (
              <div className="flex items-center gap-1.5 min-w-0">
                <input
                  type="text"
                  value={headerTitleDraft}
                  onChange={(e) => setHeaderTitleDraft(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') commitHeaderRename();
                    if (e.key === 'Escape') setHeaderEditing(false);
                  }}
                  onBlur={commitHeaderRename}
                  autoFocus
                  aria-label="Edit active conversation title"
                  className="px-2 py-1 rounded-lg border border-emerald-300 bg-white text-sm font-semibold text-slate-900 focus:outline-none min-w-[160px]"
                />
              </div>
            ) : (
              <div className="flex items-center gap-1.5 min-w-0">
                <h1 className="text-sm font-semibold text-slate-900 truncate">
                  {activeConversation?.title || t('New Chat')}
                </h1>
                {activeConversation && canRename && (
                  <button
                    type="button"
                    onClick={beginHeaderRename}
                    aria-label="Rename active conversation"
                    className="p-1 rounded-md text-slate-400 hover:text-slate-700 hover:bg-slate-100 transition-colors cursor-pointer flex-shrink-0"
                  >
                    <Pencil className="w-3 h-3" />
                  </button>
                )}
              </div>
            )}
          </div>

          <div className="flex items-center gap-2 flex-shrink-0">
            <span className="hidden sm:inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-emerald-50 border border-emerald-200/80 text-[11px] font-medium text-emerald-700 whitespace-nowrap">
              <Sparkles className="w-3 h-3 text-[#16A34A]" />
              <span>the vahan Intelligence</span>
            </span>
            <button
              type="button"
              onClick={startNewChat}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-xl border border-slate-200 bg-white hover:bg-emerald-50 hover:border-[#16A34A]/40 hover:text-[#16A34A] text-xs font-medium text-slate-700 transition-colors cursor-pointer whitespace-nowrap flex-shrink-0"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>New</span>
            </button>
          </div>
        </header>

        {/* Scrollable Message Feed */}
        <div className="relative flex-1 min-h-0 flex flex-col">
          <div
            ref={messagesScrollRef}
            onScroll={handleMessagesScroll}
            data-testid="copilot-message-feed"
            className="flex-1 overflow-y-auto fg-scrollbar px-4 sm:px-6 py-6"
          >
            <div className="max-w-3xl mx-auto space-y-5">
              {isLoading ? (
                <div className="flex items-center justify-center py-16 text-slate-400 text-xs gap-2">
                  <Loader2 className="w-4 h-4 animate-spin text-[#16A34A]" />
                  <span>Loading conversation...</span>
                </div>
              ) : isEmpty ? (
                /* ── Centered Welcome Empty State with 2x2 Starter Cards ── */
                <div
                  data-testid="copilot-empty-state"
                  className="py-8 sm:py-12 flex flex-col items-center text-center space-y-7"
                >
                  <div className="space-y-3 max-w-md">
                    <div className="w-12 h-12 mx-auto rounded-2xl bg-emerald-50 border border-emerald-200/80 flex items-center justify-center shadow-xs p-2">
                      <img
                        src="/assets/the_vahan_logo.png"
                        alt="the vahan"
                        className="w-full h-full object-contain"
                      />
                    </div>
                    <div className="space-y-1">
                      <span className="text-[11px] font-semibold uppercase tracking-wider text-[#16A34A]">
                        the vahan AI Co-Pilot
                      </span>
                      <h2 className="text-xl font-semibold text-slate-900 tracking-tight">
                        How can I help run your fleet today?
                      </h2>
                      <p className="text-xs sm:text-sm text-slate-500 leading-relaxed">
                        Inspect diesel leaks, monitor live truck delays, or settle driver khata in seconds.
                      </p>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 w-full text-left">
                    {STARTER_CARDS.map((card) => {
                      const CardIcon = card.icon;
                      return (
                        <button
                          key={card.id}
                          type="button"
                          onClick={() => handleSend(card.prompt)}
                          className="group flex items-start gap-3 p-4 rounded-2xl border border-slate-200 bg-white hover:border-[#16A34A]/50 hover:bg-emerald-50/30 hover:shadow-sm transition-all text-left cursor-pointer"
                        >
                          <div className={cn('p-2 rounded-xl border flex-shrink-0', card.accent)}>
                            <CardIcon className="w-4 h-4" />
                          </div>
                          <div className="min-w-0 space-y-0.5">
                            <p className="text-sm font-semibold text-slate-900 group-hover:text-[#15803D] transition-colors">
                              {card.title}
                            </p>
                            <p className="text-xs text-slate-500 leading-snug">{card.subtitle}</p>
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </div>
              ) : (
                <>
                  {messages.map((msg) => (
                    <ChatMessageBubble
                      key={msg.id}
                      message={msg}
                      streamStatus={streamStatus}
                      isTyping={isTyping}
                      onAction={(promptText) => handleSend(promptText)}
                      onRetry={(targetMsg) => retryMessage(targetMsg, activeContext)}
                      onSelectCitation={setSelectedCitation}
                      onOpenTrip={(tripId) => navigate(`/dashboard/trips/${tripId}`)}
                    />
                  ))}

                  <AnimatePresence>
                    {(isTyping || isUploadingReceipt) &&
                      !messages[messages.length - 1]?.isStreaming && (
                        <TypingIndicator status={streamStatus} />
                      )}
                  </AnimatePresence>
                </>
              )}
              <div ref={messagesEndRef} />
            </div>
          </div>

          {/* Floating Scroll-to-Bottom Button */}
          {showScrollBottom && !isEmpty && (
            <button
              type="button"
              onClick={scrollToBottom}
              aria-label="Scroll to bottom"
              className="absolute bottom-4 right-6 z-20 p-2 rounded-full bg-white border border-slate-200 shadow-md text-slate-600 hover:text-[#16A34A] hover:border-[#16A34A]/40 transition-colors cursor-pointer"
            >
              <ArrowDown className="w-4 h-4" />
            </button>
          )}
        </div>

        {/* ═══════════ STICKY BOTTOM COMPOSER ═══════════ */}
        <div className="flex-shrink-0 border-t border-slate-200 bg-white px-4 sm:px-6 py-3">
          <div className="max-w-3xl mx-auto space-y-2">
            {/* Removable Context Chip + Attachment Preview Chip */}
            {(contextChipLabel || pendingAttachment) && (
              <div className="flex flex-wrap items-center gap-2">
                {contextChipLabel && (
                  <div
                    data-testid="copilot-context-chip"
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-emerald-50 border border-emerald-200 text-xs font-medium text-emerald-800"
                  >
                    <Sparkles className="w-3 h-3 text-[#16A34A]" />
                    <span>{contextChipLabel}</span>
                    <button
                      type="button"
                      onClick={() => setContextDismissed(true)}
                      aria-label="Remove attached context"
                      className="ml-0.5 p-0.5 rounded-full hover:bg-emerald-100 text-emerald-700 cursor-pointer"
                    >
                      <X className="w-3 h-3" />
                    </button>
                  </div>
                )}

                {pendingAttachment && (
                  <div
                    data-testid="copilot-attachment-chip"
                    className="inline-flex items-center gap-2 pl-2 pr-2.5 py-1 rounded-full bg-slate-100 border border-slate-200 text-xs font-medium text-slate-700"
                  >
                    {pendingAttachment.previewUrl ? (
                      <img
                        src={pendingAttachment.previewUrl}
                        alt={pendingAttachment.name}
                        className="w-4 h-4 rounded object-cover"
                      />
                    ) : (
                      <Paperclip className="w-3 h-3 text-slate-500" />
                    )}
                    <span className="max-w-[180px] truncate">{pendingAttachment.name}</span>
                    <button
                      type="button"
                      onClick={clearPendingAttachment}
                      aria-label="Remove attachment"
                      className="p-0.5 rounded-full hover:bg-slate-200 text-slate-500 cursor-pointer"
                    >
                      <X className="w-3 h-3" />
                    </button>
                  </div>
                )}
              </div>
            )}

            {/* Voice Status Banner */}
            {(isRecording || isTranscribing || voiceError) && (
              <div className="flex items-center justify-between px-3 py-1.5 rounded-xl border border-slate-200 bg-slate-50 text-xs">
                {isRecording ? (
                  <div className="flex items-center gap-2 text-red-600 font-medium">
                    <span className="w-2 h-2 rounded-full bg-red-500 animate-pulse" />
                    <span>
                      Recording... {String(Math.floor(elapsedSec / 60)).padStart(2, '0')}:
                      {String(elapsedSec % 60).padStart(2, '0')}
                    </span>
                  </div>
                ) : isTranscribing ? (
                  <div className="flex items-center gap-2 text-slate-600">
                    <Loader2 className="w-3.5 h-3.5 animate-spin text-[#16A34A]" />
                    <span>Transcribing voice command...</span>
                  </div>
                ) : (
                  <span className="text-red-600">{voiceError}</span>
                )}
                {voiceError && (
                  <button
                    type="button"
                    onClick={clearVoiceError}
                    className="text-slate-400 hover:text-slate-600 cursor-pointer"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                )}
              </div>
            )}

            {/* Main Composer Box */}
            <div className="relative rounded-2xl border border-slate-200 bg-white focus-within:border-[#16A34A] focus-within:ring-2 focus-within:ring-[#16A34A]/15 transition-all shadow-2xs px-3 pt-2.5 pb-2">
              <textarea
                ref={inputRef}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={handleKeyDown}
                rows={1}
                placeholder="Ask where trucks are, schedule a trip, or analyze fuel..."
                className="w-full bg-transparent border-none outline-none resize-none text-sm text-slate-900 placeholder:text-slate-400 max-h-[160px] leading-relaxed px-1"
              />

              {/* Bottom Composer Toolbar */}
              <div className="flex items-center justify-between gap-2 pt-2 mt-1 border-t border-slate-100">
                <div className="flex items-center gap-1">
                  {/* Attachment */}
                  <input
                    ref={receiptInputRef}
                    type="file"
                    accept="image/*,.pdf"
                    onChange={handleReceiptSelect}
                    className="hidden"
                  />
                  <button
                    type="button"
                    onClick={() => receiptInputRef.current?.click()}
                    disabled={isUploadingReceipt}
                    aria-label="Attach fuel receipt"
                    title="Attach fuel receipt image for extraction"
                    className="p-2 rounded-xl text-slate-500 hover:text-slate-800 hover:bg-slate-100 disabled:opacity-50 transition-colors cursor-pointer"
                  >
                    <Paperclip className="w-4 h-4" />
                  </button>

                  {/* Quick Prompt Menu (Lightning Icon) */}
                  <div ref={quickMenuRef} className="relative">
                    <button
                      type="button"
                      onClick={() => setQuickPromptsOpen((prev) => !prev)}
                      aria-label="Quick prompts"
                      title="Quick Fleet Ops prompts"
                      className={cn(
                        'p-2 rounded-xl transition-colors cursor-pointer',
                        quickPromptsOpen
                          ? 'bg-[#ECEAE4] text-[#1C1F22]'
                          : 'text-[#525860] hover:text-[#1C1F22] hover:bg-[#F5F4F0]'
                      )}
                    >
                      <Zap className="w-4 h-4" />
                    </button>

                    {quickPromptsOpen && (
                      <div
                        data-testid="quick-prompts-menu"
                        className="absolute bottom-11 left-0 z-30 w-64 rounded-2xl border border-slate-200 bg-white shadow-lg p-1.5 space-y-0.5"
                      >
                        <div className="px-2.5 py-1 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                          Quick Fleet Prompts
                        </div>
                        {QUICK_PROMPTS.map((qp) => (
                          <button
                            key={qp.label}
                            type="button"
                            onClick={() => {
                              setQuickPromptsOpen(false);
                              handleSend(qp.prompt);
                            }}
                            className="w-full text-left px-2.5 py-2 rounded-xl text-xs text-slate-700 hover:bg-emerald-50 hover:text-[#15803D] transition-colors cursor-pointer"
                          >
                            {qp.label}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Voice Record Button */}
                  <button
                    type="button"
                    onClick={handleToggleVoice}
                    disabled={isTranscribing}
                    aria-label={isRecording ? 'Stop recording' : 'Record voice command'}
                    title={isRecording ? 'Stop recording' : 'Voice command'}
                    className={cn(
                      'p-2 rounded-xl transition-colors cursor-pointer',
                      isRecording
                        ? 'bg-red-50 text-red-600 hover:bg-red-100'
                        : 'text-slate-500 hover:text-slate-800 hover:bg-slate-100'
                    )}
                  >
                    {isRecording ? <Square className="w-4 h-4" /> : <Mic className="w-4 h-4" />}
                  </button>

                  {/* Auto-send Voice Toggle */}
                  <button
                    type="button"
                    onClick={() => setAutoSendVoice((prev) => !prev)}
                    aria-label={`Auto-send voice: ${autoSendVoice ? 'On' : 'Off'}`}
                    title={`Auto-send voice transcripts: ${autoSendVoice ? 'On' : 'Off'}`}
                    className={cn(
                      'px-2 py-1 rounded-lg text-[11px] font-medium border transition-colors cursor-pointer',
                      autoSendVoice
                        ? 'bg-emerald-50 border-emerald-200 text-[#16A34A]'
                        : 'bg-slate-50 border-slate-200 text-slate-500 hover:text-slate-700'
                    )}
                  >
                    Auto-send: {autoSendVoice ? 'On' : 'Off'}
                  </button>
                </div>

                <div className="flex items-center gap-2">
                  <span className="hidden sm:inline text-[10px] text-slate-400">
                    Enter to send · Shift+Enter newline
                  </span>
                  {isTyping ? (
                    <button
                      type="button"
                      onClick={stopStreaming}
                      aria-label="Stop generating"
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-red-600 hover:bg-red-700 text-white text-xs font-semibold shadow-xs transition-colors cursor-pointer"
                    >
                      <Square className="w-3.5 h-3.5" />
                      <span>Stop</span>
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={() => handleSend()}
                      disabled={!input.trim() && !pendingAttachment}
                      aria-label="Send message"
                      className="inline-flex items-center justify-center p-2 rounded-[8px] bg-[#1C1F22] hover:bg-[#2C3137] disabled:bg-[#ECEAE4] disabled:text-[#8C929B] text-[#F5F4F0] transition-colors cursor-pointer shadow-xs"
                    >
                      <Send className="w-4 h-4" />
                    </button>
                  )}
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* ═══════════ DELETE CONVERSATION CONFIRMATION MODAL ═══════════ */}
      {convToDelete && (
        <div
          className="fixed inset-0 z-50 bg-black/40 backdrop-blur-[1px] flex items-center justify-center p-4"
          onClick={() => setConvToDelete(null)}
        >
          <div
            className="w-full max-w-sm rounded-2xl bg-white border border-slate-200 shadow-xl p-5 space-y-4"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="space-y-1">
              <h3 className="text-sm font-semibold text-slate-900">Delete Conversation?</h3>
              <p className="text-xs text-slate-500">
                &ldquo;{convToDelete.title || 'Untitled Conversation'}&rdquo; will be permanently removed.
              </p>
            </div>
            <div className="flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setConvToDelete(null)}
                className="px-3 py-1.5 rounded-xl border border-slate-200 text-xs font-medium text-slate-700 hover:bg-slate-50 cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleDeleteConfirm}
                className="px-3 py-1.5 rounded-xl bg-red-600 hover:bg-red-700 text-white text-xs font-semibold cursor-pointer"
              >
                Delete
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ═══════════ CLEAR ALL CONFIRMATION MODAL ═══════════ */}
      {showClearConfirm && (
        <div
          className="fixed inset-0 z-50 bg-black/40 backdrop-blur-[1px] flex items-center justify-center p-4"
          onClick={() => setShowClearConfirm(false)}
        >
          <div
            className="w-full max-w-sm rounded-2xl bg-white border border-slate-200 shadow-xl p-5 space-y-4"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="space-y-1">
              <h3 className="text-sm font-semibold text-slate-900">Clear All Conversations?</h3>
              <p className="text-xs text-slate-500">
                All past AI Co-Pilot threads will be permanently cleared.
              </p>
            </div>
            <div className="flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowClearConfirm(false)}
                className="px-3 py-1.5 rounded-xl border border-slate-200 text-xs font-medium text-slate-700 hover:bg-slate-50 cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleClearAllConfirm}
                className="px-3 py-1.5 rounded-xl bg-red-600 hover:bg-red-700 text-white text-xs font-semibold cursor-pointer"
              >
                Clear All
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ═══════════ EVENT EVIDENCE DRAWER ═══════════ */}
      {selectedCitation && (
        <EventEvidenceDrawer
          citation={selectedCitation}
          onClose={() => setSelectedCitation(null)}
        />
      )}
    </div>
  );
}
