import React, { useState, useRef, useEffect, useCallback, useMemo } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { motion, AnimatePresence } from 'framer-motion';
import {
  Paperclip, Mic, Send, Sparkles, MessageSquare, Plus, Trash2,
  History, Clock, Calendar, CheckCircle2, Truck,
  MapPin, User, ChevronRight, X, AlertTriangle, Loader2, ArrowLeft, Square, Zap
} from 'lucide-react';
import { cn } from '@/utils/cn';
import { useLanguage } from '@/i18n/LanguageContext';
import MarkdownMessage from '@/components/shared/MarkdownMessage';
import IntelligenceFindingCard from '@/components/shared/IntelligenceFindingCard';
import CopilotActionButtons from '@/components/shared/CopilotActionButtons';
import StructuredCopilotCard, { resolveCardEntity } from '@/components/shared/StructuredCopilotCard';
import EventEvidenceDrawer from '@/components/shared/EventEvidenceDrawer';
import MorningBriefCard from '@/components/MorningBriefCard';
import { useCopilotConversation } from '@/hooks/useCopilotConversation';
import { useVoiceRecorder } from '@/hooks/useVoiceRecorder';

const SUGGESTED_PROMPTS = [
  "Show me the fleet health overview",
  "Where are both my trucks?",
  "Which trips are overdue or need updates?",
  "Which vehicles need maintenance?"
];

function formatRelativeTime(dateStr) {
  if (!dateStr) return '';
  const d = new Date(dateStr);
  const now = new Date();
  const diffMs = now - d;
  const diffSec = Math.floor(diffMs / 1000);
  const diffMin = Math.floor(diffSec / 60);
  const diffHour = Math.floor(diffMin / 60);
  const diffDay = Math.floor(diffHour / 24);

  if (diffSec < 60) return 'Just now';
  if (diffMin < 60) return `${diffMin}m ago`;
  if (diffHour < 24) return `${diffHour}h ago`;
  if (diffDay === 1) return 'Yesterday';
  if (diffDay < 7) return `${diffDay}d ago`;
  return d.toLocaleDateString([], { month: 'short', day: 'numeric' });
}

// ── Message Types ──
function ChatMessageBubble({ message, onAction, onSelectCitation, onOpenTrip }) {
  const isUser = message.role === 'user';
  const metadata = message.metadata || {};
  const proposals = metadata.proposals || [];
  const locations = metadata.locations || [];
  const drivers = metadata.drivers || [];
  const verifiedTrip = metadata.verified_trip;
  const findings = metadata.intelligence_findings || [];
  const citations = metadata.citations || [];
  const expenseDrafts = metadata.expense_drafts || [];
  const whatsappDrafts = metadata.whatsapp_drafts || [];
  const actions = metadata.actions || [];

  const citationsByRef = useMemo(() => {
    const map = {};
    for (const cit of citations) {
      if (cit?.ref) map[cit.ref] = cit;
    }
    return map;
  }, [citations]);

  const textContent = typeof message.content === 'object' ? message.content?.text : message.content;
  const hasEntityCard = !isUser && Boolean(resolveCardEntity(metadata));
  const hasStructuredCards =
    hasEntityCard || locations.length > 0 || proposals.length > 0 || drivers.length > 0 || findings.length > 0 || expenseDrafts.length > 0 || whatsappDrafts.length > 0 || actions.length > 0;

  return (
    <motion.div
      initial={{ opacity: 0, y: 10, scale: 0.97 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      transition={{ type: 'spring', stiffness: 200, damping: 20 }}
      className={cn('flex gap-3 max-w-[88%]', isUser ? 'ml-auto flex-row-reverse' : '')}
    >
      {/* Avatar */}
      {!isUser && (
        <div className="w-8 h-8 rounded-full bg-fg-green-deep flex items-center justify-center flex-shrink-0 mt-1 border border-fg-green/20">
          <Sparkles className="w-4 h-4 text-fg-green" />
        </div>
      )}

      {/* Bubble */}
      <div className={cn(
        'px-4 py-3 max-w-full rounded-2xl shadow-sm border backdrop-blur-md space-y-2',
        isUser
          ? 'bg-fg-green/10 border-fg-green/20 text-content rounded-br-sm'
          : 'bg-surface/50 border-border text-content rounded-bl-sm'
      )}>
        {isUser ? (
          textContent && (
            <div className="text-sm leading-relaxed whitespace-pre-wrap font-light">
              {textContent}
            </div>
          )
        ) : hasEntityCard ? (
          <>
            <StructuredCopilotCard
              content={textContent}
              metadata={metadata}
              citationsByRef={citationsByRef}
              onSelectCitation={onSelectCitation}
              onOpenTrip={onOpenTrip}
              compact
            />
            {expenseDrafts.length > 0 && (
              <MarkdownMessage
                content=""
                suppressTables
                citationsByRef={citationsByRef}
                expenseDrafts={expenseDrafts}
                onSelectCitation={onSelectCitation}
              />
            )}
          </>
        ) : (
          (textContent || expenseDrafts.length > 0) && (
            <MarkdownMessage
              content={textContent}
              suppressTables={hasStructuredCards}
              citationsByRef={citationsByRef}
              expenseDrafts={expenseDrafts}
              onSelectCitation={onSelectCitation}
            />
          )
        )}

        {/* GPS Telemetry Cards */}
        {!hasEntityCard && locations.length > 0 && (
          <div className="space-y-2 pt-1">
            {locations.map((loc, idx) => (
              <div key={idx} className="p-2.5 rounded-xl border border-border/70 bg-white text-content">
                <div className="flex items-center justify-between gap-1.5 mb-1">
                  <div className="flex items-center gap-1.5">
                    <Truck className="w-3.5 h-3.5 text-brand-500" />
                    <span className="text-xs font-bold font-mono">{loc.registration_number}</span>
                    {loc.make_model && (
                      <span className="text-[11px] text-content-secondary">({loc.make_model})</span>
                    )}
                  </div>
                  <span className={cn(
                    "text-[9px] font-semibold px-2 py-0.5 rounded-full border flex items-center gap-1",
                    loc.freshness === "FRESH" ? "bg-emerald-50 text-emerald-700 border-emerald-200" :
                    loc.freshness === "STALE" ? "bg-amber-50 text-amber-700 border-amber-200" :
                    loc.freshness === "VERY_STALE" ? "bg-rose-50 text-rose-700 border-rose-200" :
                    loc.freshness === "FUTURE_TIMESTAMP" ? "bg-purple-50 text-purple-700 border-purple-200" :
                    "bg-slate-100 text-slate-600 border-slate-200"
                  )}>
                    <span className={cn(
                      "w-1 h-1 rounded-full",
                      loc.freshness === "FRESH" ? "bg-emerald-500 animate-pulse" :
                      loc.freshness === "STALE" ? "bg-amber-500" :
                      loc.freshness === "VERY_STALE" ? "bg-rose-500" :
                      loc.freshness === "FUTURE_TIMESTAMP" ? "bg-purple-500" : "bg-slate-400"
                    )} />
                    {loc.freshness_label || (
                      loc.freshness === "FRESH" ? "Live GPS" :
                      loc.freshness === "STALE" ? "Last-Known (Stale)" :
                      loc.freshness === "VERY_STALE" ? "Last-Known (Very Stale)" :
                      loc.freshness === "FUTURE_TIMESTAMP" ? "Invalid Timestamp" : "Unavailable"
                    )}
                  </span>
                </div>
                {loc.has_location ? (
                  <div className="space-y-1 text-[11px] text-content-secondary">
                    <div className="flex items-center gap-1">
                      <MapPin className={cn(
                        "w-3 h-3",
                        loc.freshness === "FRESH" ? "text-emerald-500" : "text-amber-500"
                      )} />
                      <span className="text-[10px] text-content-secondary font-medium">
                        {loc.freshness === "FRESH" ? "Current Position:" : "Last-Known Position:"}
                      </span>
                      <span className="font-mono">{loc.latitude?.toFixed(4)}, {loc.longitude?.toFixed(4)}</span>
                    </div>
                    {loc.timestamp && (
                      <div className="flex items-center gap-1 text-[10px] text-content-muted">
                        <Clock className="w-2.5 h-2.5" />
                        <span>
                          Recorded: {loc.freshness === "FRESH"
                            ? new Date(loc.timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })
                            : `${new Date(loc.timestamp).toLocaleDateString([], { month: 'short', day: 'numeric' })} at ${new Date(loc.timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`
                          } ({loc.source})
                        </span>
                      </div>
                    )}
                    {loc.assigned_driver && (
                      <div className="flex items-center gap-1 text-[10px] text-content-muted">
                        <User className="w-2.5 h-2.5" />
                        <span>Driver: {loc.assigned_driver}</span>
                      </div>
                    )}
                    {loc.freshness === "VERY_STALE" && (
                      <div className="flex items-center gap-1 text-[10px] text-rose-700 bg-rose-50/80 px-2 py-0.5 rounded border border-rose-200/60 mt-1">
                        <AlertTriangle className="w-3 h-3 flex-shrink-0 text-rose-600" />
                        <span>Device inactive or offline. Last-known position from {loc.age_seconds ? `${Math.round(loc.age_seconds / 3600)}h ago` : 'past records'}.</span>
                      </div>
                    )}
                    {loc.freshness === "STALE" && (
                      <div className="flex items-center gap-1 text-[10px] text-amber-700 bg-amber-50/80 px-2 py-0.5 rounded border border-amber-200/60 mt-1">
                        <AlertTriangle className="w-3 h-3 flex-shrink-0 text-amber-600" />
                        <span>Last-known position. Telemetry delayed ({loc.age_seconds ? `${Math.round(loc.age_seconds / 60)}m ago` : 'stale'}).</span>
                      </div>
                    )}
                  </div>
                ) : (
                  <p className="text-[11px] text-content-muted italic">{loc.message || "Location Unavailable: No GPS telemetry recorded."}</p>
                )}
              </div>
            ))}
          </div>
        )}

        {/* ── Structured Driver Availability Cards ── */}
        {!hasEntityCard && drivers.length > 0 && (
          <div className="space-y-1.5 pt-1">
            {drivers.map((drv, idx) => (
              <div key={idx} className="p-2.5 rounded-xl border border-border/70 bg-white text-content">
                <div className="flex items-center justify-between gap-1.5 mb-1">
                  <div className="flex items-center gap-1.5">
                    <User className="w-3.5 h-3.5 text-brand-500" />
                    <span className="text-xs font-bold text-content">{drv.name}</span>
                    {drv.employee_id && (
                      <span className="text-[10px] font-mono text-content-secondary">({drv.employee_id})</span>
                    )}
                  </div>
                  <span className={cn(
                    "text-[9px] font-semibold px-2 py-0.5 rounded-full border flex items-center gap-1",
                    drv.is_available ? "bg-emerald-50 text-emerald-700 border-emerald-200" :
                    drv.availability_status === "BUSY_ON_TRIP" ? "bg-amber-50 text-amber-700 border-amber-200" :
                    "bg-slate-100 text-slate-600 border-slate-200"
                  )}>
                    <span className={cn(
                      "w-1 h-1 rounded-full",
                      drv.is_available ? "bg-emerald-500" : drv.availability_status === "BUSY_ON_TRIP" ? "bg-amber-500" : "bg-slate-400"
                    )} />
                    {drv.is_available ? "Available" : drv.availability_status === "BUSY_ON_TRIP" ? "On Trip" : "Inactive"}
                  </span>
                </div>
                {drv.active_trip && (
                  <div className="text-[10px] text-content-secondary flex items-center gap-1 mt-0.5">
                    <Truck className="w-3 h-3 text-amber-500 flex-shrink-0" />
                    <span>Active Route: <strong className="font-mono text-content">{drv.active_trip.business_id}</strong> ({drv.active_trip.route})</span>
                  </div>
                )}
                {drv.phone_number && (
                  <div className="text-[10px] text-content-secondary mt-0.5">
                    Contact: <span className="font-mono">{drv.phone_number}</span>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}


        {/* Proposals (Read-Only Historical Summary) */}
        {proposals.map((prop, idx) => (
          <div key={idx} className="p-3 rounded-xl border border-brand-200 bg-brand-50/50 text-content space-y-2 mt-1.5">
            <div className="flex items-center justify-between border-b border-brand-100 pb-1.5">
              <span className="text-[11px] font-semibold text-brand-700 uppercase flex items-center gap-1">
                <Calendar className="w-3 h-3" /> Trip Proposal
              </span>
              <span className="text-[9px] font-mono bg-brand-100 text-brand-800 px-1.5 py-0.5 rounded font-bold">
                {prop.proposal_id}
              </span>
            </div>
            <div className="text-[11px] space-y-0.5">
              <p><span className="text-content-secondary">Route:</span> <span className="font-medium">{prop.summary?.origin} → {prop.summary?.destination}</span></p>
              <p><span className="text-content-secondary">Vehicle:</span> <span className="font-medium">{prop.summary?.vehicle}</span></p>
              <p><span className="text-content-secondary">Driver:</span> <span className="font-medium">{prop.summary?.driver || 'Unassigned'}</span></p>
            </div>
          </div>
        ))}

        {/* Verified Trip */}
        {verifiedTrip && (
          <div className="p-2.5 rounded-xl border border-emerald-300 bg-emerald-50/50 text-content space-y-1 mt-1.5">
            <div className="flex items-center gap-1.5 text-emerald-800 font-semibold text-[11px]">
              <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
              Verified Trip: {verifiedTrip.business_id}
            </div>
            <div className="text-[11px] text-emerald-950/80">
              <p>{verifiedTrip.origin} → {verifiedTrip.destination} ({verifiedTrip.vehicle})</p>
            </div>
          </div>
        )}

        {/* ── Evidence-Grounded Fleet Intelligence Findings ── */}
        {!hasEntityCard && findings.length > 0 && (
          <div className="space-y-2 pt-1">
            {findings.map((f, idx) => (
              <IntelligenceFindingCard
                key={f.finding_id || idx}
                finding={f}
                citationsByRef={citationsByRef}
                onSelectCitation={onSelectCitation}
                onAction={(fnd) => onAction && onAction(`Inspect ${fnd.title}`)}
              />
            ))}
          </div>
        )}

        {/* ── One-Click Structured Owner Actions ── */}
        {!isUser && !hasEntityCard && (actions.length > 0 || whatsappDrafts.length > 0) && (
          <CopilotActionButtons
            actions={actions}
            whatsappDrafts={whatsappDrafts}
            onOpenTrip={onOpenTrip}
          />
        )}
      </div>
    </motion.div>
  );
}

// ── Typing Indicator ──
function TypingIndicator({ status }) {
  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      className="flex gap-3 max-w-[85%]"
    >
      <div className="w-8 h-8 rounded-full bg-fg-green-deep flex items-center justify-center flex-shrink-0 mt-1 border border-fg-green/20">
        <Sparkles className="w-4 h-4 text-fg-green" />
      </div>
      <div className="fg-chat-ai px-3.5 py-2.5 flex items-center gap-2">
        {status ? (
          <div className="inline-flex items-center gap-1.5 text-[11px] text-content-secondary">
            <Loader2 className="w-3 h-3 animate-spin text-brand-500 flex-shrink-0" />
            <span>{status}</span>
          </div>
        ) : (
          <div className="flex items-center gap-1.5 py-1">
            <div className="fg-typing-dot" />
            <div className="fg-typing-dot" />
            <div className="fg-typing-dot" />
          </div>
        )}
      </div>
    </motion.div>
  );
}

// ── Main AiCopilot Component ──
export function AiCopilot() {
  const { t } = useLanguage();
  const location = useLocation();
  const navigate = useNavigate();
  const [isOpen, setIsOpen] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [input, setInput] = useState('');
  const [convToDelete, setConvToDelete] = useState(null);
  const [selectedCitation, setSelectedCitation] = useState(null);
  const [autoSendVoice, setAutoSendVoice] = useState(false);

  const {
    conversations,
    activeConversationId,
    messages,
    isLoading,
    isLoadingHistory,
    isTyping,
    isUploadingReceipt,
    streamStatus,
    loadConversations,
    selectConversation,
    startNewChat,
    sendMessage,
    uploadReceipt,
    stopStreaming,
    deleteConversation,
  } = useCopilotConversation();

  const messagesEndRef = useRef(null);
  const inputRef = useRef(null);
  const receiptInputRef = useRef(null);

  const routeContext = useMemo(() => {
    if (location.state?.context) return location.state.context;
    const match = (location.pathname || '').match(/\/(?:trucks|vehicles)\/(\d+)/i);
    if (match) {
      return { screen: location.pathname, entity_type: 'vehicle', entity_id: match[1] };
    }
    return { screen: location.pathname };
  }, [location.pathname, location.state]);

  const handleReceiptSelect = useCallback(async (e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    await uploadReceipt(file, routeContext);
  }, [routeContext, uploadReceipt]);

  const {
    isRecording,
    isTranscribing,
    elapsedSec,
    error: voiceError,
    clearError: clearVoiceError,
    startRecording,
    stopRecording,
  } = useVoiceRecorder({
    onTranscript: (transcript) => {
      if (!transcript) return;
      if (autoSendVoice) {
        handleSend(transcript, routeContext);
      } else {
        setInput((prev) => (prev.trim() ? `${prev.trim()} ${transcript}` : transcript));
        inputRef.current?.focus();
      }
    },
  });

  const handleToggleVoice = useCallback(() => {
    clearVoiceError();
    if (isRecording) {
      stopRecording();
    } else {
      startRecording();
    }
  }, [clearVoiceError, isRecording, startRecording, stopRecording]);

  const [user, setUser] = useState(null);
  useEffect(() => {
    const cached = localStorage.getItem('fleetguard_user') || sessionStorage.getItem('fleetguard_user');
    if (cached) setUser(JSON.parse(cached));
  }, []);

  // When drawer opens, refresh conversations list if history open
  useEffect(() => {
    if (isOpen && showHistory) {
      loadConversations();
    }
  }, [isOpen, showHistory, loadConversations]);

  const handleSend = useCallback(async (text, contextOverride = null) => {
    const messageText = text || input.trim();
    if (!messageText) return;

    setInput('');
    const context = contextOverride || { screen: location.pathname };
    await sendMessage(messageText, context);
  }, [input, location.pathname, sendMessage]);

  // Handle initial message from search bar navigation
  const initialMessageSent = useRef(false);
  useEffect(() => {
    if (location.state?.initialMessage && !initialMessageSent.current) {
      initialMessageSent.current = true;
      setIsOpen(true);
      handleSend(location.state.initialMessage);
      window.history.replaceState({}, document.title);
    }
  }, [location.state, handleSend]);

  const scrollToBottom = useCallback(() => {
    messagesEndRef.current?.scrollIntoView?.({ behavior: 'smooth' });
  }, []);

  useEffect(() => {
    if (isOpen && !showHistory) {
      scrollToBottom();
    }
  }, [messages, isTyping, isOpen, showHistory, scrollToBottom]);

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const handlePromptClick = (prompt, contextOverride = null) => {
    setInput(prompt);
    setTimeout(() => handleSend(prompt, contextOverride), 150);
  };

  const handleDeleteConfirm = async () => {
    if (!convToDelete) return;
    try {
      await deleteConversation(convToDelete.id);
    } catch (err) {
      console.error(err);
    } finally {
      setConvToDelete(null);
    }
  };

  const userName = user?.name || 'Owner';
  const isEmpty = messages.length === 0;

  return (
    <>
      {!isOpen && (
        <button
          onClick={() => setIsOpen(true)}
          className="fixed bottom-6 right-6 w-14 h-14 bg-brand-500 rounded-full shadow-lg flex items-center justify-center hover:scale-105 transition-transform z-50 text-white shadow-[0_4px_20px_rgba(34,197,94,0.3)] cursor-pointer"
        >
          <MessageSquare className="w-6 h-6" />
        </button>
      )}

      <AnimatePresence>
        {isOpen && (
          <motion.div
            initial={{ opacity: 0, y: 20, scale: 0.95 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 20, scale: 0.95 }}
            transition={{ type: 'spring', stiffness: 300, damping: 25 }}
            className="fixed bottom-24 right-6 w-[430px] h-[640px] max-h-[85vh] z-50 flex flex-col bg-white border border-border/80 rounded-2xl overflow-hidden shadow-2xl"
          >
            {/* ═══════════ HEADER ═══════════ */}
            <div className="flex items-center justify-between px-4 py-3 border-b border-border/40 flex-shrink-0 relative z-10 bg-surface/50 backdrop-blur-md">
              <div className="flex items-center gap-2.5">
                <div className="w-8 h-8 rounded-xl bg-brand-50 flex items-center justify-center border border-brand-100">
                  <img src="/assets/the_vahan_logo.png" alt="the vahan" className="w-5 h-5 object-contain" />
                </div>
                <div>
                  <div className="flex items-center gap-1.5">
                    <h1 className="text-sm font-semibold text-content">{t("AI Co-Pilot")}</h1>
                    <span className="text-[9px] text-brand-600 bg-brand-50 border border-brand-100 px-1.5 py-0.5 rounded font-medium">
                      the vahan AI
                    </span>
                  </div>
                  <p className="text-[10px] text-content-secondary">{t("Fleet operations intelligence")}</p>
                </div>
              </div>

              {/* Action Buttons */}
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  onClick={() => {
                    const next = !showHistory;
                    setShowHistory(next);
                    if (next) loadConversations();
                  }}
                  title="Conversation History"
                  aria-label="Conversation History"
                  className={cn(
                    "p-1.5 rounded-lg transition-colors cursor-pointer",
                    showHistory ? "bg-brand-50 text-brand-600" : "text-content-secondary hover:bg-surface-secondary hover:text-content"
                  )}
                >
                  <History className="w-4 h-4" />
                </button>
                <button
                  type="button"
                  onClick={() => {
                    startNewChat();
                    setShowHistory(false);
                  }}
                  title="New Chat"
                  aria-label="New Chat"
                  className="p-1.5 rounded-lg text-content-secondary hover:text-[#16A34A] hover:bg-surface-secondary transition-colors cursor-pointer"
                >
                  <Plus className="w-4 h-4" />
                </button>
                <button
                  type="button"
                  onClick={() => setIsOpen(false)}
                  title="Close AI Co-Pilot"
                  className="p-1.5 rounded-lg text-content-secondary hover:bg-surface-secondary transition-colors cursor-pointer"
                >
                  <X className="w-4.5 h-4.5" />
                </button>
              </div>
            </div>

            {/* ═══════════ CONTENT + SLIDE-OVER HISTORY DRAWER ═══════════ */}
            <div className="relative flex-1 flex flex-col overflow-hidden">
              <AnimatePresence>
                {showHistory && (
                  <motion.div
                    initial={{ x: '-100%', opacity: 0.4 }}
                    animate={{ x: 0, opacity: 1 }}
                    exit={{ x: '-100%', opacity: 0.4 }}
                    transition={{ type: 'spring', stiffness: 320, damping: 32 }}
                    className="absolute inset-0 z-20 flex flex-col bg-white"
                  >
                    <div className="p-3 border-b border-border/40 flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => setShowHistory(false)}
                          aria-label="Close History"
                          className="p-1 rounded-md text-content-secondary hover:bg-surface-secondary transition-colors cursor-pointer"
                        >
                          <ArrowLeft className="w-4 h-4" />
                        </button>
                        <span className="text-xs font-semibold text-content">{t("Past Conversations")}</span>
                      </div>
                    </div>

                    <div className="flex-1 overflow-y-auto fg-scrollbar p-2 space-y-1">
                      {isLoadingHistory ? (
                        <div className="flex items-center justify-center py-12 text-content-muted text-xs gap-2">
                          <Loader2 className="w-4 h-4 animate-spin text-brand-500" />
                          <span>Loading history...</span>
                        </div>
                      ) : conversations.length === 0 ? (
                        <div className="text-center py-12 px-4 text-content-muted text-xs space-y-1">
                          <MessageSquare className="w-6 h-6 mx-auto opacity-30" />
                          <p>No past conversations found</p>
                        </div>
                      ) : (
                        conversations.map((conv) => {
                          const isActive = conv.id === activeConversationId;
                          return (
                            <div
                              key={conv.id}
                              className={cn(
                                "group flex items-center justify-between rounded-xl px-2.5 py-2 text-xs transition-all cursor-pointer",
                                isActive
                                  ? "bg-brand-500/10 border border-brand-500/30 text-brand-700 font-medium shadow-xs"
                                  : "hover:bg-surface-secondary/80 text-content border border-transparent"
                              )}
                              onClick={() => {
                                selectConversation(conv.id);
                                setShowHistory(false);
                              }}
                            >
                              <div className="truncate pr-4">
                                <span className="truncate block font-medium">
                                  {conv.title || "Untitled Conversation"}
                                </span>
                                <span className="text-[10px] text-content-muted block font-normal">
                                  {formatRelativeTime(conv.updated_at || conv.created_at)}
                                </span>
                              </div>

                              <button
                                onClick={(e) => {
                                  e.stopPropagation();
                                  setConvToDelete(conv);
                                }}
                                title="Delete"
                                className="opacity-0 group-hover:opacity-100 p-1 text-content-muted hover:text-rose-600 transition-opacity cursor-pointer"
                              >
                                <Trash2 className="w-3.5 h-3.5" />
                              </button>
                            </div>
                          );
                        })
                      )}
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>

              {/* ── Main Chat Area ── */}
              <>
                <div className="flex-1 overflow-y-auto fg-scrollbar relative p-3">
                  {isLoading ? (
                    <div className="flex flex-col items-center justify-center h-full text-content-muted gap-2">
                      <Loader2 className="w-6 h-6 animate-spin text-brand-500" />
                      <p className="text-xs">Restoring conversation...</p>
                    </div>
                  ) : isEmpty ? (
                    /* ── Empty State ── */
                    <div className="flex flex-col justify-start min-h-full text-center space-y-3 px-2 py-2">
                      <div className="space-y-1">
                        <h2 className="text-base font-light text-content">
                          {t("How can I help you today,")}{' '}
                          <span className="font-semibold">{userName}</span>?
                        </h2>
                        <p className="text-xs text-content-secondary font-light">
                          {t("Review today's priority exceptions or ask about vehicles, trips, and expenses.")}
                        </p>
                      </div>

                      <MorningBriefCard
                        compact
                        limit={3}
                        onAskCopilot={(item, copilotContext) =>
                          handlePromptClick(item.suggested_copilot_prompt, copilotContext)
                        }
                        onSelectCitation={setSelectedCitation}
                      />

                      <div className="flex flex-wrap gap-1.5 justify-center pt-1">
                        {SUGGESTED_PROMPTS.map((prompt, i) => (
                          <motion.button
                            key={i}
                            initial={{ opacity: 0, y: 10 }}
                            animate={{ opacity: 1, y: 0 }}
                            transition={{ delay: 0.1 + i * 0.08 }}
                            onClick={() => handlePromptClick(prompt)}
                            className="flex items-center gap-1 px-2.5 py-1.5 rounded-xl bg-surface/50 border border-border text-[11px] text-content-secondary hover:text-content hover:bg-surface-secondary transition-all cursor-pointer"
                          >
                            <Sparkles className="w-3 h-3 text-brand-500" />
                            {prompt}
                          </motion.button>
                        ))}
                      </div>
                    </div>
                  ) : (
                    /* ── Chat Messages ── */
                    <div className="space-y-4">
                      {messages.map((msg) => (
                        <ChatMessageBubble
                          key={msg.id}
                          message={msg}
                          onAction={handleSend}
                          onSelectCitation={setSelectedCitation}
                          onOpenTrip={(act) => {
                            const route = act.route || (act.trip_id ? `/dashboard/trips/${act.trip_id}` : '/dashboard/trips');
                            setIsOpen(false);
                            navigate(route);
                          }}
                        />
                      ))}
                      <AnimatePresence>
                        {(isTyping || isUploadingReceipt) && <TypingIndicator status={streamStatus} />}
                      </AnimatePresence>
                      <div ref={messagesEndRef} />
                    </div>
                  )}
                </div>

                {/* ═══════════ INPUT BAR ═══════════ */}
                <div className="flex-shrink-0 px-3.5 pt-2 pb-3.5 space-y-1.5 relative z-10 bg-surface/40 border-t border-border/40">
                  {voiceError && (
                    <div className="flex items-center justify-between gap-2 px-2.5 py-1 rounded-lg bg-rose-50 border border-rose-200 text-[11px] text-rose-700">
                      <span>{voiceError}</span>
                      <button
                        type="button"
                        onClick={clearVoiceError}
                        aria-label="Dismiss voice error"
                        className="text-rose-500 hover:text-rose-700 cursor-pointer"
                      >
                        <X className="w-3 h-3" />
                      </button>
                    </div>
                  )}
                  <div className="max-w-[820px] mx-auto w-full flex items-center gap-1.5 bg-white border border-border rounded-xl px-3 py-2
                    focus-within:border-[#16A34A] focus-within:ring-2 focus-within:ring-[#16A34A]/20 transition-all">
                    <input
                      ref={receiptInputRef}
                      type="file"
                      accept="image/jpeg,image/png,image/webp"
                      onChange={handleReceiptSelect}
                      className="hidden"
                      aria-label="Receipt image file input"
                    />
                    <button
                      type="button"
                      onClick={() => receiptInputRef.current?.click()}
                      disabled={isUploadingReceipt || isTyping || isRecording || isTranscribing}
                      aria-label="Upload receipt"
                      title="Upload fuel receipt"
                      className="p-1.5 rounded-lg hover:bg-surface-secondary text-content-secondary transition-colors flex-shrink-0 cursor-pointer disabled:opacity-50"
                    >
                      {isUploadingReceipt ? (
                        <Loader2 className="w-3.5 h-3.5 animate-spin text-[#16A34A]" />
                      ) : (
                        <Paperclip className="w-3.5 h-3.5" />
                      )}
                    </button>
                    <textarea
                      ref={inputRef}
                      value={input}
                      onChange={(e) => setInput(e.target.value)}
                      onKeyDown={handleKeyDown}
                      placeholder={t("Ask anything...")}
                      rows={1}
                      className="flex-1 bg-transparent border-none outline-none text-xs text-content placeholder:text-content-muted font-light resize-none leading-relaxed max-h-20 overflow-y-auto"
                      style={{ minHeight: '18px' }}
                    />
                    {(isRecording || isTranscribing) && (
                      <span className="inline-flex items-center gap-1 text-[10px] font-mono text-rose-600 flex-shrink-0">
                        <span className="w-1.5 h-1.5 rounded-full bg-rose-500 animate-pulse" />
                        {isTranscribing ? '...' : `${elapsedSec}s`}
                      </span>
                    )}
                    <button
                      type="button"
                      onClick={() => setAutoSendVoice((v) => !v)}
                      aria-pressed={autoSendVoice}
                      aria-label={`Auto-send voice: ${autoSendVoice ? 'On' : 'Off'}`}
                      title={`Auto-send voice: ${autoSendVoice ? 'On' : 'Off'}`}
                      className={cn(
                        'p-1.5 rounded-lg transition-colors flex-shrink-0 cursor-pointer',
                        autoSendVoice
                          ? 'bg-emerald-50 text-[#16A34A] border border-emerald-200'
                          : 'text-content-muted hover:text-content hover:bg-surface-secondary'
                      )}
                    >
                      <Zap className="w-3 h-3" />
                    </button>
                    <button
                      type="button"
                      onClick={handleToggleVoice}
                      disabled={isTranscribing || isTyping}
                      aria-label={isRecording ? 'Stop recording' : 'Record voice command'}
                      title={isRecording ? 'Stop voice recording' : 'Speak Hinglish or English command'}
                      className={cn(
                        'p-1.5 rounded-lg transition-colors flex-shrink-0 cursor-pointer disabled:opacity-50 relative',
                        isRecording
                          ? 'bg-rose-50 text-rose-600 border border-rose-200'
                          : 'hover:bg-surface-secondary text-content-secondary'
                      )}
                    >
                      {isTranscribing ? (
                        <Loader2 className="w-3.5 h-3.5 animate-spin text-[#16A34A]" />
                      ) : (
                        <Mic className={cn('w-3.5 h-3.5', isRecording && 'animate-pulse text-rose-600')} />
                      )}
                    </button>
                    {isTyping ? (
                      <button
                        type="button"
                        onClick={stopStreaming}
                        aria-label="Stop generating"
                        title="Stop generating"
                        className="p-2 rounded-lg bg-rose-500 hover:bg-rose-600 text-white transition-all flex-shrink-0 cursor-pointer shadow-xs"
                      >
                        <Square className="w-3.5 h-3.5 fill-current" />
                      </button>
                    ) : (
                      <button
                        onClick={() => handleSend()}
                        disabled={!input.trim()}
                        aria-label="Send message"
                        className={cn(
                          'p-2 rounded-lg transition-all flex-shrink-0',
                          input.trim()
                            ? 'bg-[#16A34A] hover:bg-[#15803D] text-white cursor-pointer shadow-xs'
                            : 'bg-surface-secondary text-content-muted cursor-not-allowed'
                        )}
                      >
                        <Send className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </div>
                </div>
              </>
            </div>

            {/* ═══════════ DELETE CONFIRMATION ═══════════ */}
            <AnimatePresence>
              {convToDelete && (
                <div className="absolute inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-xs p-4">
                  <motion.div
                    initial={{ scale: 0.95, opacity: 0 }}
                    animate={{ scale: 1, opacity: 1 }}
                    exit={{ scale: 0.95, opacity: 0 }}
                    className="bg-white rounded-xl p-4 max-w-xs w-full shadow-xl border border-border space-y-3"
                  >
                    <div className="flex items-center gap-2 text-rose-600">
                      <AlertTriangle className="w-4 h-4 flex-shrink-0" />
                      <h4 className="text-xs font-semibold">Delete Conversation?</h4>
                    </div>
                    <p className="text-[11px] text-content-secondary">
                      Delete "{convToDelete.title || 'Untitled'}"? This cannot be undone.
                    </p>
                    <div className="flex items-center justify-end gap-2 pt-1">
                      <button
                        onClick={() => setConvToDelete(null)}
                        className="px-2.5 py-1 rounded-md border border-border text-[11px] text-content hover:bg-surface-secondary cursor-pointer"
                      >
                        Cancel
                      </button>
                      <button
                        onClick={handleDeleteConfirm}
                        className="px-2.5 py-1 rounded-md bg-rose-600 hover:bg-rose-700 text-white text-[11px] font-semibold cursor-pointer"
                      >
                        Delete
                      </button>
                    </div>
                  </motion.div>
                </div>
              )}
            </AnimatePresence>
          </motion.div>
        )}
      </AnimatePresence>

      <EventEvidenceDrawer
        citation={selectedCitation}
        onClose={() => setSelectedCitation(null)}
      />
    </>
  );
}
