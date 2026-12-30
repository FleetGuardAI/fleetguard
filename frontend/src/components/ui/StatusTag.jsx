import React from 'react';
import { AlertCircle, CheckCircle2, Clock } from 'lucide-react';
import { cn } from '@/utils/cn';

const STATUS_META = {
  leak: {
    defaultLabel: 'Leak flagged',
    icon: AlertCircle,
    classes: 'text-[#B91C1C] bg-[#B91C1C]/[0.06] border-[#B91C1C]/30',
  },
  verified: {
    defaultLabel: 'Verified',
    icon: CheckCircle2,
    classes: 'text-[#166534] bg-[#166534]/[0.07] border-[#166534]/25',
  },
  pending: {
    defaultLabel: 'Pending',
    icon: Clock,
    classes: 'text-[#B45309] bg-[#B45309]/[0.07] border-[#B45309]/30',
  },
};

const sizeClasses = {
  xs: 'px-1.5 py-0.5 text-[10px] gap-1',
  sm: 'px-2 py-0.5 text-[11px] gap-1.5',
  md: 'px-2.5 py-1 text-[12px] gap-1.5',
};

/**
 * Sharp 4px-6px outlined status tag with subtle tint and tiny semantic icon.
 * Strictly avoids puffy rounded-full pills and neon glows.
 */
export function StatusTag({
  status = 'pending',
  label,
  children,
  size = 'sm',
  showIcon = true,
  className,
  ...props
}) {
  const meta = STATUS_META[status] || STATUS_META.pending;
  const Icon = meta.icon;

  return (
    <span
      className={cn(
        'inline-flex items-center font-v2 font-medium rounded-[5px] border whitespace-nowrap leading-none',
        meta.classes,
        sizeClasses[size] || sizeClasses.sm,
        className
      )}
      {...props}
    >
      {showIcon && <Icon className={size === 'xs' ? 'h-2.5 w-2.5 shrink-0' : 'h-3 w-3 shrink-0'} strokeWidth={2} />}
      <span>{children ?? label ?? meta.defaultLabel}</span>
    </span>
  );
}
