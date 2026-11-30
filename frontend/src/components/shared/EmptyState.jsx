import React from 'react';
import { PackageOpen } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { cn } from '@/utils/cn';

export function EmptyState({
  icon,
  title,
  description,
  actionLabel,
  onAction,
  action,
  children,
  className
}) {
  const renderIcon = () => {
    if (!icon) {
      return <PackageOpen className="h-8 w-8 text-content-muted" />;
    }
    if (React.isValidElement(icon)) {
      return icon;
    }
    if (typeof icon === 'function' || (typeof icon === 'object' && icon !== null && ('render' in icon || '$$typeof' in icon))) {
      const IconComponent = icon;
      return <IconComponent className="h-8 w-8 text-content-muted" />;
    }
    return <PackageOpen className="h-8 w-8 text-content-muted" />;
  };

  return (
    <div className={cn('flex flex-col items-center justify-center py-16 px-4 text-center', className)}>
      <div className="w-16 h-16 rounded-2xl bg-surface-secondary flex items-center justify-center mb-4">
        {renderIcon()}
      </div>
      <h3 className="text-lg font-semibold text-content mb-1">{title}</h3>
      {description && <p className="text-sm text-content-secondary max-w-sm mb-6">{description}</p>}
      {action || (actionLabel && onAction ? (
        <Button variant="primary" size="md" onClick={onAction}>{actionLabel}</Button>
      ) : null)}
      {children}
    </div>
  );
}
