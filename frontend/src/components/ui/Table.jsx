import React from 'react';
import { ArrowUpDown, ArrowUp, ArrowDown } from 'lucide-react';
import { cn } from '@/utils/cn';

export function Table({
  columns = [],
  data = [],
  keyExtractor,
  sortBy,
  sortOrder,
  onSort,
  onRowClick,
  emptyMessage = 'No data found',
  className,
}) {
  const safeData = Array.isArray(data)
    ? data
    : (Array.isArray(data?.items) ? data.items : (Array.isArray(data?.data) ? data.data : []));

  const SortIcon = ({ colKey }) => {
    if (sortBy !== colKey) return <ArrowUpDown className="h-3.5 w-3.5 text-content-muted" />;
    return sortOrder === 'asc' ? <ArrowUp className="h-3.5 w-3.5 text-brand-600" /> : <ArrowDown className="h-3.5 w-3.5 text-brand-600" />;
  };

  const getRowKey = (item, idx) => {
    try {
      if (typeof keyExtractor === 'function') {
        const k = keyExtractor(item, idx);
        if (typeof k === 'string' || typeof k === 'number') return k;
      }
    } catch {
      // ignore keyExtractor error and fall back
    }
    if (typeof item === 'object' && item !== null) {
      const candidate = item.id ?? item._id ?? item.business_id ?? item.key;
      if (typeof candidate === 'string' || typeof candidate === 'number') return candidate;
    }
    return idx;
  };

  return (
    <div className={cn('overflow-x-auto', className)}>
      <table className="w-full">
        <thead>
          <tr className="border-b border-border">
            {columns.map(col => (
              <th
                key={col.key}
                className={cn(
                  'px-4 py-3 text-left text-xs font-semibold text-content-secondary uppercase tracking-wider',
                  col.sortable && 'cursor-pointer select-none hover:text-content',
                  col.className
                )}
                onClick={() => col.sortable && onSort?.(col.key)}
              >
                <div className="flex items-center gap-1.5">
                  {col.label}
                  {col.sortable && <SortIcon colKey={col.key} />}
                </div>
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {safeData.length === 0 ? (
            <tr>
              <td colSpan={columns.length} className="px-4 py-12 text-center text-sm text-content-muted">
                {emptyMessage}
              </td>
            </tr>
          ) : (
            safeData.map((item, idx) => (
              <tr
                key={getRowKey(item, idx)}
                className={cn(
                  'hover:bg-surface-secondary/50 transition-colors',
                  onRowClick && 'cursor-pointer'
                )}
                onClick={() => onRowClick?.(item)}
              >
                {columns.map(col => {
                  let cellContent;
                  if (col.render) {
                    try {
                      cellContent = col.render(item);
                    } catch (e) {
                      console.error(`Table column render error for ${col.key}:`, e);
                      cellContent = '—';
                    }
                  } else {
                    const rawVal = item?.[col.key];
                    if (rawVal === null || rawVal === undefined) {
                      cellContent = '';
                    } else if (typeof rawVal === 'object') {
                      cellContent = JSON.stringify(rawVal);
                    } else {
                      cellContent = String(rawVal);
                    }
                  }

                  return (
                    <td key={col.key} className={cn('px-4 py-3 text-sm text-content', col.className)}>
                      {cellContent}
                    </td>
                  );
                })}
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  );
}
