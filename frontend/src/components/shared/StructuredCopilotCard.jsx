import React, { useMemo, useState } from 'react';
import { ChevronDown, ChevronUp, MapPin, Navigation, Truck, User } from 'lucide-react';
import { cn } from '@/utils/cn';
import MarkdownMessage from '@/components/shared/MarkdownMessage';
import CopilotActionButtons, { mergeActionsWithWhatsappDrafts } from '@/components/shared/CopilotActionButtons';

function normalizeStatusStyle(rawStatus) {
  const s = String(rawStatus || '').trim().toUpperCase();
  if (!s) return null;
  if (['CRITICAL', 'DELAYED', 'OVERDUE', 'MAINTENANCE', 'VERY_STALE', 'EXPIRED'].includes(s)) {
    return { label: s.replace(/_/g, ' '), cls: 'bg-rose-50 text-rose-700 border-rose-200' };
  }
  if (['HIGH', 'STALE', 'IN_PROGRESS', 'PAUSED', 'PENDING', 'DUE_SOON'].includes(s)) {
    return { label: s.replace(/_/g, ' '), cls: 'bg-amber-50 text-amber-700 border-amber-200' };
  }
  if (['ACTIVE', 'FRESH', 'AVAILABLE', 'VERIFIED', 'COMPLETED', 'RELIABLE', 'VALID'].includes(s)) {
    return { label: s.replace(/_/g, ' '), cls: 'bg-emerald-50 text-emerald-700 border-emerald-200' };
  }
  return { label: s.replace(/_/g, ' '), cls: 'bg-slate-100 text-slate-700 border-slate-200' };
}

/**
 * Derive top entity metadata from Copilot message metadata when available.
 */
export function resolveCardEntity(metadata = {}) {
  const es = metadata.entity_summary || {};
  const loc = Array.isArray(metadata.locations) && metadata.locations.length === 1 ? metadata.locations[0] : null;
  const drv = Array.isArray(metadata.drivers) && metadata.drivers.length === 1 ? metadata.drivers[0] : null;
  const f0 = Array.isArray(metadata.intelligence_findings) ? metadata.intelligence_findings[0] : null;
  const actions = Array.isArray(metadata.actions) ? metadata.actions : [];

  const tripAction = actions.find((a) => a?.type === 'open_trip_modal');
  const waAction = actions.find((a) => a?.type === 'draft_whatsapp');

  const tripBusinessId =
    es.trip_business_id ||
    tripAction?.trip_business_id ||
    waAction?.trip_business_id ||
    drv?.active_trip?.business_id ||
    (String(f0?.entity_type || '').toUpperCase() === 'TRIP'
      ? String(f0?.entity_name || '').split(' ')[0]
      : null) ||
    null;

  const vehicleReg =
    es.vehicle_reg ||
    loc?.registration_number ||
    waAction?.vehicle_reg ||
    tripAction?.vehicle_reg ||
    (String(f0?.entity_type || '').toUpperCase() === 'VEHICLE'
      ? String(f0?.entity_name || '').split(' ')[0]
      : null) ||
    null;

  const driverName =
    es.driver_name ||
    loc?.assigned_driver ||
    drv?.name ||
    waAction?.recipient_name ||
    null;

  let route =
    es.route ||
    drv?.active_trip?.route ||
    null;
  if (!route && f0?.entity_name && /\((.+?)\s*(?:->|→|to)\s*(.+?)\)/.test(f0.entity_name)) {
    const m = f0.entity_name.match(/\((.+?)\s*(?:->|→|to)\s*(.+?)\)/);
    if (m) route = `${m[1].trim()} → ${m[2].trim()}`;
  }
  if (typeof route === 'string' && route.includes('->')) {
    route = route.replace(/\s*->\s*/g, ' → ');
  }

  const status =
    es.status ||
    loc?.freshness ||
    (drv ? (drv.is_available ? 'AVAILABLE' : drv.availability_status) : null) ||
    f0?.severity ||
    null;

  if (!tripBusinessId && !vehicleReg && !driverName && !route) {
    return null;
  }

  return {
    tripBusinessId,
    vehicleReg,
    driverName,
    route,
    statusStyle: normalizeStatusStyle(status),
  };
}

/**
 * Split assistant markdown prose into 1 bold verdict line + max 3 compact evidence bullets.
 */
export function splitVerdictAndBullets(rawText) {
  const cleaned = String(rawText || '').trim();
  if (!cleaned) {
    return { verdict: '', bullets: [], hasOverflow: false };
  }

  const lines = cleaned
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean);

  const bulletLines = [];
  const proseLines = [];
  for (const line of lines) {
    if (/^(?:[-*•]|\d+\.)\s+/.test(line)) {
      bulletLines.push(line.replace(/^(?:[-*•]|\d+\.)\s+/, '').trim());
    } else if (!/^#{1,3}\s*$/.test(line)) {
      proseLines.push(line.replace(/^#{1,3}\s+/, '').trim());
    }
  }

  let verdict = '';
  let bullets = [];
  let hasOverflow = false;

  if (proseLines.length > 0) {
    // Split first paragraph by sentence boundary if single block holds verdict + details
    const firstPara = proseLines[0];
    const sentences = firstPara
      .split(/(?<=[.!?])\s+(?=[A-Z0-9[*"'])/)
      .map((s) => s.trim())
      .filter(Boolean);
    verdict = sentences[0] || firstPara;
    const remainderSentences = [...sentences.slice(1), ...proseLines.slice(1)];
    const combinedEvidence = bulletLines.length > 0 ? bulletLines : remainderSentences;
    bullets = combinedEvidence.slice(0, 3);
    hasOverflow = combinedEvidence.length > 3 || (bulletLines.length > 0 && proseLines.length > 1);
  } else {
    verdict = bulletLines[0] || '';
    bullets = bulletLines.slice(1, 4);
    hasOverflow = bulletLines.length > 4;
  }

  return { verdict, bullets, hasOverflow };
}

export default function StructuredCopilotCard({
  content,
  metadata = {},
  citationsByRef = {},
  onSelectCitation,
  onOpenTrip,
  compact = false,
}) {
  const [expandedFull, setExpandedFull] = useState(false);

  const entity = useMemo(() => resolveCardEntity(metadata), [metadata]);
  const { verdict, bullets, hasOverflow } = useMemo(() => splitVerdictAndBullets(content), [content]);
  const whatsappDrafts = Array.isArray(metadata?.whatsapp_drafts) ? metadata.whatsapp_drafts : [];
  const actions = useMemo(() => {
    const merged = mergeActionsWithWhatsappDrafts(metadata?.actions, whatsappDrafts);
    if (merged.length <= 3) return merged;
    const primary = merged.filter((a) => a.type === 'draft_whatsapp' || a.type === 'open_trip_modal').slice(0, 3);
    return primary.length > 0 ? primary : merged.slice(0, 3);
  }, [metadata?.actions, whatsappDrafts]);

  if (!entity) return null;

  return (
    <div
      data-testid="structured-copilot-card"
      className={cn(
        'rounded-xl border border-border/80 bg-white shadow-xs overflow-hidden space-y-2.5',
        compact ? 'p-3' : 'p-3.5'
      )}
    >
      {/* Top Entity Strip */}
      <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-border/60">
        <div className="flex flex-wrap items-center gap-1.5 min-w-0">
          {entity.tripBusinessId && (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-brand-50 border border-brand-200 text-brand-800 font-mono text-[11px] font-bold">
              <Navigation className="w-3 h-3 text-brand-600" />
              {entity.tripBusinessId}
            </span>
          )}
          {entity.vehicleReg && (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-surface-secondary border border-border/70 text-content font-mono text-[11px] font-semibold">
              <Truck className="w-3 h-3 text-brand-600" />
              {entity.vehicleReg}
            </span>
          )}
          {entity.route && (
            <span className="inline-flex items-center gap-1 text-xs font-medium text-content-secondary">
              <MapPin className="w-3 h-3 text-content-muted flex-shrink-0" />
              <span className="truncate">{entity.route}</span>
            </span>
          )}
          {entity.driverName && (
            <span className="inline-flex items-center gap-1 text-xs text-content-secondary">
              <User className="w-3 h-3 text-content-muted flex-shrink-0" />
              <span>{entity.driverName}</span>
            </span>
          )}
        </div>

        {entity.statusStyle && (
          <span
            className={cn(
              'text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-full border flex-shrink-0',
              entity.statusStyle.cls
            )}
          >
            {entity.statusStyle.label}
          </span>
        )}
      </div>

      {/* Verdict & Evidence */}
      {!expandedFull ? (
        <div className="space-y-2">
          {verdict && (
            <div className="text-[13px] font-semibold text-content leading-snug">
              <MarkdownMessage
                content={verdict}
                suppressTables
                citationsByRef={citationsByRef}
                onSelectCitation={onSelectCitation}
                className="text-[13px] font-semibold text-content leading-snug"
              />
            </div>
          )}

          {bullets.length > 0 && (
            <ul className="space-y-1.5 pl-1">
              {bullets.map((b, idx) => (
                <li key={idx} className="flex items-start gap-2 text-xs text-content-secondary">
                  <span className="w-1.5 h-1.5 rounded-full bg-brand-500 mt-1.5 flex-shrink-0" />
                  <div className="flex-1 min-w-0">
                    <MarkdownMessage
                      content={b}
                      suppressTables
                      citationsByRef={citationsByRef}
                      onSelectCitation={onSelectCitation}
                      className="text-xs text-content-secondary leading-relaxed"
                    />
                  </div>
                </li>
              ))}
            </ul>
          )}

          {hasOverflow && (
            <button
              type="button"
              onClick={() => setExpandedFull(true)}
              className="inline-flex items-center gap-1 text-[11px] font-medium text-brand-700 hover:text-brand-800 cursor-pointer"
            >
              <span>Show full note</span>
              <ChevronDown className="w-3 h-3" />
            </button>
          )}
        </div>
      ) : (
        <div className="space-y-2">
          <MarkdownMessage
            content={content}
            suppressTables
            citationsByRef={citationsByRef}
            onSelectCitation={onSelectCitation}
          />
          <button
            type="button"
            onClick={() => setExpandedFull(false)}
            className="inline-flex items-center gap-1 text-[11px] font-medium text-brand-700 hover:text-brand-800 cursor-pointer"
          >
            <span>Show compact view</span>
            <ChevronUp className="w-3 h-3" />
          </button>
        </div>
      )}

      {/* Bottom Action Strip */}
      {(actions.length > 0 || whatsappDrafts.length > 0) && (
        <div className="pt-1.5 border-t border-border/50">
          <CopilotActionButtons
            actions={actions}
            whatsappDrafts={whatsappDrafts}
            onOpenTrip={onOpenTrip}
          />
        </div>
      )}
    </div>
  );
}
