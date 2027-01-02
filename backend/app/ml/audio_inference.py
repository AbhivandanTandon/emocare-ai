import logging
import os
import subprocess
import tempfile
import threading

import librosa
import numpy as np
import torch

from app.ml.model_loader import TRIAGE, get_audio_model, get_device

logger = logging.getLogger("emocare.audio")

SR = 16_000
MAX_LEN = SR * 30
FFMPEG_TIMEOUT_SECONDS = 30

_asr_model = None
_asr_lock = threading.Lock()


def get_asr():
    global _asr_model
    if _asr_model is not None:
        return _asr_model
    with _asr_lock:
        if _asr_model is None:
            from faster_whisper import WhisperModel
            download_root = None
            hf_home = os.environ.get("HF_HOME")
            if hf_home:
                download_root = os.path.join(hf_home, "faster-whisper")
                os.makedirs(download_root, exist_ok=True)
            logger.info(
                "Loading Whisper ASR model (base, CPU int8, cache=%s)",
                download_root or "default",
            )
            _asr_model = WhisperModel(
                "base",
                device="cpu",
                compute_type="int8",
                download_root=download_root,
            )
            logger.info("Whisper ASR model ready.")
    return _asr_model


def _safe_remove(path: str) -> None:
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def _decode_bytes_to_array(audio_bytes: bytes) -> np.ndarray:
    tmp_in = ""
    tmp_out = ""
    try:
        with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as f:
            f.write(audio_bytes)
            tmp_in = f.name

        tmp_out = f"{tmp_in}.wav"
        try:
            subprocess.run(
                ["ffmpeg", "-y", "-i", tmp_in, "-acodec", "pcm_s16le",
                 "-ar", str(SR), "-ac", "1", tmp_out],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
                timeout=FFMPEG_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired as exc:
            raise ValueError("Audio decoding timed out") from exc
        except subprocess.CalledProcessError as exc:
            raise ValueError("Invalid or unsupported audio file") from exc

        arr, _ = librosa.load(tmp_out, sr=SR, mono=True)
    finally:
        _safe_remove(tmp_in)
        _safe_remove(tmp_out)

    if arr.size == 0:
        raise ValueError("Audio is silent")
    arr, _ = librosa.effects.trim(arr, top_db=25)
    if arr.size == 0:
        raise ValueError("Audio is silent")
    arr = arr[:MAX_LEN].astype(np.float32)
    if arr.std() < 1e-8:
        raise ValueError("Audio is silent")
    # Whisper expects waveform samples in [-1, 1]. Do not z-normalise here:
    # dividing by the standard deviation can push clear speech far beyond
    # that range, causing clipping/distortion and empty transcripts.
    return np.clip(arr, -1.0, 1.0).astype(np.float32)


def _normalize_for_audio_model(audio_array: np.ndarray) -> np.ndarray:
    """Preserve the old WavLM input scaling without distorting Whisper input."""
    std = audio_array.std()
    if std < 1e-8:
        return audio_array.astype(np.float32)
    return ((audio_array - audio_array.mean()) / std).astype(np.float32)


def transcribe(audio_array: np.ndarray) -> str:
    model = get_asr()
    audio = np.clip(audio_array, -1.0, 1.0).astype(np.float32)
    # Let Whisper auto-detect the language instead of forcing English, so
    # Hindi/Hinglish speech is not rejected or mistranscribed.
    segments, info = model.transcribe(
        audio,
        beam_size=5,
        vad_filter=False,
        condition_on_previous_text=False,
        without_timestamps=True,
    )
    segment_list = list(segments)
    transcript = " ".join(s.text for s in segment_list).strip()
    logger.info(
        "Whisper transcription: duration=%.2fs peak=%.3f rms=%.3f "
        "language=%s language_probability=%.2f segments=%d transcript_chars=%d",
        len(audio) / SR,
        float(np.max(np.abs(audio))) if audio.size else 0.0,
        float(np.sqrt(np.mean(np.square(audio)))) if audio.size else 0.0,
        getattr(info, "language", "unknown"),
        float(getattr(info, "language_probability", 0.0) or 0.0),
        len(segment_list),
        len(transcript),
    )
    return transcript or "[No speech detected]"


def run_audio_inference(audio_array: np.ndarray) -> dict:
    model = get_audio_model()
    device = get_device()

    if model is None:
        return {
            "label": "Neutral",
            "index": 0,
            "probabilities": {"Neutral": 0.8, "Anxiety": 0.1, "Depression": 0.1},
            "confidence": 0.8,
        }

    x = torch.tensor(audio_array, dtype=torch.float32).unsqueeze(0).to(device)
    with torch.no_grad():
        probs = torch.softmax(model(x), dim=1).cpu().numpy()[0]

    pred = int(np.argmax(probs))
    return {
        "label": TRIAGE[pred],
        "index": pred,
        "probabilities": {TRIAGE[i]: float(probs[i]) for i in range(3)},
        "confidence": float(probs[pred]),
    }


def process_audio_bytes(audio_bytes: bytes) -> tuple:
    arr = _decode_bytes_to_array(audio_bytes)
    transcript = transcribe(arr)
    prediction = run_audio_inference(_normalize_for_audio_model(arr))
    return arr, prediction, transcript