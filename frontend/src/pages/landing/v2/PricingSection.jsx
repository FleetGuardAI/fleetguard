import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, Calculator, Check, Minus, Plus } from 'lucide-react';
import { matteButtonClasses } from '@/components/ui/MatteButton';
import { RevealOnScroll } from '@/components/ui/RevealOnScroll';
import { cn } from '@/utils/cn';

const PRICING_TIERS = [
  {
    code: 'STARTER',
    name: 'Starter',
    range: '1–15 trucks',
    price: 299,
    popular: false,
    bullets: [
      'Owner dashboard & action queue',
      'Trip khata & Lorry Receipt (LR) tracking',
      'Diesel bill upload & odometer OCR',
      'Digital document expiry alerts',
      'Driver QR companion (English & हिन्दी)',
    ],
  },
  {
    code: 'GROWTH',
    name: 'Growth',
    range: '5–50 trucks',
    price: 599,
    popular: true,
    bullets: [
      'Everything in Starter, plus:',
      'Live GPS corridor & offline truck alerts',
      'Automated diesel variance & leak audit',
      'Morning 8 AM audio fleet brief',
      'Maintenance schedules & role permissions',
    ],
  },
  {
    code: 'PRO',
    name: 'Pro',
    range: '15+ trucks',
    price: 899,
    popular: false,
    bullets: [
      'Everything in Growth, plus:',
      'Multi-depot mileage intelligence',
      'Custom report views & GST exports',
      'Dedicated WhatsApp pilot onboarding',
      'Priority fleet support SLA',
    ],
  },
];

function formatInr(val) {
  return new Intl.NumberFormat('en-IN').format(val);
}

export function PricingSection() {
  const [trucks, setTrucks] = useState(15);

  return (
    <section
      id="pricing"
      className="bg-[#ECEAE4] border-y border-[#DFDCD4] py-16 sm:py-20 font-v2"
    >
      <div className="mx-auto max-w-[1200px] px-4 sm:px-6 lg:px-8">
        <RevealOnScroll>
          <div className="text-center max-w-2xl mx-auto">
            <h2 className="text-[28px] sm:text-[34px] font-semibold tracking-[-0.02em] text-[#1C1F22]">
              Simple, transparent per-truck pricing.
            </h2>
            <p className="mt-2.5 text-[15px] text-[#525860]">
              All prices are per active truck per month. Applicable GST (18%) billed separately.
            </p>

            {/* Live Truck-Count Stepper */}
            <div className="mx-auto mt-7 inline-flex flex-wrap items-center justify-center gap-4 rounded-[8px] border border-[#E5E2DA] bg-[#FFFFFF] px-4 py-2.5 shadow-v2-card">
              <div className="flex items-center gap-2 text-[13px] font-medium text-[#1C1F22]">
                <Calculator className="h-4 w-4 text-[#2B4C7E]" />
                <span>Estimate monthly cost for</span>
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  aria-label="Decrease truck count"
                  onClick={() => setTrucks((v) => Math.max(1, v - 1))}
                  className="inline-flex h-8 w-8 items-center justify-center rounded-[6px] border border-[#E2DFD7] bg-[#ECEAE4] text-[#1C1F22] hover:bg-[#E4E1D9] transition-colors"
                >
                  <Minus className="h-3.5 w-3.5" />
                </button>
                <input
                  type="number"
                  aria-label="Truck count"
                  min={1}
                  max={5000}
                  value={trucks}
                  onChange={(e) => setTrucks(Math.max(1, parseInt(e.target.value || '1', 10) || 1))}
                  className="w-16 rounded-[6px] border border-[#E2DFD7] bg-[#F5F4F0] px-2 py-1 text-center font-tabular-mono text-[14px] font-semibold text-[#1C1F22] focus:border-[#2B4C7E] focus:bg-white focus:outline-none"
                />
                <button
                  type="button"
                  aria-label="Increase truck count"
                  onClick={() => setTrucks((v) => Math.min(5000, v + 1))}
                  className="inline-flex h-8 w-8 items-center justify-center rounded-[6px] border border-[#E2DFD7] bg-[#ECEAE4] text-[#1C1F22] hover:bg-[#E4E1D9] transition-colors"
                >
                  <Plus className="h-3.5 w-3.5" />
                </button>
                <span className="text-[12px] font-medium text-[#525860]">trucks / mo</span>
              </div>
            </div>
          </div>
        </RevealOnScroll>

        {/* 3 Crisp Tier Cards */}
        <RevealOnScroll delay={80}>
          <div className="mt-10 grid grid-cols-1 lg:grid-cols-3 gap-6 items-stretch">
            {PRICING_TIERS.map((tier) => {
              const monthlyTotal = tier.price * trucks;
              return (
                <div
                  key={tier.code}
                  className={cn(
                    'relative rounded-[8px] bg-[#FFFFFF] p-6 sm:p-7 flex flex-col justify-between transition-all duration-200 hover:-translate-y-0.5 hover:shadow-md',
                    tier.popular
                      ? 'border-2 border-[#1C1F22] shadow-v2-card'
                      : 'border border-[#E5E2DA] shadow-v2-card'
                  )}
                >
                  {tier.popular && (
                    <div className="absolute -top-3 left-6">
                      <span className="inline-flex items-center rounded-[5px] bg-[#1C1F22] px-2.5 py-1 text-[11px] font-medium text-[#F5F4F0]">
                        Most popular
                      </span>
                    </div>
                  )}

                  <div>
                    <div className="flex items-center justify-between gap-2">
                      <h3 className="text-[18px] font-semibold text-[#1C1F22]">{tier.name}</h3>
                      <span className="rounded-[5px] border border-[#E2DFD7] bg-[#F5F4F0] px-2 py-0.5 font-tabular-mono text-[11px] font-medium text-[#525860]">
                        {tier.range}
                      </span>
                    </div>

                    <div className="mt-4 pb-4 border-b border-[#ECEAE4]">
                      <div className="flex items-baseline gap-1.5">
                        <span className="font-tabular-mono text-[32px] font-semibold tracking-tight text-[#1C1F22]">
                          ₹{formatInr(tier.price)}
                        </span>
                        <span className="text-[13px] text-[#525860]">/ truck / month</span>
                      </div>

                      <div className="mt-3 rounded-[6px] border border-[#E2DFD7] bg-[#F5F4F0] px-3 py-2 text-[12px] text-[#525860]">
                        Est. for{' '}
                        <span className="font-tabular-mono font-semibold text-[#1C1F22]">
                          {trucks} trucks
                        </span>
                        :{' '}
                        <span className="font-tabular-mono font-semibold text-[#1C1F22]">
                          ₹{formatInr(monthlyTotal)}/mo
                        </span>{' '}
                        <span className="text-[#6E747C]">(excl. GST)</span>
                      </div>
                    </div>

                    <ul className="mt-5 space-y-2.5">
                      {tier.bullets.map((bullet) => (
                        <li key={bullet} className="flex items-start gap-2.5 text-[13px] text-[#525860]">
                          <span className="mt-0.5 inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-[4px] bg-[#166534]/[0.08] text-[#166534]">
                            <Check className="h-3 w-3" strokeWidth={2.5} />
                          </span>
                          <span>{bullet}</span>
                        </li>
                      ))}
                    </ul>
                  </div>

                  <div className="mt-6">
                    <Link
                      to={`/plans?plan=${tier.code}`}
                      className={matteButtonClasses(
                        tier.popular ? 'primary-dark' : 'secondary-stone',
                        'md',
                        'w-full'
                      )}
                    >
                      <span>Select {tier.name}</span>
                      <ArrowRight className="h-4 w-4" />
                    </Link>
                  </div>
                </div>
              );
            })}
          </div>
        </RevealOnScroll>

        <div className="mt-8 text-center">
          <Link
            to="/plans"
            className="inline-flex items-center gap-1.5 text-[13px] font-medium text-[#2B4C7E] hover:underline"
          >
            <span>Compare all capabilities in detail</span>
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>
      </div>
    </section>
  );
}
