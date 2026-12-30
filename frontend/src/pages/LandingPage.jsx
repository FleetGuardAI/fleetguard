import React, { useState } from 'react';
import { TopNav } from './landing/v2/TopNav';
import { HeroStage } from './landing/v2/HeroStage';
import { BeforeAfterSection } from './landing/v2/BeforeAfterSection';
import { ManualCostCalculator } from './landing/v2/ManualCostCalculator';
import { EkFleetShowcase } from './landing/v2/EkFleetShowcase';
import { BentoOperationsGrid } from './landing/v2/BentoOperationsGrid';
import { PricingSection } from './landing/v2/PricingSection';
import { OnboardingStrip } from './landing/v2/OnboardingStrip';
import { GraphiteFooter } from './landing/v2/GraphiteFooter';
import { LegalInfoModal, PilotDemoModal, WatchDemoModal } from './landing/v2/LandingModals';

export default function LandingPage() {
  const [pilotModal, setPilotModal] = useState({ open: false, mode: 'pilot' });
  const [demoTourOpen, setDemoTourOpen] = useState(false);
  const [legalKind, setLegalKind] = useState(null);

  return (
    <div className="min-h-screen bg-[#F5F4F0] text-[#1C1F22] font-v2 antialiased selection:bg-[#2B4C7E]/15 selection:text-[#1C1F22]">
      {/* 1. Sticky TopNav */}
      <TopNav onBookDemo={() => setPilotModal({ open: true, mode: 'demo' })} />

      <main>
        {/* 2. Hero with Overlapping Desktop + Mobile Mockup */}
        <HeroStage
          onStartPilot={() => setPilotModal({ open: true, mode: 'pilot' })}
          onWatchDemo={() => setDemoTourOpen(true)}
        />

        {/* 3. Before & After Comparison */}
        <BeforeAfterSection />

        {/* 4. Interactive Manual Cost & Leak Calculator */}
        <ManualCostCalculator />

        {/* 5. Same Fleet, Same Truth — Side-by-Side Mockup Showcase */}
        <EkFleetShowcase />

        {/* 6. Daily Automation Bento + Real Per-Truck Pricing + Onboarding */}
        <BentoOperationsGrid />
        <PricingSection />
        <OnboardingStrip />
      </main>

      {/* Closing Graphite CTA & Minimal Footer */}
      <GraphiteFooter
        onStartPilot={() => setPilotModal({ open: true, mode: 'pilot' })}
        onOpenLegal={(kind) => setLegalKind(kind)}
      />

      {/* Interactive Modals */}
      <PilotDemoModal
        open={pilotModal.open}
        mode={pilotModal.mode}
        onClose={() => setPilotModal((prev) => ({ ...prev, open: false }))}
      />
      <WatchDemoModal
        open={demoTourOpen}
        onClose={() => setDemoTourOpen(false)}
        onStartPilot={() => setPilotModal({ open: true, mode: 'pilot' })}
      />
      <LegalInfoModal kind={legalKind} onClose={() => setLegalKind(null)} />
    </div>
  );
}
