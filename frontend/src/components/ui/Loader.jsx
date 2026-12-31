import { TruckLoader } from '@/components/ui/TruckLoader';
import { cn } from '@/utils/cn';

/**
 * Shared Loader wrapper — delegates all page, route, and inline loaders
 * to the monochrome animated TruckLoader component.
 */
export function Loader({ size = 'md', className, fullPage, text, subtext }) {
  const compact = size === 'sm';

  if (fullPage) {
    return (
      <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#F5F4F0]/90 backdrop-blur-sm">
        <TruckLoader message={text} subtext={subtext} />
      </div>
    );
  }

  return (
    <div className={cn('flex items-center justify-center', compact ? 'py-4' : 'py-10', className)}>
      <TruckLoader message={text} subtext={subtext} compact={compact} />
    </div>
  );
}
