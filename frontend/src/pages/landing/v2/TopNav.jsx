import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { Menu, X } from 'lucide-react';
import { BRAND_NAME } from '@/config/brand';
import { MatteButton, matteButtonClasses } from '@/components/ui/MatteButton';

function HighwayMark() {
  return (
    <svg
      width="20"
      height="20"
      viewBox="0 0 24 24"
      fill="none"
      aria-hidden="true"
      className="shrink-0 text-[#F5F4F0]"
    >
      <path
        d="M8.5 4L4 20M15.5 4L20 20"
        stroke="currentColor"
        strokeWidth="1.75"
        strokeLinecap="round"
      />
      <path
        d="M12 5V8M12 11V14M12 17V20"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        opacity="0.7"
      />
    </svg>
  );
}

const NAV_ANCHORS = [
  { label: 'How it works', href: '#how-it-works' },
  { label: 'Before & after', href: '#before-after' },
  { label: 'Calculator', href: '#calculator' },
  { label: 'Pricing', href: '#pricing' },
];

export function TopNav({ onBookDemo }) {
  const [mobileOpen, setMobileOpen] = useState(false);

  const handleAnchorClick = (e, href) => {
    e.preventDefault();
    setMobileOpen(false);
    const target = document.querySelector(href);
    if (target) {
      target.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  };

  return (
    <header className="sticky top-0 z-50 h-16 bg-[#1C1F22]/95 backdrop-blur-sm border-b border-white/[0.08] font-v2">
      <div className="mx-auto flex h-full max-w-[1200px] items-center justify-between px-4 sm:px-6 lg:px-8">
        {/* Left: Brand */}
        <a
          href="#top"
          onClick={(e) => {
            e.preventDefault();
            window.scrollTo({ top: 0, behavior: 'smooth' });
          }}
          className="flex items-center gap-2.5 text-[#F5F4F0] hover:opacity-90 transition-opacity shrink-0"
        >
          <HighwayMark />
          <span className="text-[15px] font-semibold tracking-[-0.01em]">{BRAND_NAME}</span>
        </a>

        {/* Center: Smooth-scroll anchors */}
        <nav
          aria-label="Primary navigation"
          className="hidden lg:flex items-center gap-7 text-[13px] font-medium text-[#F5F4F0]/75"
        >
          {NAV_ANCHORS.map((item) => (
            <a
              key={item.href}
              href={item.href}
              onClick={(e) => handleAnchorClick(e, item.href)}
              className="py-1 text-[#F5F4F0]/75 hover:text-[#F5F4F0] transition-colors whitespace-nowrap"
            >
              {item.label}
            </a>
          ))}
        </nav>

        {/* Right: Actions */}
        <div className="hidden lg:flex items-center gap-2.5 shrink-0">
          <Link to="/login" className={matteButtonClasses('outline-dark', 'sm')}>
            Owner login
          </Link>
          <MatteButton variant="primary-inverted" size="sm" onClick={onBookDemo}>
            Book demo
          </MatteButton>
        </div>

        {/* Mobile menu button */}
        <button
          type="button"
          aria-label={mobileOpen ? 'Close navigation menu' : 'Open navigation menu'}
          aria-expanded={mobileOpen}
          onClick={() => setMobileOpen((prev) => !prev)}
          className="lg:hidden inline-flex h-9 w-9 items-center justify-center rounded-[8px] border border-white/[0.14] text-[#F5F4F0] hover:bg-white/[0.06]"
        >
          {mobileOpen ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
        </button>
      </div>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="lg:hidden border-b border-white/[0.08] bg-[#1C1F22] px-4 py-4 space-y-3">
          <div className="flex flex-col gap-1">
            {NAV_ANCHORS.map((item) => (
              <a
                key={item.href}
                href={item.href}
                onClick={(e) => handleAnchorClick(e, item.href)}
                className="px-3 py-2 text-[14px] font-medium text-[#F5F4F0]/85 rounded-[8px] hover:bg-white/[0.05]"
              >
                {item.label}
              </a>
            ))}
          </div>
          <div className="flex items-center gap-2.5 pt-2 border-t border-white/[0.08]">
            <Link
              to="/login"
              onClick={() => setMobileOpen(false)}
              className={matteButtonClasses('outline-dark', 'md', 'flex-1')}
            >
              Owner login
            </Link>
            <MatteButton
              variant="primary-inverted"
              size="md"
              className="flex-1"
              onClick={() => {
                setMobileOpen(false);
                onBookDemo?.();
              }}
            >
              Book demo
            </MatteButton>
          </div>
        </div>
      )}
    </header>
  );
}
