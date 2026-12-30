import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { CheckCircle2, Play, X } from 'lucide-react';
import { BRAND_CONFIG, BRAND_NAME } from '@/config/brand';
import { MatteButton, matteButtonClasses } from '@/components/ui/MatteButton';
import { PlateBadge } from '@/components/ui/PlateBadge';
import { StatusTag } from '@/components/ui/StatusTag';
import { cn } from '@/utils/cn';

export function PilotDemoModal({ open, mode = 'pilot', onClose }) {
  const [name, setName] = useState('');
  const [phone, setPhone] = useState('');
  const [fleetBand, setFleetBand] = useState('5–15 trucks');
  const [submitted, setSubmitted] = useState(false);

  useEffect(() => {
    if (!open) return;
    setSubmitted(false);
    const onKeyDown = (e) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const isDemo = mode === 'demo';

  const handleSubmit = (e) => {
    e.preventDefault();
    setSubmitted(true);
  };

  return (
    <div
      className="fixed inset-0 z-[120] flex items-center justify-center bg-[#1C1F22]/70 backdrop-blur-sm p-4 font-v2"
      role="dialog"
      aria-modal="true"
      aria-labelledby="pilot-modal-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="w-full max-w-md rounded-[8px] border border-[#E5E2DA] bg-[#FFFFFF] p-6 text-[#1C1F22] shadow-v2-frame">
        <div className="flex items-start justify-between gap-4">
          <div>
            <p className="text-[12px] font-medium text-[#525860]">{BRAND_NAME}</p>
            <h2 id="pilot-modal-title" className="mt-1 text-[20px] font-semibold text-[#1C1F22]">
              {isDemo ? 'Book a live walkthrough' : 'Start a guided free pilot'}
            </h2>
          </div>
          <button
            type="button"
            aria-label="Close modal"
            onClick={onClose}
            className="rounded-[6px] p-1 text-[#6E747C] hover:bg-[#ECEAE4] hover:text-[#1C1F22]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {submitted ? (
          <div className="mt-5 space-y-4">
            <div className="rounded-[8px] border border-[#166534]/25 bg-[#166534]/[0.06] p-4 flex items-start gap-3">
              <CheckCircle2 className="h-5 w-5 text-[#166534] shrink-0 mt-0.5" />
              <div className="text-[13px] leading-[1.55] text-[#1C1F22]">
                <p className="font-semibold">Pilot request prepared for {name || 'your fleet'}</p>
                <p className="mt-1 text-[#525860]">
                  Our onboarding team will reach out on <span className="font-tabular-mono">{phone}</span> for your{' '}
                  <span>{fleetBand}</span> setup, or you can select a plan directly below.
                </p>
              </div>
            </div>
            <div className="flex items-center justify-end gap-2">
              <Link
                to="/plans"
                onClick={onClose}
                className={matteButtonClasses('secondary-stone', 'md')}
              >
                Explore plans
              </Link>
              <MatteButton variant="primary-dark" size="md" onClick={onClose}>
                Done
              </MatteButton>
            </div>
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="mt-5 space-y-4">
            <label className="block">
              <span className="text-[12px] font-medium text-[#525860]">Owner or manager name</span>
              <input
                type="text"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Suryansh Chaudhary"
                className="mt-1.5 w-full rounded-[8px] border border-[#E2DFD7] bg-[#F5F4F0] px-3 py-2 text-[14px] text-[#1C1F22] outline-none focus:border-[#2B4C7E] focus:bg-white"
              />
            </label>

            <label className="block">
              <span className="text-[12px] font-medium text-[#525860]">WhatsApp mobile number</span>
              <input
                type="tel"
                required
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                placeholder="+91 98765 43210"
                className="mt-1.5 w-full rounded-[8px] border border-[#E2DFD7] bg-[#F5F4F0] px-3 py-2 text-[14px] text-[#1C1F22] outline-none focus:border-[#2B4C7E] focus:bg-white"
              />
            </label>

            <div>
              <span className="text-[12px] font-medium text-[#525860]">Fleet size</span>
              <div className="mt-1.5 grid grid-cols-3 gap-2">
                {['5–15 trucks', '15–50 trucks', '50+ fleet'].map((band) => (
                  <button
                    key={band}
                    type="button"
                    onClick={() => setFleetBand(band)}
                    className={cn(
                      'rounded-[6px] border px-2 py-2 text-[12px] font-medium transition-colors',
                      fleetBand === band
                        ? 'bg-[#1C1F22] border-[#1C1F22] text-[#F5F4F0]'
                        : 'bg-[#ECEAE4] border-[#E2DFD7] text-[#1C1F22] hover:bg-[#E4E1D9]'
                    )}
                  >
                    {band}
                  </button>
                ))}
              </div>
            </div>

            <div className="pt-2 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
              <Link
                to="/plans"
                onClick={onClose}
                className="text-[13px] font-medium text-[#2B4C7E] hover:underline"
              >
                Or choose a plan directly
              </Link>
              <MatteButton type="submit" variant="primary-dark" size="md">
                {isDemo ? 'Request demo' : 'Start free pilot'}
              </MatteButton>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}

const DEMO_CHAPTERS = [
  {
    id: 'audit',
    time: '00:00',
    title: 'Diesel leak caught before payout',
    summary:
      'Odometer OCR reads 210 L on the pump receipt while GPS highway distance expects 102 L. The ₹9,720 variance is held in one tap.',
    plate: 'UP 12 AZ 2390',
    status: 'leak',
    statusLabel: 'Leak flagged',
  },
  {
    id: 'gps',
    time: '00:30',
    title: 'Offline trucks & route deviations',
    summary:
      'Spot trucks that go dark for hours alongside live highway corridors, speed, and active driver contact.',
    plate: 'HR 55 AC 8821',
    status: 'pending',
    statusLabel: 'Offline 23h',
  },
  {
    id: 'khata',
    time: '01:00',
    title: 'Driver QR app & trip khata',
    summary:
      'Drivers upload bills in English or Hindi with zero passwords. Owners reconcile freight minus diesel and tolls cleanly.',
    plate: 'UP 16 AT 4512',
    status: 'verified',
    statusLabel: 'Verified',
  },
];

export function WatchDemoModal({ open, onClose, onStartPilot }) {
  const [chapterIdx, setChapterIdx] = useState(0);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const current = DEMO_CHAPTERS[chapterIdx];

  return (
    <div
      className="fixed inset-0 z-[120] flex items-center justify-center bg-[#1C1F22]/75 backdrop-blur-sm p-4 font-v2"
      role="dialog"
      aria-modal="true"
      aria-labelledby="watch-demo-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="w-full max-w-2xl rounded-[8px] border border-[#E5E2DA] bg-[#FFFFFF] overflow-hidden shadow-v2-frame">
        <div className="bg-[#1C1F22] text-[#F5F4F0] px-6 py-4 flex items-center justify-between border-b border-white/[0.08]">
          <div className="flex items-center gap-2.5">
            <Play className="h-4 w-4 text-[#D9A11B]" />
            <h2 id="watch-demo-title" className="text-[16px] font-semibold">
              90-second operations walkthrough
            </h2>
          </div>
          <button
            type="button"
            aria-label="Close walkthrough"
            onClick={onClose}
            className="rounded-[6px] p-1 text-[#F5F4F0]/70 hover:bg-white/[0.08] hover:text-[#F5F4F0]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="p-6 bg-[#F5F4F0]">
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
            {DEMO_CHAPTERS.map((chap, idx) => (
              <button
                key={chap.id}
                type="button"
                onClick={() => setChapterIdx(idx)}
                className={cn(
                  'rounded-[8px] border p-3 text-left transition-colors',
                  idx === chapterIdx
                    ? 'bg-white border-[#1C1F22] shadow-v2-card'
                    : 'bg-[#ECEAE4] border-[#E2DFD7] hover:bg-[#E4E1D9]'
                )}
              >
                <div className="font-tabular-mono text-[11px] text-[#525860]">{chap.time}</div>
                <div className="mt-1 text-[13px] font-semibold text-[#1C1F22]">{chap.title}</div>
              </button>
            ))}
          </div>

          <div className="mt-4 rounded-[8px] border border-[#E5E2DA] bg-white p-5 shadow-v2-card">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <PlateBadge plate={current.plate} size="md" />
              <StatusTag status={current.status} label={current.statusLabel} />
            </div>
            <h3 className="mt-4 text-[17px] font-semibold text-[#1C1F22]">{current.title}</h3>
            <p className="mt-2 text-[14px] leading-[1.6] text-[#525860]">{current.summary}</p>
          </div>

          <div className="mt-5 flex flex-wrap items-center justify-between gap-3">
            <span className="text-[12px] text-[#6E747C]">
              Ready to test with your own trucks?
            </span>
            <div className="flex items-center gap-2">
              <MatteButton variant="secondary-stone" size="sm" onClick={onClose}>
                Close
              </MatteButton>
              <MatteButton
                variant="primary-dark"
                size="sm"
                onClick={() => {
                  onClose();
                  onStartPilot?.();
                }}
              >
                Start free pilot
              </MatteButton>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

export function LegalInfoModal({ kind, onClose }) {
  useEffect(() => {
    if (!kind) return;
    const onKeyDown = (e) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [kind, onClose]);

  if (!kind) return null;

  const isPrivacy = kind === 'privacy';

  return (
    <div
      className="fixed inset-0 z-[120] flex items-center justify-center bg-[#1C1F22]/70 backdrop-blur-sm p-4 font-v2"
      role="dialog"
      aria-modal="true"
      aria-labelledby="legal-modal-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="w-full max-w-lg rounded-[8px] border border-[#E5E2DA] bg-white p-6 text-[#1C1F22] shadow-v2-frame">
        <div className="flex items-center justify-between">
          <h2 id="legal-modal-title" className="text-[18px] font-semibold">
            {isPrivacy ? 'Privacy policy' : 'Terms of service'}
          </h2>
          <button
            type="button"
            aria-label="Close"
            onClick={onClose}
            className="rounded-[6px] p-1 text-[#6E747C] hover:bg-[#ECEAE4]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="mt-4 space-y-3 text-[13px] leading-[1.6] text-[#525860]">
          {isPrivacy ? (
            <>
              <p>
                {BRAND_NAME} stores vehicle registration details, trip logs, fuel receipts, and GPS telemetry solely for your fleet organization.
              </p>
              <p>
                Uploaded diesel bills and odometer photos remain tenant-isolated per fleet and are never shared with third-party advertisers.
              </p>
            </>
          ) : (
            <>
              <p>
                {BRAND_NAME} provides fuel variance auditing, trip khata accounting, and driver companion tools for commercial fleet operators.
              </p>
              <p>
                Fleet owners remain responsible for final payout approvals and statutory compliance verification for their vehicles.
              </p>
            </>
          )}
          <p className="text-[12px] text-[#6E747C]">
            Support: <span className="text-[#2B4C7E]">{BRAND_CONFIG.supportEmail}</span>
          </p>
        </div>
        <div className="mt-5 flex justify-end">
          <MatteButton variant="primary-dark" size="sm" onClick={onClose}>
            Close
          </MatteButton>
        </div>
      </div>
    </div>
  );
}
