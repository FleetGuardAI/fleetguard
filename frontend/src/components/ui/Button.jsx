import React from 'react';
import { Loader2 } from 'lucide-react';
import { cn } from '@/utils/cn';

const variants = {
  primary:
    'bg-gradient-to-b from-[#2C3137] to-[#1C1F22] text-[#F5F4F0] border border-[#1C1F22] shadow-[inset_0_1px_0_rgba(255,255,255,0.12)] hover:from-[#343A41] hover:to-[#22262A]',
  secondary:
    'bg-[#ECEAE4] text-[#1C1F22] border border-[#E2DFD7] hover:bg-[#E4E1D9]',
  outline:
    'border border-[#E2DFD7] text-[#1C1F22] bg-[#FFFFFF] hover:bg-[#F5F4F0]',
  ghost:
    'text-[#525860] hover:text-[#1C1F22] hover:bg-[#ECEAE4]/70',
  danger:
    'bg-[#B91C1C] text-[#F5F4F0] border border-[#B91C1C] hover:bg-[#991B1B]',
  success:
    'bg-[#166534] text-[#F5F4F0] border border-[#166534] hover:bg-[#14532D]',
};

const sizes = {
  sm: 'h-8 px-3 text-xs gap-1.5',
  md: 'h-10 px-4 text-sm gap-2',
  lg: 'h-11 px-5 text-sm gap-2',
};

export const Button = React.forwardRef(
  ({ className, variant = 'primary', size = 'md', loading, icon, iconRight, children, disabled, ...props }, ref) => (
    <button
      ref={ref}
      className={cn(
        'inline-flex items-center justify-center font-v2 font-medium rounded-[8px] transition-colors duration-150',
        'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#2B4C7E]/30 focus-visible:ring-offset-1',
        'disabled:opacity-50 disabled:pointer-events-none',
        'active:translate-y-[0.5px]',
        variants[variant] || variants.primary,
        sizes[size] || sizes.md,
        className
      )}
      disabled={disabled || loading}
      {...props}
    >
      {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : icon}
      {children}
      {iconRight}
    </button>
  )
);
Button.displayName = 'Button';
