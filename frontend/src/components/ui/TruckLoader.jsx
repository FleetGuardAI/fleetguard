import { cn } from '@/utils/cn';

/**
 * Compact monochrome animated SVG truck driving over a scrolling dashed road.
 * Reserved for cold workspace boot and heavy full-page compute screens (e.g. Reports KPIs).
 */
export function TruckLoader({ message, subtext, compact = false, fullHeight = false, className }) {
  return (
    <div
      role="status"
      aria-live="polite"
      className={cn(
        'flex flex-col items-center justify-center text-center select-none font-v2',
        fullHeight ? 'min-h-[60vh]' : compact ? 'py-3' : 'py-10',
        compact ? 'gap-1.5' : 'gap-2.5',
        className
      )}
    >
      <div className="flex flex-col items-center">
        <svg
          viewBox="0 0 220 84"
          fill="none"
          xmlns="http://www.w3.org/2000/svg"
          aria-hidden="true"
          className={cn('overflow-visible', compact ? 'w-14 h-9' : 'w-20 h-12')}
        >
          {/* Animated Exhaust Puffs */}
          <circle cx="48" cy="54" r="3.5" fill="#A1A1AA" className="truck-loader-puff truck-loader-puff-1" />
          <circle cx="38" cy="50" r="2.8" fill="#A1A1AA" className="truck-loader-puff truck-loader-puff-2" />
          <circle cx="28" cy="46" r="2.2" fill="#D4D4D8" className="truck-loader-puff truck-loader-puff-3" />

          {/* Truck Chassis & Cargo Body with Gentle Bounce */}
          <g className="truck-loader-body">
            <rect x="56" y="22" width="86" height="34" rx="3" fill="#18181B" />
            <line x1="78" y1="27" x2="78" y2="51" stroke="#3F3F46" strokeWidth="1.5" />
            <line x1="100" y1="27" x2="100" y2="51" stroke="#3F3F46" strokeWidth="1.5" />
            <line x1="122" y1="27" x2="122" y2="51" stroke="#3F3F46" strokeWidth="1.5" />
            <rect x="142" y="48" width="8" height="4" fill="#52525B" />
            <path d="M148 30H169C171.2 30 173.2 31.1 174.3 33L182 46V56H148V30Z" fill="#27272A" />
            <path d="M154 34H167.5L173.5 44H154V34Z" fill="#F4F4F5" opacity="0.92" />
            <path d="M182 48H186V52H182V48Z" fill="#F4F4F5" />
            <rect x="52" y="54" width="132" height="5" rx="1.5" fill="#18181B" />
            <rect x="50" y="51" width="5" height="4" rx="1" fill="#52525B" />
          </g>

          {/* Wheels */}
          <g>
            <circle cx="74" cy="61" r="7" fill="#18181B" />
            <circle cx="74" cy="61" r="2.6" fill="#E4E4E7" />
            <circle cx="92" cy="61" r="7" fill="#18181B" />
            <circle cx="92" cy="61" r="2.6" fill="#E4E4E7" />
            <circle cx="165" cy="61" r="7" fill="#18181B" />
            <circle cx="165" cy="61" r="2.6" fill="#E4E4E7" />
          </g>

          {/* Road Base & Animated Dashes */}
          <line x1="20" y1="70" x2="200" y2="70" stroke="#D4D4D8" strokeWidth="2.5" strokeLinecap="round" />
          <line
            x1="20"
            y1="77"
            x2="200"
            y2="77"
            stroke="#71717A"
            strokeWidth="2.5"
            strokeLinecap="round"
            strokeDasharray="12 14"
            className="truck-loader-road"
          />
        </svg>
        <div className="w-28 h-px bg-zinc-200/70 rounded-full -mt-1" aria-hidden="true" />
      </div>

      {message && (
        <p className="text-xs font-medium text-zinc-500">
          {message}
        </p>
      )}
      {subtext && (
        <p className="text-[11px] text-zinc-400 max-w-xs">
          {subtext}
        </p>
      )}
      {!message && <span className="sr-only">Loading...</span>}
    </div>
  );
}

export default TruckLoader;
