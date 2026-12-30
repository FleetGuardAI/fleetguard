import React, { useState } from 'react';
import { BRAND_NAME } from '@/config/brand';
import { PlateBadge } from '@/components/ui/PlateBadge';
import { StatusTag } from '@/components/ui/StatusTag';
import { RevealOnScroll } from '@/components/ui/RevealOnScroll';
import { cn } from '@/utils/cn';

const BEFORE_TIMELINE = [
  {
    time: '08:00 AM',
    title: '14 driver calls',
    description: 'Where is the truck? No live update, GPS offline since last night.',
  },
  {
    time: '02:30 PM',
    title: 'Scattered WhatsApp pump bills',
    descriptionParts: [
      { text: '210 L', mono: true },
      { text: ' diesel bill uploaded—no time to verify against actual highway km.', mono: false },
    ],
  },
  {
    time: '10:00 PM',
    title: 'Late-night Excel & register khata',
    description:
      'Reconciling freight, tolls, and advances manually while thousands leak every month.',
  },
];

export function BeforeAfterSection() {
  const [mobileView, setMobileView] = useState('before');

  return (
    <section id="before-after" className="bg-[#F5F4F0] py-16 sm:py-20 font-v2">
      <div className="mx-auto max-w-[1200px] px-4 sm:px-6 lg:px-8">
        {/* Header */}
        <RevealOnScroll>
          <div className="max-w-2xl">
            <p className="text-[12px] font-medium text-[#2B4C7E]">The daily difference</p>
            <h2 className="mt-2 text-[28px] sm:text-[34px] font-semibold leading-[1.15] tracking-[-0.02em] text-[#1C1F22]">
              Stop chasing updates. Run your fleet from one calm screen.
            </h2>
          </div>
        </RevealOnScroll>

        {/* Mobile Toggle */}
        <div className="mt-6 md:hidden">
          <div
            role="tablist"
            aria-label="Before and after comparison"
            className="inline-flex rounded-[8px] border border-[#DFDCD4] bg-[#ECEAE4] p-1"
          >
            <button
              type="button"
              role="tab"
              aria-selected={mobileView === 'before'}
              onClick={() => setMobileView('before')}
              className={cn(
                'px-3.5 py-1.5 text-[12px] font-medium rounded-[6px] transition-colors',
                mobileView === 'before'
                  ? 'bg-[#FFFFFF] text-[#1C1F22] shadow-sm'
                  : 'text-[#525860]'
              )}
            >
              Without {BRAND_NAME}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mobileView === 'after'}
              onClick={() => setMobileView('after')}
              className={cn(
                'px-3.5 py-1.5 text-[12px] font-medium rounded-[6px] transition-colors',
                mobileView === 'after'
                  ? 'bg-[#FFFFFF] text-[#1C1F22] shadow-sm'
                  : 'text-[#525860]'
              )}
            >
              With {BRAND_NAME}
            </button>
          </div>
        </div>

        {/* 2-Column Side-by-Side Comparison */}
        <RevealOnScroll delay={80}>
          <div className="mt-6 md:mt-10 grid grid-cols-1 md:grid-cols-2 gap-6 items-stretch">
            {/* Left Card: Without BRAND_NAME */}
            <div
              className={cn(
                'rounded-[8px] border border-[#DFDCD4] bg-[#ECEAE4] p-6 sm:p-7 flex-col justify-between transition-all duration-200 hover:-translate-y-0.5 hover:shadow-md',
                mobileView === 'before' ? 'flex' : 'hidden md:flex'
              )}
            >
              <div>
                <div className="flex flex-wrap items-center justify-between gap-2 pb-4 border-b border-[#DFDCD4]">
                  <h3 className="text-[17px] font-semibold text-[#1C1F22]">
                    Without {BRAND_NAME}
                  </h3>
                  <StatusTag status="leak" label="Daily leakage" />
                </div>

                <div className="mt-5 space-y-5">
                  {BEFORE_TIMELINE.map((item) => (
                    <div key={item.time} className="flex items-start gap-4">
                      <span className="font-tabular-mono text-[12px] font-medium text-[#525860] w-[68px] shrink-0 pt-0.5">
                        {item.time}
                      </span>
                      <div className="min-w-0">
                        <h4 className="text-[14px] font-semibold text-[#1C1F22]">{item.title}</h4>
                        <p className="mt-1 text-[13px] leading-[1.55] text-[#525860]">
                          {item.descriptionParts
                            ? item.descriptionParts.map((part, i) =>
                                part.mono ? (
                                  <span key={i} className="font-tabular-mono font-medium text-[#1C1F22]">
                                    {part.text}
                                  </span>
                                ) : (
                                  <React.Fragment key={i}>{part.text}</React.Fragment>
                                )
                              )
                            : item.description}
                        </p>
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              <div className="mt-6 pt-4 border-t border-[#DFDCD4] font-tabular-mono text-[13px] font-medium text-[#B91C1C]">
                Result: ₹40,000+ monthly hidden fuel and time loss
              </div>
            </div>

            {/* Right Card: With BRAND_NAME */}
            <div
              className={cn(
                'rounded-[8px] border border-[#E5E2DA] border-t-[3px] border-t-[#166534] bg-[#FFFFFF] p-6 sm:p-7 shadow-v2-card flex-col justify-between transition-all duration-200 hover:-translate-y-0.5 hover:shadow-md',
                mobileView === 'after' ? 'flex' : 'hidden md:flex'
              )}
            >
              <div>
                <div className="flex flex-wrap items-center justify-between gap-2 pb-4 border-b border-[#ECEAE4]">
                  <h3 className="text-[17px] font-semibold text-[#1C1F22]">
                    With {BRAND_NAME}
                  </h3>
                  <StatusTag status="verified" label="Full control" />
                </div>

                <div className="mt-5 space-y-5">
                  {/* 08:00 AM */}
                  <div className="flex items-start gap-4">
                    <span className="font-tabular-mono text-[12px] font-medium text-[#525860] w-[68px] shrink-0 pt-0.5">
                      08:00 AM
                    </span>
                    <div className="min-w-0">
                      <h4 className="text-[14px] font-semibold text-[#1C1F22]">
                        15-second morning audio brief
                      </h4>
                      <p className="mt-1 text-[13px] leading-[1.55] text-[#525860]">
                        Hear running trucks, idle halts, and offline units before your day starts.
                      </p>
                    </div>
                  </div>

                  {/* 02:30 PM */}
                  <div className="flex items-start gap-4">
                    <span className="font-tabular-mono text-[12px] font-medium text-[#525860] w-[68px] shrink-0 pt-0.5">
                      02:30 PM
                    </span>
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <h4 className="text-[14px] font-semibold text-[#1C1F22]">
                          1 flagged alert—instant action
                        </h4>
                        <StatusTag status="leak" label="Leak flagged" size="xs" />
                      </div>
                      <p className="mt-1.5 text-[13px] leading-[1.6] text-[#525860]">
                        <PlateBadge plate="UP 12 AZ 2390" size="sm" className="mr-1.5 align-middle" />
                        flagged{' '}
                        <span className="font-tabular-mono font-semibold text-[#B91C1C]">+108 L</span>{' '}
                        fuel variance. Hold settlement from your phone.
                      </p>
                    </div>
                  </div>

                  {/* 10:00 PM */}
                  <div className="flex items-start gap-4">
                    <span className="font-tabular-mono text-[12px] font-medium text-[#525860] w-[68px] shrink-0 pt-0.5">
                      10:00 PM
                    </span>
                    <div className="min-w-0">
                      <h4 className="text-[14px] font-semibold text-[#1C1F22]">
                        One-tap trip settlement
                      </h4>
                      <p className="mt-1 text-[13px] leading-[1.55] text-[#525860]">
                        Freight, diesel, tolls, and driver khata reconciled automatically.
                      </p>
                    </div>
                  </div>
                </div>
              </div>

              <div className="mt-6 pt-4 border-t border-[#ECEAE4] font-tabular-mono text-[13px] font-medium text-[#166534]">
                Result: 10 minutes a day—zero manual follow-ups
              </div>
            </div>
          </div>
        </RevealOnScroll>
      </div>
    </section>
  );
}
