import { create } from 'zustand';
import API from '../api/client';

function loadStoredUser() {
  try {
    return JSON.parse(localStorage.getItem('user') || 'null');
  } catch {
    localStorage.removeItem('user');
    return null;
  }
}

// Clear any legacy plaintext JWT left over from pre-cookie auth
localStorage.removeItem('access_token');

export const useAuthStore = create((set) => ({
  user: loadStoredUser(),

  login: (userData) => {
    localStorage.setItem('user', JSON.stringify(userData));
    set({ user: userData });
  },

  clearUser: () => {
    localStorage.removeItem('access_token');
    localStorage.removeItem('user');
    set({ user: null });
  },

  logout: async () => {
    try {
      await API.post('/auth/logout');
    } catch {
      // Clear local state even if the backend logout request fails
    } finally {
      localStorage.removeItem('access_token');
      localStorage.removeItem('user');
      set({ user: null });
    }
  },
}));
