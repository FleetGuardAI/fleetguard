import { cn } from '@/utils/cn';

/**
 * Unified monochrome segmented pill bar for module-level tabs.
 * Accepts items: [{ key | id, label, icon?: Component, badge?: ReactNode, disabled?: boolean }]
 */
export function PageTabs({ items = [], activeKey, onChange, className, ariaLabel = 'Section tabs' }) {
  return (
    <div
      role="tablist"
      aria-label={ariaLabel}
      className={cn(
        'inline-flex max-w-full flex-wrap items-center gap-1 rounded-[8px] border border-[#E4E4E7] bg-[#F4F4F5] p-1 font-v2',
        className
      )}
    >
      {items.map((item) => {
        const key = item.key ?? item.id;
        const isActive = activeKey === key;
        const Icon = item.icon;
        return (
          <button
            key={key}
            type="button"
            role="tab"
            aria-selected={isActive}
            disabled={item.disabled}
            onClick={() => onChange?.(key)}
            className={cn(
              'inline-flex items-center gap-1.5 px-3 py-1.5 text-[12.5px] font-medium rounded-[6px] transition-all whitespace-nowrap cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed',
              isActive
                ? 'bg-[#FFFFFF] text-[#18181B] shadow-sm border border-[#E4E4E7]/70'
                : 'text-[#52525B] hover:text-[#18181B] border border-transparent'
            )}
          >
            {Icon && (
              <Icon
                className={cn(
                  'h-3.5 w-3.5 shrink-0',
                  isActive ? 'text-[#18181B]' : 'text-[#71717A]'
                )}
              />
            )}
            <span>{item.label}</span>
            {item.badge != null && (
              <span
                className={cn(
                  'ml-0.5 inline-flex items-center rounded-[4px] px-1.5 py-0.5 text-[10px] font-medium font-tabular-mono',
                  isActive
                    ? 'bg-[#18181B] text-[#FAFAFA]'
                    : 'bg-[#E4E4E7] text-[#3F3F46]'
                )}
              >
                {item.badge}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}

export default PageTabs;
