import React, { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Eye,
  Fuel,
  Loader2,
  Receipt,
  Trash2,
  X,
} from 'lucide-react';
import api from '@/api/client';
import { cn } from '@/utils/cn';

function toDatetimeLocalValue(isoOrDate) {
  if (!isoOrDate) return '';
  const d = new Date(isoOrDate);
  if (Number.isNaN(d.getTime())) return '';
  const pad = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export default function ReceiptDraftCard({ draft, onSelectCitation, onUpdateDraft }) {
  const [status, setStatus] = useState(draft?.status || 'DRAFT');
  const [vehicles, setVehicles] = useState([]);
  const [vehicleId, setVehicleId] = useState(
    draft?.matched_vehicle_id != null ? String(draft.matched_vehicle_id) : ''
  );
  const [amountInr, setAmountInr] = useState(
    draft?.amount_inr != null ? String(draft.amount_inr) : ''
  );
  const [liters, setLiters] = useState(
    draft?.liters != null ? String(draft.liters) : ''
  );
  const [occurredAt, setOccurredAt] = useState(toDatetimeLocalValue(draft?.occurred_at));
  const [pumpName, setPumpName] = useState(draft?.pump_name || '');
  const [odometerKm, setOdometerKm] = useState(
    draft?.odometer_km != null ? String(draft.odometer_km) : ''
  );
  const [showPreview, setShowPreview] = useState(false);
  const [submitError, setSubmitError] = useState(null);
  const [loggedCitation, setLoggedCitation] = useState(draft?.logged_citation || null);

  useEffect(() => {
    let active = true;
    if (typeof api?.trucks?.list !== 'function') return () => { active = false; };
    api.trucks
      .list({ limit: 200 })
      .then((res) => {
        if (!active) return;
        const rows = Array.isArray(res) ? res : (res?.items || res?.vehicles || []);
        setVehicles(rows);
      })
      .catch(() => {
        // Ignore gracefully; matched vehicle option remains selectable
      });
    return () => {
      active = false;
    };
  }, []);

  const vehicleOptions = useMemo(() => {
    const map = new Map();
    for (const v of vehicles) {
      if (v?.id != null) {
        map.set(String(v.id), v.registration_number || `Vehicle #${v.id}`);
      }
    }
    if (draft?.matched_vehicle_id != null && !map.has(String(draft.matched_vehicle_id))) {
      map.set(
        String(draft.matched_vehicle_id),
        draft.matched_vehicle_reg || `Vehicle #${draft.matched_vehicle_id}`
      );
    }
    return Array.from(map.entries()).map(([id, label]) => ({ id, label }));
  }, [vehicles, draft?.matched_vehicle_id, draft?.matched_vehicle_reg]);

  const warningChips = useMemo(() => {
    const items = [];
    const seen = new Set();
    const pushUnique = (kind, text) => {
      const key = `${kind}:${text}`;
      if (!seen.has(key) && text) {
        seen.add(key);
        items.push({ kind, text });
      }
    };
    for (const f of draft?.low_confidence_fields || []) {
      pushUnique('low_confidence', `Uncertain: ${f}`);
    }
    for (const w of draft?.warnings || []) {
      pushUnique('warning', w);
    }
    for (const d of draft?.duplicate_warnings || []) {
      pushUnique('duplicate', d);
    }
    return items;
  }, [draft]);

  if (!draft) return null;

  const isLocked = status === 'LOGGED' || status === 'DISCARDED' || status === 'SUBMITTING';

  const handleLogExpense = async () => {
    setSubmitError(null);
    const parsedVehicleId = Number(vehicleId);
    const parsedAmount = Number(amountInr);
    const parsedLiters = Number(liters);

    if (!parsedVehicleId) {
      setSubmitError('Please select a vehicle before logging.');
      return;
    }
    if (!Number.isFinite(parsedAmount) || parsedAmount <= 0) {
      setSubmitError('Please enter a valid fuel amount in ₹.');
      return;
    }
    if (!Number.isFinite(parsedLiters) || parsedLiters <= 0) {
      setSubmitError('Please enter a valid fuel quantity in liters.');
      return;
    }

    const computedPricePerLiter = Number((parsedAmount / parsedLiters).toFixed(4));
    const parsedOdometer = odometerKm !== '' && Number.isFinite(Number(odometerKm))
      ? Number(odometerKm)
      : null;

    const payload = {
      vehicle_id: parsedVehicleId,
      quantity_liters: parsedLiters,
      price_per_liter: computedPricePerLiter,
      odometer: parsedOdometer,
      station: pumpName.trim() || null,
      occurred_at: occurredAt ? new Date(occurredAt).toISOString() : null,
      receipt_document_id: draft.receipt_document_id || null,
      receipt_sha256: draft.receipt_sha256 || null,
    };

    setStatus('SUBMITTING');
    try {
      const res = await api.fuel.createTransaction(payload, {
        headers: { 'Idempotency-Key': draft.draft_id },
      });
      const opEventId = res?.operational_event_id ? String(res.operational_event_id) : null;
      const citation = opEventId
        ? {
            ref: 'E1',
            event_id: opEventId,
            event_type: 'FUEL_FILLED',
            occurred_at: res?.timestamp || payload.occurred_at || new Date().toISOString(),
            verification_status: 'VERIFIED',
            label: `Fuel · ₹${Math.round(parsedAmount).toLocaleString()}`,
          }
        : null;
      setLoggedCitation(citation);
      setStatus('LOGGED');
      onUpdateDraft?.({
        ...draft,
        status: 'LOGGED',
        logged_citation: citation,
      });
    } catch (err) {
      setStatus('DRAFT');
      setSubmitError(err?.message || 'Failed to log fuel expense.');
    }
  };

  const handleDiscard = () => {
    setStatus('DISCARDED');
    onUpdateDraft?.({ ...draft, status: 'DISCARDED' });
  };

  if (status === 'DISCARDED') {
    return (
      <div className="p-3 rounded-xl border border-border/70 bg-surface-secondary/50 text-xs text-content-secondary flex items-center justify-between">
        <span>Fuel receipt draft discarded.</span>
        <span className="text-[10px] font-mono uppercase px-2 py-0.5 rounded bg-slate-200/70 text-slate-600">
          DISCARDED
        </span>
      </div>
    );
  }

  return (
    <div className="p-3.5 rounded-xl border border-border bg-white text-content shadow-xs space-y-3 mt-2">
      {/* Header + Thumbnail */}
      <div className="flex items-start justify-between gap-2 pb-2 border-b border-border/60">
        <div className="flex items-center gap-2.5">
          <button
            type="button"
            onClick={() => draft.preview_url && setShowPreview(true)}
            aria-label="Preview receipt image"
            title={draft.preview_url ? 'Click to preview receipt' : 'No preview available'}
            className={cn(
              'w-11 h-11 rounded-lg border border-border overflow-hidden flex items-center justify-center bg-surface-secondary flex-shrink-0 relative group',
              draft.preview_url ? 'cursor-pointer hover:border-brand-400' : 'cursor-default'
            )}
          >
            {draft.preview_url ? (
              <>
                <img
                  src={draft.preview_url}
                  alt="Fuel receipt thumbnail"
                  className="w-full h-full object-cover"
                />
                <span className="absolute inset-0 bg-black/30 opacity-0 group-hover:opacity-100 flex items-center justify-center transition-opacity">
                  <Eye className="w-3.5 h-3.5 text-white" />
                </span>
              </>
            ) : (
              <Receipt className="w-4 h-4 text-content-secondary" />
            )}
          </button>

          <div>
            <div className="flex items-center gap-1.5">
              <Fuel className="w-3.5 h-3.5 text-[#18181B]" />
              <span className="text-xs font-semibold text-content">Fuel Receipt Draft</span>
            </div>
            {draft.vehicle_reg_raw && (
              <p className="text-[11px] text-content-secondary mt-0.5">
                OCR Vehicle: <span className="font-mono font-medium">{draft.vehicle_reg_raw}</span>
              </p>
            )}
          </div>
        </div>

        {status === 'LOGGED' ? (
          loggedCitation ? (
            <button
              type="button"
              onClick={() => onSelectCitation?.(loggedCitation)}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200 text-[11px] font-semibold hover:bg-emerald-100 cursor-pointer"
              title="Inspect verified Operational Event"
            >
              <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
              <span>Logged · [{loggedCitation.ref}]</span>
            </button>
          ) : (
            <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200 text-[11px] font-semibold">
              <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
              <span>Logged</span>
            </span>
          )
        ) : (
          <span className="text-[10px] font-mono uppercase px-2 py-0.5 rounded-full bg-amber-50 text-amber-700 border border-amber-200 font-semibold">
            {status}
          </span>
        )}
      </div>

      {/* Warning Chips */}
      {warningChips.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {warningChips.map((item, idx) => (
            <span
              key={idx}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-amber-50 text-amber-800 border border-amber-200 text-[11px]"
            >
              <AlertTriangle className="w-3 h-3 text-amber-600 flex-shrink-0" />
              <span>{item.text}</span>
            </span>
          ))}
        </div>
      )}

      {/* Editable Draft Fields */}
      <div className="grid grid-cols-2 gap-2.5 text-xs">
        <label className="col-span-2 sm:col-span-1 space-y-1">
          <span className="text-[10px] font-semibold uppercase text-content-secondary block">
            Vehicle
          </span>
          <select
            aria-label="Vehicle"
            value={vehicleId}
            disabled={isLocked}
            onChange={(e) => setVehicleId(e.target.value)}
            className="w-full px-2.5 py-1.5 rounded-lg border border-border bg-white text-xs text-content disabled:bg-surface-secondary"
          >
            <option value="">Select vehicle...</option>
            {vehicleOptions.map((v) => (
              <option key={v.id} value={v.id}>
                {v.label}
              </option>
            ))}
          </select>
        </label>

        <label className="space-y-1">
          <span className="text-[10px] font-semibold uppercase text-content-secondary block">
            Amount ₹
          </span>
          <input
            aria-label="Amount ₹"
            type="number"
            step="0.01"
            min="0"
            value={amountInr}
            disabled={isLocked}
            onChange={(e) => setAmountInr(e.target.value)}
            className="w-full px-2.5 py-1.5 rounded-lg border border-border bg-white text-xs text-content font-mono disabled:bg-surface-secondary"
          />
        </label>

        <label className="space-y-1">
          <span className="text-[10px] font-semibold uppercase text-content-secondary block">
            Liters
          </span>
          <input
            aria-label="Liters"
            type="number"
            step="0.01"
            min="0"
            value={liters}
            disabled={isLocked}
            onChange={(e) => setLiters(e.target.value)}
            className="w-full px-2.5 py-1.5 rounded-lg border border-border bg-white text-xs text-content font-mono disabled:bg-surface-secondary"
          />
        </label>

        <label className="space-y-1">
          <span className="text-[10px] font-semibold uppercase text-content-secondary block">
            Date / Time
          </span>
          <input
            aria-label="Date/Time"
            type="datetime-local"
            value={occurredAt}
            disabled={isLocked}
            onChange={(e) => setOccurredAt(e.target.value)}
            className="w-full px-2.5 py-1.5 rounded-lg border border-border bg-white text-xs text-content disabled:bg-surface-secondary"
          />
        </label>

        <label className="space-y-1">
          <span className="text-[10px] font-semibold uppercase text-content-secondary block">
            Pump
          </span>
          <input
            aria-label="Pump"
            type="text"
            value={pumpName}
            disabled={isLocked}
            onChange={(e) => setPumpName(e.target.value)}
            placeholder="Fuel station"
            className="w-full px-2.5 py-1.5 rounded-lg border border-border bg-white text-xs text-content disabled:bg-surface-secondary"
          />
        </label>

        <label className="space-y-1">
          <span className="text-[10px] font-semibold uppercase text-content-secondary block">
            Odometer (km)
          </span>
          <input
            aria-label="Odometer"
            type="number"
            min="0"
            value={odometerKm}
            disabled={isLocked}
            onChange={(e) => setOdometerKm(e.target.value)}
            placeholder="Optional"
            className="w-full px-2.5 py-1.5 rounded-lg border border-border bg-white text-xs text-content font-mono disabled:bg-surface-secondary"
          />
        </label>
      </div>

      {submitError && (
        <p className="text-[11px] text-rose-600 font-medium">{submitError}</p>
      )}

      {/* Actions */}
      {status !== 'LOGGED' && (
        <div className="flex items-center justify-end gap-2 pt-1">
          <button
            type="button"
            onClick={handleDiscard}
            disabled={status === 'SUBMITTING'}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-border text-xs font-medium text-content-secondary hover:bg-surface-secondary cursor-pointer disabled:opacity-50"
          >
            <Trash2 className="w-3.5 h-3.5" />
            <span>Discard</span>
          </button>
          <button
            type="button"
            onClick={handleLogExpense}
            disabled={status === 'SUBMITTING'}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-[8px] bg-[#18181B] hover:bg-[#27272A] text-[#FAFAFA] text-xs font-medium shadow-xs cursor-pointer disabled:opacity-60"
          >
            {status === 'SUBMITTING' && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
            <span>Log Fuel Expense</span>
          </button>
        </div>
      )}

      {/* Expandable Receipt Preview Modal */}
      {showPreview && draft.preview_url && (
        <div
          className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4"
          onClick={() => setShowPreview(false)}
        >
          <div
            className="relative max-w-lg w-full bg-white rounded-2xl p-3 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <button
              type="button"
              onClick={() => setShowPreview(false)}
              aria-label="Close receipt preview"
              className="absolute top-2 right-2 p-1.5 rounded-full bg-black/60 text-white hover:bg-black/80 cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
            <img
              src={draft.preview_url}
              alt="Fuel receipt full preview"
              className="w-full max-h-[75vh] object-contain rounded-xl"
            />
          </div>
        </div>
      )}
    </div>
  );
}
