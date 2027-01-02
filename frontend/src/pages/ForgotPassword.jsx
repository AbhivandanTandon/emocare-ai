import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { motion } from 'framer-motion';
import toast from 'react-hot-toast';
import API from '../api/client';
import Logo from '../components/Logo';
import './Auth.css';

export default function ForgotPassword() {
  const [email, setEmail] = useState('');
  const [loading, setLoading] = useState(false);
  const [sent, setSent] = useState(false);

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!email.trim()) {
      toast.error('Email is required');
      return;
    }
    setLoading(true);
    try {
      await API.post('/auth/forgot-password', { email: email.trim() });
      setSent(true);
      toast.success('If an account exists for that email, a reset link has been sent.');
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Could not request a password reset');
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
        <div className="auth-wordmark">
          <div className="auth-wordmark-logo">
            <Logo size={22} animated />
          </div>
          <div className="auth-wordmark-text">
            Emo<span>Care</span> AI
          </div>
        </div>

        <div className="auth-card">
          <div className="auth-card-header">
            <h1 className="auth-card-title">Forgot password</h1>
            <p className="auth-card-sub">
              Enter your account email and we will send you a link to create a new password.
            </p>
          </div>

          {sent ? (
            <div className="auth-warning" role="status">
              <span>
                If an account exists for that email, a password reset link has been sent.
                The link expires in 30 minutes. Please also check Spam or Promotions.
              </span>
            </div>
          ) : (
            <form className="auth-form" onSubmit={handleSubmit}>
              <div className="auth-field">
                <label className="input-label" htmlFor="forgot-email">Email *</label>
                <input
                  id="forgot-email"
                  className="input"
                  type="email"
                  placeholder="name@example.com"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  required
                  autoComplete="email"
                />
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
                    'Send reset link'
                  )}
                </button>
              </div>
            </form>
          )}

          <div className="auth-card-footer">
            <div className="auth-link-row">
              Remembered your password? <Link to="/login">Log in</Link>
            </div>
          </div>
        </div>
      </motion.div>
    </div>
  );
}
