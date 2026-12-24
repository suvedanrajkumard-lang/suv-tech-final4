// SUV Tech Solutions — High-Output Arena Sound Synthesizer (100% Offline)
window.SUVAudio = (function () {
  let ctx = null;
  let lastSeq = -1;
  let onStateChange = null;

  function ensureCtx() {
    if (!ctx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (AC) ctx = new AC();
    }
    if (ctx && ctx.state === "suspended") {
      ctx.resume().then(() => notify()).catch(() => {});
    }
    notify();
    return ctx;
  }

  function notify() {
    if (typeof onStateChange === "function") {
      onStateChange(ctx ? ctx.state : "unavailable");
    }
  }

  ["click", "touchstart", "keydown"].forEach(ev => {
    window.addEventListener(ev, () => ensureCtx(), { passive: true });
  });

  function makeMaster(volume) {
    const c = ensureCtx();
    if (!c || c.state !== "running") return null;
    const comp = c.createDynamicsCompressor();
    comp.threshold.setValueAtTime(-10, c.currentTime);
    comp.knee.setValueAtTime(8, c.currentTime);
    comp.ratio.setValueAtTime(10, c.currentTime);
    comp.attack.setValueAtTime(0.002, c.currentTime);
    comp.release.setValueAtTime(0.14, c.currentTime);

    const gain = c.createGain();
    gain.gain.setValueAtTime(Math.max(0.05, Math.min(2.6, volume || 1.8)), c.currentTime);
    gain.connect(comp);
    comp.connect(c.destination);
    return { ctx: c, dest: gain, now: c.currentTime };
  }

  function tone(m, type, freq, startOffset, dur, level = 0.65, endFreq = null) {
    const osc = m.ctx.createOscillator();
    const g = m.ctx.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(freq, m.now + startOffset);
    if (endFreq !== null) {
      osc.frequency.exponentialRampToValueAtTime(endFreq, m.now + startOffset + dur);
    }
    g.gain.setValueAtTime(0.001, m.now + startOffset);
    g.gain.linearRampToValueAtTime(level, m.now + startOffset + 0.012);
    g.gain.setValueAtTime(level, m.now + startOffset + Math.max(0.02, dur - 0.05));
    g.gain.exponentialRampToValueAtTime(0.001, m.now + startOffset + dur);
    osc.connect(g);
    g.connect(m.dest);
    osc.start(m.now + startOffset);
    osc.stop(m.now + startOffset + dur + 0.02);
  }

  function play(name, volume = 1.8, style = "arena", muted = false) {
    if (muted || !name) return;
    const m = makeMaster(volume);
    if (!m) return;

    if (name === "beep") {
      tone(m, "sine", 1046, 0, 0.13, 0.78);
    } else if (name === "warn10") {
      tone(m, "square", 920, 0, 0.13, 0.58);
      tone(m, "square", 920, 0.18, 0.13, 0.58);
    } else if (name === "point") {
      tone(m, "triangle", 1240, 0, 0.075, 0.65);
      tone(m, "sine", 1680, 0.04, 0.10, 0.58);
    } else if (name === "gamjeom") {
      tone(m, "sawtooth", 240, 0, 0.2, 0.65);
      tone(m, "sawtooth", 175, 0.22, 0.26, 0.72);
    } else if (name === "ivr") {
      tone(m, "sawtooth", 640, 0, 0.2, 0.72);
      tone(m, "sawtooth", 960, 0.22, 0.34, 0.78);
    } else if (name === "gong") {
      tone(m, "triangle", 440, 0, 0.55, 0.85, 385);
      tone(m, "sine", 880, 0, 0.42, 0.52, 770);
      tone(m, "sawtooth", 220, 0, 0.48, 0.48);
    } else if (name === "buzzer") {
      if (style === "gong") {
        tone(m, "triangle", 310, 0, 1.35, 0.92, 240);
        tone(m, "sawtooth", 155, 0, 1.35, 0.68, 130);
        tone(m, "sine", 620, 0, 0.95, 0.48);
      } else if (style === "electronic") {
        [311, 466, 622].forEach(f => tone(m, "square", f, 0, 1.25, 0.52));
      } else {
        [220, 224, 330, 440, 445].forEach(f => tone(m, "sawtooth", f, 0, 1.4, 0.44));
      }
    } else if (name === "victory") {
      tone(m, "triangle", 523.25, 0.00, 0.15, 0.78);
      tone(m, "triangle", 659.25, 0.15, 0.15, 0.78);
      tone(m, "triangle", 783.99, 0.30, 0.15, 0.78);
      tone(m, "sawtooth", 1046.5, 0.45, 0.72, 0.68);
      tone(m, "triangle", 523.25, 0.45, 0.72, 0.58);
    }
  }

  function handleStateAudio(audioState) {
    if (!audioState) return;
    if (lastSeq === -1) {
      lastSeq = audioState.eventSeq || 0;
      return;
    }
    if ((audioState.eventSeq || 0) > lastSeq) {
      lastSeq = audioState.eventSeq;
      play(audioState.lastEvent, audioState.volume, audioState.buzzerStyle, audioState.muted);
    }
  }

  function watchState(cb) {
    onStateChange = cb;
    notify();
  }

  return { play, handleStateAudio, unlock: ensureCtx, watchState };
})();
