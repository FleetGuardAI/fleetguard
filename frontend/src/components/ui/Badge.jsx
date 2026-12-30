import { cn } from '@/utils/cn';

const variants = {
  success: 'bg-[#166534]/[0.07] text-[#166534] border-[#166534]/25',
  warning: 'bg-[#B45309]/[0.07] text-[#B45309] border-[#B45309]/30',
  danger: 'bg-[#B91C1C]/[0.06] text-[#B91C1C] border-[#B91C1C]/30',
  info: 'bg-[#2B4C7E]/[0.07] text-[#2B4C7E] border-[#2B4C7E]/25',
  neutral: 'bg-[#ECEAE4] text-[#525860] border-[#E2DFD7]',
  default: 'bg-[#ECEAE4] text-[#525860] border-[#E2DFD7]',
  brand: 'bg-[#1C1F22]/[0.06] text-[#1C1F22] border-[#1C1F22]/20',
};

export function Badge({ variant = 'neutral', size = 'sm', dot, children, className }) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 font-v2 font-medium rounded-[5px] border whitespace-nowrap leading-none',
        size === 'sm' ? 'px-2 py-1 text-[11px]' : 'px-2.5 py-1 text-[12px]',
        variants[variant] || variants.neutral,
        className
      )}
    >
      {dot && (
        <span
          className={cn('w-1.5 h-1.5 rounded-full shrink-0', {
            'bg-[#166534]': variant === 'success',
            'bg-[#B45309]': variant === 'warning',
            'bg-[#B91C1C]': variant === 'danger',
            'bg-[#2B4C7E]': variant === 'info',
            'bg-[#6E747C]': variant === 'neutral' || variant === 'default',
            'bg-[#1C1F22]': variant === 'brand',
          })}
        />
      )}
      {children}
    </span>
  );
}
