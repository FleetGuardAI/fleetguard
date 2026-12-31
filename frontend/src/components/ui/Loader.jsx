import { Loader2 } from 'lucide-react';
import { TruckLoader } from '@/components/ui/TruckLoader';
import { cn } from '@/utils/cn';

/**
 * Lightweight monochrome Loader for inline cards, tables, modals, and buttons.
 * Pass `heavy` or `fullPage` ONLY for cold boot / heavy full-page compute screens
 * (like Reports & Analytics KPI computation) to show the compact animated TruckLoader.
 */
export function Loader({ size = 'md', className, fullPage, heavy = false, text, subtext }) {
  if (fullPage) {
    return (
      <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#F5F4F0]/90 backdrop-blur-sm">
        <TruckLoader message={text} subtext={subtext} fullHeight />
      </div>
    );
  }

  if (heavy) {
    return (
      <div className={cn('flex items-center justify-center w-full', className)}>
        <TruckLoader message={text} subtext={subtext} fullHeight />
      </div>
    );
  }

  if (size === 'sm') {
    return (
      <div className={cn('inline-flex items-center justify-center gap-2', className)}>
        <Loader2 className="h-4 w-4 animate-spin text-zinc-500 shrink-0" />
        {text && <span className="text-xs font-medium text-zinc-500">{text}</span>}
      </div>
    );
  }

  return (
    <div
      role="status"
      aria-live="polite"
      className={cn('w-full flex flex-col items-center justify-center gap-3 py-8 px-4', className)}
    >
      <div className="w-full max-w-sm space-y-2.5">
        <div className="h-3 w-3/4 mx-auto rounded-lg bg-zinc-200/70 animate-pulse" />
        <div className="h-3 w-1/2 mx-auto rounded-lg bg-zinc-200/60 animate-pulse" />
      </div>
      {text && <p className="text-xs font-medium text-zinc-500">{text}</p>}
      {!text && <span className="sr-only">Loading...</span>}
    </div>
  );
}
