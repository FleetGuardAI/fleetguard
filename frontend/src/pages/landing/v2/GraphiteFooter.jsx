import React from 'react';
import { Link } from 'react-router-dom';
import { BRAND_CONFIG, BRAND_NAME } from '@/config/brand';
import { MatteButton } from '@/components/ui/MatteButton';

export function GraphiteFooter({ onStartPilot, onOpenLegal }) {
  const scrollToSection = (e, id) => {
    e.preventDefault();
    const target = document.querySelector(id);
    if (target) {
      target.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  };

  return (
    <footer className="v2-graphite-sheen text-[#F5F4F0] font-v2">
      {/* Closing Graphite CTA Band */}
      <div className="mx-auto max-w-[1200px] px-4 sm:px-6 lg:px-8 py-14 sm:py-16">
        <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-6">
          <div>
            <h2 className="text-[26px] sm:text-[32px] font-semibold tracking-[-0.02em] text-[#F5F4F0]">
              Run your fleet from one calm screen.
            </h2>
            <p className="mt-2 text-[15px] text-[#A8ADB5]">
              Start a guided pilot for your trucks directly on WhatsApp.
            </p>
          </div>
          <div className="shrink-0">
            <MatteButton variant="primary-inverted" size="lg" onClick={onStartPilot}>
              Start free pilot
            </MatteButton>
          </div>
        </div>
      </div>

      {/* 1px Hairline Divider + Minimal Footer */}
      <div className="border-t border-white/[0.08]">
        <div className="mx-auto max-w-[1200px] px-4 sm:px-6 lg:px-8 py-6 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 text-[13px] text-[#A8ADB5]">
          <div className="flex items-center gap-2">
            <span className="font-medium text-[#F5F4F0]/90">{BRAND_NAME}</span>
            <span aria-hidden="true">·</span>
            <span>© {BRAND_CONFIG.copyrightYear}</span>
          </div>

          <nav aria-label="Footer navigation" className="flex flex-wrap items-center gap-5">
            <a
              href="#how-it-works"
              onClick={(e) => scrollToSection(e, '#how-it-works')}
              className="hover:text-[#F5F4F0] transition-colors"
            >
              How it works
            </a>
            <Link to="/login" className="hover:text-[#F5F4F0] transition-colors">
              Owner login
            </Link>
            <button
              type="button"
              onClick={() => onOpenLegal?.('privacy')}
              className="hover:text-[#F5F4F0] transition-colors"
            >
              Privacy
            </button>
            <button
              type="button"
              onClick={() => onOpenLegal?.('terms')}
              className="hover:text-[#F5F4F0] transition-colors"
            >
              Terms
            </button>
          </nav>
        </div>
      </div>
    </footer>
  );
}
