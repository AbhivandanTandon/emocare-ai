import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { motion } from 'framer-motion';
import toast from 'react-hot-toast';
import API from '../api/client';
import { useAuthStore } from '../store/authStore';
import Logo from '../components/Logo';
import './Auth.css';

export default function Login() {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const login = useAuthStore((s) => s.login);
  const navigate = useNavigate();

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!email.trim() || !password.trim()) {
      toast.error('Email and password are required');
      return;
    }
    setLoading(true);
    try {
      const form = new FormData();
      form.append('username', email.trim());
      form.append('password', password);
      const { data } = await API.post('/auth/login', form);
      login({ email, role: data.role, user_id: data.user_id, full_name: data.full_name });
      toast.success(`Welcome back, ${data.full_name}`);
      navigate(
        data.role === 'admin' ? '/admin' :
        data.role === 'therapist' ? '/therapist' : '/chat'
      );
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Invalid credentials');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="auth-root">
      <div className="auth-grid" />

      <motion.div
        className="auth-panel"
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.5, ease: [0.16, 1, 0.3, 1] }}
      >
        {/* Wordmark */}
        <div className="auth-wordmark">
          <div className="auth-wordmark-logo">
            <Logo size={22} animated />
          </div>
          <div className="auth-wordmark-text">
            Emo<span>Care</span> AI
          </div>
        </div>

        {/* Card */}
        <div className="auth-card">
          <div className="auth-card-header">
            <h1 className="auth-card-title">Sign in</h1>
            <p className="auth-card-sub">Access your mental health dashboard</p>
          </div>

          <form className="auth-form" onSubmit={handleSubmit}>
            <div className="auth-field">
              <label className="input-label">Email *</label>
              <input
                className="input"
                type="email"
                placeholder="name@example.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
                autoComplete="email"
              />
            </div>

            <div className="auth-field">
              <label className="input-label" htmlFor="login-password">Password *</label>
              <div className="password-field">
                <input
                  id="login-password"
                  className="input password-input"
                  type={showPassword ? 'text' : 'password'}
                  placeholder="••••••••••"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                  autoComplete="current-password"
                />
                <button
                  type="button"
                  className="password-toggle"
                  onClick={() => setShowPassword((visible) => !visible)}
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                  aria-pressed={showPassword}
                >
                  {showPassword ? 'Hide' : 'Show'}
                </button>
              </div>
            </div>

            <div className="auth-forgot-row">
              <Link to="/forgot-password">Forgot password?</Link>
            </div>

            <div className="auth-submit">
              <button
                type="submit"
                className="btn btn-primary btn-lg btn-full"
                disabled={loading}
              >
                {loading ? (
                  <span className="dots"><span /><span /><span /></span>
                ) : (
                  'Log in'
                )}
              </button>
            </div>
          </form>

          <div className="auth-card-footer">
            <div className="auth-link-row">
              Don't have an account? <Link to="/register">Create one</Link>
            </div>
            <div className="auth-warning" role="note">
              <span aria-hidden="true">⚠️</span>
              <span>
                <strong>Disclaimer:</strong> EmoCare AI is an experimental research prototype and
                has not been clinically validated for accuracy. Its responses and assessments are
                for informational purposes only and should not be taken as a medical diagnosis,
                treatment plan, or substitute for professional care. If you are experiencing
                distress, please consult a qualified mental health professional.
                <br />
                Emergency: 112 · Tele-MANAS: 14416
              </span>
            </div>
          </div>
        </div>
      </motion.div>
    </div>
  );
}