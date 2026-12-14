import React, { useEffect, useMemo, useState } from 'react';
import {
  Check,
  CheckCircle2,
  Clock,
  Copy,
  ExternalLink,
  MessageSquare,
  Route,
  Send,
  X,
} from 'lucide-react';
import api from '@/api/client';
import { cn } from '@/utils/cn';

const SUPPORTED_ACTION_TYPES = ['draft_whatsapp', 'open_trip_modal', 'snooze_exception'];

export function getActionKey(act, idx) {
  return `${act.type}:${act.finding_key || act.trip_id || act.trip_business_id || act.recipient_name || idx}`;
}

/**
 * Merge metadata.actions with metadata.whatsapp_drafts cleanly without duplicates.
 */
export function mergeActionsWithWhatsappDrafts(actions = [], whatsappDrafts = []) {
  const merged = [];
  const seen = new Set();

  const addItem = (item) => {
    if (!item || typeof item !== 'object') return;
    const type = SUPPORTED_ACTION_TYPES.includes(item.type) ? item.type : (item.message_text ? 'draft_whatsapp' : null);
    if (!type) return;
    const normalized = type === item.type ? item : { ...item, type };
    const dedupeId = String(
      normalized.finding_key ||
        normalized.trip_id ||
        normalized.trip_business_id ||
        normalized.vehicle_reg ||
        normalized.recipient_name ||
        normalized.label ||
        ''
    ).toLowerCase();
    const msgSig = type === 'draft_whatsapp' ? String(normalized.message_text || '').trim().toLowerCase() : '';
    const key = `${type}:${dedupeId}:${msgSig}`;
    if (seen.has(key)) return;
    seen.add(key);
    merged.push(normalized);
  };

  if (Array.isArray(actions)) {
    actions.forEach(addItem);
  }
  if (Array.isArray(whatsappDrafts)) {
    whatsappDrafts.forEach((draft) => {
      if (!draft || typeof draft !== 'object') return;
      const recipient = draft.recipient_name || 'Driver';
      addItem({
        ...draft,
        type: 'draft_whatsapp',
        label: draft.label || `WhatsApp ${recipient}`,
      });
    });
  }
  return merged;
}

function buildWhatsappUrl(action, text) {
  const rawPhone = String(action?.phone_number || action?.recipient_phone || '').replace(/[^\d]/g, '');
  const encodedText = encodeURIComponent(text || '');
  return rawPhone ? `https://wa.me/${rawPhone}?text=${encodedText}` : `https://wa.me/?text=${encodedText}`;
}

/**
 * Renders structured one-click action buttons emitted in Copilot message metadata:
 *   - draft_whatsapp: opens an editable inline WhatsApp draft card with Send & Copy
 *   - open_trip_modal: navigates to the trip detail route (/dashboard/trips/:id)
 *   - snooze_exception: calls api.copilot.saveFindingResolution (SNOOZED)
 */
export default function CopilotActionButtons({
  actions = [],
  whatsappDrafts = [],
  autoOpenWhatsapp,
  onOpenTrip,
  onSnoozed,
  onSendWhatsapp,
  className = '',
}) {
  const validActions = useMemo(
    () => mergeActionsWithWhatsappDrafts(actions, whatsappDrafts),
    [actions, whatsappDrafts]
  );

  const shouldAutoOpen =
    typeof autoOpenWhatsapp === 'boolean'
      ? autoOpenWhatsapp
      : Array.isArray(whatsappDrafts) && whatsappDrafts.length > 0;

  const firstWhatsappKey = useMemo(() => {
    if (!shouldAutoOpen) return null;
    const idx = validActions.findIndex((a) => a.type === 'draft_whatsapp');
    return idx >= 0 ? getActionKey(validActions[idx], idx) : null;
  }, [shouldAutoOpen, validActions]);

  const [activeWhatsappKey, setActiveWhatsappKey] = useState(firstWhatsappKey);
  const [draftMessages, setDraftMessages] = useState({});
  const [copiedKey, setCopiedKey] = useState(null);
  const [sentKeys, setSentKeys] = useState({});
  const [snoozeState, setSnoozeState] = useState({});

  useEffect(() => {
    if (shouldAutoOpen && firstWhatsappKey && activeWhatsappKey == null) {
      setActiveWhatsappKey(firstWhatsappKey);
    }
  }, [shouldAutoOpen, firstWhatsappKey, activeWhatsappKey]);

  if (validActions.length === 0) return null;

  const handleOpenTrip = (act) => {
    if (typeof onOpenTrip === 'function') {
      onOpenTrip(act);
      return;
    }
    const targetRoute =
      act.route || (act.trip_id ? `/dashboard/trips/${act.trip_id}` : '/dashboard/trips');
    if (typeof window !== 'undefined' && window.location?.assign) {
      window.location.assign(targetRoute);
    }
  };

  const handleSnooze = async (act, key) => {
    if (!act.finding_key) return;
    setSnoozeState((prev) => ({ ...prev, [key]: { status: 'loading', error: null } }));
    const snoozeDays = Number(act.snooze_days) > 0 ? Number(act.snooze_days) : 7;
    try {
      const saved = await api.copilot.saveFindingResolution({
        finding_key: act.finding_key,
        domain: act.domain || 'fuel',
        entity_type: act.entity_type ? String(act.entity_type) : null,
        entity_id: act.entity_id != null ? String(act.entity_id) : null,
        status: 'SNOOZED',
        snooze_days: snoozeDays,
      });
      setSnoozeState((prev) => ({
        ...prev,
        [key]: { status: 'done', snoozeDays, error: null },
      }));
      onSnoozed?.(act, saved);
    } catch (err) {
      setSnoozeState((prev) => ({
        ...prev,
        [key]: {
          status: 'error',
          error: err?.message || 'Could not snooze exception.',
        },
      }));
    }
  };

  const activeWhatsappAction = validActions.find(
    (act, idx) => act.type === 'draft_whatsapp' && getActionKey(act, idx) === activeWhatsappKey
  );
  const activeDraftText =
    activeWhatsappAction != null
      ? draftMessages[activeWhatsappKey] ?? activeWhatsappAction.message_text ?? ''
      : '';

  const handleCopyDraft = async () => {
    if (!activeDraftText) return;
    try {
      if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(activeDraftText);
      }
      setCopiedKey(activeWhatsappKey);
      setTimeout(() => setCopiedKey(null), 2000);
    } catch {
      // Ignore clipboard failures cleanly
    }
  };

  const handleSendClick = () => {
    if (!activeWhatsappAction || !activeWhatsappKey) return;
    setSentKeys((prev) => ({ ...prev, [activeWhatsappKey]: true }));
    onSendWhatsapp?.(activeWhatsappAction, activeDraftText);
  };

  const waUrl = activeWhatsappAction ? buildWhatsappUrl(activeWhatsappAction, activeDraftText) : '#';
  const isSent = Boolean(activeWhatsappKey && sentKeys[activeWhatsappKey]);

  return (
    <div className={cn('space-y-2 pt-1.5', className)} data-testid="copilot-action-buttons">
      <div className="flex flex-wrap items-center gap-1.5">
        {validActions.map((act, idx) => {
          const key = getActionKey(act, idx);

          if (act.type === 'draft_whatsapp') {
            const isOpen = activeWhatsappKey === key;
            return (
              <button
                key={key}
                type="button"
                onClick={() => setActiveWhatsappKey(isOpen ? null : key)}
                className={cn(
                  'inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border text-[11px] font-medium transition-colors cursor-pointer',
                  isOpen
                    ? 'bg-emerald-600 text-white border-emerald-600 shadow-xs'
                    : 'bg-emerald-50/80 hover:bg-emerald-100 text-emerald-800 border-emerald-200'
                )}
              >
                <MessageSquare className="w-3.5 h-3.5 flex-shrink-0" />
                <span>{act.label || `WhatsApp ${act.recipient_name || 'Driver'}`}</span>
              </button>
            );
          }

          if (act.type === 'open_trip_modal') {
            return (
              <button
                key={key}
                type="button"
                onClick={() => handleOpenTrip(act)}
                className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-brand-200 bg-brand-50/70 hover:bg-brand-100 text-brand-800 text-[11px] font-medium transition-colors cursor-pointer"
              >
                <Route className="w-3.5 h-3.5 flex-shrink-0" />
                <span>
                  {act.label || (act.trip_business_id ? `Open ${act.trip_business_id}` : 'Open Trip')}
                </span>
                <ExternalLink className="w-3 h-3 opacity-70" />
              </button>
            );
          }

          if (act.type === 'snooze_exception') {
            const state = snoozeState[key];
            const isDone = state?.status === 'done';
            const isLoading = state?.status === 'loading';
            return (
              <button
                key={key}
                type="button"
                disabled={isDone || isLoading}
                onClick={() => handleSnooze(act, key)}
                className={cn(
                  'inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border text-[11px] font-medium transition-colors',
                  isDone
                    ? 'bg-emerald-50 border-emerald-200 text-emerald-700 cursor-default'
                    : 'bg-amber-50/80 hover:bg-amber-100 text-amber-800 border-amber-200 cursor-pointer disabled:opacity-60'
                )}
              >
                {isDone ? (
                  <CheckCircle2 className="w-3.5 h-3.5 flex-shrink-0" />
                ) : (
                  <Clock className="w-3.5 h-3.5 flex-shrink-0" />
                )}
                <span>
                  {isDone
                    ? `Snoozed ${state.snoozeDays}d`
                    : isLoading
                    ? 'Snoozing...'
                    : act.label || `Snooze ${act.snooze_days || 7}d`}
                </span>
              </button>
            );
          }

          return null;
        })}
      </div>

      {/* Snooze error banner if any */}
      {Object.values(snoozeState).some((s) => s?.status === 'error' && s.error) && (
        <p className="text-[11px] text-rose-600">
          {Object.values(snoozeState).find((s) => s?.status === 'error')?.error}
        </p>
      )}

      {/* Inline editable WhatsApp Draft Preview */}
      {activeWhatsappAction && (
        <div
          role="region"
          aria-label="WhatsApp message draft"
          className="rounded-xl border border-emerald-200 bg-white/95 p-3 shadow-xs space-y-2"
        >
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 flex-wrap">
              <MessageSquare className="w-3.5 h-3.5 text-emerald-600" />
              <span className="text-xs font-semibold text-content">
                WhatsApp Draft{activeWhatsappAction.recipient_name ? ` · ${activeWhatsappAction.recipient_name}` : ''}
              </span>
              {activeWhatsappAction.vehicle_reg && (
                <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-surface-secondary text-content-secondary">
                  {activeWhatsappAction.vehicle_reg}
                </span>
              )}
            </div>
            <button
              type="button"
              onClick={() => setActiveWhatsappKey(null)}
              aria-label="Close WhatsApp draft"
              className="p-1 rounded-md text-content-muted hover:text-content hover:bg-surface-secondary cursor-pointer"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>

          <textarea
            rows={2}
            value={activeDraftText}
            onChange={(e) =>
              setDraftMessages((prev) => ({
                ...prev,
                [activeWhatsappKey]: e.target.value,
              }))
            }
            aria-label="WhatsApp draft text"
            className="w-full rounded-lg border border-border bg-surface/50 px-2.5 py-1.5 text-xs text-content focus:outline-none focus:border-emerald-400 resize-y"
          />

          <div className="flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={handleCopyDraft}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-border bg-white hover:bg-surface-secondary text-[11px] font-medium text-content-secondary hover:text-content cursor-pointer"
            >
              {copiedKey === activeWhatsappKey ? (
                <>
                  <Check className="w-3 h-3 text-emerald-600" />
                  <span>Copied</span>
                </>
              ) : (
                <>
                  <Copy className="w-3 h-3" />
                  <span>Copy</span>
                </>
              )}
            </button>
            <a
              href={waUrl}
              target="_blank"
              rel="noopener noreferrer"
              onClick={handleSendClick}
              className="inline-flex items-center gap-1 px-3 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-[11px] font-semibold transition-colors"
            >
              {isSent ? (
                <>
                  <Check className="w-3 h-3" />
                  <span>Sent on WhatsApp</span>
                </>
              ) : (
                <>
                  <Send className="w-3 h-3" />
                  <span>Send on WhatsApp</span>
                </>
              )}
              <ExternalLink className="w-3 h-3 opacity-85" />
            </a>
          </div>
        </div>
      )}
    </div>
  );
}
