import React, { useEffect, useRef, useState } from 'react';
import { Check, MessageSquare, Pause, Play } from 'lucide-react';
import { PlateBadge } from '@/components/ui/PlateBadge';
import { MatteButton } from '@/components/ui/MatteButton';
import { RevealOnScroll } from '@/components/ui/RevealOnScroll';
import { cn } from '@/utils/cn';

const WAVEFORM_BARS = [
  14, 24, 18, 30, 22, 12, 26, 32, 20, 16, 28, 22, 14, 26, 18, 30, 24, 16, 22, 14, 28, 20, 12, 18,
];

function MorningAudioBriefTile() {
  const DURATION_SEC = 15;
  const [isPlaying, setIsPlaying] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const audioRef = useRef(null);
  const timerRef = useRef(null);

  const stopPlayback = () => {
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (audioRef.current) {
      try {
        audioRef.current.pause();
      } catch {
        // Ignore pause errors
      }
    }
    setIsPlaying(false);
  };

  useEffect(() => {
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
      if (audioRef.current) {
        try {
          audioRef.current.pause();
        } catch {
          // Ignore cleanup errors
        }
      }
    };
  }, []);

  const startDemoTimer = () => {
    if (timerRef.current) clearInterval(timerRef.current);
    timerRef.current = setInterval(() => {
      setElapsed((prev) => {
        if (prev + 0.1 >= DURATION_SEC) {
          clearInterval(timerRef.current);
          timerRef.current = null;
          setIsPlaying(false);
          return 0;
        }
        return Number((prev + 0.1).toFixed(1));
      });
    }, 100);
  };

  const handleTogglePlay = async () => {
    if (isPlaying) {
      stopPlayback();
      return;
    }
    setIsPlaying(true);

    try {
      if (!audioRef.current && typeof Audio !== 'undefined') {
        const audio = new Audio('/audio/morning-brief-sample.mp3');
        audioRef.current = audio;
        audio.onended = () => {
          stopPlayback();
          setElapsed(0);
        };
      }
      if (audioRef.current) {
        await audioRef.current.play();
        startDemoTimer();
        return;
      }
    } catch {
      // Smoothly animate 15s fallback demo playback
    }

    startDemoTimer();
  };

  const progressPct = Math.min(100, (elapsed / DURATION_SEC) * 100);
  const remainingSec = Math.max(0, Math.ceil(DURATION_SEC - elapsed));

  return (
    <div className="rounded-[8px] border border-[#E5E2DA] bg-white p-5 shadow-v2-card flex flex-col justify-between transition-all duration-200 hover:-translate-y-0.5 hover:shadow-md">
      <div>
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-[15px] font-semibold text-[#1C1F22] whitespace-nowrap">
            Morning audio brief
          </h3>
          <MatteButton
            variant="secondary-stone"
            size="xs"
            onClick={handleTogglePlay}
            icon={isPlaying ? <Pause className="h-3 w-3" /> : <Play className="h-3 w-3" />}
          >
            {isPlaying ? 'Pause brief' : 'Play 8 AM brief'}
          </MatteButton>
        </div>

        <div className="mt-4 rounded-[8px] border border-[#E2DFD7] bg-[#F5F4F0] p-3">
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              aria-label={isPlaying ? 'Pause audio waveform' : 'Play audio waveform'}
              onClick={handleTogglePlay}
              className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-[6px] bg-[#1C1F22] text-[#F5F4F0] hover:bg-[#2C3137] transition-colors"
            >
              {isPlaying ? <Pause className="h-3 w-3" /> : <Play className="h-3 w-3 ml-0.5" />}
            </button>

            <div className="flex-1 flex items-center gap-[2.5px] h-7" aria-hidden="true">
              {WAVEFORM_BARS.map((height, idx) => {
                const barPct = ((idx + 1) / WAVEFORM_BARS.length) * 100;
                const active = barPct <= progressPct;
                return (
                  <span
                    key={idx}
                    style={{ height: `${Math.round(height * 0.8)}px` }}
                    className={cn(
                      'flex-1 rounded-[2px] transition-colors duration-150',
                      active ? 'bg-[#1C1F22]' : 'bg-[#D5D1C7]'
                    )}
                  />
                );
              })}
            </div>

            <span className="font-tabular-mono text-[11px] text-[#525860] shrink-0">
              {isPlaying ? `${remainingSec}s` : '15s'}
            </span>
          </div>

          <div className="mt-2.5 h-1.5 w-full rounded-[3px] bg-[#ECEAE4] overflow-hidden">
            <div
              className="h-full bg-[#2B4C7E] transition-all duration-100"
              style={{ width: `${progressPct}%` }}
            />
          </div>
        </div>
      </div>

      <p className="mt-4 text-[13px] leading-[1.5] text-[#525860]">
        Hear a voice summary of delays, diesel leaks, and active trips before your day begins.
      </p>
    </div>
  );
}

function TripKhataTile() {
  const [settled, setSettled] = useState(false);

  return (
    <div className="rounded-[8px] border border-[#E5E2DA] bg-white p-5 shadow-v2-card flex flex-col justify-between transition-all duration-200 hover:-translate-y-0.5 hover:shadow-md">
      <div>
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-[15px] font-semibold text-[#1C1F22] whitespace-nowrap">
            One-tap trip khata
          </h3>
          <span className="font-tabular-mono text-[11px] text-[#6E747C]">TRP-4082</span>
        </div>

        <dl className="mt-4 space-y-2 text-[13px]">
          <div className="flex items-center justify-between">
            <dt className="text-[#525860]">Freight</dt>
            <dd className="font-tabular-mono font-medium text-[#1C1F22]">₹28,500</dd>
          </div>
          <div className="flex items-center justify-between">
            <dt className="text-[#525860]">Diesel & tolls</dt>
            <dd className="font-tabular-mono font-medium text-[#B91C1C]">-₹11,200</dd>
          </div>
          <div className="pt-2 border-t border-[#E5E2DA] flex items-center justify-between">
            <dt className="font-semibold text-[#1C1F22]">Net</dt>
            <dd className="font-tabular-mono font-semibold text-[#1C1F22]">₹14,300</dd>
          </div>
        </dl>
      </div>

      <MatteButton
        variant={settled ? 'secondary-stone' : 'primary-dark'}
        size="sm"
        className="mt-4 w-full"
        icon={settled ? <Check className="h-3.5 w-3.5 text-[#166534]" /> : null}
        onClick={() => setSettled((prev) => !prev)}
      >
        {settled ? 'Trip settled' : 'Settle trip'}
      </MatteButton>
    </div>
  );
}

function WhatsAppAlertsTile() {
  const [action, setAction] = useState(null);

  return (
    <div className="rounded-[8px] border border-[#E5E2DA] bg-white p-5 shadow-v2-card flex flex-col justify-between transition-all duration-200 hover:-translate-y-0.5 hover:shadow-md">
      <div>
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-[15px] font-semibold text-[#1C1F22] whitespace-nowrap">
            WhatsApp action alerts
          </h3>
          <MessageSquare className="h-4 w-4 text-[#166534]" aria-hidden="true" />
        </div>

        <div className="mt-4 rounded-[8px] border border-[#E2DFD7] bg-[#F5F4F0] p-3.5 space-y-2">
          <PlateBadge plate="UP 12 AZ 2390" size="sm" />
          <div className="text-[13px] text-[#525860]">
            Fuel leak flagged (<span className="font-tabular-mono font-medium text-[#B91C1C]">+108 L</span>)
          </div>
        </div>
      </div>

      <div className="mt-4 grid grid-cols-2 gap-2">
        <MatteButton
          variant={action === 'approved' ? 'secondary-stone' : 'primary-dark'}
          size="sm"
          onClick={() => setAction((prev) => (prev === 'approved' ? null : 'approved'))}
        >
          {action === 'approved' ? 'Approved' : 'Approve'}
        </MatteButton>
        <MatteButton
          variant={action === 'held' ? 'primary-dark' : 'secondary-stone'}
          size="sm"
          onClick={() => setAction((prev) => (prev === 'held' ? null : 'held'))}
        >
          {action === 'held' ? 'Held' : 'Hold'}
        </MatteButton>
      </div>
    </div>
  );
}

export function BentoOperationsGrid() {
  return (
    <section id="diesel-audit" className="bg-[#F5F4F0] pb-14 sm:pb-16 pt-4 font-v2">
      <div className="mx-auto max-w-[1200px] px-4 sm:px-6 lg:px-8">
        <RevealOnScroll>
          <div className="mb-6 flex flex-col sm:flex-row sm:items-end sm:justify-between gap-2">
            <div>
              <p className="text-[12px] font-medium text-[#525860]">Daily automation</p>
              <h2 className="mt-1 text-[24px] sm:text-[28px] font-semibold tracking-[-0.02em] text-[#1C1F22]">
                Routine operations that run on autopilot.
              </h2>
            </div>
          </div>
        </RevealOnScroll>

        <RevealOnScroll delay={80}>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <MorningAudioBriefTile />
            <TripKhataTile />
            <WhatsAppAlertsTile />
          </div>
        </RevealOnScroll>
      </div>
    </section>
  );
}
