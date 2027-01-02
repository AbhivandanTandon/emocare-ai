import React, { useState, useRef, useEffect } from 'react';
import { motion } from 'framer-motion';
import toast from 'react-hot-toast';

function getSupportedMimeType() {
  if (typeof MediaRecorder === 'undefined') return '';
  const candidates = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg'];
  return candidates.find((t) => MediaRecorder.isTypeSupported(t)) || '';
}

export default function AudioRecorder({ onRecorded }) {
  const [recording, setRecording] = useState(false);
  const [secs, setSecs]           = useState(0);
  const mrRef     = useRef(null);
  const streamRef = useRef(null);
  const chunks    = useRef([]);
  const timerRef  = useRef(null);

  useEffect(() => () => {
    clearInterval(timerRef.current);
    if (mrRef.current && mrRef.current.state !== 'inactive') {
      mrRef.current.onstop = null;
      mrRef.current.stop();
    }
    streamRef.current?.getTracks().forEach((t) => t.stop());
  }, []);

  const toggle = async () => {
    if (recording) {
      mrRef.current?.stop();
      clearInterval(timerRef.current);
    } else {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        streamRef.current = stream;
        const mimeType = getSupportedMimeType();
        const mr = mimeType
          ? new MediaRecorder(stream, { mimeType })
          : new MediaRecorder(stream);
        const resolvedType = mr.mimeType || mimeType || 'audio/webm';

        chunks.current = [];
        setSecs(0);

        mr.ondataavailable = (e) => {
          if (e.data.size > 0) chunks.current.push(e.data);
        };
        mr.onstop = () => {
          onRecorded(new Blob(chunks.current, { type: resolvedType }));
          stream.getTracks().forEach((t) => t.stop());
          streamRef.current = null;
          setRecording(false);
          setSecs(0);
        };

        mr.start();
        mrRef.current = mr;
        setRecording(true);
        timerRef.current = setInterval(() => setSecs((s) => s + 1), 1000);
      } catch {
        toast.error('Microphone access denied or unavailable.');
      }
    }
  };

  return (
    <motion.button
      onClick={toggle}
      style={{
        height:       38,
        minWidth:     recording ? 72 : 52,
        borderRadius: 10,
        background:   recording ? 'rgba(192,56,32,0.1)' : 'var(--c01)',
        border:       `1px solid ${recording ? 'var(--danger)' : 'var(--ribbon)'}`,
        color:        recording ? 'var(--danger)' : 'var(--ribbon)',
        display:      'flex',
        alignItems:   'center',
        justifyContent: 'center',
        gap:          6,
        padding:      '0 14px',
        fontSize:     '0.875rem',
        fontWeight:   600,
        fontFamily:   'var(--font-body)',
        transition:   'all 0.15s',
        flexShrink:   0,
        cursor:       'pointer',
        letterSpacing: '0.1px',
        boxShadow:    '0 2px 8px rgba(70, 41, 17, 0.14)',
      }}
      whileHover={{ y: -1 }}
      whileTap={{ scale: 0.97 }}
      title={recording ? `Stop recording (${secs}s)` : 'Record audio'}
    >
      {recording ? (
        <>
          <span style={{
            width: 7, height: 7,
            borderRadius: '50%',
            background: 'var(--r-high)',
            animation: 'rec-blink 1s ease-in-out infinite',
            flexShrink: 0,
          }} />
          {secs}s
          <style>{`
            @keyframes rec-blink {
              0%, 100% { opacity: 1; }
              50% { opacity: 0.3; }
            }
          `}</style>
        </>
      ) : (
        'Rec'
      )}
    </motion.button>
  );
}
