import React, { useState } from 'react';
import { motion } from 'framer-motion';
import toast from 'react-hot-toast';
import API from '../api/client';
import { useAuthStore } from '../store/authStore';
import './BookAppointmentModal.css';

export default function PrivacyModal({ onClose }) {
  const clearUser = useAuthStore((s) => s.clearUser);
  const [exporting, setExporting] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [confirmText, setConfirmText] = useState('');

  const handleExport = async () => {
    setExporting(true);
    try {
      const { data } = await API.get('/users/export');
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `emocare-data-export-${new Date().toISOString().slice(0, 10)}.json`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast.success('Data export downloaded');
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to export data');
    } finally {
      setExporting(false);
    }
  };

  const handleDelete = async () => {
    if (confirmText.trim() !== 'DELETE') {
      toast.error('Please type DELETE to confirm');
      return;
    }
    setDeleting(true);
    try {
      await API.delete('/users/me');
      toast.success('Account and data permanently deleted');
      clearUser();
      window.location.replace('/login');
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to delete account');
      setDeleting(false);
    }
  };

  return (
    <motion.div
      className="modal-overlay"
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      onClick={(e) => e.target === e.currentTarget && onClose()}
    >
      <motion.div
        className="modal-box privacy-modal"
        initial={{ opacity: 0, y: 24, scale: 0.96 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        exit={{ opacity: 0, y: 24 }}
        transition={{ duration: 0.25, ease: [0.16, 1, 0.3, 1] }}
      >
        <div className="modal-header">
          <h2 className="modal-title">Privacy & Data Controls</h2>
          <button className="modal-close" onClick={onClose}>×</button>
        </div>

        <div className="modal-body">
          <div className="modal-field">
            <label className="input-label">Export your data (JSON)</label>
            <p style={{ fontSize: '0.85rem', color: 'var(--text-3)', margin: '0 0 8px' }}>
              Download your profile, intake answers, appointments, and decrypted chat history.
            </p>
            <button
              className="btn btn-secondary btn-sm"
              onClick={handleExport}
              disabled={exporting}
            >
              {exporting ? 'Preparing export...' : 'Download My Data'}
            </button>
          </div>

          <hr style={{ border: 'none', borderTop: '1px solid var(--border-1)', margin: '16px 0' }} />

          <div className="modal-field">
            <label className="input-label" style={{ color: 'var(--r-high)' }}>
              Delete account permanently
            </label>
            <p style={{ fontSize: '0.85rem', color: 'var(--text-3)', margin: '0 0 8px' }}>
              This permanently removes your profile, sessions, messages, stored audio, alerts,
              and appointments. Type <strong>DELETE</strong> to confirm.
            </p>
            <input
              className="input"
              type="text"
              placeholder="Type DELETE"
              required
              value={confirmText}
              onChange={(e) => setConfirmText(e.target.value)}
            />
          </div>
        </div>

        <div className="modal-footer">
          <button className="btn btn-secondary" onClick={onClose}>Close</button>
          <button
            className="btn btn-danger"
            onClick={handleDelete}
            disabled={deleting || confirmText.trim() !== 'DELETE'}
          >
            {deleting ? 'Deleting...' : 'Delete My Account'}
          </button>
        </div>
      </motion.div>
    </motion.div>
  );
}
