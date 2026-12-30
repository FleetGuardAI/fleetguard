import React from 'react';
import { RevealOnScroll } from '@/components/ui/RevealOnScroll';

const STEPS = [
  {
    number: '01',
    title: 'Add your trucks',
    description: 'Enter plate numbers or upload RC photos.',
  },
  {
    number: '02',
    title: 'Drivers join via QR',
    description: 'Works in English or Hindi, no passwords or training.',
  },
  {
    number: '03',
    title: 'Approve from your phone',
    description: 'Your first fuel audit runs on day one.',
  },
];

export function OnboardingStrip() {
  return (
    <section id="how-it-works" className="bg-[#F5F4F0] py-14 sm:py-16 font-v2">
      <div className="mx-auto max-w-[1200px] px-4 sm:px-6 lg:px-8">
        <RevealOnScroll>
          <div className="grid grid-cols-1 md:grid-cols-3 divide-y md:divide-y-0 md:divide-x divide-[#E2DFD7]">
            {STEPS.map((step, idx) => (
              <div
                key={step.number}
                className={
                  idx === 0
                    ? 'py-4 md:py-2 md:pr-8'
                    : idx === 1
                      ? 'py-4 md:py-2 md:px-8'
                      : 'py-4 md:py-2 md:pl-8'
                }
              >
                <h3 className="text-[16px] font-semibold text-[#1C1F22]">
                  <span className="font-tabular-mono text-[#525860] mr-1.5">{step.number} /</span>
                  {step.title}
                </h3>
                <p className="mt-1.5 text-[14px] leading-[1.55] text-[#525860]">
                  {step.description}
                </p>
              </div>
            ))}
          </div>
        </RevealOnScroll>
      </div>
    </section>
  );
}
