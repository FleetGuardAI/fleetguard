import { useCallback, useEffect, useRef, useState } from 'react';
import api from '@/api/client';

const MAX_RECORDING_SECONDS = 60;

function pickSupportedMimeType() {
  if (typeof MediaRecorder === 'undefined' || typeof MediaRecorder.isTypeSupported !== 'function') {
    return '';
  }
  const candidates = [
    'audio/webm;codecs=opus',
    'audio/webm',
    'audio/mp4',
    'audio/ogg;codecs=opus',
  ];
  for (const mime of candidates) {
    if (MediaRecorder.isTypeSupported(mime)) {
      return mime;
    }
  }
  return '';
}

function extensionForMime(mimeType) {
  const base = (mimeType || '').split(';')[0].trim().toLowerCase();
  if (base === 'audio/mp4') return '.m4a';
  if (base === 'audio/ogg') return '.ogg';
  if (base === 'audio/wav') return '.wav';
  if (base === 'audio/mpeg') return '.mp3';
  return '.webm';
}

/**
 * Ephemeral browser voice recorder with 60-second auto-stop, Safari MP4 fallback,
 * guaranteed MediaStream track cleanup on unmount, and Copilot STT upload.
 */
export function useVoiceRecorder({ onTranscript } = {}) {
  const [isRecording, setIsRecording] = useState(false);
  const [isTranscribing, setIsTranscribing] = useState(false);
  const [elapsedSec, setElapsedSec] = useState(0);
  const [error, setError] = useState(null);

  const recorderRef = useRef(null);
  const streamRef = useRef(null);
  const timerRef = useRef(null);
  const chunksRef = useRef([]);
  const cancelledRef = useRef(false);
  const mountedRef = useRef(true);
  const onTranscriptRef = useRef(onTranscript);
  onTranscriptRef.current = onTranscript;

  const isSupported =
    typeof window !== 'undefined' &&
    typeof navigator !== 'undefined' &&
    Boolean(navigator.mediaDevices?.getUserMedia) &&
    typeof MediaRecorder !== 'undefined';

  const stopTimer = useCallback(() => {
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const stopMediaTracks = useCallback(() => {
    if (streamRef.current) {
      for (const track of streamRef.current.getTracks()) {
        try {
          track.stop();
        } catch {
          // ignore track cleanup error
        }
      }
      streamRef.current = null;
    }
  }, []);

  const stopRecording = useCallback(() => {
    stopTimer();
    const rec = recorderRef.current;
    if (rec && rec.state !== 'inactive') {
      try {
        rec.stop();
      } catch {
        stopMediaTracks();
      }
    } else {
      stopMediaTracks();
    }
    if (mountedRef.current) {
      setIsRecording(false);
    }
  }, [stopMediaTracks, stopTimer]);

  const cancelRecording = useCallback(() => {
    cancelledRef.current = true;
    stopRecording();
    chunksRef.current = [];
    if (mountedRef.current) {
      setElapsedSec(0);
    }
  }, [stopRecording]);

  const startRecording = useCallback(async () => {
    setError(null);
    if (!isSupported) {
      setError('Voice recording is not supported in this browser.');
      return;
    }
    if (isRecording || isTranscribing) {
      return;
    }

    cancelledRef.current = false;
    chunksRef.current = [];

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!mountedRef.current) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }

      streamRef.current = stream;
      const preferredMime = pickSupportedMimeType();
      const recorder = preferredMime
        ? new MediaRecorder(stream, { mimeType: preferredMime })
        : new MediaRecorder(stream);

      recorderRef.current = recorder;

      recorder.ondataavailable = (event) => {
        if (event.data && event.data.size > 0) {
          chunksRef.current.push(event.data);
        }
      };

      recorder.onstop = async () => {
        stopTimer();
        stopMediaTracks();
        recorderRef.current = null;

        if (!mountedRef.current || cancelledRef.current) {
          chunksRef.current = [];
          return;
        }

        const effectiveMime = recorder.mimeType || preferredMime || 'audio/webm';
        const blob = new Blob(chunksRef.current, { type: effectiveMime });
        chunksRef.current = [];

        if (!blob.size || typeof api?.copilot?.transcribeVoice !== 'function') {
          if (mountedRef.current) setIsRecording(false);
          return;
        }

        setIsRecording(false);
        setIsTranscribing(true);
        try {
          const formData = new FormData();
          formData.append('file', blob, `voice${extensionForMime(effectiveMime)}`);
          const res = await api.copilot.transcribeVoice(formData);
          if (mountedRef.current && res?.transcript) {
            onTranscriptRef.current?.(res.transcript, res);
          }
        } catch (err) {
          if (mountedRef.current) {
            setError(err?.message || 'Failed to transcribe voice command.');
          }
        } finally {
          if (mountedRef.current) {
            setIsTranscribing(false);
            setElapsedSec(0);
          }
        }
      };

      recorder.start();
      setElapsedSec(0);
      setIsRecording(true);

      timerRef.current = setInterval(() => {
        setElapsedSec((prev) => {
          const next = prev + 1;
          if (next >= MAX_RECORDING_SECONDS) {
            stopRecording();
            return MAX_RECORDING_SECONDS;
          }
          return next;
        });
      }, 1000);
    } catch (err) {
      stopMediaTracks();
      if (mountedRef.current) {
        setIsRecording(false);
        const denied =
          err?.name === 'NotAllowedError' ||
          err?.name === 'PermissionDeniedError' ||
          /denied|permission/i.test(err?.message || '');
        setError(
          denied
            ? 'Microphone permission denied. Please allow microphone access to use voice commands.'
            : err?.message || 'Could not access microphone.'
        );
      }
    }
  }, [isRecording, isSupported, isTranscribing, stopMediaTracks, stopRecording, stopTimer]);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      cancelledRef.current = true;
      stopTimer();
      const rec = recorderRef.current;
      if (rec && rec.state !== 'inactive') {
        try {
          rec.stop();
        } catch {
          // ignore cleanup stop errors
        }
      }
      stopMediaTracks();
    };
  }, [stopMediaTracks, stopTimer]);

  return {
    isSupported,
    isRecording,
    isTranscribing,
    elapsedSec,
    error,
    clearError: () => setError(null),
    startRecording,
    stopRecording,
    cancelRecording,
  };
}
