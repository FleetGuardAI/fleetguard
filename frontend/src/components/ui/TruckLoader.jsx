import { cn } from '@/utils/cn';

/**
 * Monochrome animated SVG truck driving over a scrolling dashed road.
 * Used across route loaders, KPI computations, and inline data fetches.
 */
export function TruckLoader({ message, subtext, compact = false, className }) {
  const width = compact ? 120 : 220;
  const height = compact ? 52 : 84;

  return (
    <div
      role="status"
      aria-live="polite"
      className={cn(
        'flex flex-col items-center justify-center text-center select-none font-v2',
        compact ? 'py-3 gap-1.5' : 'py-10 gap-3',
        className
      )}
    >
      <svg
        width={width}
        height={height}
        viewBox="0 0 220 84"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        aria-hidden="true"
        className="overflow-visible"
      >
        {/* Subtle Horizon / Road Base */}
        <line
          x1="12"
          y1="68"
          x2="208"
          y2="68"
          stroke="#D4D4D8"
          strokeWidth="2"
          strokeLinecap="round"
        />

        {/* Animated Dashed Highway Marks */}
        <line
          x1="12"
          y1="75"
          x2="208"
          y2="75"
          stroke="#71717A"
          strokeWidth="2"
          strokeLinecap="round"
          strokeDasharray="12 14"
          className="truck-loader-road"
        />

        {/* Animated Exhaust Puffs */}
        <circle cx="48" cy="54" r="3.5" fill="#A1A1AA" className="truck-loader-puff truck-loader-puff-1" />
        <circle cx="38" cy="50" r="2.8" fill="#A1A1AA" className="truck-loader-puff truck-loader-puff-2" />
        <circle cx="28" cy="46" r="2.2" fill="#D4D4D8" className="truck-loader-puff truck-loader-puff-3" />

        {/* Truck Chassis & Cargo Body with Gentle Bounce */}
        <g className="truck-loader-body">
          {/* Trailer / Cargo Box */}
          <rect
            x="56"
            y="22"
            width="86"
            height="34"
            rx="3"
            fill="#18181B"
          />
          {/* Subtle Architectural Cargo Panel Lines */}
          <line x1="78" y1="27" x2="78" y2="51" stroke="#3F3F46" strokeWidth="1.5" />
          <line x1="100" y1="27" x2="100" y2="51" stroke="#3F3F46" strokeWidth="1.5" />
          <line x1="122" y1="27" x2="122" y2="51" stroke="#3F3F46" strokeWidth="1.5" />

          {/* Trailer Connector */}
          <rect x="142" y="48" width="8" height="4" fill="#52525B" />

          {/* Cab Body */}
          <path
            d="M148 30H169C171.2 30 173.2 31.1 174.3 33L182 46V56H148V30Z"
            fill="#27272A"
          />
          {/* Cab Windshield */}
          <path
            d="M154 34H167.5L173.5 44H154V34Z"
            fill="#F4F4F5"
            opacity="0.92"
          />
          {/* Headlight Beam */}
          <path
            d="M182 48H186V52H182V48Z"
            fill="#F4F4F5"
          />
          {/* Chassis Rail */}
          <rect x="52" y="54" width="132" height="5" rx="1.5" fill="#18181B" />
          {/* Rear Exhaust Pipe */}
          <rect x="50" y="51" width="5" height="4" rx="1" fill="#52525B" />
        </g>

        {/* Wheels */}
        <g>
          {/* Rear Trailer Wheel 1 */}
          <circle cx="74" cy="61" r="7" fill="#18181B" />
          <circle cx="74" cy="61" r="2.6" fill="#E4E4E7" />
          {/* Rear Trailer Wheel 2 */}
          <circle cx="92" cy="61" r="7" fill="#18181B" />
          <circle cx="92" cy="61" r="2.6" fill="#E4E4E7" />
          {/* Front Cab Wheel */}
          <circle cx="165" cy="61" r="7" fill="#18181B" />
          <circle cx="165" cy="61" r="2.6" fill="#E4E4E7" />
        </g>
      </svg>

      {message && (
        <p className={cn('font-medium text-[#18181B]', compact ? 'text-xs' : 'text-sm')}>
          {message}
        </p>
      )}
      {subtext && (
        <p className="text-xs text-[#71717A] max-w-sm">
          {subtext}
        </p>
      )}
      {!message && <span className="sr-only">Loading...</span>}
    </div>
  );
}

export default TruckLoader;
