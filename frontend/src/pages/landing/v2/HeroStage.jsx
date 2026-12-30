import React, { useState } from 'react';
import { Camera, ChevronRight, Languages, PhoneCall } from 'lucide-react';
import { BRAND_NAME } from '@/config/brand';
import { MatteButton } from '@/components/ui/MatteButton';
import { cn } from '@/utils/cn';

const TABS = [
  { id: 'dashboard', label: 'Dashboard' },
  { id: 'live-gps', label: 'Live GPS' },
  { id: 'driver-app', label: 'Driver app' },
];

const DRIVER_HIGHLIGHTS = [
  {
    icon: Languages,
    title: 'English or हिन्दी — in one tap',
    description: 'Drivers operate in the language they trust, with zero training.',
  },
  {
    icon: Camera,
    title: 'Camera-first odometer & diesel receipt',
    description: 'Pump bills are checked automatically against live GPS highway distance.',
  },
  {
    icon: PhoneCall,
    title: 'Direct owner call & highway SOS',
    description: 'Drivers reach you in one tap whenever a breakdown or route issue hits.',
  },
];

export function HeroStage({ onStartPilot, onWatchDemo }) {
  const [activeTab, setActiveTab] = useState('dashboard');
  const [driverLang, setDriverLang] = useState('en');

  const isDriverTab = activeTab === 'driver-app';

  return (
    <section id="top" className="relative font-v2 overflow-x-clip">
      {/* Split #1C1F22 Graphite Hero -> #F5F4F0 Warm Paper below */}
      <div className="relative bg-[#1C1F22] pt-8 sm:pt-12 pb-12 sm:pb-16">
        {/* Highway truck photo layer with directional matte graphite scrim */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 bg-cover bg-center opacity-[0.26]"
          style={{ backgroundImage: "url('/assets/hero-truck-bg.jpg')" }}
        />
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 bg-gradient-to-r from-[#1C1F22] via-[#1C1F22]/85 to-[#1C1F22]/75"
        />
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 bg-gradient-to-b from-[#1C1F22]/60 via-transparent to-[#1C1F22]/90"
        />

        {/* Subtle architectural dot-grid overlay */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 opacity-[0.06]"
          style={{
            backgroundImage:
              'radial-gradient(rgba(245, 244, 240, 0.85) 1px, transparent 1px)',
            backgroundSize: '24px 24px',
          }}
        />

        {/* Warm Paper transition band at bottom */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-x-0 bottom-0 h-24 sm:h-32 bg-[#F5F4F0]"
        />

        <div className="relative z-10 mx-auto max-w-[1200px] px-4 sm:px-6 lg:px-8">
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 lg:gap-10 items-start">
            {/* Left (40% -> 5 cols) */}
            <div className="lg:col-span-5 pt-2 sm:pt-4 lg:pt-6 pb-2 lg:pb-28">
              {/* Live status tag with pulsing pine-green dot */}
              <div className="inline-flex items-center gap-2 rounded-[5px] border border-white/[0.16] bg-[#1C1F22]/80 backdrop-blur-sm px-2.5 py-1 text-[12px] font-medium text-[#F5F4F0]/90 mb-5">
                <span className="h-2 w-2 rounded-full bg-[#166534] animate-pulse shrink-0" />
                <span>Live fleet intelligence · Built for Indian highways</span>
              </div>

              <h1 className="text-[34px] sm:text-[42px] lg:text-[46px] font-semibold leading-[1.09] tracking-[-0.025em] text-[#F5F4F0]">
                Know what every truck burns, owes, and earns.
              </h1>
              <p className="mt-4 text-[16px] leading-relaxed text-[#D0D4DA] max-w-[440px]">
                Catch diesel leaks, spot offline trucks, and settle trip khata in one tap. Built for Indian fleet owners—without software headaches.
              </p>

              <div className="mt-7 flex flex-wrap items-center gap-3">
                <MatteButton variant="primary-inverted" size="lg" onClick={onStartPilot}>
                  Start free pilot
                </MatteButton>
                <MatteButton
                  variant="outline-dark"
                  size="lg"
                  onClick={onWatchDemo}
                  iconRight={<ChevronRight className="h-4 w-4 opacity-75" />}
                >
                  Watch 90s demo
                </MatteButton>
              </div>
            </div>

            {/* Right (60% -> 7 cols): Real High-Res Mockup Stage */}
            <div className="lg:col-span-7 relative">
              {/* Soft radial spotlight behind the product stage */}
              <div
                aria-hidden="true"
                className="pointer-events-none absolute -inset-6 rounded-full bg-[#2B4C7E]/15 blur-3xl"
              />

              <div className="relative z-10">
                {/* Segmented Tab Switcher above frame */}
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                  <div
                    role="tablist"
                    aria-label="Product stage views"
                    className="inline-flex rounded-[8px] border border-white/[0.12] bg-[#16181B]/95 p-1"
                  >
                    {TABS.map((tab) => {
                      const isActive = activeTab === tab.id;
                      return (
                        <button
                          key={tab.id}
                          type="button"
                          role="tab"
                          aria-selected={isActive}
                          onClick={() => setActiveTab(tab.id)}
                          className={cn(
                            'px-3 py-1.5 text-[12px] font-medium rounded-[6px] transition-colors whitespace-nowrap',
                            isActive
                              ? 'bg-[#F5F4F0] text-[#1C1F22]'
                              : 'text-[#F5F4F0]/70 hover:text-[#F5F4F0]'
                          )}
                        >
                          {tab.label}
                        </button>
                      );
                    })}
                  </div>
                  <span className="text-[11px] text-[#F5F4F0]/65">Click a tab to explore</span>
                </div>

                {/* Stage Frame */}
                <div className="relative pb-4 sm:pb-8">
                  {!isDriverTab ? (
                    <div className="relative">
                      {/* Desktop Browser/Monitor Frame */}
                      <div className="w-full rounded-xl bg-[#14171A] p-1.5 sm:p-2 border border-white/10 shadow-2xl overflow-hidden">
                        <div className="relative aspect-[16/10] w-full overflow-hidden rounded-[8px] bg-[#1C1F22]">
                          <img
                            src="/mockups/dashboard-today.png"
                            alt={`${BRAND_NAME} Today dashboard view`}
                            className={cn(
                              'absolute inset-0 h-full w-full object-cover object-top transition-opacity duration-300',
                              activeTab === 'dashboard' ? 'opacity-100' : 'opacity-0 pointer-events-none'
                            )}
                          />
                          <img
                            src="/mockups/dashboard-gps.png"
                            alt={`${BRAND_NAME} Live GPS fleet tracking view`}
                            className={cn(
                              'absolute inset-0 h-full w-full object-cover object-top transition-opacity duration-300',
                              activeTab === 'live-gps' ? 'opacity-100' : 'opacity-0 pointer-events-none'
                            )}
                          />
                        </div>
                      </div>

                      {/* Overlapping Mobile Owner App Frame anchored to far bottom-left edge */}
                      <div
                        className={cn(
                          'hidden sm:block absolute -left-6 -bottom-8 w-[22%] z-20 transition-all duration-300',
                          activeTab === 'live-gps' ? 'opacity-85 scale-[0.97]' : 'opacity-100 scale-100'
                        )}
                      >
                        <div className="rounded-[20px] bg-[#14171A] p-[5px] border border-white/15 shadow-2xl overflow-hidden">
                          <img
                            src="/mockups/owner-app.png"
                            alt={`${BRAND_NAME} Owner mobile app Today screen`}
                            className="w-full h-auto block rounded-[15px] object-cover object-top"
                          />
                        </div>
                      </div>
                    </div>
                  ) : (
                    /* Driver App 2-Column Dark Matte Stage */
                    <div className="rounded-xl bg-[#14171A] p-4 sm:p-6 border border-white/10 shadow-2xl overflow-hidden">
                      <div className="grid grid-cols-1 md:grid-cols-12 gap-6 items-center">
                        {/* Left (45% -> 5 cols): Language switcher + Crisp larger phone frame */}
                        <div className="md:col-span-5 flex flex-col items-center">
                          <div
                            role="group"
                            aria-label="Driver app language"
                            className="mb-3.5 inline-flex rounded-[8px] border border-white/[0.14] bg-[#1C1F22] p-0.5"
                          >
                            <button
                              type="button"
                              onClick={() => setDriverLang('en')}
                              className={cn(
                                'px-3 py-1 text-[12px] font-medium rounded-[6px] transition-colors',
                                driverLang === 'en'
                                  ? 'bg-[#F5F4F0] text-[#1C1F22]'
                                  : 'text-[#F5F4F0]/70 hover:text-[#F5F4F0]'
                              )}
                            >
                              English
                            </button>
                            <button
                              type="button"
                              onClick={() => setDriverLang('hi')}
                              className={cn(
                                'px-3 py-1 text-[12px] font-medium rounded-[6px] transition-colors',
                                driverLang === 'hi'
                                  ? 'bg-[#F5F4F0] text-[#1C1F22]'
                                  : 'text-[#F5F4F0]/70 hover:text-[#F5F4F0]'
                              )}
                            >
                              हिन्दी
                            </button>
                          </div>

                          <div className="w-[195px] sm:w-[215px] rounded-[26px] bg-[#1C1F22] p-[6px] border border-white/15 shadow-2xl">
                            <div className="relative aspect-[9/19] w-full overflow-hidden rounded-[20px] bg-[#F5F4F0]">
                              <img
                                src="/mockups/driver-app-en.png"
                                alt={`${BRAND_NAME} Driver app in English`}
                                className={cn(
                                  'absolute inset-0 h-full w-full object-cover object-top transition-opacity duration-300',
                                  driverLang === 'en' ? 'opacity-100' : 'opacity-0 pointer-events-none'
                                )}
                              />
                              <img
                                src="/mockups/driver-app-hi.png"
                                alt={`${BRAND_NAME} Driver app in Hindi`}
                                className={cn(
                                  'absolute inset-0 h-full w-full object-cover object-top transition-opacity duration-300',
                                  driverLang === 'hi' ? 'opacity-100' : 'opacity-0 pointer-events-none'
                                )}
                              />
                            </div>
                          </div>
                        </div>

                        {/* Right (55% -> 7 cols): 3 Scannable English highlight rows */}
                        <div className="md:col-span-7 divide-y divide-white/[0.08]">
                          {DRIVER_HIGHLIGHTS.map((item) => {
                            const Icon = item.icon;
                            return (
                              <div key={item.title} className="py-4 first:pt-0 last:pb-0 flex items-start gap-3.5">
                                <span className="mt-0.5 inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-[8px] border border-white/[0.12] bg-[#1C1F22] text-[#D9A11B]">
                                  <Icon className="h-4 w-4" />
                                </span>
                                <div>
                                  <h3 className="text-[14px] font-semibold text-[#F5F4F0]">
                                    {item.title}
                                  </h3>
                                  <p className="mt-1 text-[13px] leading-[1.55] text-[#A8ADB5]">
                                    {item.description}
                                  </p>
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    </div>
                  )}
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
