import React from 'react';
import './IntakePromptModal.css';

export default function IntakePromptModal({ onComplete, onLater }) {
  return (
    <div className="intake-prompt-backdrop" role="presentation">
      <div
        className="intake-prompt-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="intake-prompt-title"
        aria-describedby="intake-prompt-description"
      >
        <p className="intake-prompt-eyebrow">Before you start chatting</p>
        <h2 id="intake-prompt-title">Complete your intake and consent form</h2>
        <p id="intake-prompt-description">
          EmoCare AI needs your intake details and consent before the AI chat can
          process your messages. The form takes a few minutes and includes the
          required AI-support and data-processing consent options.
        </p>
        <div className="intake-prompt-actions">
          <button type="button" className="btn btn-primary" onClick={onComplete}>
            Complete intake form
          </button>
          <button type="button" className="btn btn-secondary" onClick={onLater}>
            Remind me later
          </button>
        </div>
      </div>
    </div>
  );
}
