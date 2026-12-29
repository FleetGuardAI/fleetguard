import { useState, useEffect, useCallback, useRef } from 'react';
import api from '@/api/client';

const TRIVIAL_GREETING_RE = /^(?:hi+|hey+|hello+|namaste|hola|yo+|hlo+|good\s*(?:morning|afternoon|evening))[\s!?.]*$/i;
const INTERNAL_PREFIX_RE = /\[(?:Context|Vehicle Verified|Trip Verified|Driver Verified):[^\]]*\]\s*/gi;

export function stripInternalContextPrefixes(text) {
  if (typeof text !== 'string') return '';
  return text.replace(INTERNAL_PREFIX_RE, '').replace(/^\s*\n+/, '').trim();
}

export function isTrivialConversation(conv) {
  if (!conv) return true;
  const msgCount = Number(conv.message_count ?? 0);
  if (msgCount > 2) return false;
  const sample = String(conv.last_message_preview || conv.title || '')
    .split('\n')
    .filter((ln) => !ln.startsWith('[Context:') && !ln.startsWith('[Vehicle Verified:') && !ln.startsWith('[Trip Verified:'))
    .join(' ')
    .trim();
  if (!sample) return msgCount <= 1;
  return sample.length < 3 || TRIVIAL_GREETING_RE.test(sample);
}

export function useCopilotConversation() {
  const [conversations, setConversations] = useState([]);
  const [activeConversationId, setActiveConversationId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [isLoading, setIsLoading] = useState(false);
  const [isLoadingHistory, setIsLoadingHistory] = useState(false);
  const [isTyping, setIsTyping] = useState(false);
  const [isUploadingReceipt, setIsUploadingReceipt] = useState(false);
  const [streamStatus, setStreamStatus] = useState(null);
  const [error, setError] = useState(null);
  const [totalConversations, setTotalConversations] = useState(0);
  const streamAbortRef = useRef(null);

  const stopStreaming = useCallback(() => {
    if (streamAbortRef.current) {
      streamAbortRef.current.abort();
      streamAbortRef.current = null;
    }
    setIsTyping(false);
    setStreamStatus(null);
  }, []);

  useEffect(() => () => {
    streamAbortRef.current?.abort();
  }, []);

  // Get current user id for scoped storage key
  const getStorageKey = useCallback(() => {
    try {
      const cached = localStorage.getItem('fleetguard_user') || sessionStorage.getItem('fleetguard_user');
      if (cached) {
        const u = JSON.parse(cached);
        if (u?.id) return `fleetguard_copilot_active_conv_${u.id}`;
      }
    } catch {
      // fallback
    }
    return 'fleetguard_copilot_active_conv_default';
  }, []);

  // Fetch list of conversations
  const loadConversations = useCallback(async (limit = 30, offset = 0) => {
    setIsLoadingHistory(true);
    try {
      const data = await api.copilot.getConversations({ limit, offset });
      const filtered = (data?.conversations || []).filter((c) => !isTrivialConversation(c));
      setConversations(filtered);
      setTotalConversations(filtered.length);
      return filtered;
    } catch (err) {
      console.warn('Failed to load conversation history:', err);
      return [];
    } finally {
      setIsLoadingHistory(false);
    }
  }, []);

  // Load a specific conversation and its messages
  const selectConversation = useCallback(async (convId) => {
    if (!convId) {
      setActiveConversationId(null);
      setMessages([]);
      try {
        localStorage.removeItem(getStorageKey());
      } catch {}
      return;
    }

    setIsLoading(true);
    setError(null);
    try {
      const detail = await api.copilot.getConversation(convId);
      if (!detail) {
        throw new Error('Conversation not found');
      }
      const targetId = detail?.id || detail?.conversation?.id || convId;
      setActiveConversationId(targetId);
      try {
        localStorage.setItem(getStorageKey(), targetId);
      } catch {}

      // Normalize messages for UI rendering
      const rawMsgs = detail?.messages || detail?.conversation?.messages || [];
      const normalized = rawMsgs
        .filter((m) => m.role === 'user' || m.role === 'assistant')
        .map((m) => ({
          id: m.id || m.sequence_number || `${m.role}-${Date.now()}-${Math.random()}`,
          role: m.role,
          content: { text: m.content },
          metadata: m.message_metadata ?? m.metadata ?? {},
          timestamp: new Date(m.created_at || Date.now()),
        }));

      setMessages(normalized);
    } catch (err) {
      console.error('Failed to load conversation:', err);
      // If 404 or unauthorized, reset pointer
      setActiveConversationId(null);
      setMessages([]);
      try {
        localStorage.removeItem(getStorageKey());
      } catch {}
      setError('Could not load the requested conversation.');
    } finally {
      setIsLoading(false);
    }
  }, [getStorageKey]);

  // Start a fresh conversation
  const startNewChat = useCallback(() => {
    stopStreaming();
    setActiveConversationId(null);
    setMessages([]);
    setError(null);
    try {
      localStorage.removeItem(getStorageKey());
    } catch {}
  }, [getStorageKey, stopStreaming]);

  // Initial load: restore active conversation if pointer exists
  const initialRestoreDone = useRef(false);
  useEffect(() => {
    if (initialRestoreDone.current) return;
    initialRestoreDone.current = true;

    let savedId = null;
    try {
      savedId = localStorage.getItem(getStorageKey());
    } catch {}

    loadConversations();

    if (savedId) {
      selectConversation(savedId);
    }
  }, [getStorageKey, loadConversations, selectConversation]);

  // Send message (prefers SSE streaming; falls back to synchronous chat when unavailable)
  const sendMessage = useCallback(async (messageText, context = null, options = {}) => {
    if (!messageText || !messageText.trim()) return;

    const { skipUserBubble = false, replaceErrorId = null } = options || {};
    const trimmed = messageText.trim();
    const tempUserId = `user-${Date.now()}`;
    const userMsg = {
      id: tempUserId,
      role: 'user',
      content: { text: trimmed },
      timestamp: new Date(),
    };

    setMessages((prev) => {
      const base = replaceErrorId ? prev.filter((m) => m.id !== replaceErrorId) : prev;
      return skipUserBubble ? base : [...base, userMsg];
    });
    setIsTyping(true);
    setStreamStatus(null);
    setError(null);

    const payload = {
      message: trimmed,
    };
    if (activeConversationId) {
      payload.conversation_id = activeConversationId;
    }
    if (context) {
      payload.context = context;
    }

    if (typeof api.copilot.chatStream === 'function') {
      const controller = new AbortController();
      streamAbortRef.current = controller;
      const tempAssistantId = `assistant-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
      let currentMessageId = tempAssistantId;
      let streamedText = '';
      let streamedMetadata = {};
      let hasAssistantMessage = false;
      let streamErrorMessage = null;
      let donePayload = null;

      const upsertAssistantMessage = (text, metadata, nextId = currentMessageId, isStreaming = true) => {
        const prevId = currentMessageId;
        currentMessageId = nextId;
        hasAssistantMessage = true;
        setMessages((prev) => {
          const nextMsg = {
            id: nextId,
            role: 'assistant',
            content: { text },
            metadata: metadata || {},
            isStreaming,
            timestamp: new Date(),
          };
          const idx = prev.findIndex((m) => m.id === prevId || m.id === nextId);
          if (idx === -1) {
            return [...prev, nextMsg];
          }
          const copy = [...prev];
          copy[idx] = nextMsg;
          return copy;
        });
      };

      try {
        await api.copilot.chatStream(payload, {
          signal: controller.signal,
          onEvent: (eventName, data) => {
            if (eventName === 'status') {
              if (data?.phase === 'tool_start') {
                setStreamStatus(data.label || `Running ${data.tool || 'tool'}...`);
              } else if (data?.phase === 'tool_end') {
                setStreamStatus(null);
              }
            } else if (eventName === 'citations') {
              streamedMetadata = {
                ...streamedMetadata,
                citations: Array.isArray(data?.citations) ? data.citations : [],
              };
              upsertAssistantMessage(streamedText, streamedMetadata, currentMessageId, true);
            } else if (eventName === 'metadata') {
              streamedMetadata = {
                ...streamedMetadata,
                ...(data || {}),
              };
              upsertAssistantMessage(streamedText, streamedMetadata, currentMessageId, true);
            } else if (eventName === 'token') {
              setStreamStatus(null);
              streamedText += data?.delta || '';
              upsertAssistantMessage(streamedText, streamedMetadata, currentMessageId, true);
            } else if (eventName === 'done') {
              setStreamStatus(null);
              donePayload = data || {};
              const canonicalId = data?.message_id || currentMessageId;
              const canonicalMeta = {
                ...streamedMetadata,
                ...(data?.metadata || {}),
              };
              upsertAssistantMessage(streamedText, canonicalMeta, canonicalId, false);
              if (data?.conversation_id && data.conversation_id !== activeConversationId) {
                setActiveConversationId(data.conversation_id);
                try {
                  localStorage.setItem(getStorageKey(), data.conversation_id);
                } catch {}
                loadConversations();
              }
            } else if (eventName === 'error') {
              setStreamStatus(null);
              streamErrorMessage = data?.message || 'An unexpected streaming error occurred.';
            }
          },
        });

        if (streamErrorMessage) {
          throw new Error(streamErrorMessage);
        }
        return donePayload;
      } catch (err) {
        if (err?.name === 'AbortError') {
          if (hasAssistantMessage) {
            upsertAssistantMessage(streamedText, streamedMetadata, currentMessageId, false);
          }
          return null;
        }
        console.error('Copilot stream message error:', err);
        let errMsg = "I'm sorry, I encountered an error while processing your request. Please try again later.";
        if (err.response?.data?.detail) {
          errMsg = `Error: ${err.response.data.detail}`;
        } else if (err.message) {
          errMsg = `Error: ${err.message}`;
        }
        const errorBubble = {
          id: `err-${Date.now()}`,
          role: 'assistant',
          isError: true,
          content: { text: errMsg },
          retryPayload: { messageText: trimmed, context },
          timestamp: new Date(),
        };
        setMessages((prev) => [...prev, errorBubble]);
        setError(errMsg);
      } finally {
        if (streamAbortRef.current === controller) {
          streamAbortRef.current = null;
        }
        setStreamStatus(null);
        setIsTyping(false);
      }
      return null;
    }

    try {
      const response = await api.copilot.chat(payload);

      // If this was a new conversation, record its ID
      if (response.conversation_id && response.conversation_id !== activeConversationId) {
        setActiveConversationId(response.conversation_id);
        try {
          localStorage.setItem(getStorageKey(), response.conversation_id);
        } catch {}
        // Refresh conversations list to show new title
        loadConversations();
      }

      const aiMsg = {
        id: `assistant-${Date.now()}`,
        role: 'assistant',
        content: { text: response.message },
        metadata: response.metadata || {},
        timestamp: new Date(),
      };

      setMessages((prev) => [...prev, aiMsg]);
      return response;
    } catch (err) {
      console.error('Copilot send message error:', err);
      let errMsg = "I'm sorry, I encountered an error while processing your request. Please try again later.";
      if (err.response?.data?.detail) {
        errMsg = `Error: ${err.response.data.detail}`;
      } else if (err.message) {
        errMsg = `Error: ${err.message}`;
      }

      const errorBubble = {
        id: `err-${Date.now()}`,
        role: 'assistant',
        isError: true,
        content: { text: errMsg },
        retryPayload: { messageText: trimmed, context },
        timestamp: new Date(),
      };
      setMessages((prev) => [...prev, errorBubble]);
      setError(errMsg);
    } finally {
      setIsTyping(false);
    }
  }, [activeConversationId, getStorageKey, loadConversations]);

  // Rename an individual conversation
  const renameConversation = useCallback(async (convId, newTitle) => {
    const cleanTitle = (newTitle || '').trim();
    if (!convId || !cleanTitle || typeof api?.copilot?.updateConversationTitle !== 'function') return null;
    try {
      const res = await api.copilot.updateConversationTitle(convId, { title: cleanTitle });
      setConversations((prev) =>
        prev.map((c) => (c.id === convId ? { ...c, title: res?.title || cleanTitle } : c))
      );
      return res;
    } catch (err) {
      console.error('Failed to rename conversation:', err);
      throw err;
    }
  }, []);

  // Retry a failed response or regenerate an assistant response
  const retryMessage = useCallback(async (targetMsg, fallbackContext = null) => {
    if (!targetMsg) return null;
    if (targetMsg.retryPayload?.messageText) {
      return sendMessage(targetMsg.retryPayload.messageText, targetMsg.retryPayload.context ?? fallbackContext, {
        skipUserBubble: true,
        replaceErrorId: targetMsg.id,
      });
    }
    const idx = messages.findIndex((m) => m.id === targetMsg.id);
    if (idx <= 0) return null;
    let promptText = null;
    for (let i = idx - 1; i >= 0; i -= 1) {
      if (messages[i]?.role === 'user') {
        promptText = typeof messages[i].content === 'object' ? messages[i].content?.text : messages[i].content;
        break;
      }
    }
    if (!promptText) return null;
    return sendMessage(promptText, fallbackContext, {
      skipUserBubble: true,
      replaceErrorId: targetMsg.id,
    });
  }, [messages, sendMessage]);

  // Delete an individual conversation
  const deleteConversation = useCallback(async (convId) => {
    if (!convId) return;
    try {
      await api.copilot.deleteConversation(convId);
      setConversations((prev) => prev.filter((c) => c.id !== convId));
      setTotalConversations((prev) => Math.max(0, prev - 1));

      // If the deleted one is currently active, start new chat
      if (activeConversationId === convId) {
        startNewChat();
      }
    } catch (err) {
      console.error('Failed to delete conversation:', err);
      throw err;
    }
  }, [activeConversationId, startNewChat]);

  // Clear all conversations
  const clearAllConversations = useCallback(async () => {
    try {
      await api.copilot.clearConversations();
      setConversations([]);
      setTotalConversations(0);
      startNewChat();
    } catch (err) {
      console.error('Failed to clear conversations:', err);
      throw err;
    }
  }, [startNewChat]);

  // Upload a fuel receipt image and extract an editable draft card
  const uploadReceipt = useCallback(async (file, context = null) => {
    if (!file || typeof api?.copilot?.extractReceipt !== 'function') return null;

    const userMsg = {
      id: `user-receipt-${Date.now()}`,
      role: 'user',
      content: { text: `Uploaded fuel receipt: ${file.name || 'receipt'}` },
      timestamp: new Date(),
    };
    setMessages((prev) => [...prev, userMsg]);
    setIsUploadingReceipt(true);
    setStreamStatus('Extracting fuel receipt details...');
    setError(null);

    try {
      const formData = new FormData();
      formData.append('file', file);
      if (activeConversationId) {
        formData.append('conversation_id', activeConversationId);
      }
      if (context?.entity_type === 'vehicle' && context?.entity_id) {
        formData.append('vehicle_id', String(context.entity_id));
      }

      const draft = await api.copilot.extractReceipt(formData);
      const aiMsg = {
        id: `assistant-receipt-${Date.now()}`,
        role: 'assistant',
        content: {
          text: 'Extracted fuel receipt details below. Review the fields and click **Log Fuel Expense** to confirm.',
        },
        metadata: {
          expense_drafts: [draft],
        },
        timestamp: new Date(),
      };
      setMessages((prev) => [...prev, aiMsg]);
      return draft;
    } catch (err) {
      const errMsg = err?.message || 'Failed to extract receipt details.';
      setMessages((prev) => [
        ...prev,
        {
          id: `err-receipt-${Date.now()}`,
          role: 'assistant',
          isError: true,
          content: { text: `Error: ${errMsg}` },
          timestamp: new Date(),
        },
      ]);
      setError(errMsg);
      return null;
    } finally {
      setStreamStatus(null);
      setIsUploadingReceipt(false);
    }
  }, [activeConversationId]);

  return {
    conversations,
    activeConversationId,
    messages,
    isLoading,
    isLoadingHistory,
    isTyping,
    isUploadingReceipt,
    streamStatus,
    error,
    totalConversations,
    loadConversations,
    selectConversation,
    startNewChat,
    sendMessage,
    retryMessage,
    renameConversation,
    uploadReceipt,
    stopStreaming,
    deleteConversation,
    clearAllConversations,
  };
}
