import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { motion } from 'framer-motion';
import toast from 'react-hot-toast';
import API from '../api/client';
import { useAuthStore } from '../store/authStore';
import Logo from '../components/Logo';
import './Auth.css';

export default function Register() {
  const [form, setForm] = useState({ full_name: '', email: '', password: '' });
  const [consent, setConsent] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const login = useAuthStore((s) => s.login);
  const navigate = useNavigate();

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!form.full_name.trim() || !form.email.trim() || !form.password.trim()) {
      toast.error('Full name, email and password are required');
      return;
    }
    if (!consent) { toast.error('Please accept the research consent'); return; }
    setLoading(true);
    try {
      const payload = { ...form, full_name: form.full_name.trim(), email: form.email.trim() };
      const { data } = await API.post('/auth/register', payload);
      login({ email: payload.email, role: data.role, user_id: data.user_id, full_name: data.full_name, intake_completed: false });
      toast.success('Account created! Please complete your intake form.');
      navigate('/intake');
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Registration failed');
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
            <h1 className="auth-card-title">Create account</h1>
            <p className="auth-card-sub">Join the EmoCare AI research platform</p>
          </div>

          <form className="auth-form" onSubmit={handleSubmit}>
            {[
              { key: 'full_name', label: 'Full Name',    type: 'text',     placeholder: 'Your full name'    },
              { key: 'email',     label: 'Email',        type: 'email',    placeholder: 'name@example.com'  },
              { key: 'password',  label: 'Password',     type: 'password', placeholder: '••••••••••'        },
            ].map((f) => (
              <div className="auth-field" key={f.key}>
                <label className="input-label" htmlFor={`register-${f.key}`}>{f.label} *</label>
                {f.key === 'password' ? (
                  <div className="password-field">
                    <input
                      id={`register-${f.key}`}
                      className="input password-input"
                      type={showPassword ? 'text' : 'password'}
                      placeholder={f.placeholder}
                      value={form[f.key]}
                      onChange={(e) => setForm({ ...form, [f.key]: e.target.value })}
                      required
                      autoComplete="new-password"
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
                ) : (
                  <input
                    id={`register-${f.key}`}
                    className="input"
                    type={f.type}
                    placeholder={f.placeholder}
                    value={form[f.key]}
                    onChange={(e) => setForm({ ...form, [f.key]: e.target.value })}
                    required
                    autoComplete={f.key === 'email' ? 'email' : 'name'}
                  />
                )}
              </div>
            ))}

            <label className="auth-consent">
              <input
                type="checkbox"
                checked={consent}
                required
                onChange={(e) => setConsent(e.target.checked)}
              />
              <span className="auth-consent-text">
                I understand this is a research prototype. AI outputs are not medical
                diagnoses or clinical recommendations. Emergency: 112 | Tele-MANAS: 14416
              </span>
            </label>

            <button
              type="submit"
              className="btn btn-primary btn-lg btn-full auth-submit"
              disabled={loading || !consent}
            >
              {loading ? (
                <span className="dots"><span /><span /><span /></span>
              ) : (
                'Sign up'
              )}
            </button>
          </form>

          <div className="auth-card-footer">
            <div className="auth-link-row">
              Already have an account? <Link to="/login">Sign in</Link>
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