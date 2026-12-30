import React, { useState } from 'react';
import { RevealOnScroll } from '@/components/ui/RevealOnScroll';
import { cn } from '@/utils/cn';

export function EkFleetShowcase() {
  const [lang, setLang] = useState('en');

  return (
    <section
      id="same-fleet-same-truth"
      className="bg-[#F5F4F0] py-16 sm:py-20 font-v2 overflow-x-clip"
    >
      <div className="mx-auto max-w-[1200px] px-4 sm:px-6 lg:px-8">
        {/* Header */}
        <RevealOnScroll>
          <div className="text-center max-w-2xl mx-auto">
            <p className="text-[12px] font-medium text-[#2B4C7E]">Same fleet, same truth</p>
            <h2 className="mt-2 text-[28px] sm:text-[34px] font-semibold leading-[1.15] tracking-[-0.02em] text-[#1C1F22]">
              One fleet. Two operating surfaces.
            </h2>
            <p className="mt-3 text-[15px] leading-[1.6] text-[#525860]">
              Same data. Same context. A calmer way for drivers and owners to work.
            </p>
          </div>
        </RevealOnScroll>

        {/* Side-by-Side Showcase using real PNG mockups */}
        <RevealOnScroll delay={80}>
          <div className="mt-12 grid grid-cols-1 lg:grid-cols-12 gap-8 lg:gap-4 items-center">
            {/* Left: Driver App Phone Frame + English | हिन्दी toggle (4 cols) */}
            <div className="lg:col-span-4 flex flex-col items-center">
              <div
                role="group"
                aria-label="Driver app showcase language"
                className="mb-4 inline-flex rounded-[8px] border border-[#DFDCD4] bg-[#ECEAE4] p-0.5"
              >
                <button
                  type="button"
                  onClick={() => setLang('en')}
                  className={cn(
                    'px-3.5 py-1.5 text-[12px] font-medium rounded-[6px] transition-colors',
                    lang === 'en'
                      ? 'bg-[#FFFFFF] text-[#1C1F22] shadow-sm'
                      : 'text-[#525860] hover:text-[#1C1F22]'
                  )}
                >
                  English
                </button>
                <button
                  type="button"
                  onClick={() => setLang('hi')}
                  className={cn(
                    'px-3.5 py-1.5 text-[12px] font-medium rounded-[6px] transition-colors',
                    lang === 'hi'
                      ? 'bg-[#FFFFFF] text-[#1C1F22] shadow-sm'
                      : 'text-[#525860] hover:text-[#1C1F22]'
                  )}
                >
                  हिन्दी
                </button>
              </div>

              <div className="w-[230px] sm:w-[250px] rounded-[28px] bg-[#14171A] p-[7px] border border-[#1C1F22] shadow-v2-frame transition-transform duration-200 hover:-translate-y-0.5">
                <div className="relative aspect-[9/19] w-full overflow-hidden rounded-[21px] bg-[#F5F4F0]">
                  <img
                    src="/mockups/driver-app-en.png"
                    alt="Driver mobile app in English"
                    className={cn(
                      'absolute inset-0 h-full w-full object-cover object-top transition-opacity duration-300',
                      lang === 'en' ? 'opacity-100' : 'opacity-0 pointer-events-none'
                    )}
                  />
                  <img
                    src="/mockups/driver-app-hi.png"
                    alt="Driver mobile app in Hindi"
                    className={cn(
                      'absolute inset-0 h-full w-full object-cover object-top transition-opacity duration-300',
                      lang === 'hi' ? 'opacity-100' : 'opacity-0 pointer-events-none'
                    )}
                  />
                </div>
              </div>

              <p className="mt-5 max-w-[290px] text-center text-[13px] leading-[1.55] text-[#525860]">
                <span className="font-semibold text-[#1C1F22]">Driver app</span> — Simple tools for the highway. Upload diesel bills, odometer photos, and Lorry Receipt (LR) proof in English or Hindi.
              </p>
            </div>

            {/* Center Connector (2 cols) */}
            <div className="lg:col-span-2 flex flex-col items-center justify-center py-2">
              <div className="hidden lg:flex w-full items-center">
                <div className="h-[1px] flex-1 bg-[#DFDCD4]" />
                <span className="mx-2 rounded-[5px] border border-[#E2DFD7] bg-white px-2.5 py-1 text-[11px] font-medium text-[#1C1F22] whitespace-nowrap shadow-sm">
                  Same fleet · Same truth
                </span>
                <div className="h-[1px] flex-1 bg-[#DFDCD4]" />
              </div>

              <div className="lg:hidden flex flex-col items-center gap-2">
                <div className="h-5 w-[1px] bg-[#DFDCD4]" />
                <span className="rounded-[5px] border border-[#E2DFD7] bg-white px-3 py-1 text-[11px] font-medium text-[#1C1F22] shadow-sm">
                  Same fleet · Same truth
                </span>
                <div className="h-5 w-[1px] bg-[#DFDCD4]" />
              </div>
            </div>

            {/* Right: Owner Command Center Browser Frame (6 cols) */}
            <div className="lg:col-span-6 flex flex-col items-center lg:items-stretch">
              <div className="w-full rounded-xl bg-[#14171A] border border-white/10 shadow-v2-frame overflow-hidden transition-transform duration-200 hover:-translate-y-0.5">
                <div className="h-8 bg-[#1C1F22] border-b border-white/[0.08] px-3.5 flex items-center justify-between">
                  <div className="flex items-center gap-1.5">
                    <span className="h-2 w-2 rounded-full bg-white/25" />
                    <span className="h-2 w-2 rounded-full bg-white/25" />
                    <span className="h-2 w-2 rounded-full bg-white/25" />
                  </div>
                  <span className="text-[11px] text-[#A8ADB5]">Owner command center</span>
                  <span className="w-8" />
                </div>

                <div className="aspect-[16/10] w-full overflow-hidden bg-[#1C1F22]">
                  <img
                    src="/mockups/dashboard-today.png"
                    alt="Owner command center dashboard Today view"
                    className="h-full w-full object-cover object-top block"
                  />
                </div>
              </div>

              <p className="mt-5 max-w-[460px] text-center lg:text-left text-[13px] leading-[1.55] text-[#525860]">
                <span className="font-semibold text-[#1C1F22]">Owner dashboard & app</span> — Full visibility and control. Catch diesel leaks, call drivers, and settle trip khata in one tap.
              </p>
            </div>
          </div>
        </RevealOnScroll>
      </div>
    </section>
  );
}
