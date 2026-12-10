import React from 'react';
import { render, renderHook, act, screen, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import api from '@/api/client';
import { useCopilotConversation } from '../useCopilotConversation';
import MarkdownMessage from '@/components/shared/MarkdownMessage';

function makeSseStream(chunks) {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(encoder.encode(chunk));
      }
      controller.close();
    },
  });
}

describe('Copilot SSE Streaming (api.copilot.chatStream + useCopilotConversation)', () => {
  let originalFetch;

  beforeEach(() => {
    originalFetch = global.fetch;
    localStorage.clear();
    document.cookie = 'fg_csrf_token=csrf-stream-test; path=/';
  });

  afterEach(() => {
    global.fetch = originalFetch;
    document.cookie = 'fg_csrf_token=; Max-Age=0; path=/';
    vi.restoreAllMocks();
  });

  it('api.copilot.chatStream sends credentials/CSRF and parses split SSE frames incrementally', async () => {
    const bodyStream = makeSseStream([
      'event: status\ndata: {"phase":"tool_start","tool":"get_fleet_anomalies","label":"Checking fuel anomalies..."}\n\n',
      'event: citations\ndata: {"citations":[{"ref":"E1","event_id":"ev-101","event_type":"FUEL_FILLED","occurred_at":"2026-12-09T10:00:00Z","verification_status":"VERIFIED","label":"Fuel · ₹4,200"}]}\n\n',
      'event: token\ndata: {"delta":"Fuel anomaly "}\n\nevent: token\n',
      'data: {"delta":"in [E1]."}\n\n',
      'event: done\ndata: {"conversation_id":"conv-sse-1","message_id":42,"metadata":{"citations":[{"ref":"E1","event_id":"ev-101","event_type":"FUEL_FILLED","verification_status":"VERIFIED","cited_in_prose":true}]}}\n\n',
    ]);

    let capturedConfig = null;
    global.fetch = vi.fn().mockImplementation((url, config) => {
      capturedConfig = { url, config };
      return Promise.resolve({
        ok: true,
        status: 200,
        body: bodyStream,
      });
    });

    const received = [];
    await api.copilot.chatStream(
      { message: 'Check fuel anomalies' },
      { onEvent: (event, data) => received.push({ event, data }) }
    );

    expect(capturedConfig.url).toMatch(/\/v1\/copilot\/chat\/stream$/);
    expect(capturedConfig.config.credentials).toBe('include');
    expect(capturedConfig.config.headers['X-CSRF-Token']).toBe('csrf-stream-test');
    expect(received.map((r) => r.event)).toEqual(['status', 'citations', 'token', 'token', 'done']);
    expect(received[1].data.citations[0].ref).toBe('E1');
  });

  it('useCopilotConversation updates messages from SSE events and MarkdownMessage renders clickable [E1] chips', async () => {
    vi.spyOn(api.copilot, 'getConversations').mockResolvedValue({ conversations: [], total_count: 0 });
    vi.spyOn(api.copilot, 'chatStream').mockImplementation(async (_payload, { onEvent }) => {
      onEvent('status', { phase: 'tool_start', tool: 'get_fleet_anomalies', label: 'Checking fuel anomalies...' });
      onEvent('citations', {
        citations: [
          {
            ref: 'E1',
            event_id: 'ev-900',
            event_type: 'FUEL_FILLED',
            occurred_at: '2026-12-09T10:00:00Z',
            verification_status: 'VERIFIED',
            label: 'Fuel · ₹4,200',
          },
        ],
      });
      onEvent('token', { delta: 'Fuel anomaly in ' });
      onEvent('token', { delta: '[E1].' });
      onEvent('done', {
        conversation_id: 'conv-sse-ui',
        message_id: 99,
        metadata: {
          tools_used: ['get_fleet_anomalies'],
          citations: [
            {
              ref: 'E1',
              event_id: 'ev-900',
              event_type: 'FUEL_FILLED',
              occurred_at: '2026-12-09T10:00:00Z',
              verification_status: 'VERIFIED',
              cited_in_prose: true,
            },
          ],
        },
      });
    });

    const { result } = renderHook(() => useCopilotConversation());

    await act(async () => {
      await result.current.sendMessage('Check fuel anomalies');
    });

    expect(result.current.activeConversationId).toBe('conv-sse-ui');
    expect(result.current.streamStatus).toBeNull();
    expect(result.current.messages).toHaveLength(2);
    const assistantMsg = result.current.messages[1];
    expect(assistantMsg.id).toBe(99);
    expect(assistantMsg.content.text).toBe('Fuel anomaly in [E1].');
    expect(assistantMsg.metadata.citations[0].event_id).toBe('ev-900');

    const onSelect = vi.fn();
    render(
      <MarkdownMessage
        content={assistantMsg.content.text}
        citationsByRef={{ E1: assistantMsg.metadata.citations[0] }}
        onSelectCitation={onSelect}
      />
    );

    const chip = await waitFor(() => screen.getByRole('button', { name: /E1/i }));
    expect(chip).toBeInTheDocument();
  });
});
