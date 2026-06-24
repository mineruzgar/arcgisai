/**
 * JARVIS HUD efektleri — ses, boot, typewriter, sesli komut, telemetri
 */
(function initHudEffects(global) {
  function resolveApiBase(override) {
    return (
      override ||
      global.__ARCGIS_API_BASE__ ||
      global.arcgisAI?.apiBaseUrl ||
      "http://127.0.0.1:8765"
    );
  }

  /* ── Ses motoru (Web Audio API) ── */
  class SoundEngine {
    constructor() {
      this.ctx = null;
      this.master = null;
      this.enabled = true;
      this.unlocked = false;
      this.unlockPromise = null;
    }

    bindUnlock() {
      const tryUnlock = () => {
        this.unlock().catch(() => {});
      };
      document.addEventListener("pointerdown", tryUnlock, { passive: true });
      document.addEventListener("keydown", tryUnlock, { passive: true });
    }

    async unlock() {
      if (!this.enabled) return false;
      if (this.unlocked && this.ctx?.state === "running") return true;
      if (this.unlockPromise) return this.unlockPromise;

      this.unlockPromise = (async () => {
        if (!this.ctx) {
          const AudioCtx = global.AudioContext || global.webkitAudioContext;
          if (!AudioCtx) return false;
          this.ctx = new AudioCtx();
          this.master = this.ctx.createGain();
          this.master.gain.value = 0.55;
          this.master.connect(this.ctx.destination);
        }
        if (this.ctx.state === "suspended") {
          await this.ctx.resume();
        }
        this.unlocked = this.ctx.state === "running";
        return this.unlocked;
      })();

      try {
        return await this.unlockPromise;
      } finally {
        this.unlockPromise = null;
      }
    }

    async tone(freq, duration, type = "sine", gain = 0.12, delay = 0) {
      if (!this.enabled) return;
      const ok = await this.unlock();
      if (!ok || !this.ctx || !this.master) return;

      const ctx = this.ctx;
      const t0 = ctx.currentTime + delay;
      const osc = ctx.createOscillator();
      const g = ctx.createGain();
      osc.type = type;
      osc.frequency.setValueAtTime(freq, t0);
      g.gain.setValueAtTime(0.0001, t0);
      g.gain.linearRampToValueAtTime(gain, t0 + 0.015);
      g.gain.linearRampToValueAtTime(0.0001, t0 + duration);
      osc.connect(g);
      g.connect(this.master);
      osc.start(t0);
      osc.stop(t0 + duration + 0.02);
    }

    async playSend() {
      await this.tone(880, 0.09, "sine", 0.14);
      await this.tone(1320, 0.07, "sine", 0.1, 0.05);
    }

    async playReceive() {
      await this.tone(440, 0.14, "triangle", 0.13);
      await this.tone(660, 0.11, "triangle", 0.1, 0.07);
      await this.tone(880, 0.16, "sine", 0.08, 0.14);
    }

    async playBoot() {
      const notes = [220, 330, 440, 660];
      for (let i = 0; i < notes.length; i += 1) {
        await this.tone(notes[i], 0.16, "sine", 0.1, i * 0.1);
      }
    }

    async playError() {
      await this.tone(180, 0.28, "sawtooth", 0.12);
      await this.tone(140, 0.32, "sawtooth", 0.08, 0.12);
    }

    async playListenStart() {
      await this.tone(520, 0.12, "sine", 0.12);
    }

    async playListenEnd() {
      await this.tone(780, 0.14, "sine", 0.1);
    }

    async test() {
      await this.playSend();
      await sleep(120);
      await this.playReceive();
    }

    toggle() {
      this.enabled = !this.enabled;
      return this.enabled;
    }
  }

  /* ── TTS — OpenAI neural (birincil) + macOS / web yedek ── */
  class SpeechOutput {
    constructor() {
      this.enabled = localStorage.getItem("arcgis-tts-enabled") === "1";
      this.synth = global.speechSynthesis;
      this.voice = null;
      this.nativeAvailable = global.arcgisAI?.platform === "darwin";
      this.apiBase = global.arcgisAI?.apiBaseUrl || "http://127.0.0.1:8765";
      this.speaking = false;
      this.currentAudio = null;
      this.ttsSource = null;
      this.ttsStatus = null;
      this.onEngineUsed = null;

      if (this.synth) {
        const pickVoice = () => {
          const voices = this.synth.getVoices();
          const prefer = (fn) => voices.find(fn);
          this.voice =
            prefer((v) => /yelda|melisa|filiz|turk/i.test(v.name) && v.lang.startsWith("tr")) ||
            prefer((v) => v.lang === "tr-TR" && /premium|enhanced|natural/i.test(v.name)) ||
            prefer((v) => v.lang === "tr-TR") ||
            prefer((v) => v.lang.startsWith("tr")) ||
            null;
        };
        pickVoice();
        this.synth.addEventListener("voiceschanged", pickVoice);
      }
    }

    summarize(text, maxLen = 500) {
      const clean = String(text || "")
        .replace(/\s+/g, " ")
        .replace(/[·•|/\\*_#]/g, " ")
        .trim();
      if (clean.length <= maxLen) return clean;
      const cut = clean.slice(0, maxLen);
      const lastSpace = cut.lastIndexOf(" ");
      return `${cut.slice(0, lastSpace > 40 ? lastSpace : maxLen)}...`;
    }

    async refreshStatus(force = false) {
      if (this.ttsStatus && !force) return this.ttsStatus;
      try {
        const res = await fetch(`${resolveApiBase(this.apiBase)}/api/speech/status`);
        this.ttsStatus = await res.json();
      } catch (_err) {
        this.ttsStatus = { tts_engine: "native" };
      }
      return this.ttsStatus;
    }

    usesOpenAiTts() {
      return this.ttsStatus?.tts_engine === "openai";
    }

    async speakOpenAI(text) {
      await sound.unlock().catch(() => {});

      const res = await fetch(`${resolveApiBase(this.apiBase)}/api/speech/synthesize`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text }),
      });

      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(typeof data.detail === "string" ? data.detail : `TTS HTTP ${res.status}`);
      }

      const contentType = res.headers.get("content-type") || "";
      const arrayBuffer = await res.arrayBuffer();
      if (!arrayBuffer.byteLength) {
        throw new Error("TTS boş yanıt döndü");
      }
      if (contentType.includes("application/json")) {
        const err = JSON.parse(new TextDecoder().decode(arrayBuffer));
        throw new Error(typeof err.detail === "string" ? err.detail : "TTS hatası");
      }

      try {
        await this.playMp3WithWebAudio(arrayBuffer);
        return true;
      } catch (webAudioErr) {
        /* Web Audio başarısız — blob + HTMLAudio yedek */
        try {
          await this.playMp3WithAudioElement(arrayBuffer);
          return true;
        } catch (elementErr) {
          const detail = elementErr?.message || webAudioErr?.message || "bilinmeyen hata";
          throw new Error(`Ses oynatılamadı: ${detail}`);
        }
      }
    }

    async playMp3WithWebAudio(arrayBuffer) {
      await sound.unlock().catch(() => {});
      if (!sound.ctx) {
        throw new Error("Ses bağlamı kapalı");
      }
      if (sound.ctx.state === "suspended") {
        await sound.ctx.resume();
      }

      this.stopAudioOnly();
      const audioBuffer = await sound.ctx.decodeAudioData(arrayBuffer.slice(0));

      return new Promise((resolve, reject) => {
        const source = sound.ctx.createBufferSource();
        source.buffer = audioBuffer;
        const gain = sound.ctx.createGain();
        gain.gain.value = 1;
        source.connect(gain);
        gain.connect(sound.ctx.destination);
        this.ttsSource = source;

        source.onended = () => {
          if (this.ttsSource === source) this.ttsSource = null;
          resolve(true);
        };

        try {
          source.start(0);
        } catch (err) {
          this.ttsSource = null;
          reject(err);
        }
      });
    }

    async playMp3WithAudioElement(arrayBuffer) {
      await sound.unlock().catch(() => {});
      this.stopAudioOnly();

      const blob = new Blob([arrayBuffer], { type: "audio/mpeg" });
      const url = URL.createObjectURL(blob);

      return new Promise((resolve, reject) => {
        const audio = new Audio();
        audio.src = url;
        audio.volume = 1;
        this.currentAudio = audio;

        const cleanup = () => {
          URL.revokeObjectURL(url);
          if (this.currentAudio === audio) this.currentAudio = null;
        };

        audio.onended = () => {
          cleanup();
          resolve(true);
        };
        audio.onerror = () => {
          cleanup();
          const code = audio.error?.code;
          const msg = code === 4 ? "desteklenmeyen format" : code ? `kod ${code}` : "decode hatası";
          reject(new Error(msg));
        };

        audio.play().catch((err) => {
          cleanup();
          reject(err);
        });
      });
    }

    speakWeb(text) {
      if (!this.synth || !text) return;
      this.synth.cancel();
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.lang = "tr-TR";
      utterance.rate = 1;
      utterance.pitch = 1;
      utterance.volume = 1;
      if (this.voice) utterance.voice = this.voice;
      this.synth.speak(utterance);
    }

    stopAudioOnly() {
      if (this.ttsSource) {
        try {
          this.ttsSource.stop();
        } catch (_err) {
          /* zaten durmuş olabilir */
        }
        this.ttsSource = null;
      }
      if (this.currentAudio) {
        this.currentAudio.pause();
        this.currentAudio.removeAttribute("src");
        this.currentAudio = null;
      }
    }

    notifyEngine(engine, detail = "") {
      if (typeof this.onEngineUsed === "function") {
        this.onEngineUsed(engine, detail);
      }
    }

    async speak(text) {
      if (!this.enabled || !text) return false;
      const summary = this.summarize(text);
      this.speaking = true;
      systemHUD.setMode("speaking");

      try {
        await this.refreshStatus(true);
        const openAiConfigured = this.usesOpenAiTts();

        if (openAiConfigured) {
          try {
            await this.speakOpenAI(summary);
            this.notifyEngine("openai", this.ttsStatus?.tts_voice || "nova");
            return true;
          } catch (err) {
            this.notifyEngine("openai-error", err.message || "TTS hatası");
            throw err;
          }
        }

        if (this.nativeAvailable && global.arcgisAI?.nativeSpeak) {
          const ok = await global.arcgisAI.nativeSpeak(summary);
          if (ok) {
            this.notifyEngine("macos-say");
            return true;
          }
        }

        this.speakWeb(summary);
        this.notifyEngine("web-speech");
        return true;
      } finally {
        this.speaking = false;
        if (systemHUD.mode === "speaking") {
          systemHUD.setMode("idle");
        }
      }
    }

    stop() {
      this.stopAudioOnly();
      if (global.arcgisAI?.stopNativeSpeak) {
        global.arcgisAI.stopNativeSpeak();
      }
      this.synth?.cancel();
      this.speaking = false;
    }

    toggle() {
      this.enabled = !this.enabled;
      localStorage.setItem("arcgis-tts-enabled", this.enabled ? "1" : "0");
      if (!this.enabled) this.stop();
      return this.enabled;
    }
  }

  /* ── Boot sekansı ── */
  const BOOT_LINES_HUD = [
    "GIS INTELLIGENCE v1.0",
    "Neural coğrafi motor yükleniyor…",
    "Portal bağlantısı kuruluyor…",
    "Spatial analiz modülü senkronize",
    "Harita görselleştirme hazır",
    "Sistem online — komut bekleniyor",
  ];

  const BOOT_LINES_CLASSIC = [
    "Melikgazi CBS Portal",
    "Oturum servisi başlatılıyor…",
    "Portal bağlantısı kontrol ediliyor…",
    "Harita katmanları yükleniyor…",
    "Analiz modülleri hazır",
    "Giriş için hazır",
  ];

  function getBootLines() {
    return document.documentElement.dataset.uiTheme === "classic"
      ? BOOT_LINES_CLASSIC
      : BOOT_LINES_HUD;
  }

  async function runBootSequence(onLine, onProgress) {
    const lines = getBootLines();
    for (let i = 0; i < lines.length; i += 1) {
      onLine(lines[i], i);
      onProgress((i + 1) / lines.length);
      await sleep(320 + i * 40);
    }
    await sleep(400);
  }

  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  /* ── Typewriter ── */
  async function typewriter(element, text, speed = 14) {
    element.textContent = "";
    element.classList.add("typing");
    for (let i = 0; i < text.length; i += 1) {
      element.textContent += text[i];
      if (i % 3 === 0) scrollChat();
      await sleep(speed);
    }
    element.classList.remove("typing");
  }

  const DECODE_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789@<>/\\|";

  async function decodeTypewriter(element, text, speed = 12, options = {}) {
    const { skipDecode = false } = options;
    if (!skipDecode) {
      element.classList.add("decoding");
      const len = Math.min(text.length, 28);
      for (let frame = 0; frame < 14; frame += 1) {
        let scramble = "";
        for (let i = 0; i < len; i += 1) {
          scramble += DECODE_CHARS[Math.floor(Math.random() * DECODE_CHARS.length)];
        }
        element.textContent = scramble + (text.length > len ? "…" : "");
        await sleep(32);
      }
      element.classList.remove("decoding");
    }
    await typewriter(element, text, speed);
  }

  async function presentAssistantMessage(element, text, options = {}) {
    const { live = false, speak = false, onSpeakStart = null } = options;
    if (!text) {
      element.textContent = "";
      return;
    }

    const instant = live || document.body.classList.contains("reduce-motion");

    if (instant) {
      element.textContent = text;
      scrollChat();
      if (speak && speech.enabled) {
        onSpeakStart?.();
        await speech.speak(text);
      }
      return;
    }

    const typeSpeed = speak ? 8 : 12;

    if (speak && speech.enabled) {
      onSpeakStart?.();
      await Promise.all([
        decodeTypewriter(element, text, typeSpeed, { skipDecode: true }),
        speech.speak(text),
      ]);
      return;
    }

    await decodeTypewriter(element, text, typeSpeed);
    await sound.playReceive().catch(() => {});
  }

  /* ── Sistem modu + waveform + tema ── */
  class SystemHUD {
    constructor() {
      this.mode = "idle";
      this.badgeEl = null;
      this.waveWrap = null;
      this.waveCanvas = null;
      this.waveCtx = null;
      this.analyser = null;
      this.waveRaf = null;
      this.modes = {
        idle: { label: "Beklemede", cls: "mode-idle" },
        listening: { label: "Dinliyor", cls: "mode-listen" },
        processing: { label: "İşleniyor", cls: "mode-process" },
        speaking: { label: "Konuşuyor", cls: "mode-speak" },
      };
    }

    bind() {
      this.badgeEl = document.getElementById("systemModeBadge");
      this.waveWrap = document.getElementById("waveformWrap");
      this.waveCanvas = document.getElementById("waveformCanvas");
      if (this.waveCanvas) this.waveCtx = this.waveCanvas.getContext("2d");
      const themeBtn = document.getElementById("themeToggleBtn");
      themeBtn?.addEventListener("click", () => cycleUiTheme());
      loadUiTheme();
      this.setMode("idle");
    }

    setMode(mode) {
      if (!this.modes[mode]) mode = "idle";
      this.mode = mode;
      const cfg = this.modes[mode];
      if (this.badgeEl) {
        this.badgeEl.className = `system-mode-badge ${cfg.cls}`;
        const label = this.badgeEl.querySelector(".mode-label");
        if (label) label.textContent = cfg.label;
      }
      document.body.dataset.systemMode = mode;
      const logo = document.getElementById("logoCore");
      if (logo) {
        logo.classList.remove("reactor-listen", "reactor-speak", "reactor-process");
        if (mode === "listening") logo.classList.add("reactor-listen");
        if (mode === "speaking") logo.classList.add("reactor-speak");
        if (mode === "processing") logo.classList.add("reactor-process");
      }
      if (mode !== "listening") this.stopWaveform();
      if (mode === "listening" && this.analyser) this.startWaveform();
    }

    attachAnalyser(analyser) {
      this.analyser = analyser;
      if (this.mode === "listening") this.startWaveform();
    }

    detachAnalyser() {
      this.analyser = null;
      this.stopWaveform();
    }

    startWaveform() {
      this.waveWrap?.classList.remove("hidden");
      if (this.waveRaf) return;
      const draw = () => {
        this.drawWaveform();
        this.waveRaf = requestAnimationFrame(draw);
      };
      this.waveRaf = requestAnimationFrame(draw);
    }

    stopWaveform() {
      this.waveWrap?.classList.add("hidden");
      if (this.waveRaf) {
        cancelAnimationFrame(this.waveRaf);
        this.waveRaf = null;
      }
      if (this.waveCtx && this.waveCanvas) {
        this.waveCtx.clearRect(0, 0, this.waveCanvas.width, this.waveCanvas.height);
      }
    }

    drawWaveform() {
      if (!this.waveCtx || !this.waveCanvas || !this.analyser) return;
      const buffer = new Uint8Array(this.analyser.frequencyBinCount);
      this.analyser.getByteFrequencyData(buffer);
      const { width, height } = this.waveCanvas;
      const ctx = this.waveCtx;
      ctx.clearRect(0, 0, width, height);

      const bars = 32;
      const step = Math.floor(buffer.length / bars);
      const gap = 2;
      const barW = (width - gap * (bars - 1)) / bars;
      const accent = getComputedStyle(document.documentElement).getPropertyValue("--cyan").trim() || "#00f0ff";

      for (let i = 0; i < bars; i += 1) {
        const v = buffer[i * step] / 255;
        const barH = Math.max(2, v * height * 0.92);
        const x = i * (barW + gap);
        const y = (height - barH) / 2;
        ctx.fillStyle = accent;
        ctx.globalAlpha = 0.35 + v * 0.65;
        ctx.fillRect(x, y, barW, barH);
      }
      ctx.globalAlpha = 1;
    }
  }

  let scrollChatFn = () => {};
  function setScrollChat(fn) {
    scrollChatFn = fn;
  }
  function scrollChat() {
    scrollChatFn();
  }

  /* ── Canlı diyalog (Whisper STT → LLM → OpenAI TTS döngüsü) ── */
  const WHISPER_JUNK_RE =
    /^(altyaz[ıi]\s+m\.?\s*k\.?|subtitle[s]?( by)?|captions?( by)?|thank you for watching|izledi[ğg]iniz i[çc]in|abone ol(may[ıi])?( unutmay[ıi]n)?|eri[sş]im\s|sesli\s*betimleme|betimleme\s*derne|\[m[üu]zik\]|\[music\]|\.{2,})/i;
  const URL_IN_STT_RE = /https?:\/\/|www\.\S+|\b[\w-]+\.(com|org|net|tr|io|edu)\b/i;
  const SUBTITLE_JUNK_RE = /seslibetimleme|sesli\s*betimleme|betimleme\s*derne|eri[sş]im\s*www|altyaz[ıi]/i;

  function isMeaningfulSpeech(text) {
    const t = String(text || "").trim();
    if (!t || t.length < 2) return false;
    const compact = t.toLowerCase().replace(/\./g, "").replace(/,/g, "").replace(/\s+/g, " ");
    if (compact === "altyazı mk" || compact === "altyazı m k") return false;
    if (WHISPER_JUNK_RE.test(t)) return false;
    if (URL_IN_STT_RE.test(t)) return false;
    if (SUBTITLE_JUNK_RE.test(t)) return false;
    if (t.length <= 24 && /altyaz/i.test(t) && /\bm\.?\s*k\.?/i.test(t)) return false;
    return true;
  }

  class LiveDialog {
    constructor(inputEl, options = {}) {
      this.inputEl = inputEl;
      this.apiBase = options.apiBase || "http://127.0.0.1:8765";
      this.onStatus = options.onStatus || (() => {});
      this.onAutoSend = options.onAutoSend || null;
      this.canListen = options.canListen || (() => true);
      this.silenceMs = options.silenceMs || 1500;
      this.calibrateMs = options.calibrateMs || 400;
      this.minRecordMs = options.minRecordMs || 400;
      this.active = false;
      this.listening = false;
      this.supported = !!(global.navigator?.mediaDevices?.getUserMedia);
      this.mediaStream = null;
      this.mediaRecorder = null;
      this.chunks = [];
      this.mimeType = "";
      this.toggleBtn = null;
      this.transcribing = false;
      this.sttEngineLabel = null;
      this.resumeAfterReply = false;
      this.autoStopping = false;
      this.skipSend = false;
      this.recordStartAt = 0;
      this.vadTimer = null;
      this.vadAnalyser = null;
      this.vadSource = null;
      this.vadBuffer = null;
      this.lastSpeechAt = 0;
      this.speechDetected = false;
      this.vadThreshold = options.vadThreshold || 0.01;
      this.vadNoiseFloor = 0.008;
      this.peakRms = 0;
      this.maxRecordMs = options.maxRecordMs || 14000;
      this.maxRecordTimer = null;
      this.calibrated = false;
      this.idleTimeoutMs = options.idleTimeoutMs ?? 10000;
      this.onIdleEnd = options.onIdleEnd || null;
      this.endingIdle = false;
    }

    micLevelBars(rms) {
      const level = Math.min(1, rms / 0.08);
      const filled = Math.round(level * 8);
      return `${"▮".repeat(filled)}${"▯".repeat(8 - filled)}`;
    }

    rejectLiveText() {
      if (this.inputEl) this.inputEl.value = "";
      this.lastLiveText = "";
    }

    bindToggle(btn) {
      this.toggleBtn = btn;
      if (!this.supported) {
        btn.disabled = true;
        btn.title = "Mikrofon desteklenmiyor";
        return;
      }
      btn.addEventListener("click", () => this.toggleDialogue());
    }

    syncToggleUi() {
      if (!this.toggleBtn) return;
      this.toggleBtn.classList.toggle("active", this.active);
      this.toggleBtn.classList.toggle("listening", this.listening);
      this.toggleBtn.setAttribute("aria-pressed", String(this.active));
      this.toggleBtn.title = this.active ? "Canlı diyalog açık (duraklat)" : "Canlı diyalog kapalı (başlat)";
      document.body.classList.toggle("dialog-active", this.active);
      localStorage.setItem("arcgis-live-dialog", this.active ? "1" : "0");
    }

    async startDialogue() {
      if (!this.supported || this.active) return;
      this.active = true;
      this.syncToggleUi();
      await this.startListening();
    }

    async stopDialogue(skipSend = true) {
      this.active = false;
      this.endingIdle = false;
      this.skipSend = skipSend;
      this.syncToggleUi();
      if (this.listening) await this.stopListening();
      else this.onStatus("");
    }

    async endIdleSession() {
      if (!this.active || this.endingIdle || this.transcribing || speech.speaking) return;
      this.endingIdle = true;
      this.skipSend = true;
      this.autoStopping = true;
      if (this.listening) await this.stopListening();
      const msg = "Konuşma devam etmiyor, görüşme sonlandırılacak.";
      this.onStatus(msg);
      try {
        if (typeof this.onIdleEnd === "function") {
          await this.onIdleEnd(msg);
        } else if (speech.enabled) {
          await speech.speak(msg);
        }
      } catch (_err) {
        /* ignore */
      }
      await this.stopDialogue(true);
      this.endingIdle = false;
    }

    toggleDialogue() {
      if (this.active) {
        this.stopDialogue(true).catch(() => {});
      } else {
        this.startDialogue().catch(() => {});
      }
    }

    clearVad() {
      systemHUD.detachAnalyser();
      if (this.vadTimer) {
        clearInterval(this.vadTimer);
        this.vadTimer = null;
      }
      if (this.maxRecordTimer) {
        clearTimeout(this.maxRecordTimer);
        this.maxRecordTimer = null;
      }
      if (this.vadSource) {
        try {
          this.vadSource.disconnect();
        } catch (_err) {
          /* ignore */
        }
        this.vadSource = null;
      }
      this.vadAnalyser = null;
      this.vadBuffer = null;
    }

    async startVad() {
      this.clearVad();
      await sound.unlock().catch(() => {});
      const AudioCtx = global.AudioContext || global.webkitAudioContext;
      if (!sound.ctx && AudioCtx) {
        sound.ctx = new AudioCtx();
        sound.master = sound.ctx.createGain();
        sound.master.gain.value = 0.55;
        sound.master.connect(sound.ctx.destination);
      }
      if (!sound.ctx || !this.mediaStream) return;

      if (sound.ctx.state === "suspended") {
        await sound.ctx.resume();
      }

      this.vadSource = sound.ctx.createMediaStreamSource(this.mediaStream);
      this.vadAnalyser = sound.ctx.createAnalyser();
      this.vadAnalyser.fftSize = 2048;
      this.vadSource.connect(this.vadAnalyser);
      this.vadBuffer = new Uint8Array(this.vadAnalyser.fftSize);
      this.lastSpeechAt = Date.now();
      this.speechDetected = false;
      this.peakRms = 0;
      this.vadNoiseFloor = 0.008;
      this.calibrated = false;
      systemHUD.attachAnalyser(this.vadAnalyser);

      this.vadTimer = setInterval(() => {
        this.pollVad().catch(() => {});
      }, 80);
    }

    measureRms() {
      if (!this.vadAnalyser || !this.vadBuffer) return 0;
      this.vadAnalyser.getByteTimeDomainData(this.vadBuffer);
      let sum = 0;
      for (let i = 0; i < this.vadBuffer.length; i += 1) {
        const sample = (this.vadBuffer[i] - 128) / 128;
        sum += sample * sample;
      }
      return Math.sqrt(sum / this.vadBuffer.length);
    }

    async pollVad() {
      if (!this.listening || this.transcribing || speech.speaking) return;

      const rms = this.measureRms();
      const now = Date.now();
      if (rms > this.peakRms) this.peakRms = rms;

      const calibrating = now - this.recordStartAt < this.calibrateMs;
      if (calibrating) {
        this.vadNoiseFloor = Math.min(0.04, Math.max(this.vadNoiseFloor, rms) * 0.85 + this.vadNoiseFloor * 0.15);
        this.onStatus(`Hazır… ${this.micLevelBars(rms)}`);
        return;
      }

      if (!this.calibrated) {
        this.calibrated = true;
        this.vadThreshold = Math.max(0.007, this.vadNoiseFloor * 2.2 + 0.005);
      }

      const speaking = rms >= this.vadThreshold;

      if (speaking) {
        this.speechDetected = true;
        this.lastSpeechAt = now;
        this.onStatus(`Dinliyorum… ${this.micLevelBars(rms)}`);
        return;
      }

      if (!this.speechDetected && now - this.recordStartAt > 2500) {
        this.onStatus(`Konuşun… ${this.micLevelBars(rms)} (eşik ${Math.round(this.vadThreshold * 1000)})`);
      }

      if (!this.speechDetected) {
        if (now - this.recordStartAt >= this.idleTimeoutMs) {
          await this.endIdleSession();
        }
        return;
      }

      const silentFor = now - this.lastSpeechAt;
      const recordedFor = now - this.recordStartAt;
      if (silentFor >= this.silenceMs && recordedFor >= this.minRecordMs) {
        this.autoStopping = true;
        await this.stopListening();
      }
    }

    shouldResumeAfterReply() {
      return this.active;
    }

    async resumeAfterAssistantReply() {
      if (!this.active || this.listening) return;

      await sleep(80);

      for (let attempt = 0; attempt < 60; attempt += 1) {
        if (!this.active || this.listening) return;
        if (typeof this.canListen === "function" && !this.canListen()) {
          await sleep(200);
          continue;
        }
        break;
      }

      if (!this.active || this.listening) return;

      try {
        await this.startListening();
      } catch (_err) {
        setTimeout(() => this.resumeAfterAssistantReply(), 600);
      }
    }

    pickMimeType() {
      const types = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus"];
      return types.find((t) => MediaRecorder.isTypeSupported(t)) || "";
    }

    setListening(state) {
      this.listening = state;
      this.syncToggleUi();
      if (this.inputEl) {
        this.inputEl.classList.toggle("live-listening", state);
        if (state && this.active) {
          this.inputEl.placeholder = "Konuşun — cümle bitince ~1.5 sn susun…";
        } else if (!this.active) {
          this.inputEl.placeholder =
            "Yazarak da komut verebilirsiniz… örn: 400m'den uzun yolları göster";
        }
      }
    }

    async startListening() {
      if (!this.active || this.listening) return;
      this.chunks = [];
      this.lastLiveText = "";
      this.speechDetected = false;
      this.rejectLiveText();
      this.mimeType = this.pickMimeType();

      try {
        await sound.unlock().catch(() => {});
        this.mediaStream = await navigator.mediaDevices.getUserMedia({
          audio: {
            echoCancellation: true,
            noiseSuppression: false,
            autoGainControl: true,
            channelCount: 1,
          },
        });
        await this.startRecorder();
      } catch (err) {
        this.setListening(false);
        this.cleanupStream();
        const msg =
          err.name === "NotAllowedError"
            ? "Mikrofon izni reddedildi."
            : `Mikrofon açılamadı: ${err.message}`;
        this.onStatus(msg);
        sound.playError().catch(() => {});
      }
    }

    async resolveSttLabel() {
      if (this.sttEngineLabel) return this.sttEngineLabel;
      try {
        const res = await fetch(`${resolveApiBase(this.apiBase)}/api/speech/status`);
        const data = await res.json();
        this.sttEngineLabel = data.whisper_configured ? "Whisper" : "Google STT";
      } catch (_err) {
        this.sttEngineLabel = "STT";
      }
      return this.sttEngineLabel;
    }

    async startRecorder() {
      const options = this.mimeType ? { mimeType: this.mimeType } : undefined;
      this.mediaRecorder = new MediaRecorder(this.mediaStream, options);
      this.mediaRecorder.ondataavailable = (event) => {
        if (event.data?.size) this.chunks.push(event.data);
      };

      this.mediaRecorder.start(200);
      this.recordStartAt = Date.now();
      await this.startVad();
      systemHUD.setMode("listening");
      this.setListening(true);
      this.onStatus("Konuşun… mikrofon açık");
      sound.playListenStart().catch(() => {});

      this.maxRecordTimer = setTimeout(() => {
        if (this.listening) {
          this.speechDetected = this.speechDetected || this.peakRms > this.vadNoiseFloor * 1.6;
          this.autoStopping = true;
          this.stopListening().catch(() => {});
        }
      }, this.maxRecordMs);
    }

    async transcribeBlob(blob, live = false) {
      const form = new FormData();
      const ext = (this.mimeType || "").includes("mp4") ? "m4a" : "webm";
      form.append("audio", blob, `speech.${ext}`);

      const query = live ? "?live=1" : "";
      const res = await fetch(`${resolveApiBase(this.apiBase)}/api/speech/transcribe${query}`, {
        method: "POST",
        body: form,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(typeof data.detail === "string" ? data.detail : `HTTP ${res.status}`);
      }
      return {
        text: String(data.text || "").trim(),
        engine: data.engine || "unknown",
        rejected: Boolean(data.rejected),
      };
    }

    async stopListening() {
      const skipSend = this.skipSend;
      this.autoStopping = false;
      this.skipSend = false;
      this.setListening(false);
      this.clearVad();

      if (!skipSend) sound.playListenEnd().catch(() => {});

      if (this.mediaRecorder?.state === "recording") {
        try {
          this.mediaRecorder.requestData();
        } catch (_err) {
          /* ignore */
        }
        await new Promise((resolve) => {
          this.mediaRecorder.onstop = resolve;
          this.mediaRecorder.stop();
        });
      }

      const blob = new Blob(this.chunks, { type: this.mimeType || "audio/webm" });
      const heardSomething =
        this.speechDetected || this.peakRms > (this.vadNoiseFloor || 0.008) * 1.8;
      this.cleanupStream();

      if (skipSend) {
        this.onStatus(this.active ? "" : "Canlı diyalog duraklatıldı.");
        return;
      }

      this.speechDetected = false;
      this.peakRms = 0;

      if (blob.size < 900) {
        this.rejectLiveText();
        this.onStatus(`Duymadım — kayıt çok kısa (${blob.size} bayt). Tekrar konuşun.`);
        await this.resumeAfterAssistantReply();
        return;
      }

      if (!heardSomething) {
        this.rejectLiveText();
        this.onStatus("Ses seviyesi düşük — daha yüksek/net konuşun.");
        await this.resumeAfterAssistantReply();
        return;
      }

      this.transcribing = true;
      systemHUD.setMode("processing");
      this.onStatus("Anladım, yazıya dökülüyor…");
      let sentViaAutoSend = false;
      try {
        const { text, rejected } = await this.transcribeBlob(blob, false);
        if (rejected || !text || !isMeaningfulSpeech(text)) {
          this.rejectLiveText();
          this.onStatus("Anlaşılamadı — tekrar konuşun.");
          await this.resumeAfterAssistantReply();
          return;
        }

        this.lastLiveText = text;
        if (this.inputEl) this.inputEl.value = text;
        if (typeof this.onAutoSend === "function") {
          this.transcribing = false;
          sentViaAutoSend = true;
          this.onStatus("Gönderiliyor…");
          await this.onAutoSend(text);
        }
      } catch (err) {
        this.rejectLiveText();
        const msg = err.message || String(err);
        this.onStatus(msg.includes("HTTP") ? `STT hatası: ${msg}` : `Hata: ${msg}`);
        if (this.active) await this.resumeAfterAssistantReply();
      } finally {
        this.transcribing = false;
      }

      if (sentViaAutoSend && this.active && !this.listening) {
        await this.resumeAfterAssistantReply();
      }
    }

    cleanupStream() {
      this.clearVad();
      this.mediaStream?.getTracks().forEach((track) => track.stop());
      this.mediaStream = null;
      this.mediaRecorder = null;
    }
  }

  /* ── Telemetri paneli ── */
  class TelemetryPanel {
    constructor() {
      this.commands = 0;
      this.matches = 0;
      this.lastLatency = null;
      this.activity = new Array(40).fill(0);
      this.stream = [];
      this.els = {};
    }

    bind() {
      this.els.commands = document.getElementById("telCommands");
      this.els.matches = document.getElementById("telMatches");
      this.els.latency = document.getElementById("telLatency");
      this.els.stream = document.getElementById("telStream");
      this.canvas = document.getElementById("telChart");
      this.ctx = this.canvas?.getContext("2d");
      this.render();
    }

    log(line) {
      const ts = new Date().toLocaleTimeString("tr-TR", { hour12: false });
      this.stream.unshift({ ts, line });
      if (this.stream.length > 6) this.stream.pop();
      this.renderStream();
    }

    recordCommand() {
      this.commands += 1;
      this.bump(0.6);
      this.log("Komut alındı");
      this.render();
    }

    recordResponse(data, latencyMs) {
      if (latencyMs != null) this.lastLatency = Math.round(latencyMs);
      const matches = this.extractMatches(data);
      if (matches != null) {
        this.matches = matches;
        this.bump(1);
        this.log(`${matches} kayıt eşleşti`);
      } else {
        this.bump(0.35);
        this.log(data.type || "Yanıt işlendi");
      }
      this.render();
    }

    recordError(msg) {
      this.bump(0.2);
      this.log(`HATA: ${msg}`);
      this.render();
    }

    extractMatches(data) {
      if (data.spatial_preview?.matched_count != null) return data.spatial_preview.matched_count;
      if (data.filter_preview?.matched_count != null) return data.filter_preview.matched_count;
      if (data.query?.total_matched != null) return data.query.total_matched;
      if (data.type === "search_results" && data.items?.length != null) return data.items.length;
      if (data.map_preview?.matched_count != null) return data.map_preview.matched_count;
      return null;
    }

    bump(intensity) {
      this.activity.shift();
      this.activity.push(intensity);
      this.drawChart();
    }

    render() {
      if (this.els.commands) this.els.commands.textContent = String(this.commands);
      if (this.els.matches) this.els.matches.textContent = String(this.matches);
      if (this.els.latency) {
        this.els.latency.textContent = this.lastLatency != null ? String(this.lastLatency) : "—";
      }
    }

    renderStream() {
      if (!this.els.stream) return;
      this.els.stream.innerHTML = this.stream
        .map(
          (entry) =>
            `<div class="tel-stream-line"><span class="tel-ts">${entry.ts}</span>${entry.line}</div>`
        )
        .join("");
    }

    drawChart() {
      if (!this.ctx || !this.canvas) return;
      const { ctx, canvas } = this;
      const w = canvas.width;
      const h = canvas.height;
      ctx.clearRect(0, 0, w, h);

      ctx.strokeStyle = "rgba(0, 240, 255, 0.12)";
      ctx.lineWidth = 1;
      for (let i = 0; i < 4; i += 1) {
        const y = (h / 4) * i;
        ctx.beginPath();
        ctx.moveTo(0, y);
        ctx.lineTo(w, y);
        ctx.stroke();
      }

      ctx.beginPath();
      ctx.strokeStyle = "#00f0ff";
      ctx.lineWidth = 1.5;
      ctx.shadowColor = "#00f0ff";
      ctx.shadowBlur = 6;
      const step = w / (this.activity.length - 1);
      this.activity.forEach((val, i) => {
        const x = i * step;
        const y = h - val * (h - 6) - 3;
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.stroke();
      ctx.shadowBlur = 0;
    }
  }

  /* ── Particle field ── */
  class ParticleField {
    constructor(canvas) {
      this.canvas = canvas;
      this.ctx = canvas?.getContext("2d");
      this.particles = [];
      this.raf = null;
      this.enabled = !global.matchMedia("(prefers-reduced-motion: reduce)").matches;
    }

    resize() {
      if (!this.canvas) return;
      this.canvas.width = global.innerWidth;
      this.canvas.height = global.innerHeight;
    }

    init() {
      if (!this.enabled || !this.ctx) return;
      this.resize();
      this.particles = Array.from({ length: 55 }, () => this.spawn(true));
      global.addEventListener("resize", () => this.resize());
      this.start();
    }

    spawn(randomY = false) {
      const w = this.canvas?.width || 800;
      const h = this.canvas?.height || 600;
      return {
        x: Math.random() * w,
        y: randomY ? Math.random() * h : h + 8,
        r: 0.6 + Math.random() * 1.4,
        vy: -(0.15 + Math.random() * 0.35),
        vx: (Math.random() - 0.5) * 0.2,
        alpha: 0.15 + Math.random() * 0.45,
      };
    }

    start() {
      if (!this.enabled || this.raf) return;
      const tick = () => {
        this.draw();
        this.raf = requestAnimationFrame(tick);
      };
      this.raf = requestAnimationFrame(tick);
    }

    stop() {
      if (this.raf) cancelAnimationFrame(this.raf);
      this.raf = null;
    }

    draw() {
      if (!this.ctx || !this.canvas) return;
      const { ctx, canvas } = this;
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      const accent = getComputedStyle(document.documentElement).getPropertyValue("--cyan").trim() || "#00f0ff";

      this.particles.forEach((p, i) => {
        p.x += p.vx;
        p.y += p.vy;
        if (p.y < -10) this.particles[i] = this.spawn();
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
        ctx.fillStyle = accent;
        ctx.globalAlpha = p.alpha;
        ctx.fill();
      });
      ctx.globalAlpha = 1;
    }
  }

  /* ── Komut paleti (Ctrl+K) ── */
  class CommandPalette {
    constructor() {
      this.root = null;
      this.input = null;
      this.list = null;
      this.backdrop = null;
      this.open = false;
      this.commands = [];
      this.filtered = [];
      this.selected = 0;
      this.onRecent = null;
    }

    register(cmd) {
      this.commands.push({
        id: cmd.id,
        label: cmd.label,
        hint: cmd.hint || "",
        keywords: cmd.keywords || "",
        run: cmd.run,
        when: cmd.when || (() => true),
      });
    }

    bind() {
      this.root = document.getElementById("cmdPalette");
      this.input = document.getElementById("cmdPaletteInput");
      this.list = document.getElementById("cmdPaletteList");
      this.backdrop = document.getElementById("cmdPaletteBackdrop");
      if (!this.root) return;

      this.backdrop?.addEventListener("click", () => this.hide());
      this.input?.addEventListener("input", () => {
        this.selected = 0;
        this.renderList();
      });
      this.input?.addEventListener("keydown", (e) => this.onKeyDown(e));

      document.addEventListener("keydown", (e) => {
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
          e.preventDefault();
          this.toggle();
        }
        if (e.key === "F11") {
          e.preventDefault();
          this.runById("fullscreen");
        }
      });
    }

    toggle() {
      if (this.open) this.hide();
      else this.show();
    }

    show() {
      if (!this.root) return;
      this.open = true;
      this.root.classList.remove("hidden");
      this.selected = 0;
      if (this.input) {
        this.input.value = "";
        this.input.focus();
      }
      this.renderList();
    }

    hide() {
      if (!this.root) return;
      this.open = false;
      this.root.classList.add("hidden");
    }

    availableCommands() {
      return this.commands.filter((c) => c.when());
    }

    renderList() {
      if (!this.list) return;
      const q = (this.input?.value || "").trim().toLowerCase();
      const pool = this.availableCommands();
      this.filtered = q
        ? pool.filter((c) => {
            const hay = `${c.label} ${c.hint} ${c.keywords}`.toLowerCase();
            return hay.includes(q);
          })
        : pool;
      if (!this.filtered.length) {
        this.list.innerHTML = `<li class="cmd-palette-empty">Sonuç yok</li>`;
        return;
      }
      if (this.selected >= this.filtered.length) this.selected = 0;

      this.list.innerHTML = this.filtered
        .map(
          (c, i) =>
            `<li class="cmd-palette-item${i === this.selected ? " selected" : ""}" data-idx="${i}">
              <span class="cmd-label">${c.label}</span>
              <span class="cmd-hint">${c.hint}</span>
            </li>`
        )
        .join("");

      this.list.querySelectorAll(".cmd-palette-item").forEach((el) => {
        el.addEventListener("click", () => {
          this.selected = Number(el.dataset.idx);
          this.executeSelected();
        });
      });
    }

    onKeyDown(e) {
      if (e.key === "Escape") {
        e.preventDefault();
        this.hide();
        return;
      }
      if (e.key === "ArrowDown") {
        e.preventDefault();
        this.selected = Math.min(this.selected + 1, this.filtered.length - 1);
        this.renderList();
        return;
      }
      if (e.key === "ArrowUp") {
        e.preventDefault();
        this.selected = Math.max(this.selected - 1, 0);
        this.renderList();
        return;
      }
      if (e.key === "Enter") {
        e.preventDefault();
        this.executeSelected();
      }
    }

    executeSelected() {
      const cmd = this.filtered[this.selected];
      if (!cmd) {
        const text = (this.input?.value || "").trim();
        if (text && typeof this.onFreeText === "function") {
          this.hide();
          this.onFreeText(text);
        }
        return;
      }
      this.hide();
      cmd.run();
    }

    runById(id) {
      const cmd = this.commands.find((c) => c.id === id);
      if (cmd && cmd.when()) cmd.run();
    }
  }

  function flashCommand() {
    const el = document.getElementById("cmdFlash");
    if (!el) return;
    el.classList.remove("active");
    void el.offsetWidth;
    el.classList.add("active");
    setTimeout(() => el.classList.remove("active"), 450);
  }

  function toggleFullscreenHud() {
    const on = document.body.classList.toggle("hud-fullscreen");
    localStorage.setItem("arcgis-hud-fullscreen", on ? "1" : "0");
    const btn = document.getElementById("fullscreenBtn");
    btn?.classList.toggle("active", on);
  }

  function loadFullscreenHud() {
    if (localStorage.getItem("arcgis-hud-fullscreen") === "1") {
      document.body.classList.add("hud-fullscreen");
      document.getElementById("fullscreenBtn")?.classList.add("active");
    }
  }

  function loadFullscreenHud() {
    if (localStorage.getItem("arcgis-hud-fullscreen") === "1") {
      document.body.classList.add("hud-fullscreen");
      document.getElementById("fullscreenBtn")?.classList.add("active");
    }
  }

  /* ── Oturum timeline ── */
  class SessionTimeline {
    constructor() {
      this.track = null;
      this.empty = null;
      this.items = [];
      this.maxItems = 24;
    }

    bind() {
      this.track = document.getElementById("timelineTrack");
      this.empty = document.getElementById("timelineEmpty");
    }

    push(type, label) {
      if (!this.track || !label) return;
      const ts = new Date().toLocaleTimeString("tr-TR", { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" });
      this.items.push({ type, label, ts });
      if (this.items.length > this.maxItems) this.items.shift();
      this.render();
    }

    render() {
      if (!this.track) return;
      if (!this.items.length) {
        if (this.empty) this.empty.classList.remove("hidden");
        return;
      }
      if (this.empty) this.empty.classList.add("hidden");
      this.track.innerHTML = this.items
        .map(
          (item) =>
            `<div class="timeline-node timeline-${item.type}" title="${item.ts}">
              <span class="timeline-dot"></span>
              <span class="timeline-text">${item.label}</span>
            </div>`
        )
        .join("");
      this.track.scrollLeft = this.track.scrollWidth;
    }
  }

  const UI_THEME_ORDER = ["classic", "hud", "hud-amber"];

  const UI_THEME_LABELS = {
    classic: "Kurumsal",
    hud: "HUD",
    "hud-amber": "HUD Amber",
  };

  function getCurrentUiTheme() {
    const saved = localStorage.getItem("arcgis-ui-theme");
    if (saved && UI_THEME_ORDER.includes(saved)) return saved;
    if (localStorage.getItem("arcgis-theme") === "amber") return "hud-amber";
    return "classic";
  }

  function syncParticlesForTheme(theme) {
    if (theme === "classic" || document.body.classList.contains("reduce-motion")) {
      particleField.stop();
    } else {
      particleField.init();
    }
    if (global.ClassicGeo) {
      if (theme === "classic" && !document.body.classList.contains("reduce-motion")) {
        global.ClassicGeo.start();
      } else {
        global.ClassicGeo.stop();
      }
    }
  }

  function applyUiTheme(theme) {
    const themeBtn = document.getElementById("themeToggleBtn");
    const root = document.documentElement;

    root.dataset.uiTheme = theme === "classic" ? "classic" : "hud";
    themeBtn?.classList.remove("active-theme-amber", "active-theme-classic", "active-theme-hud");

    if (theme === "classic") {
      delete root.dataset.theme;
      themeBtn?.classList.add("active-theme-classic");
    } else if (theme === "hud-amber") {
      root.dataset.theme = "amber";
      themeBtn?.classList.add("active-theme-amber", "active-theme-hud");
    } else {
      delete root.dataset.theme;
      themeBtn?.classList.add("active-theme-hud");
    }

    localStorage.setItem("arcgis-ui-theme", theme);
    if (theme === "hud-amber") {
      localStorage.setItem("arcgis-theme", "amber");
    } else if (theme === "hud") {
      localStorage.setItem("arcgis-theme", "cyan");
    }

    const label = UI_THEME_LABELS[theme] || theme;
    if (themeBtn) {
      themeBtn.title = `Tema: ${label} (tıkla: değiştir)`;
    }

    syncParticlesForTheme(theme);
  }

  function loadUiTheme() {
    applyUiTheme(getCurrentUiTheme());
  }

  function cycleUiTheme() {
    const current = getCurrentUiTheme();
    const next = UI_THEME_ORDER[(UI_THEME_ORDER.indexOf(current) + 1) % UI_THEME_ORDER.length];
    applyUiTheme(next);
    return next;
  }

  function toggleReduceMotion() {
    const on = document.body.classList.toggle("reduce-motion");
    localStorage.setItem("arcgis-reduce-motion", on ? "1" : "0");
    document.getElementById("reduceMotionBtn")?.classList.toggle("active", on);
    if (on) particleField.stop();
    else syncParticlesForTheme(getCurrentUiTheme());
  }

  function loadReduceMotion() {
    if (localStorage.getItem("arcgis-reduce-motion") === "1") {
      document.body.classList.add("reduce-motion");
      document.getElementById("reduceMotionBtn")?.classList.add("active");
      particleField.stop();
    }
  }

  let lastMapPayload = null;

  function postMapToFrame(payload) {
    const frame = document.getElementById("mapSplitFrame");
    if (!frame?.contentWindow) return false;
    const apiBase = window.__ARCGIS_API_BASE__ || "http://127.0.0.1:8765";
    frame.contentWindow.postMessage({ type: "map-config", apiBase }, "*");
    frame.contentWindow.postMessage({ type: "map-data", payload }, "*");
    return true;
  }

  function openMapSplit(payload) {
    lastMapPayload = payload;
    const panel = document.getElementById("mapSplitPanel");
    const title = document.getElementById("mapSplitTitle");
    const mapTitle = payload?.title || payload?.map_preview?.title || "Harita Önizleme";
    if (title) title.textContent = mapTitle;
    panel?.classList.remove("hidden");
    document.body.classList.add("split-map-active");
    localStorage.setItem("arcgis-split-map", "1");
    document.getElementById("splitMapBtn")?.classList.add("active");

    const send = () => postMapToFrame(payload);
    const frame = document.getElementById("mapSplitFrame");
    if (frame) {
      if (frame.dataset.loaded === "1") send();
      else {
        frame.addEventListener("load", () => {
          frame.dataset.loaded = "1";
          send();
        }, { once: true });
        if (frame.contentDocument?.readyState === "complete") {
          frame.dataset.loaded = "1";
          send();
        }
      }
    }
    sessionTimeline?.push("map", "Harita");
  }

  function closeMapSplit() {
    document.getElementById("mapSplitPanel")?.classList.add("hidden");
    document.body.classList.remove("split-map-active");
    localStorage.setItem("arcgis-split-map", "0");
    document.getElementById("splitMapBtn")?.classList.remove("active");
  }

  function loadMapSplit() {
    if (localStorage.getItem("arcgis-split-map") === "1") {
      document.body.classList.add("split-map-active");
      document.getElementById("mapSplitPanel")?.classList.remove("hidden");
      document.getElementById("splitMapBtn")?.classList.add("active");
    }
  }

  const sound = new SoundEngine();
  sound.bindUnlock();
  const speech = new SpeechOutput();
  const telemetry = new TelemetryPanel();
  const systemHUD = new SystemHUD();
  const commandPalette = new CommandPalette();
  const particleField = new ParticleField(document.getElementById("hudParticles"));
  const sessionTimeline = new SessionTimeline();

  global.HUD = {
    sound,
    speech,
    telemetry,
    systemHUD,
    commandPalette,
    particleField,
    sessionTimeline,
    flashCommand,
    toggleFullscreenHud,
    loadFullscreenHud,
    toggleReduceMotion,
    loadReduceMotion,
    loadUiTheme,
    cycleUiTheme,
    getCurrentUiTheme,
    setUiTheme: applyUiTheme,
    openMapSplit,
    closeMapSplit,
    loadMapSplit,
    getLastMapPayload: () => lastMapPayload,
    runBootSequence,
    typewriter,
    decodeTypewriter,
    presentAssistantMessage,
    LiveDialog,
    setScrollChat,
    sleep,
  };
})(window);
