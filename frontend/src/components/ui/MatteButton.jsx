import React from 'react';
import { cn } from '@/utils/cn';

const variantStyles = {
  'primary-dark': [
    'text-[#F5F4F0] border border-[#1C1F22]',
    'bg-gradient-to-b from-[#2C3137] to-[#1C1F22]',
    'shadow-[inset_0_1px_0_rgba(255,255,255,0.12),0_1px_2px_rgba(28,31,34,0.14)]',
    'hover:from-[#343A41] hover:to-[#22262A]',
  ].join(' '),
  'primary-inverted': [
    'text-[#1C1F22] bg-[#F5F4F0] border border-[#F5F4F0]',
    'shadow-[0_1px_2px_rgba(0,0,0,0.18)]',
    'hover:bg-[#EAE8E1] hover:border-[#EAE8E1]',
  ].join(' '),
  'secondary-stone': [
    'text-[#1C1F22] bg-[#ECEAE4] border border-[#E2DFD7]',
    'hover:bg-[#E4E1D9] hover:border-[#D7D3C9]',
  ].join(' '),
  'outline-dark': [
    'text-[#F5F4F0] bg-transparent border border-white/[0.18]',
    'hover:bg-white/[0.06] hover:border-white/[0.28]',
  ].join(' '),
};

const sizeStyles = {
  xs: 'h-7 px-2.5 text-[12px] gap-1.5',
  sm: 'h-8 px-3.5 text-[13px] gap-1.5',
  md: 'h-10 px-4 text-[14px] gap-2',
  lg: 'h-11 px-5 text-[14px] gap-2',
};

export function matteButtonClasses(variant = 'primary-dark', size = 'md', className) {
  return cn(
    'inline-flex items-center justify-center font-v2 font-medium rounded-[8px]',
    'transition-colors duration-150 whitespace-nowrap select-none',
    'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#2B4C7E]/40 focus-visible:ring-offset-1',
    'disabled:opacity-50 disabled:pointer-events-none active:translate-y-[0.5px]',
    variantStyles[variant] || variantStyles['primary-dark'],
    sizeStyles[size] || sizeStyles.md,
    className
  );
}

/**
 * Matte v2 button with 8px radius, Sentence case discipline, and zero gloss or neon glow.
 */
export const MatteButton = React.forwardRef(
  (
    {
      variant = 'primary-dark',
      size = 'md',
      icon,
      iconRight,
      className,
      children,
      type = 'button',
      ...props
    },
    ref
  ) => {
    return (
      <button
        ref={ref}
        type={type}
        className={matteButtonClasses(variant, size, className)}
        {...props}
      >
        {icon}
        <span>{children}</span>
        {iconRight}
      </button>
    );
  }
);

MatteButton.displayName = 'MatteButton';
