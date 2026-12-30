import { cn } from '@/utils/cn';

export function Card({ children, className, hover = false, padding = 'md' }) {
  const paddings = { none: '', sm: 'p-4', md: 'p-5 sm:p-6', lg: 'p-7' };
  return (
    <div
      className={cn(
        'bg-[#FFFFFF] border border-[#E5E2DA] rounded-[8px] shadow-v2-card transition-all duration-150 font-v2',
        hover && 'hover:border-[#D2CEC2] hover:-translate-y-0.5 cursor-pointer',
        paddings[padding],
        className
      )}
    >
      {children}
    </div>
  );
}

export function CardHeader({ children, className }) {
  return <div className={cn('mb-4', className)}>{children}</div>;
}

export function CardTitle({ children, className }) {
  return <h3 className={cn('text-[16px] font-semibold text-[#1C1F22]', className)}>{children}</h3>;
}

export function CardDescription({ children, className }) {
  return <p className={cn('text-[13px] text-[#525860] mt-1', className)}>{children}</p>;
}
