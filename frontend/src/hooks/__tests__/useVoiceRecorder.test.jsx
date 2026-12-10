import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, renderHook, act } from '@testing-library/react';
import { renderWithMemoryRouter } from '@/utils/test-utils';
import ChatBox from '@/pages/chatbox/ChatBox';
import { useVoiceRecorder } from '@/hooks/useVoiceRecorder';
import api from '@/api/client';

describe('useVoiceRecorder & Voice Composer UI', () => {
  let trackStopSpy;
  let fakeRecorderInstance;

  beforeEach(() => {
    Element.prototype.scrollIntoView = vi.fn();
    trackStopSpy = vi.fn();
    const fakeStream = {
      getTracks: () => [{ stop: trackStopSpy }],
    };

    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: {
        getUserMedia: vi.fn().mockResolvedValue(fakeStream),
      },
    });

    class MockMediaRecorder {
      static isTypeSupported = vi.fn((mime) => mime === 'audio/webm;codecs=opus');

      constructor(stream, options = {}) {
        this.stream = stream;
        this.mimeType = options.mimeType || 'audio/webm';
        this.state = 'inactive';
        this.ondataavailable = null;
        this.onstop = null;
        fakeRecorderInstance = this;
      }

      start() {
        this.state = 'recording';
      }

      stop() {
        this.state = 'inactive';
        this.ondataavailable?.({ data: new Blob(['webm-audio-data'], { type: this.mimeType }) });
        this.onstop?.();
      }
    }

    global.MediaRecorder = MockMediaRecorder;

    vi.spyOn(api.copilot, 'getConversations').mockResolvedValue({ conversations: [], total_count: 0 });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('records voice via Mic button, calls transcribeVoice, and populates composer input by default', async () => {
    const transcribeSpy = vi.spyOn(api.copilot, 'transcribeVoice').mockResolvedValue({
      transcript: 'UP-16-AB-1234 mein 4500 ka diesel daal do',
      detected_language: 'hi-IN',
      duration_sec: 3.1,
    });
    const chatStreamSpy = vi.spyOn(api.copilot, 'chatStream').mockResolvedValue({});

    renderWithMemoryRouter(<ChatBox />, { initialEntries: ['/copilot'] });

    const micBtn = screen.getByRole('button', { name: /Record voice command/i });
    fireEvent.click(micBtn);

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Stop recording/i })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Stop recording/i }));

    await waitFor(() => {
      expect(transcribeSpy).toHaveBeenCalledTimes(1);
    });

    const inputBox = screen.getByPlaceholderText(/Ask where trucks are/i);
    await waitFor(() => {
      expect(inputBox.value).toBe('UP-16-AB-1234 mein 4500 ka diesel daal do');
    });
    expect(chatStreamSpy).not.toHaveBeenCalled();
    expect(trackStopSpy).toHaveBeenCalled();
  });

  it('auto-sends transcribed voice command when Auto-send toggle is enabled', async () => {
    vi.spyOn(api.copilot, 'transcribeVoice').mockResolvedValue({
      transcript: 'UP-16-AB-1234 ka fuel check karo',
      detected_language: 'hi-IN',
      duration_sec: 2.4,
    });
    const chatStreamSpy = vi.spyOn(api.copilot, 'chatStream').mockImplementation(async (_payload, { onEvent }) => {
      onEvent?.('done', { conversation_id: 'conv-1', message_id: 1, metadata: {} });
    });

    renderWithMemoryRouter(<ChatBox />, { initialEntries: ['/copilot'] });

    fireEvent.click(screen.getByRole('button', { name: /Auto-send voice: Off/i }));
    fireEvent.click(screen.getByRole('button', { name: /Record voice command/i }));

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Stop recording/i })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Stop recording/i }));

    await waitFor(() => {
      expect(chatStreamSpy).toHaveBeenCalledWith(
        expect.objectContaining({ message: 'UP-16-AB-1234 ka fuel check karo' }),
        expect.any(Object)
      );
    });
  });

  it('stops active MediaStream tracks on unmount and surfaces permission denial cleanly', async () => {
    const { result, unmount } = renderHook(() => useVoiceRecorder());

    await act(async () => {
      await result.current.startRecording();
    });
    expect(result.current.isRecording).toBe(true);
    expect(fakeRecorderInstance).toBeTruthy();

    unmount();
    expect(trackStopSpy).toHaveBeenCalled();

    navigator.mediaDevices.getUserMedia = vi
      .fn()
      .mockRejectedValue(Object.assign(new Error('Permission denied'), { name: 'NotAllowedError' }));

    const deniedHook = renderHook(() => useVoiceRecorder());
    await act(async () => {
      await deniedHook.result.current.startRecording();
    });
    expect(deniedHook.result.current.error).toMatch(/Microphone permission denied/i);
  });
});
