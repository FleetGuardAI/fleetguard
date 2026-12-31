import { useState, useRef, useEffect, useCallback } from 'react';
import { AudioLines, Loader2, Pause, Play, RotateCcw, X, AlertCircle } from 'lucide-react';
import { API_BASE } from '@/api/client';
import { cn } from '@/utils/cn';

function getTodayListenedKey() {
  const today = new Date().toISOString().slice(0, 10);
  return `fleetguard_brief_listened_${today}`;
}

function formatClock(sec) {
  const s = Number.isFinite(sec) && sec > 0 ? Math.floor(sec) : 0;
  const mins = Math.floor(s / 60);
  const rem = s % 60;
  return `${mins}:${String(rem).padStart(2, '0')}`;
}

/**
 * Morphing topbar Morning Brief audio pill supporting:
 * idle (with unread warm dot) -> loading -> playing (equalizer + progress + scrub)
 * -> paused -> completed -> error retry.
 */
export function MorningBriefAudioPill({ lang = 'en' }) {
  const [phase, setPhase] = useState('idle'); // idle | loading | playing | paused | completed | error
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [hasListenedToday, setHasListenedToday] = useState(() => {
    try {
      return localStorage.getItem(getTodayListenedKey()) === '1';
    } catch {
      return false;
    }
  });

  const audioRef = useRef(null);
  const objectUrlRef = useRef(null);
  const completeTimerRef = useRef(null);

  const cleanupAudio = useCallback(() => {
    if (completeTimerRef.current) {
      clearTimeout(completeTimerRef.current);
      completeTimerRef.current = null;
    }
    if (audioRef.current) {
      try {
        audioRef.current.pause();
        audioRef.current.src = '';
      } catch {
        // ignore cleanup error
      }
      audioRef.current = null;
    }
    if (objectUrlRef.current) {
      try {
        URL.revokeObjectURL(objectUrlRef.current);
      } catch {
        // ignore
      }
      objectUrlRef.current = null;
    }
  }, []);

  useEffect(() => cleanupAudio, [cleanupAudio]);

  const markListened = () => {
    setHasListenedToday(true);
    try {
      localStorage.setItem(getTodayListenedKey(), '1');
    } catch {
      // ignore storage errors
    }
  };

  const handleStart = async () => {
    cleanupAudio();
    setCurrentTime(0);
    setDuration(0);
    setPhase('loading');

    try {
      const res = await fetch(
        `${API_BASE}/v1/copilot/morning-briefing/audio?lang=${encodeURIComponent(lang === 'hi' ? 'hi' : 'en')}`,
        { credentials: 'include' }
      );
      if (!res.ok) {
        setPhase('error');
        return;
      }

      const blob = await res.blob();
      if (!blob || blob.size === 0) {
        setPhase('error');
        return;
      }

      const url = URL.createObjectURL(blob);
      objectUrlRef.current = url;
      const audio = new Audio(url);
      audioRef.current = audio;

      audio.addEventListener('loadedmetadata', () => {
        if (Number.isFinite(audio.duration) && audio.duration > 0) {
          setDuration(audio.duration);
        }
      });

      audio.addEventListener('timeupdate', () => {
        setCurrentTime(audio.currentTime || 0);
        if (Number.isFinite(audio.duration) && audio.duration > 0) {
          setDuration(audio.duration);
        }
      });

      audio.addEventListener('ended', () => {
        markListened();
        setCurrentTime(audio.duration || 0);
        setPhase('completed');
        completeTimerRef.current = setTimeout(() => {
          cleanupAudio();
          setCurrentTime(0);
          setDuration(0);
          setPhase('idle');
        }, 4500);
      });

      audio.addEventListener('error', () => {
        cleanupAudio();
        setPhase('error');
      });

      await audio.play();
      setPhase('playing');
    } catch {
      cleanupAudio();
      setPhase('error');
    }
  };

  const handleTogglePlayPause = () => {
    const audio = audioRef.current;
    if (!audio) return;
    if (phase === 'playing') {
      audio.pause();
      setPhase('paused');
    } else if (phase === 'paused') {
      audio
        .play()
        .then(() => setPhase('playing'))
        .catch(() => setPhase('error'));
    }
  };

  const handleStop = (e) => {
    e?.stopPropagation();
    cleanupAudio();
    setCurrentTime(0);
    setDuration(0);
    setPhase('idle');
  };

  const handleScrub = (e) => {
    const audio = audioRef.current;
    if (!audio || !duration || duration <= 0) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const ratio = Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width));
    audio.currentTime = ratio * duration;
    setCurrentTime(audio.currentTime);
  };

  const progressPct = duration > 0 ? Math.min(100, (currentTime / duration) * 100) : 0;
  const remaining = duration > 0 ? Math.max(0, duration - currentTime) : 0;

  if (phase === 'idle') {
    return (
      <button
        type="button"
        onClick={handleStart}
        className="relative inline-flex items-center gap-2 rounded-[8px] border border-white/[0.16] bg-white/[0.06] hover:bg-white/[0.11] px-3 py-1.5 text-[12px] font-medium text-[#FAFAF9] transition-colors whitespace-nowrap cursor-pointer"
      >
        <AudioLines className="h-3.5 w-3.5 text-[#D6D3D1]" />
        <span>Play morning brief</span>
        {!hasListenedToday && (
          <span
            aria-label="Unread morning brief"
            className="h-2 w-2 rounded-full bg-amber-400 animate-pulse shrink-0"
          />
        )}
      </button>
    );
  }

  if (phase === 'loading') {
    return (
      <button
        type="button"
        disabled
        className="inline-flex items-center gap-2 rounded-[8px] border border-white/[0.16] bg-white/[0.08] px-3 py-1.5 text-[12px] font-medium text-[#FAFAF9]/85 whitespace-nowrap cursor-wait"
      >
        <Loader2 className="h-3.5 w-3.5 animate-spin text-[#D6D3D1]" />
        <span>Preparing brief...</span>
      </button>
    );
  }

  if (phase === 'completed') {
    return (
      <button
        type="button"
        onClick={handleStart}
        className="inline-flex items-center gap-2 rounded-[8px] border border-white/[0.2] bg-white/[0.1] hover:bg-white/[0.15] px-3 py-1.5 text-[12px] font-medium text-[#FAFAF9] transition-colors whitespace-nowrap cursor-pointer"
      >
        <RotateCcw className="h-3.5 w-3.5 text-[#D6D3D1]" />
        <span>Brief complete · Replay</span>
      </button>
    );
  }

  if (phase === 'error') {
    return (
      <button
        type="button"
        onClick={handleStart}
        className="inline-flex items-center gap-2 rounded-[8px] border border-amber-400/40 bg-amber-500/15 hover:bg-amber-500/25 px-3 py-1.5 text-[12px] font-medium text-amber-100 transition-colors whitespace-nowrap cursor-pointer"
      >
        <AlertCircle className="h-3.5 w-3.5 text-amber-300" />
        <span>Audio unavailable · Retry</span>
      </button>
    );
  }

  // Playing or Paused — inline morphing pill with equalizer, scrub progress & elapsed/remaining time
  return (
    <div
      className="relative overflow-hidden inline-flex items-center gap-2 rounded-[8px] border border-white/[0.22] bg-white/[0.08] px-2.5 py-1.5 text-[12px] text-[#FAFAF9] select-none min-w-[188px]"
      role="group"
      aria-label="Morning brief audio player"
    >
      {/* Translucent sweeping progress fill */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-y-0 left-0 bg-white/[0.11] transition-[width] duration-150 ease-linear"
        style={{ width: `${progressPct}%` }}
      />

      {/* Pause / Resume toggle */}
      <button
        type="button"
        onClick={handleTogglePlayPause}
        aria-label={phase === 'playing' ? 'Pause morning brief' : 'Resume morning brief'}
        className="relative z-10 p-0.5 rounded hover:bg-white/[0.14] text-[#FAFAF9] cursor-pointer"
      >
        {phase === 'playing' ? (
          <Pause className="h-3.5 w-3.5" />
        ) : (
          <Play className="h-3.5 w-3.5" />
        )}
      </button>

      {/* Animated Equalizer Bars */}
      <div
        aria-hidden="true"
        className={cn(
          'relative z-10 flex items-end gap-[2px] h-3.5 px-0.5',
          phase === 'paused' && 'brief-eq-paused'
        )}
      >
        <span className="brief-eq-bar brief-eq-bar-1" />
        <span className="brief-eq-bar brief-eq-bar-2" />
        <span className="brief-eq-bar brief-eq-bar-3" />
        <span className="brief-eq-bar brief-eq-bar-4" />
      </div>

      {/* Scrubbable Time Readout */}
      <button
        type="button"
        onClick={handleScrub}
        title="Click to seek"
        aria-label="Seek morning brief audio"
        className="relative z-10 font-tabular-mono text-[11px] text-[#FAFAF9]/90 hover:text-white whitespace-nowrap flex-1 text-center cursor-pointer"
      >
        {phase === 'paused'
          ? `${formatClock(remaining)} left`
          : duration > 0
            ? `${formatClock(currentTime)} / ${formatClock(duration)}`
            : formatClock(currentTime)}
      </button>

      {/* Stop / Reset */}
      <button
        type="button"
        onClick={handleStop}
        aria-label="Stop morning brief"
        className="relative z-10 p-0.5 rounded hover:bg-white/[0.14] text-[#A8ADB5] hover:text-[#FAFAF9] cursor-pointer"
      >
        <X className="h-3 w-3" />
      </button>

      {/* Crisp 2px warm off-white bottom progress bar */}
      <div
        aria-hidden="true"
        onClick={handleScrub}
        className="absolute bottom-0 left-0 right-0 h-[2px] bg-white/[0.1] cursor-pointer"
      >
        <div
          className="h-full bg-[#FAFAF9] transition-[width] duration-150 ease-linear"
          style={{ width: `${progressPct}%` }}
        />
      </div>
    </div>
  );
}

export default MorningBriefAudioPill;
