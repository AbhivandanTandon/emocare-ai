import axios from 'axios';
import toast from 'react-hot-toast';
import { useAuthStore } from '../store/authStore';

// In local dev the Vite proxy forwards /api → localhost:8000.
// In production (Vercel) set VITE_API_URL to the backend (e.g. https://emocare-api.up.railway.app/api).
const API = axios.create({
  baseURL: import.meta.env.VITE_API_URL || '/api',
  withCredentials: true,
  timeout: 60000,
});

API.interceptors.response.use(
  (response) => response,
  (error) => {
    const status = error.response?.status;
    const url = error.config?.url || '';
    const isAuthCall =
      url.includes('/auth/login') ||
      url.includes('/auth/register') ||
      url.includes('/auth/logout') ||
      url.includes('/auth/me');

    if (status === 401 && !isAuthCall) {
      useAuthStore.getState().clearUser();
      if (window.location.pathname !== '/login') {
        window.location.replace('/login');
      }
    } else if (status === 429) {
      toast.error('Too many requests. Please slow down and try again.');
    } else if (status === 503) {
      toast.error(error.response?.data?.detail || 'Service is starting up. Please retry shortly.');
    }

    return Promise.reject(error);
  }
);

export default API;
