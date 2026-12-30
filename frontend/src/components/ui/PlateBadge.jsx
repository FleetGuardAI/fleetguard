import React from 'react';
import { cn } from '@/utils/cn';

const sizeStyles = {
  sm: 'px-2 py-0.5 text-[11px] leading-4',
  md: 'px-2.5 py-1 text-[12px] leading-4',
  lg: 'px-3 py-1.5 text-[13px] leading-5',
};

/**
 * Framed tabular-monospace vehicle registration plate badge.
 * Uses IBM Plex Mono with tabular-nums and optional commercial amber (#D9A11B) 3px left strip.
 */
export function PlateBadge({
  plate,
  children,
  commercialStrip = true,
  size = 'md',
  className,
  ...props
}) {
  return (
    <span
      className={cn(
        'inline-flex items-center font-tabular-mono font-medium tracking-[0.01em] text-[#1C1F22]',
        'bg-[#FFFFFF] border border-[#E2DFD7] rounded-[5px] whitespace-nowrap select-all',
        commercialStrip && 'border-l-[3px] border-l-[#D9A11B]',
        sizeStyles[size] || sizeStyles.md,
        className
      )}
      {...props}
    >
      {plate ?? children}
    </span>
  );
}
