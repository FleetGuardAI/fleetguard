import React, { useState } from 'react';
import { BellOff, CheckCircle2, Clock } from 'lucide-react';
import api from '@/api/client';
import { cn } from '@/utils/cn';

/**
 * Shared compact "Snooze / Explain" popover control used on both
 * MorningBriefCard and IntelligenceFindingCard.
 */
export default function FindingResolutionPopover({
  findingKey,
  domain,
  entityType = null,
  entityId = null,
  onResolved,
  className = '',
}) {
  const [open, setOpen] = useState(false);
  const [reasonNote, setReasonNote] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState(null);

  if (!findingKey) return null;

  const submitResolution = async (status, snoozeDays = null) => {
    setSubmitting(true);
    setErrorMsg(null);
    const payload = {
      finding_key: findingKey,
      domain: domain || 'fuel',
      entity_type: entityType ? String(entityType) : null,
      entity_id: entityId ? String(entityId) : null,
      status,
      reason_note: reasonNote.trim() || null,
      ...(snoozeDays != null ? { snooze_days: snoozeDays } : {}),
    };

    try {
      const saved = await api.copilot.saveFindingResolution(payload);
      setOpen(false);
      setReasonNote('');
      onResolved?.(saved, payload);
    } catch (err) {
      setErrorMsg(err?.message || 'Could not save resolution.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className={cn('relative inline-block text-left', className)}>
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        aria-expanded={open}
        aria-label="Snooze or explain finding"
        className="inline-flex items-center gap-1 px-2 py-1.5 rounded-lg border border-border bg-white hover:bg-surface-secondary text-content-secondary hover:text-content text-[11px] font-medium transition-colors cursor-pointer"
      >
        <BellOff className="w-3 h-3" />
        <span>Snooze / Explain</span>
      </button>

      {open && (
        <div
          role="dialog"
          aria-label="Snooze or explain options"
          className="absolute right-0 mt-1.5 w-72 rounded-xl border border-border bg-white shadow-lg p-3 z-30 space-y-2.5"
        >
          <div className="space-y-1">
            <label className="block text-[10px] font-semibold uppercase tracking-wider text-content-secondary">
              Explanation (Optional)
            </label>
            <input
              type="text"
              value={reasonNote}
              onChange={(e) => setReasonNote(e.target.value)}
              maxLength={500}
              placeholder="e.g. Driver explained: AC repair"
              aria-label="Resolution explanation note"
              className="w-full rounded-lg border border-border bg-surface/50 px-2.5 py-1.5 text-xs text-content placeholder:text-content-muted focus:outline-none focus:border-brand-400"
            />
          </div>

          {errorMsg && (
            <p className="text-[11px] text-rose-600">{errorMsg}</p>
          )}

          <div className="flex flex-wrap gap-1.5">
            <button
              type="button"
              disabled={submitting}
              onClick={() => submitResolution('SNOOZED', 7)}
              className="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-amber-200 bg-amber-50 hover:bg-amber-100 text-amber-800 text-[11px] font-medium cursor-pointer disabled:opacity-50"
            >
              <Clock className="w-3 h-3" />
              Snooze 7 days
            </button>
            <button
              type="button"
              disabled={submitting}
              onClick={() => submitResolution('SNOOZED', 30)}
              className="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-amber-200 bg-amber-50 hover:bg-amber-100 text-amber-800 text-[11px] font-medium cursor-pointer disabled:opacity-50"
            >
              <Clock className="w-3 h-3" />
              Snooze 30 days
            </button>
            <button
              type="button"
              disabled={submitting}
              onClick={() => submitResolution('RESOLVED', null)}
              className="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-emerald-200 bg-emerald-50 hover:bg-emerald-100 text-emerald-800 text-[11px] font-medium cursor-pointer disabled:opacity-50"
            >
              <CheckCircle2 className="w-3 h-3" />
              Mark Resolved
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
