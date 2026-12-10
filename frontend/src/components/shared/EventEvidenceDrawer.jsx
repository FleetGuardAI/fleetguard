import React, { useEffect, useState } from 'react';
import {
  X, Copy, Check, Clock, ShieldCheck, Database, FileText,
  ChevronDown, ChevronRight, AlertTriangle, CheckCircle2, AlertCircle
} from 'lucide-react';
import api from '@/api/client';
import { cn } from '@/utils/cn';

const eventCache = new Map();

export function clearEventEvidenceCache() {
  eventCache.clear();
}

const STATUS_BADGE_CLASSES = {
  VERIFIED: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  PENDING: 'bg-amber-50 text-amber-700 border-amber-200',
  DISPUTED: 'bg-rose-50 text-rose-700 border-rose-200',
  REJECTED: 'bg-slate-100 text-slate-600 border-slate-200',
};

function formatDateTime(value) {
  if (!value) return 'N/A';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return String(value);
  return d.toLocaleString();
}

function formatPayloadValue(val) {
  if (val === null || val === undefined) return '—';
  if (typeof val === 'object') return JSON.stringify(val);
  return String(val);
}

/**
 * EventEvidenceDrawer
 * Lazy-loading slide-over drawer displaying an immutable OperationalEvent record
 * and its attached Evidence records.
 */
export default function EventEvidenceDrawer({ citation, onClose }) {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [eventData, setEventData] = useState(null);
  const [evidenceList, setEvidenceList] = useState([]);
  const [showRawJson, setShowRawJson] = useState(false);
  const [copied, setCopied] = useState(false);

  const eventId = citation?.event_id;

  // Escape key handler
  useEffect(() => {
    if (!citation) return undefined;
    const handleKeyDown = (e) => {
      if (e.key === 'Escape') {
        onClose?.();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [citation, onClose]);

  // Lazy fetch with Map cache and cancellation guard
  useEffect(() => {
    if (!eventId) {
      setEventData(null);
      setEvidenceList([]);
      setError(null);
      setLoading(false);
      return undefined;
    }

    setShowRawJson(false);
    setCopied(false);

    const cached = eventCache.get(eventId);
    if (cached) {
      setEventData(cached.event);
      setEvidenceList(cached.evidence);
      setError(null);
      setLoading(false);
      return undefined;
    }

    let active = true;
    setLoading(true);
    setError(null);
    setEventData(null);
    setEvidenceList([]);

    (async () => {
      try {
        const [ev, evd] = await Promise.all([
          api.events.get(eventId),
          api.events.getEvidence(eventId).catch(() => []),
        ]);
        if (!active) return;
        const normalizedEvidence = Array.isArray(evd) ? evd : [];
        eventCache.set(eventId, { event: ev, evidence: normalizedEvidence });
        setEventData(ev);
        setEvidenceList(normalizedEvidence);
      } catch (err) {
        if (!active) return;
        const status = err?.status;
        if (status === 403) {
          setError('You do not have permission to inspect this operational event.');
        } else if (status === 404) {
          setError('Operational event not found or outside your fleet scope.');
        } else {
          setError(err?.message || 'Failed to load operational event details.');
        }
      } finally {
        if (active) setLoading(false);
      }
    })();

    return () => {
      active = false;
    };
  }, [eventId]);

  if (!citation) return null;

  const handleCopyId = async () => {
    const targetId = eventData?.id || eventId;
    if (!targetId) return;
    try {
      await navigator.clipboard?.writeText(String(targetId));
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // Clipboard API may be unavailable in test/insecure contexts
    }
  };

  const displayType = eventData?.event_type || citation.event_type || 'OPERATIONAL_EVENT';
  const displayStatus = (eventData?.verification_status || citation.verification_status || 'PENDING').toUpperCase();
  const badgeClass = STATUS_BADGE_CLASSES[displayStatus] || STATUS_BADGE_CLASSES.PENDING;
  const payloadEntries =
    eventData?.payload && typeof eventData.payload === 'object'
      ? Object.entries(eventData.payload)
      : [];

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-black/40 backdrop-blur-xs"
      role="dialog"
      aria-modal="true"
      aria-label="Operational Event Evidence"
      data-testid="event-evidence-backdrop"
      onClick={() => onClose?.()}
    >
      <aside
        className="w-full max-w-md h-full bg-white border-l border-border shadow-2xl flex flex-col overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* 1. Header */}
        <div className="px-5 py-4 border-b border-border/60 flex items-start justify-between gap-3 bg-surface/60">
          <div className="space-y-1.5 min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              {citation.ref && (
                <span className="text-[11px] font-mono font-bold px-2 py-0.5 rounded bg-brand-50 text-brand-700 border border-brand-200">
                  {citation.ref}
                </span>
              )}
              <span className={cn('text-[10px] font-bold px-2 py-0.5 rounded-full border uppercase', badgeClass)}>
                {displayStatus}
              </span>
            </div>
            <h2 className="text-sm font-bold text-content truncate">{displayType}</h2>
            <div className="flex items-center gap-1.5 text-[11px] text-content-secondary">
              <span className="font-mono truncate">{eventData?.id || eventId}</span>
              <button
                type="button"
                onClick={handleCopyId}
                title="Copy event ID"
                className="p-1 rounded hover:bg-surface-secondary text-content-muted hover:text-content cursor-pointer"
              >
                {copied ? <Check className="w-3 h-3 text-emerald-600" /> : <Copy className="w-3 h-3" />}
              </button>
            </div>
          </div>
          <button
            type="button"
            onClick={() => onClose?.()}
            aria-label="Close evidence drawer"
            className="p-1.5 rounded-lg text-content-secondary hover:bg-surface-secondary hover:text-content cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto fg-scrollbar p-5 space-y-5">
          {loading ? (
            <div className="space-y-4 animate-pulse" data-testid="event-evidence-loading">
              <div className="h-16 rounded-xl bg-surface-secondary" />
              <div className="h-24 rounded-xl bg-surface-secondary" />
              <div className="h-32 rounded-xl bg-surface-secondary" />
            </div>
          ) : error ? (
            <div
              className="p-4 rounded-xl border border-rose-200 bg-rose-50/70 text-rose-800 space-y-1.5"
              role="alert"
            >
              <div className="flex items-center gap-2 text-xs font-semibold">
                <AlertTriangle className="w-4 h-4 text-rose-600 flex-shrink-0" />
                <span>Unable to Load Event</span>
              </div>
              <p className="text-xs text-rose-700">{error}</p>
            </div>
          ) : eventData ? (
            <>
              {/* 2. Timeline */}
              <section className="space-y-2">
                <h3 className="text-[11px] font-semibold uppercase tracking-wider text-content-muted flex items-center gap-1.5">
                  <Clock className="w-3.5 h-3.5" /> Timeline
                </h3>
                <div className="grid grid-cols-2 gap-2.5 p-3 rounded-xl border border-border/70 bg-surface/40 text-xs">
                  <div>
                    <span className="text-[10px] text-content-muted uppercase block">Occurred At</span>
                    <span className="font-medium text-content">{formatDateTime(eventData.occurred_at)}</span>
                  </div>
                  <div>
                    <span className="text-[10px] text-content-muted uppercase block">Recorded At</span>
                    <span className="font-medium text-content">{formatDateTime(eventData.recorded_at)}</span>
                  </div>
                </div>
              </section>

              {/* 3. Provenance */}
              <section className="space-y-2">
                <h3 className="text-[11px] font-semibold uppercase tracking-wider text-content-muted flex items-center gap-1.5">
                  <ShieldCheck className="w-3.5 h-3.5" /> Provenance
                </h3>
                <div className="grid grid-cols-2 gap-2.5 p-3 rounded-xl border border-border/70 bg-surface/40 text-xs">
                  <div>
                    <span className="text-[10px] text-content-muted uppercase block">Entity</span>
                    <span className="font-mono font-medium text-content">
                      {eventData.entity_type} / {eventData.entity_id}
                    </span>
                  </div>
                  <div>
                    <span className="text-[10px] text-content-muted uppercase block">Capture Method</span>
                    <span className="font-medium text-content">{eventData.capture_method || 'N/A'}</span>
                  </div>
                  <div className="col-span-2">
                    <span className="text-[10px] text-content-muted uppercase block">Created By</span>
                    <span className="font-mono text-content-secondary">{eventData.created_by || 'System'}</span>
                  </div>
                </div>
              </section>

              {/* 4. Payload */}
              <section className="space-y-2">
                <div className="flex items-center justify-between">
                  <h3 className="text-[11px] font-semibold uppercase tracking-wider text-content-muted flex items-center gap-1.5">
                    <Database className="w-3.5 h-3.5" /> Payload
                  </h3>
                  {eventData.payload && (
                    <button
                      type="button"
                      onClick={() => setShowRawJson((v) => !v)}
                      className="text-[11px] text-brand-600 hover:text-brand-700 font-medium flex items-center gap-1 cursor-pointer"
                    >
                      {showRawJson ? <ChevronDown className="w-3 h-3" /> : <ChevronRight className="w-3 h-3" />}
                      <span>{showRawJson ? 'Hide raw JSON' : 'Show raw JSON'}</span>
                    </button>
                  )}
                </div>

                {payloadEntries.length > 0 ? (
                  <div className="grid grid-cols-2 gap-2 p-3 rounded-xl border border-border/70 bg-surface/40 text-xs">
                    {payloadEntries.map(([key, val]) => (
                      <div key={key} className="min-w-0">
                        <span className="text-[10px] text-content-muted uppercase block truncate">{key}</span>
                        <span className="font-mono text-content break-all">{formatPayloadValue(val)}</span>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="text-xs text-content-muted italic">No payload data recorded.</p>
                )}

                {showRawJson && eventData.payload && (
                  <pre className="p-3 rounded-xl bg-surface-secondary/80 border border-border overflow-x-auto text-[11px] font-mono text-content">
                    {JSON.stringify(eventData.payload, null, 2)}
                  </pre>
                )}
              </section>

              {/* 5. Attached Proof */}
              <section className="space-y-2">
                <h3 className="text-[11px] font-semibold uppercase tracking-wider text-content-muted flex items-center gap-1.5">
                  <FileText className="w-3.5 h-3.5" /> Attached Proof
                </h3>
                {evidenceList.length > 0 ? (
                  <div className="space-y-2">
                    {evidenceList.map((evd) => {
                      const evdStatus = (evd.status || 'PENDING').toUpperCase();
                      return (
                        <div
                          key={evd.id}
                          className="p-3 rounded-xl border border-border/70 bg-surface/40 space-y-1 text-xs"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-semibold text-content flex items-center gap-1.5">
                              {evdStatus === 'COMPLETED' ? (
                                <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500" />
                              ) : (
                                <AlertCircle className="w-3.5 h-3.5 text-amber-500" />
                              )}
                              {evd.evidence_type}
                            </span>
                            <span className="text-[10px] font-mono text-content-muted">{evdStatus}</span>
                          </div>
                          <p className="text-content-secondary">{evd.summary}</p>
                          {evd.details && (
                            <p className="text-[11px] text-content-muted">{evd.details}</p>
                          )}
                          <div className="text-[10px] text-content-muted flex items-center justify-between pt-1">
                            <span>Source: {evd.source}</span>
                            <span>{formatDateTime(evd.created_at)}</span>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <p className="text-xs text-content-muted italic">No attached evidence records for this event.</p>
                )}
              </section>
            </>
          ) : null}
        </div>
      </aside>
    </div>
  );
}
