import React from 'react';
import { cn } from '@/utils/cn';

const STATUS_DOT_CLASSES = {
  VERIFIED: 'bg-emerald-500',
  PENDING: 'bg-amber-500',
  DISPUTED: 'bg-rose-500',
  REJECTED: 'bg-slate-400',
};

/**
 * CitationChip
 * Clickable badge representing an immutable Operational Event citation.
 *
 * @param {object} citation - Citation metadata ({ ref, event_id, event_type, verification_status, label })
 * @param {'inline' | 'card'} variant - Display style
 * @param {Function} onClick - Click handler receiving the citation object
 * @param {string} className - Optional extra classes
 */
export default function CitationChip({ citation, variant = 'inline', onClick, className = '' }) {
  if (!citation) return null;

  const status = (citation.verification_status || 'PENDING').toUpperCase();
  const dotClass = STATUS_DOT_CLASSES[status] || 'bg-slate-400';
  const refLabel = citation.ref || citation.label || citation.event_type || 'Event';
  const accessibleTitle = `${citation.event_type || 'EVENT'} · ${status}`;
  const isCard = variant === 'card';

  return (
    <button
      type="button"
      title={accessibleTitle}
      aria-label={`Inspect citation ${refLabel} (${accessibleTitle})`}
      onClick={(e) => {
        e.preventDefault();
        e.stopPropagation();
        if (onClick) onClick(citation);
      }}
      className={cn(
        'inline-flex items-center cursor-pointer transition-colors align-baseline',
        isCard
          ? 'gap-1.5 px-2 py-0.5 rounded-full border border-border/80 bg-white hover:bg-brand-50 hover:border-brand-300 text-content text-[10px] max-w-full shadow-2xs'
          : 'gap-1 px-1.5 py-0.5 mx-0.5 rounded-md border border-border/80 bg-surface-secondary/80 hover:bg-brand-50 hover:border-brand-300 text-content text-[11px]',
        className
      )}
    >
      <span className={cn('w-1.5 h-1.5 rounded-full flex-shrink-0', dotClass)} />
      <span className="font-mono font-semibold">{refLabel}</span>
      {isCard && citation.label && citation.ref && (
        <span className="text-content-secondary truncate max-w-[140px]">
          {citation.label}
        </span>
      )}
    </button>
  );
}
