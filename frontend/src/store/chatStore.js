import { create } from 'zustand';

export const useChatStore = create((set) => ({
  // Current session
  messages: [],
  sessionId: null,
  currentTitle: null,
  currentRisk: 'Low',
  isAnalyzing: false,

  // All sessions (history)
  sessions: [],
  sessionsLoaded: false,
  sessionsLoading: false,
  activeSessionId: null,

  // Current session actions
  addMessage: (msg) => set((s) => ({ messages: [...s.messages, msg] })),

  // Replace fields on an existing message by id (used to swap temp id → real DB UUID)
  updateMessage: (id, patch) =>
    set((s) => ({
      messages: s.messages.map((m) => (m.id === id ? { ...m, ...patch } : m)),
    })),

  setAnalyzing: (v) => set({ isAnalyzing: v }),
  setSessionId: (id) => set({ sessionId: id, activeSessionId: id }),
  setCurrentTitle: (title) => set({ currentTitle: title || null }),
  setRisk: (level) => set({ currentRisk: level }),

  // Start a brand new chat
  newChat: () => set({
    messages: [],
    sessionId: null,
    currentTitle: null,
    activeSessionId: null,
    currentRisk: 'Low',
    isAnalyzing: false,
  }),

  // Load a session's messages into the current view
  loadSession: (sessionId, messages, riskLabel, title = null) => set({
    sessionId,
    currentTitle: title || null,
    activeSessionId: sessionId,
    currentRisk: riskLabel || 'Low',
    isAnalyzing: false,
    messages: messages.map((m, i) => ({
      id:             m.id || `loaded-${i}`,
      role:           m.role,
      content:        m.content,
      fusion:         m.prediction,
      escalation:     m.prediction?.clinical?.escalation_level,
      // Preserve audio availability flags from history endpoint
      has_audio:      m.has_audio      || false,
      audio_available: m.audio_available || false,
    })),
  }),

  // Sessions list
  setSessions: (sessions) => set({ sessions, sessionsLoaded: true }),
  setSessionsLoading: (v) => set({ sessionsLoading: v }),

  deleteSessionFromList: (sessionId) => set((s) => ({
    sessions: s.sessions.filter((sess) => sess.id !== sessionId),
  })),
}));