import React, { useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { motion } from 'framer-motion';
import toast from 'react-hot-toast';
import API from '../api/client';
import Logo from '../components/Logo';
import './Auth.css';

export default function ResetPassword() {
  const [searchParams] = useSearchParams();
  const token = searchParams.get('token') || '';
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const navigate = useNavigate();

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!token) {
      toast.error('This password reset link is invalid or has expired.');
      return;
    }
    if (!password.trim() || !confirmPassword.trim()) {
      toast.error('New password and confirmation are required');
      return;
    }
    if (password.length < 8) {
      toast.error('Password must be at least 8 characters long');
      return;
    }
    if (password !== confirmPassword) {
      toast.error('Passwords do not match');
      return;
    }

    setLoading(true);
    try {
      await API.post('/auth/reset-password', {
        token,
        new_password: password,
      });
      toast.success('Password updated. Please log in with your new password.');
      navigate('/login');
    } catch (err) {
      toast.error(
        err.response?.data?.detail ||
        'This password reset link is invalid or has expired.'
      );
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
            <h1 className="auth-card-title">Create new password</h1>
            <p className="auth-card-sub">
              Choose a new password for your EmoCare AI account.
            </p>
          </div>

          {!token ? (
            <div className="auth-warning" role="alert">
              <span>This password reset link is invalid or has expired.</span>
            </div>
          ) : (
            <form className="auth-form" onSubmit={handleSubmit}>
              <div className="auth-field">
                <label className="input-label" htmlFor="new-password">New password *</label>
                <div className="password-field">
                  <input
                    id="new-password"
                    className="input password-input"
                    type={showPassword ? 'text' : 'password'}
                    placeholder="At least 8 characters"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    required
                    minLength={8}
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
              </div>

              <div className="auth-field">
                <label className="input-label" htmlFor="confirm-password">Confirm new password *</label>
                <input
                  id="confirm-password"
                  className="input"
                  type={showPassword ? 'text' : 'password'}
                  placeholder="Repeat new password"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  required
                  minLength={8}
                  autoComplete="new-password"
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
                    'Update password'
                  )}
                </button>
              </div>
            </form>
          )}

          <div className="auth-card-footer">
            <div className="auth-link-row">
              Need a new link? <Link to="/forgot-password">Request another</Link>
            </div>
            <div className="auth-link-row">
              Back to <Link to="/login">Log in</Link>
            </div>
          </div>
        </div>
      </motion.div>
    </div>
  );
}
