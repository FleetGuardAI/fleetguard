import { Search, X } from 'lucide-react';
import { useState, useEffect } from 'react';
import { useDebounce } from '@/hooks/useDebounce';
import { cn } from '@/utils/cn';

export function SearchBox({ value: controlledValue, onChange, placeholder = 'Search...', className, debounceMs = 300 }) {
  const [localValue, setLocalValue] = useState(controlledValue || '');
  const debouncedValue = useDebounce(localValue, debounceMs);

  useEffect(() => { onChange(debouncedValue); }, [debouncedValue, onChange]);
  useEffect(() => { if (controlledValue !== undefined) setLocalValue(controlledValue); }, [controlledValue]);

  return (
    <div className={cn('relative', className)}>
      <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-content-muted" />
      <input
        type="text"
        value={localValue}
        onChange={e => setLocalValue(e.target.value)}
        placeholder={placeholder}
        className="w-full h-10 pl-10 pr-9 rounded-[8px] border border-[#E2DFD7] bg-[#FFFFFF] text-[#1C1F22] text-sm placeholder:text-[#6E747C] focus:outline-none focus:ring-2 focus:ring-[#2B4C7E]/25 focus:border-[#2B4C7E] transition-all"
      />
      {localValue && (
        <button
          onClick={() => { setLocalValue(''); onChange(''); }}
          className="absolute right-3 top-1/2 -translate-y-1/2 text-content-muted hover:text-content transition-colors"
        >
          <X className="h-4 w-4" />
        </button>
      )}
    </div>
  );
}
