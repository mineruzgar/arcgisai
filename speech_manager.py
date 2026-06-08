"""Ses kaydı transkripsiyonu — OpenAI Whisper (birincil) veya Google STT (yedek)."""

import os
import re
import tempfile
from typing import Optional

from config import get_openai_config

WHISPER_PROMPT = ""

# Whisper sessizlik / gürültüde sık uydurduğu metinler
WHISPER_HALLUCINATION_RE = re.compile(
    r"^("
    r"altyaz[ıi]\s+m\.?\s*k\.?"
    r"|subtitle[s]?( by)?"
    r"|captions?( by)?"
    r"|thank you for watching"
    r"|thanks for watching"
    r"|izledi[ğg]iniz i[çc]in te[sş]ekk[üu]r"
    r"|abone ol(may[ıi])?( unutmay[ıi]n)?"
    r"|be[ğg]eni(yi)? unutmay[ıi]n"
    r"|eri[sş]im\s+"
    r"|sesli\s*betimleme"
    r"|betimleme\s*derne[ğg]i"
    r"|amara\.org"
    r"|\[m[üu]zik\]"
    r"|\[music\]"
    r"|\.{2,}"
    r")[\s.!]*",
    re.IGNORECASE,
)
URL_IN_STT_RE = re.compile(
    r"https?://|www\.\S+|\b[\w-]+\.(com|org|net|tr|io|edu)\b",
    re.IGNORECASE,
)
SUBTITLE_JUNK_RE = re.compile(
    r"seslibetimleme|sesli\s*betimleme|betimleme\s*derne|eri[sş]im\s*www|altyaz[ıi]",
    re.IGNORECASE,
)


class SpeechError(Exception):
    """Konuşma tanıma hatası."""


def speech_engine_status() -> dict:
    """Hangi STT/TTS motorlarının kullanılabileceğini döner."""
    openai = get_openai_config()
    tts_model = os.getenv("OPENAI_TTS_MODEL", "tts-1-hd")
    tts_voice = os.getenv("OPENAI_TTS_VOICE", "nova")
    return {
        "primary_stt": "whisper" if openai.configured else "google",
        "whisper_configured": openai.configured,
        "whisper_model": "whisper-1" if openai.configured else None,
        "tts_engine": "openai" if openai.configured else "native",
        "tts_model": tts_model if openai.configured else None,
        "tts_voice": tts_voice if openai.configured else None,
    }


def _normalize_stt_text(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip())


def _is_whisper_hallucination(text: str) -> bool:
    normalized = _normalize_stt_text(text)
    if not normalized or len(normalized) < 2:
        return True
    lower = normalized.lower()
    compact = lower.replace(".", "").replace(",", "")

    if compact in {"altyazı mk", "altyazı m k", "m k", "mk"}:
        return True
    if WHISPER_HALLUCINATION_RE.search(normalized):
        return True
    if URL_IN_STT_RE.search(normalized):
        return True
    if SUBTITLE_JUNK_RE.search(normalized):
        return True
    if len(normalized) <= 24 and "altyaz" in compact and "m" in compact and "k" in compact:
        return True
    return False


def _segment_value(segment, key, default=None):
    if isinstance(segment, dict):
        return segment.get(key, default)
    return getattr(segment, key, default)


def _audio_likely_has_speech(data: bytes, filename: str, *, live: bool = False) -> bool:
    """Çok düşük ses seviyesinde Whisper'a gitme — halüsinasyon riski."""
    min_bytes = 800 if live else 1000
    if len(data) < min_bytes:
        return False

    try:
        from pydub import AudioSegment
    except ImportError:
        return True

    suffix = _suffix_for_filename(filename)
    tmp_path = ""
    try:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(data)
            tmp_path = tmp.name
        audio = AudioSegment.from_file(tmp_path)
        min_ms = 250 if live else 350
        if len(audio) < min_ms:
            return False
        min_dbfs = -58 if live else -55
        if audio.dBFS == float("-inf") or audio.dBFS < min_dbfs:
            return False
        return True
    except Exception:
        return len(data) >= min_bytes
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)


def _suffix_for_filename(filename: str) -> str:
    lower = filename.lower()
    if lower.endswith(".webm"):
        return ".webm"
    if lower.endswith(".mp4") or lower.endswith(".m4a"):
        return ".m4a"
    if lower.endswith(".ogg"):
        return ".ogg"
    return ".webm"


def _prepare_whisper_audio(data: bytes, filename: str) -> tuple[bytes, str]:
    """WebM/Opus kayıtlarını Whisper için 16kHz mono WAV'a çevirir."""
    try:
        from pydub import AudioSegment
    except ImportError:
        return data, filename

    suffix = _suffix_for_filename(filename)
    src_path = ""
    wav_path = ""
    try:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(data)
            src_path = tmp.name
        audio = AudioSegment.from_file(src_path)
        audio = audio.set_channels(1).set_frame_rate(16000)
        wav_path = f"{src_path}.whisper.wav"
        audio.export(wav_path, format="wav")
        with open(wav_path, "rb") as wav_file:
            return wav_file.read(), "speech.wav"
    except Exception:
        return data, filename
    finally:
        for path in (src_path, wav_path):
            if path and os.path.exists(path):
                os.unlink(path)


def _transcribe_with_whisper(data: bytes, filename: str, *, strict: bool = True) -> str:
    openai_cfg = get_openai_config()
    if not openai_cfg.configured:
        raise SpeechError("OPENAI_API_KEY tanımlı değil.")

    from openai import OpenAI

    client_kwargs = {"api_key": openai_cfg.api_key}
    if openai_cfg.base_url:
        client_kwargs["base_url"] = openai_cfg.base_url
    client = OpenAI(**client_kwargs)

    whisper_data, whisper_name = _prepare_whisper_audio(data, filename)

    suffix = _suffix_for_filename(whisper_name)
    tmp_path = ""
    try:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(whisper_data)
            tmp_path = tmp.name

        with open(tmp_path, "rb") as audio_file:
            whisper_kwargs = {
                "model": "whisper-1",
                "file": audio_file,
                "language": "tr",
                "temperature": 0,
                "response_format": "json",
            }
            if WHISPER_PROMPT:
                whisper_kwargs["prompt"] = WHISPER_PROMPT
            result = client.audio.transcriptions.create(**whisper_kwargs)
        text = _normalize_stt_text(getattr(result, "text", "") or "")
        if not text:
            raise SpeechError("Whisper boş sonuç döndürdü.")
        if _is_whisper_hallucination(text):
            raise SpeechError("Konuşma algılanmadı.")
        return text
    except SpeechError:
        raise
    except Exception as exc:
        raise SpeechError(f"Whisper hatası: {exc}") from exc
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)


def _transcribe_with_google(data: bytes, filename: str) -> str:
    try:
        from pydub import AudioSegment
        import speech_recognition as sr
    except ImportError as exc:
        raise SpeechError(
            "Ses tanıma için pydub ve SpeechRecognition gerekli. "
            "pip install pydub SpeechRecognition ve ffmpeg kurulu olmalı."
        ) from exc

    suffix = _suffix_for_filename(filename)
    webm_path = ""
    wav_path = ""
    try:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(data)
            webm_path = tmp.name

        audio = AudioSegment.from_file(webm_path)
        wav_path = f"{webm_path}.wav"
        audio.export(wav_path, format="wav")

        recognizer = sr.Recognizer()
        with sr.AudioFile(wav_path) as source:
            recorded = recognizer.record(source)
        text = _normalize_stt_text(recognizer.recognize_google(recorded, language="tr-TR"))
        if not text:
            raise SpeechError("Konuşma anlaşılamadı.")
        if _is_whisper_hallucination(text):
            raise SpeechError("Konuşma algılanmadı.")
        return text
    except sr.UnknownValueError as exc:
        raise SpeechError("Konuşma anlaşılamadı. Daha net konuşmayı deneyin.") from exc
    except sr.RequestError as exc:
        raise SpeechError(f"Google STT servisine ulaşılamadı: {exc}") from exc
    except SpeechError:
        raise
    except Exception as exc:
        if "ffmpeg" in str(exc).lower() or "ffprobe" in str(exc).lower():
            raise SpeechError(
                "ffmpeg bulunamadı. brew install ffmpeg ile kurun veya OPENAI_API_KEY tanımlayın."
            ) from exc
        raise SpeechError(f"Ses işlenemedi: {exc}") from exc
    finally:
        for path in (webm_path, wav_path):
            if path and os.path.exists(path):
                os.unlink(path)


def transcribe_audio(data: bytes, filename: str = "speech.webm", *, live: bool = False) -> dict:
    """Ses dosyasını metne çevirir. {text, engine} döner; live modda yumuşak red mümkün."""
    min_bytes = 800 if live else 1000
    if not data or len(data) < min_bytes:
        if live:
            return {"text": "", "engine": "whisper", "rejected": True}
        raise SpeechError("Kayıt çok kısa. Biraz daha konuşun.")

    if not _audio_likely_has_speech(data, filename, live=live):
        if live:
            return {"text": "", "engine": "whisper", "rejected": True}
        raise SpeechError("Konuşma algılanmadı.")

    openai_cfg = get_openai_config()
    if openai_cfg.configured:
        try:
            text = _transcribe_with_whisper(data, filename, strict=not live)
            return {"text": text, "engine": "whisper"}
        except SpeechError as exc:
            if live:
                return {"text": "", "engine": "whisper", "rejected": True}
            raise
        except Exception as exc:
            raise SpeechError(f"Whisper hatası: {exc}") from exc

    try:
        text = _transcribe_with_google(data, filename)
        return {"text": text, "engine": "google"}
    except SpeechError as exc:
        if live:
            return {"text": "", "engine": "google", "rejected": True}
        raise


def _prepare_tts_text(text: str, max_len: int = 500) -> str:
    clean = (
        str(text or "")
        .replace("\n", " ")
        .replace("·", " ")
        .replace("•", " ")
        .replace("|", " ")
        .replace("/", " ")
        .replace("*", " ")
        .replace("#", " ")
        .replace("_", " ")
    )
    while "  " in clean:
        clean = clean.replace("  ", " ")
    clean = clean.strip()
    if len(clean) <= max_len:
        return clean
    cut = clean[:max_len]
    last_space = cut.rfind(" ")
    return cut[: last_space if last_space > 40 else max_len].rstrip() + "..."


def synthesize_speech(text: str) -> tuple[bytes, str]:
    """Metni doğal sese çevirir (OpenAI TTS). (mp3_bytes, engine) döner."""
    openai_cfg = get_openai_config()
    if not openai_cfg.configured:
        raise SpeechError("OPENAI_API_KEY tanımlı değil.")

    prepared = _prepare_tts_text(text)
    if not prepared:
        raise SpeechError("Okunacak metin yok.")

    from openai import OpenAI

    client_kwargs = {"api_key": openai_cfg.api_key}
    if openai_cfg.base_url:
        client_kwargs["base_url"] = openai_cfg.base_url
    client = OpenAI(**client_kwargs)

    model = os.getenv("OPENAI_TTS_MODEL", "tts-1-hd")
    voice = os.getenv("OPENAI_TTS_VOICE", "nova")
    speed = float(os.getenv("OPENAI_TTS_SPEED", "0.95"))

    try:
        response = client.audio.speech.create(
            model=model,
            voice=voice,
            input=prepared,
            response_format="mp3",
            speed=speed,
        )
        audio_bytes = response.content
        if not audio_bytes:
            raise SpeechError("TTS boş ses döndürdü.")
        return audio_bytes, "openai"
    except SpeechError:
        raise
    except Exception as exc:
        raise SpeechError(f"TTS hatası: {exc}") from exc
