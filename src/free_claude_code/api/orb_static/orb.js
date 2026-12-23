"use strict";
// JARVIS Orb: draw the orb, type the reply out, then speak it with a local voice.
(() => {
  const $ = (id) => document.getElementById(id);
  const canvas = $("orb"), ctx = canvas.getContext("2d");
  const caption = $("caption"), you = $("you"), input = $("text");
  const store = {
    get: (k, d) => { try { const v = localStorage.getItem("orb." + k); return v === null ? d : JSON.parse(v); } catch { return d; } },
    set: (k, v) => { try { localStorage.setItem("orb." + k, JSON.stringify(v)); } catch { /* private mode */ } },
  };
  // Looks the owner can switch between (gear > Look). Gold is the default.
  const THEMES = {
    core: { name: "Gold core (original)", style: "core", bg: ["#0b1a28", "#02070d"], accent: "#ffc861",
      colors: { idle: [255, 200, 97], listening: [255, 220, 140], thinking: [255, 170, 60], speaking: [255, 214, 130], error: [255, 93, 108] } },
    gold: { name: "Gold", style: "gold", bg: ["#1a1203", "#050301"], accent: "#f5c24a",
      colors: { idle: [255, 190, 70], listening: [255, 236, 160], thinking: [255, 150, 40], speaking: [255, 214, 110], error: [255, 90, 70] } },
    sun: { name: "Gold sun", style: "rays", bg: ["#170d02", "#040201"], accent: "#ffb43c",
      colors: { idle: [255, 176, 60], listening: [255, 230, 150], thinking: [255, 130, 30], speaking: [255, 205, 90], error: [255, 80, 60] } },
    arc: { name: "Arc blue", style: "rings", bg: ["#061423", "#020409"], accent: "#3fd0ff",
      colors: { idle: [63, 208, 255], listening: [80, 255, 170], thinking: [255, 196, 80], speaking: [90, 220, 255], error: [255, 90, 90] } },
    holo: { name: "Hologram", style: "sphere", bg: ["#04161a", "#010506"], accent: "#5cf2e6",
      colors: { idle: [92, 242, 230], listening: [150, 255, 200], thinking: [255, 200, 90], speaking: [120, 250, 240], error: [255, 90, 90] } },
    crimson: { name: "Crimson", style: "rings", bg: ["#1c0406", "#060102"], accent: "#ff4d5e",
      colors: { idle: [255, 70, 90], listening: [255, 170, 120], thinking: [255, 190, 70], speaking: [255, 110, 120], error: [255, 255, 255] } },
  };
  const params = new URLSearchParams(location.search);
  let theme = THEMES[params.get("look")] || THEMES[store.get("look", "core")] || THEMES.core;
  // Calm = less movement but still alive. Defaults to calm when Windows animations are off.
  let calm = store.get("calmOrb", window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  let coreCleared = false;
  const coreCanvas = $("core");
  let coreOrb = null;
  function applyTheme() {
    const useCore = theme.style === "core" && window.FCCCoreOrb;
    coreCanvas.hidden = !useCore;
    if (useCore && !coreOrb) coreOrb = window.FCCCoreOrb.createCoreOrb(coreCanvas, { calm });
    coreCleared = false;
    const root = document.documentElement.style;
    root.setProperty("--glow", theme.accent);
    root.setProperty("--bg1", theme.bg[0]); root.setProperty("--bg2", theme.bg[1]);
  }
  applyTheme();
  const sparks = Array.from({ length: 70 }, () => ({ a: Math.random() * Math.PI * 2, r: 1 + Math.random() * 1.6, s: 0.1 + Math.random() * 0.5, z: Math.random() }));
  let state = "idle", level = 0, target = 0, t = 0, busy = false;
  const still = false;
  // It breathes: slow and calm at rest, quicker while thinking or listening (core-orb.js).
  const breathOf = window.jarvisBreath || ((tt) => 0.5 - 0.5 * Math.cos((tt % 6.2) / 6.2 * Math.PI * 2));
  let voiceOn = store.get("voiceOn", true);
  let audioLevel = 0;
  let lastSay = 0;

  // ---------- orb drawing ----------
  function resize() {
    const dpr = Math.min(1.25, window.devicePixelRatio || 1);   // the glow is soft: full resolution only costs speed
    canvas.width = innerWidth * dpr; canvas.height = innerHeight * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
  addEventListener("resize", resize); resize();

  // A soft glow without shadowBlur (blur was the slowest part): a wide, faint copy of
  // the line underneath, then the line itself.
  function softStroke() {
    const width = ctx.lineWidth, alpha = ctx.globalAlpha;
    ctx.lineWidth = width * 5; ctx.globalAlpha = alpha * 0.18; ctx.stroke();
    ctx.lineWidth = width; ctx.globalAlpha = alpha; ctx.stroke();
  }
  let glowBreath = 0;
  function glowCore(cx, cy, rad, r, g, b) {
    rad *= 1 + 0.06 * glowBreath;
    const core = ctx.createRadialGradient(cx, cy, 0, cx, cy, rad);
    core.addColorStop(0, "rgba(255,252,240,0.97)");
    core.addColorStop(0.3, `rgba(${r},${g},${b},0.85)`);
    core.addColorStop(1, `rgba(${r},${g},${b},0)`);
    ctx.shadowBlur = 0; ctx.fillStyle = core;
    ctx.beginPath(); ctx.arc(cx, cy, rad, 0, Math.PI * 2); ctx.fill();
  }
  function wobblyRings(cx, cy, base, r, g, b, count, speed) {
    for (let ring = 0; ring < count; ring++) {
      ctx.beginPath();
      const spin = t * speed * (ring % 2 ? 1 : -1);
      for (let i = 0; i <= 120; i++) {
        const a = (i / 120) * Math.PI * 2;
        const wob = Math.sin(a * (3 + ring) + spin) * base * 0.06 * (1 + level * 3)
          + Math.sin(a * 7 - spin * 1.7) * base * 0.03 * level * 4;
        const rad = base * (0.78 + ring * 0.07) + wob;
        const x = cx + Math.cos(a) * rad, y = cy + Math.sin(a) * rad;
        i ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
      }
      ctx.strokeStyle = `rgba(${r},${g},${b},${0.55 - ring * 0.08})`;
      ctx.lineWidth = 1.4 + level * 2.2; ctx.shadowBlur = 0; ctx.shadowColor = `rgb(${r},${g},${b})`;
      softStroke();
    }
  }
  let lastDraw = 0;
  function draw(now) {
    requestAnimationFrame(draw);
    // 30 frames a second (20 when calm): smooth for an orb, and it leaves the GPU for the AI.
    if (document.hidden || now - lastDraw < (calm ? 50 : 33)) return;
    const dt = lastDraw ? Math.min(0.1, (now - lastDraw) / 1000) : 0.033;
    lastDraw = now;
    t += dt * (calm ? 0.6 : 1);
    if (state === "speaking") target = 0.35 + 0.65 * Math.abs(Math.sin(t * 7.3) * Math.sin(t * 3.1 + 1));
    else if (state === "thinking") target = 0.35 + 0.15 * Math.sin(t * 5);
    else if (state === "listening") target = 0.45 + 0.2 * Math.sin(t * 9);
    else target = 0.12 + 0.06 * Math.sin(t * 1.4);
    if (state === "speaking" && audioLevel > 0) target = 0.3 + audioLevel;
    level += (target - level) * 0.12;
    glowBreath = breathOf(t, state) * (still ? 0.35 : 1);
    if (theme.style === "core" && coreOrb) {
      if (!coreCleared) { ctx.clearRect(0, 0, innerWidth, innerHeight); coreCleared = true; }   // once, not every frame
      coreOrb.setState(state === "error" ? "offline" : state);
      coreOrb.setLevel(audioLevel);
      return;
    }
    const [r, g, b] = theme.colors[state] || theme.colors.idle;
    const br = breathOf(t, state) * (still ? 0.35 : 1);
    const w = innerWidth, h = innerHeight;
    const chatW = document.body.classList.contains("chatting") && w > 760 ? $("chat").offsetWidth + 28 : 0;
    const cx = (w - chatW) / 2;   // centred in the space beside the chat
    const cy = h * 0.44 + (still ? 0 : Math.sin(t * 0.45) * h * 0.008);   // floats a little
    const base = Math.min(w, h) * 0.17 * (1 + 0.05 * br);
    const spin = state === "thinking" ? 2.4 : 0.6;
    ctx.clearRect(0, 0, w, h);
    const halo = ctx.createRadialGradient(cx, cy, base * 0.2, cx, cy, base * (2.6 + level));
    halo.addColorStop(0, `rgba(${r},${g},${b},${0.16 + 0.12 * br + level * 0.25})`);
    halo.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = halo; ctx.fillRect(0, 0, w, h);

    if (theme.style === "gold") {
      // molten gold sphere: shaded body, slow golden bands and drifting sparks
      const body = ctx.createRadialGradient(cx - base * 0.3, cy - base * 0.35, base * 0.1, cx, cy, base * 0.95);
      body.addColorStop(0, "rgba(255,246,214,1)");
      body.addColorStop(0.35, `rgba(${r},${g},${b},0.95)`);
      body.addColorStop(0.8, `rgba(${Math.round(r * 0.55)},${Math.round(g * 0.4)},${Math.round(b * 0.2)},0.95)`);
      body.addColorStop(1, "rgba(40,22,4,0.0)");
      ctx.shadowBlur = 0; ctx.shadowColor = `rgb(${r},${g},${b})`;
      ctx.fillStyle = body; ctx.beginPath(); ctx.arc(cx, cy, base * (0.9 + level * 0.08), 0, Math.PI * 2); ctx.fill();
      ctx.save(); ctx.beginPath(); ctx.arc(cx, cy, base * (0.9 + level * 0.08), 0, Math.PI * 2); ctx.clip();
      for (let k = 0; k < 6; k++) {
        ctx.beginPath();
        const yy = cy + Math.sin(t * spin * 0.6 + k * 1.1) * base * 0.7;
        ctx.ellipse(cx, yy, base * 0.95, base * (0.08 + 0.05 * Math.sin(t + k)), 0, 0, Math.PI * 2);
        ctx.strokeStyle = `rgba(255,236,180,${0.12 + level * 0.18})`; ctx.lineWidth = 2; ctx.shadowBlur = 0; ctx.stroke();
      }
      ctx.restore();
      for (const p of sparks) {
        p.a += 0.004 * p.s * (1 + level * 6);
        const rad = base * (1.05 + p.z * 0.9 + level * 0.4);
        const x = cx + Math.cos(p.a) * rad, y = cy + Math.sin(p.a) * rad * 0.92;
        ctx.fillStyle = `rgba(255,${200 + Math.round(p.z * 50)},120,${0.35 + 0.5 * (1 - p.z)})`;
        ctx.shadowBlur = 0; ctx.shadowColor = "#ffcc55";
        ctx.beginPath(); ctx.arc(x, y, p.r * (1 + level), 0, Math.PI * 2); ctx.fill();
      }
      ctx.lineWidth = 1.2; ctx.strokeStyle = `rgba(${r},${g},${b},0.5)`; ctx.shadowBlur = 0;
      ctx.beginPath(); ctx.arc(cx, cy, base * (1.25 + level * 0.25), t * spin, t * spin + Math.PI * 1.3); softStroke();
      ctx.beginPath(); ctx.arc(cx, cy, base * (1.38 + level * 0.3), -t * spin * 0.7, -t * spin * 0.7 + Math.PI * 0.8); softStroke();
    } else if (theme.style === "rays") {
      for (let i = 0; i < 48; i++) {
        const a = (i / 48) * Math.PI * 2 + t * spin * 0.2;
        const len = base * (0.35 + 0.25 * Math.abs(Math.sin(i * 1.7 + t * 3)) * (0.4 + level * 2));
        ctx.beginPath();
        ctx.moveTo(cx + Math.cos(a) * base * 0.95, cy + Math.sin(a) * base * 0.95);
        ctx.lineTo(cx + Math.cos(a) * (base * 0.95 + len), cy + Math.sin(a) * (base * 0.95 + len));
        ctx.strokeStyle = `rgba(${r},${g},${b},${0.35 + level * 0.4})`; ctx.lineWidth = 2.2;
        ctx.shadowBlur = 0; ctx.shadowColor = `rgb(${r},${g},${b})`; softStroke();
      }
      glowCore(cx, cy, base * (0.95 + level * 0.15), r, g, b);
      return;
    } else if (theme.style === "sphere") {
      ctx.lineWidth = 1; ctx.shadowBlur = 0; ctx.shadowColor = `rgb(${r},${g},${b})`;
      const R = base * (0.95 + level * 0.12);
      for (let k = 0; k < 9; k++) {                       // meridians
        const ph = (k / 9) * Math.PI + t * spin * 0.5;
        ctx.beginPath(); ctx.ellipse(cx, cy, Math.abs(Math.cos(ph)) * R, R, 0, 0, Math.PI * 2);
        ctx.strokeStyle = `rgba(${r},${g},${b},${0.25 + level * 0.3})`; softStroke();
      }
      for (let k = 1; k < 6; k++) {                       // parallels
        const y = cy - R + (2 * R * k) / 6, half = Math.sqrt(Math.max(0, R * R - (y - cy) ** 2));
        ctx.beginPath(); ctx.ellipse(cx, y, half, half * 0.18, 0, 0, Math.PI * 2);
        ctx.strokeStyle = `rgba(${r},${g},${b},0.3)`; softStroke();
      }
      glowCore(cx, cy, R * (0.45 + level * 0.25), r, g, b);
      return;
    } else {
      wobblyRings(cx, cy, base, r, g, b, 5, spin);
    }
    glowCore(cx, cy, base * (theme.style === "gold" ? 0.42 + level * 0.2 : 0.72 + level * 0.18), r, g, b);
  }
  requestAnimationFrame(draw);

  // ---------- voice ----------
  // "kokoro:<name>" = Jarvis's own offline voice (served by FCC); "web:<name>" = a Windows voice.
  const synth = window.speechSynthesis;
  const PREFERRED = [/george/i, /ryan/i, /thomas/i, /uk english male/i, /en-gb.*male/i, /oliver/i, /daniel/i];
  const KOKORO_NAMES = { jarvis: "Jarvis (original: George + Lewis, offline)", bm_george: "George (British)", bm_lewis: "Lewis (British)",
    bm_daniel: "Daniel (British)", bm_fable: "Fable (British)", am_michael: "Michael (American)", am_adam: "Adam (American)",
    bf_emma: "Emma (British)", af_heart: "Heart (American)" };
  let kokoro = { ready: false, voices: [] };
  let player = null, stopAll = false;
  function chosen() { return store.get("voiceChoice", "kokoro:jarvis"); }
  function webVoices() { return synth ? synth.getVoices() : []; }
  function pickWebVoice() {
    const all = webVoices(), saved = chosen().startsWith("web:") ? chosen().slice(4) : "";
    const byName = all.find((v) => v.name === saved);
    if (byName) return byName;
    for (const re of PREFERRED) { const v = all.find((x) => re.test(x.name)); if (v) return v; }
    return all.find((v) => /^en-GB/i.test(v.lang)) || all.find((v) => /^en/i.test(v.lang)) || all[0] || null;
  }
  function fillVoices() {
    const sel = $("voice"), current = chosen();
    sel.innerHTML = "";
    const offline = document.createElement("optgroup"); offline.label = kokoro.ready ? "Jarvis's own voice (offline)" : "Jarvis's own voice (downloading...)";
    for (const name of kokoro.voices.length ? kokoro.voices : ["jarvis"]) {
      const o = document.createElement("option"); o.value = "kokoro:" + name; o.textContent = KOKORO_NAMES[name] || name;
      o.selected = o.value === current; offline.appendChild(o);
    }
    sel.appendChild(offline);
    const win = document.createElement("optgroup"); win.label = "Windows voices";
    for (const v of webVoices()) {
      const o = document.createElement("option"); o.value = "web:" + v.name; o.textContent = `${v.name} (${v.lang})`;
      o.selected = o.value === current; win.appendChild(o);
    }
    sel.appendChild(win);
  }
  if (synth) synth.onvoiceschanged = fillVoices;

  async function refreshVoice(startDownload) {
    try {
      kokoro = await api("/orb/api/voice");
      if (startDownload && !kokoro.ready && !kokoro.downloading && chosen().startsWith("kokoro:")) {
        kokoro = await api("/orb/api/voice/setup", {});
      }
      $("voiceInfo").textContent = kokoro.ready ? "Jarvis's voice runs on this PC, offline."
        : kokoro.downloading ? `Downloading Jarvis's voice (one time, ${kokoro.download_mb} MB): ${Math.round(kokoro.progress * 100)}%. A Windows voice speaks until then.`
        : kokoro.error || `Jarvis's voice needs a one-time ${kokoro.download_mb} MB download.`;
      $("effect").checked = kokoro.effect !== false;
      if (kokoro.downloading) setTimeout(() => refreshVoice(false), 3000);
    } catch { kokoro = { ready: false, voices: [] }; }
  }

  function speakable(text) {
    return text.replace(/```[\s\S]*?```/g, " (code shown on screen) ")
      .replace(/`([^`]*)`/g, "$1").replace(/\[\[([^\]|]+)(\|[^\]]+)?\]\]/g, "$1")
      .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1").replace(/https?:\/\/\S+/g, "a link")
      .replace(/[#*_>|~]+/g, " ").replace(/\s+/g, " ").trim();
  }
  function sentences(clean) { return (clean.match(/[^.!?]+[.!?]*|.+$/g) || [clean]).map((p) => p.trim()).filter(Boolean); }

  function stopSpeaking() {
    stopAll = true;
    if (synth) synth.cancel();
    if (player) { player.pause(); player = null; }
    audioLevel = 0; setState("idle");
  }

  let audioCtx = null;
  function playWav(blob) {
    return new Promise((resolve) => {
      const audio = new Audio(URL.createObjectURL(blob));
      player = audio;
      try {
        audioCtx = audioCtx || new AudioContext();
        const src = audioCtx.createMediaElementSource(audio), an = audioCtx.createAnalyser();
        an.fftSize = 512; src.connect(an); an.connect(audioCtx.destination);
        const buf = new Uint8Array(an.fftSize);
        const meter = () => {
          if (player !== audio) return;
          an.getByteTimeDomainData(buf);
          let peak = 0; for (const v of buf) peak = Math.max(peak, Math.abs(v - 128));
          audioLevel = Math.min(1, peak / 70); requestAnimationFrame(meter);
        };
        meter();
      } catch { /* no Web Audio: the orb pulses on its own */ }
      audio.onended = audio.onerror = () => { URL.revokeObjectURL(audio.src); resolve(); };
      audio.play().catch(() => resolve());
    });
  }
  async function fetchSpeech(part) {
    const res = await fetch("/orb/api/speak", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text: part }) });
    if (!res.ok) throw new Error("voice not ready");
    return res.blob();
  }
  async function speakKokoro(parts) {
    let next = fetchSpeech(parts[0]);
    for (let i = 0; i < parts.length && !stopAll; i++) {
      const blob = await next;
      if (i + 1 < parts.length) next = fetchSpeech(parts[i + 1]);   // make the next sentence while this one plays
      await playWav(blob);
    }
  }
  function speakWeb(parts) {
    return new Promise((resolve) => {
      if (!synth) { resolve(); return; }
      const voice = pickWebVoice(), rate = Number(store.get("rate", 1.0));
      let left = parts.length;
      for (const part of parts) {
        const u = new SpeechSynthesisUtterance(part);
        if (voice) u.voice = voice;
        u.rate = rate; u.pitch = 0.92;
        u.onend = u.onerror = () => { if (--left <= 0) resolve(); };
        synth.speak(u);
      }
    });
  }
  async function speak(text) {
    const clean = speakable(text);
    if (!voiceOn || !clean) return;
    stopSpeaking(); stopAll = false;
    const parts = sentences(clean);
    setState("speaking");
    try {
      if (chosen().startsWith("kokoro:") && kokoro.ready) await speakKokoro(parts);
      else await speakWeb(parts);
    } catch { if (!stopAll) await speakWeb(parts); }    // offline voice failed: a Windows voice says it
    audioLevel = 0; player = null;
    if (state === "speaking") setState("idle");
  }

  // ---------- typing then speaking ----------
  async function typeOut(text) {
    caption.textContent = "";
    const step = Math.max(1, Math.ceil(text.length / 160));
    for (let i = 0; i < text.length; i += step) {
      caption.textContent = text.slice(0, i + step);
      caption.scrollTop = caption.scrollHeight;
      await new Promise((r) => setTimeout(r, 14));
    }
    caption.textContent = text;
  }
  async function deliver(text) { await typeOut(text); await speak(text); }

  function setState(s) { state = s; }

  // ---------- talking to the server ----------
  // Only this page knows the owner token (written into it by FCC): settings and API approvals need it.
  const OWNER = (document.querySelector('meta[name="orb-owner"]') || {}).content || "";
  async function api(path, body) {
    const res = await fetch(path, body === undefined ? {} : {
      method: "POST", headers: { "Content-Type": "application/json", "X-Orb-Owner": OWNER }, body: JSON.stringify(body),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
    return data;
  }

  // ---------- chat panel: the whole conversation, like LM Studio's chat ----------
  const log = $("log");
  function bubble(who, text, extra = {}) {
    const div = document.createElement("div"); div.className = "msg " + who;
    if (extra.thinking) {
      const d = document.createElement("details"), s = document.createElement("summary"), b = document.createElement("div");
      s.textContent = "Thought"; b.textContent = extra.thinking; d.append(s, b); div.append(d);
    }
    const body = document.createElement("div"); body.textContent = text; div.append(body);
    for (const src of extra.pictures || []) {   // the owner's own screenshots JARVIS found in their Database
      if (!String(src).startsWith("data:image/")) continue;
      const img = document.createElement("img"); img.className = "pic"; img.src = src; img.alt = "From your Database";
      img.onclick = () => img.classList.toggle("big"); div.append(img);
    }
    if (extra.tools && extra.tools.length) { const t = document.createElement("div"); t.className = "tools"; t.textContent = "Used: " + extra.tools.join(", "); div.append(t); }
    if (extra.at) { const t = document.createElement("time"); t.textContent = extra.at; div.append(t); }
    log.append(div); log.scrollTop = log.scrollHeight; return div;
  }
  function showChat(on) { $("chat").hidden = !on; $("chatBtn").hidden = on; document.body.classList.toggle("chatting", on); store.set("chatOpen", on); }
  showChat(store.get("chatOpen", true));
  $("chatHide").onclick = () => showChat(false);
  $("chatBtn").onclick = () => showChat(true);
  let shownChat = "";
  async function loadHistory() {
    try {
      const h = await api("/orb/api/history");
      const sig = JSON.stringify((h.log || []).map((m) => [m.who, m.text, m.at]));
      if (sig === shownChat) return;           // nothing new
      shownChat = sig;
      log.textContent = "";
      for (const m of h.log || []) bubble(m.who, m.text, m);
      if (!(h.log || []).length) bubble("note", "Talk or type here. JARVIS uses LM Studio's model and its tools (MCP).");
      $("chatModel").textContent = h.model || "";
    } catch { /* FCC still starting */ }
  }
  loadHistory();
  // The desktop orb talks to the same JARVIS: show its messages here too.
  setInterval(() => { if (!busy && !$("chat").hidden && !document.hidden) loadHistory(); }, 4000);

  async function ask(text) {
    if (!text) return;
    if (busy) {   // never lose a message: it waits in the box (typed or heard)
      if (!input.value.trim()) input.value = text;
      caption.textContent = "Still on your last message. Your text is kept: press Enter again when he answers, or press Stop.";
      return;
    }
    busy = true; if (synth) synth.cancel();
    you.textContent = text; caption.textContent = ""; setState("thinking");
    bubble("you", text);
    const wait = bubble("note", "Thinking...");
    // Live progress: time, step, last tool and searches, plus a Stop button.
    const waitText = wait.firstChild, stop = document.createElement("button");
    stop.type = "button"; stop.textContent = "Stop"; stop.className = "stopBtn";
    stop.onclick = () => { stop.disabled = true; stop.textContent = "Stopping..."; api("/orb/api/stop", {}).catch(() => {}); };
    wait.append(stop);
    const since = Date.now();
    const ticker = setInterval(async () => {
      const secs = Math.round((Date.now() - since) / 1000);
      let line = `Thinking... ${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, "0")}`;
      try {
        const p = (await api("/orb/api/status")).progress || {};
        if (p.step) line += ` · step ${p.step}`;
        if (p.last_tool) line += ` · used ${p.last_tool}`;
        if (p.saving) line += ` · ${p.saving}`;
        if (p.searches) line += ` · ${p.searches} search${p.searches > 1 ? "es" : ""}`;
        if (p.effort) line += ` · ${p.effort} task`;
      } catch { /* keep the timer going */ }
      waitText.textContent = line;
    }, 1500);
    try {
      const data = await api("/orb/api/chat", { text });
      clearInterval(ticker); wait.remove();
      if (data.compacted) { $("info").textContent = "Older conversation saved to Obsidian memory."; bubble("note", "Older part of this chat saved to Obsidian memory."); }
      bubble("jarvis", data.reply, { tools: data.tools_used, thinking: data.thinking, pictures: data.pictures });
      shownChat = "";
      if (data.model) $("chatModel").textContent = data.model;
      setState("idle");
      await typeOut(data.reply);
      await speak(data.reply);
    } catch (err) {
      clearInterval(ticker); wait.remove(); bubble("err", "Problem: " + err.message);
      setState("error"); caption.textContent = "Problem: " + err.message;
      setTimeout(() => state === "error" && setState("idle"), 4000);
    } finally { busy = false; }
  }

  $("ask").addEventListener("submit", (e) => {
    e.preventDefault();
    const v = input.value.trim();
    if (!v) return;
    if (busy) { ask(v); return; }   // keeps the text in the box and says why
    input.value = ""; ask(v);
  });

  // ---------- microphone: recorded here, understood by Whisper on this PC ----------
  let ears = { ready: false };
  let recorder = null;
  async function refreshEars(startDownload) {
    try {
      ears = await api("/orb/api/ears");
      if (startDownload && !ears.ready && !ears.downloading) ears = await api("/orb/api/ears/setup", {});
      $("earsInfo").textContent = ears.ready ? "Ears: Whisper on this PC, offline."
        : ears.downloading ? `Ears downloading (one time, about ${ears.download_mb} MB). Type until then.`
        : ears.error || "Ears not set up yet.";
      if (ears.downloading) setTimeout(() => refreshEars(false), 4000);
    } catch { ears = { ready: false }; }
  }
  let pendingSend = 0;
  function cancelSend() {
    if (!pendingSend) return false;
    clearTimeout(pendingSend); pendingSend = 0; you.textContent = ""; caption.textContent = "Cancelled.";
    return true;
  }
  async function orbClick() {
    if (cancelSend()) return;
    if (state === "speaking") { stopSpeaking(); return; }
    if (recorder) { recorder.stop(); return; }
    if (busy) return;
    if (!ears.ready) {
      caption.textContent = ears.downloading ? "My ears are still downloading, sir. Type for now." : "My ears are not set up yet. Type for now.";
      input.focus(); return;
    }
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } }); }
    catch { caption.textContent = "I can't use the microphone. Allow it for this window, or type."; return; }
    const chunks = [], started = performance.now();
    const rec = new MediaRecorder(stream);
    recorder = rec;
    rec.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
    // Stop by itself after you finish speaking (1.4 s of quiet) or after 30 s.
    let heard = false, quietSince = 0, loudSince = 0;
    try {
      const ctxA = new AudioContext(), an = ctxA.createAnalyser(), buf = new Uint8Array(512);
      an.fftSize = 512; ctxA.createMediaStreamSource(stream).connect(an);
      const watch = () => {
        if (recorder !== rec) { ctxA.close(); return; }
        an.getByteTimeDomainData(buf);
        let peak = 0; for (const v of buf) peak = Math.max(peak, Math.abs(v - 128));
        audioLevel = Math.min(1, peak / 60);
        const now = performance.now();
        // A voice, not a bump: loud enough for a quarter of a second. Background chatter is quieter.
        if (peak > 18) { if (!loudSince) loudSince = now; if (now - loudSince > 250) heard = true; quietSince = now; }
        else if (now - quietSince > 400) loudSince = 0;
        if ((heard && now - quietSince > 1400) || now - started > 30000) { rec.stop(); return; }
        requestAnimationFrame(watch);
      };
      watch();
    } catch { /* no level meter: click the orb to stop */ }
    rec.onstop = async () => {
      stream.getTracks().forEach((t) => t.stop());
      recorder = null; audioLevel = 0;
      if (!heard && !chunks.length) { setState("idle"); you.textContent = ""; return; }
      setState("thinking"); you.textContent = "...";
      try {
        const res = await fetch("/orb/api/listen", { method: "POST", headers: { "Content-Type": rec.mimeType || "audio/webm" }, body: new Blob(chunks, { type: rec.mimeType || "audio/webm" }) });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
        setState("idle");
        let said = (data.text || "").trim();
        if (!said || said.split(/\s+/).length < 2 && !/^jarvis/i.test(said)) { you.textContent = ""; caption.textContent = "I didn't catch that, sir."; return; }
        if (store.get("wakeWord", false)) {
          if (!/^(hey |ok |okay )?jarvis\b[,.!]?\s*/i.test(said)) { you.textContent = ""; caption.textContent = "(Ignored: it didn't start with \"Jarvis\".)"; return; }
          said = said.replace(/^(hey |ok |okay )?jarvis\b[,.!]?\s*/i, "") || "Hello";
        }
        // Show what was heard for a moment: click the orb or press Esc to cancel it.
        you.textContent = caption.textContent = `Heard: "${said}" (sending... click the orb or press Esc to cancel)`;
        pendingSend = setTimeout(() => { pendingSend = 0; ask(said); }, 1600);
      } catch (err) { setState("idle"); you.textContent = ""; caption.textContent = "Problem: " + err.message; }
    };
    rec.start(250);
    setState("listening"); you.textContent = "Listening... (click the orb when you're done)";
  }
  canvas.addEventListener("click", orbClick);
  coreCanvas.addEventListener("click", orbClick);
  addEventListener("keydown", (e) => { if (e.key === "Escape") { if (!cancelSend()) stopSpeaking(); } });
  $("calmOrb").checked = calm;
  $("calmOrb").onchange = (e) => { calm = e.target.checked; store.set("calmOrb", calm); if (coreOrb) coreOrb.setCalm(calm); };
  $("wakeWord").checked = store.get("wakeWord", false);
  $("wakeWord").onchange = (e) => store.set("wakeWord", e.target.checked);

  // ---------- JARVIS speaking from LM Studio (fcc_say) ----------
  async function pollInbox() {
    try {
      const data = await api(`/orb/api/inbox?after=${lastSay}`);
      for (const item of data.items || []) {
        lastSay = Math.max(lastSay, item.id);
        if (!busy) { you.textContent = ""; await deliver(item.text); }
      }
    } catch { /* server restarting */ }
    setTimeout(pollInbox, 1200);
  }

  async function refreshStatus() {
    try {
      const s = await api("/orb/api/status");
      $("dot").className = s.last_error ? "bad" : "ok";
      askWeb().catch(() => {});   // the gold orb's Live view switch shows here too
      if (!lastSay) lastSay = s.last_say_id || 0;
      $("info").textContent = `FCC ${s.version} | model: ${s.model || "(loaded model)"} | tool servers: ${(s.servers || []).join(", ") || "none"}`
        + (s.tool_problems && s.tool_problems.length ? `\n${s.tool_problems.join("\n")}` : "")
        + `\nAdvisor: ${s.advisor_model ? s.advisor_model + " (read-only)" : "off"}`
        + `\n${s.local_only === false ? "Local only: OFF (an API advisor may be used)" : "Local only: everything stays on this PC"}`
        + (s.last_error ? `\nLast error: ${s.last_error}` : "");
    } catch { $("dot").className = "bad"; }
  }

  // ---------- settings panel ----------
  function paintVoiceToggle() { const b = $("voiceToggle"); b.textContent = voiceOn ? "Voice on" : "Voice off"; b.classList.toggle("off", !voiceOn); }
  $("voiceToggle").onclick = () => { voiceOn = !voiceOn; store.set("voiceOn", voiceOn); if (!voiceOn) stopSpeaking(); paintVoiceToggle(); };
  $("gear").onclick = async () => {
    const p = $("panel"); p.hidden = !p.hidden; if (p.hidden) return;
    await refreshVoice(false); await refreshEars(false); fillVoices(); $("rate").value = store.get("rate", 1.0); refreshStatus(); loadResearchSettings();
    try {
      const m = await api("/orb/api/models"), sel = $("model");
      sel.innerHTML = '<option value="">(loaded model in LM Studio)</option>';
      for (const x of m.models) {
        const o = document.createElement("option"); o.value = x.id; o.dataset.server = x.server || "";
        o.textContent = (x.name || x.id) + (x.server ? "  (" + x.server + ")" : "") + (x.loaded ? "  loaded" : "");
        o.selected = x.id === m.current && (!x.server || x.server === m.server); sel.appendChild(o);
      }
      if (m.think) $("think").value = m.think;
      if (typeof m.free_other === "boolean") $("freeOther").checked = m.free_other;
    } catch (err) { $("info").textContent = err.message; }
  };
  $("freeOther").onchange = (e) => {
    api("/orb/api/model", { free_other: e.target.checked }).catch((err) => { $("info").textContent = err.message; });
  };
  const lookSel = $("look");
  for (const [key, th] of Object.entries(THEMES)) {
    const o = document.createElement("option"); o.value = key; o.textContent = th.name; o.selected = th === theme; lookSel.appendChild(o);
  }
  lookSel.onchange = (e) => { theme = THEMES[e.target.value] || THEMES.gold; store.set("look", e.target.value); applyTheme(); };
  $("voice").onchange = (e) => {
    const value = e.target.value; store.set("voiceChoice", value);
    if (value.startsWith("kokoro:")) api("/orb/api/voice/settings", { voice: value.slice(7) }).then(() => refreshVoice(true)).catch(() => {});
  };
  $("effect").onchange = (e) => api("/orb/api/voice/settings", { effect: e.target.checked }).catch(() => {});
  $("rate").oninput = (e) => store.set("rate", Number(e.target.value));
  $("rate").onchange = (e) => api("/orb/api/voice/settings", { speed: Number(e.target.value) }).catch(() => {});
  $("model").onchange = (e) => {
    const o = e.target.selectedOptions[0];
    api("/orb/api/model", { model: e.target.value || null, server: (o && o.dataset.server) || null })
      .then((r) => { $("info").textContent = "JARVIS now uses " + (r.model || "the model loaded in LM Studio") + " (" + r.server + ")."; })
      .catch((err) => { $("info").textContent = err.message; });
  };
  $("think").onchange = (e) => api("/orb/api/model", { think: e.target.value }).catch((err) => { $("info").textContent = err.message; });
  $("testVoice").onclick = () => speak("Good evening, sir. All systems are online.");
  async function newChat() {
    if (busy) { caption.textContent = "Wait for this answer (or press Stop), then start a new chat."; return; }
    busy = true;   // nothing is sent while the old chat is saved, so nothing gets wiped with it
    $("info").textContent = "Saving this conversation to Obsidian...";
    bubble("note", "Saving this chat to Obsidian memory...");
    try {
      const r = await api("/orb/api/new", {}); $("info").textContent = r.saved || "Started a new conversation.";
      you.textContent = ""; caption.textContent = ""; log.textContent = ""; shownChat = "[]";
      bubble("note", "New chat. " + (r.saved ? "The last one is saved in Obsidian." : ""));
    } catch (err) { $("info").textContent = err.message; bubble("err", err.message); }
    finally { busy = false; }
  }
  $("newChat").onclick = newChat;
  $("chatNew").onclick = newChat;
  $("reloadTools").onclick = async () => { $("info").textContent = "Restarting tool servers..."; try { await api("/orb/api/tools/reload", {}); } catch (err) { $("info").textContent = err.message; } refreshStatus(); };

  // ---------- read-only advisor (off unless the owner turns it on) ----------
  function sendAdvisor() {
    const on = store.get("advisorOn", false), model = store.get("advisorModel", "");
    return api("/orb/api/advisor", { model: on && model ? model : null }).catch((err) => {
      $("info").textContent = err.message; store.set("advisorOn", false); $("advisorOn").checked = false;
    });
  }
  async function sendPrivacy() {
    try { await api("/orb/api/privacy", { local_only: store.get("localOnly", true) }); } catch { /* older FCC */ }
    $("advisorModel").placeholder = store.get("localOnly", true) ? "lmstudio/<model name>" : "lmstudio/<model> or an API model";
  }
  $("localOnly").checked = store.get("localOnly", true);
  $("localOnly").onchange = async (e) => { store.set("localOnly", e.target.checked); await sendPrivacy(); sendAdvisor(); };
  $("advisorOn").checked = store.get("advisorOn", false);
  $("advisorModel").value = store.get("advisorModel", "");
  $("advisorOn").onchange = (e) => { store.set("advisorOn", e.target.checked); sendAdvisor(); };
  $("advisorModel").onchange = (e) => { store.set("advisorModel", e.target.value.trim()); sendAdvisor(); };
  sendPrivacy().then(sendAdvisor);

  // ---------- web: Live view and "JARVIS may use my browser" (both on unless the owner turns them off),
  // and the websites he may always use (on others he only reads) ----------
  function paintWeb(w) {
    if (!w || typeof w.live_view !== "boolean") return;   // an older FCC has no switches
    $("liveView").checked = w.live_view;
    $("ownerBrowser").checked = w.owner_browser !== false;
    $("liveDot").hidden = !w.live_view;
    if (document.activeElement !== $("webSites")) $("webSites").value = (w.web_sites || []).join("\n");
  }
  let webAsked = 0;   // only the newest answer counts: an older one must not undo on the page what he just changed
  async function askWeb(change) {
    const mine = ++webAsked, w = await api("/orb/api/web", change);
    if (mine === webAsked) paintWeb(w);
    return w;
  }
  async function sendWeb(change) {
    try { await askWeb(change); }
    catch (err) { $("info").textContent = err.message; askWeb().catch(() => {}); }
  }
  $("liveView").onchange = (e) => sendWeb({ live_view: e.target.checked });
  $("ownerBrowser").onchange = (e) => sendWeb({ owner_browser: e.target.checked });
  $("webSites").onchange = async (e) => {
    // One per line, or with commas; addresses may also stand side by side ("ikea.com ebay.com").
    const typed = e.target.value.split(/[\n,;]+|\s+(?=\S*\.)|(?<=\.\S*)\s+/).map((s) => s.trim()).filter(Boolean);
    const info = $("webSitesInfo");
    try {
      const w = await askWeb({ web_sites: typed.slice(0, 200).map((s) => s.slice(0, 300)) });
      info.textContent = w.web_sites.length ? "Saved. He may always use: " + w.web_sites.join(", ") : "Saved. No website: he only reads.";
    } catch (err) { info.textContent = err.message; }
  };

  // ---------- "Use my notes automatically" (auto-recall: on unless the owner turns it off) ----------
  function paintRecall(r) { if (r && typeof r.auto_recall === "boolean") $("autoRecall").checked = r.auto_recall; }
  $("autoRecall").onchange = (e) => {
    api("/orb/api/recall", { auto_recall: e.target.checked }).then(paintRecall).catch((err) => {
      $("info").textContent = err.message; api("/orb/api/recall").then(paintRecall).catch(() => {});
    });
  };
  api("/orb/api/recall").then(paintRecall).catch(() => {});
  refreshEars(true);

  refreshVoice(true).then(() => {
    const kv = chosen().startsWith("kokoro:") ? chosen().slice(7) : null;
    if (kv) api("/orb/api/voice/settings", { voice: kv, speed: Number(store.get("rate", 1.0)) }).catch(() => {});
  });
  // ---------- activity: progress bars + live feed of what JARVIS is doing ----------
  const actBody = $("actBody");
  actBody.hidden = !store.get("activityOpen", true);
  $("actToggle").onclick = () => { actBody.hidden = !actBody.hidden; store.set("activityOpen", !actBody.hidden); };
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
  const clockText = (at) => new Date(at * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  const took = (secs) => secs < 60 ? `${Math.round(secs)}s` : `${Math.floor(secs / 60)}m ${Math.round(secs % 60)}s`;
  const STATUS_WORD = { running: "working", waiting: "waiting for you", done: "done", failed: "failed", cancelled: "cancelled", stale: "stopped" };
  // Cards are kept between polls and updated in place (keyed by task id), so the "working" bar's
  // animation and the percent bar's glide run smoothly instead of restarting every second.
  const cards = new Map();
  function setText(node, text) { if (node.textContent !== text) node.textContent = text; }
  function makeCard() {
    const card = el("div", "task");
    const head = el("div", "head"), title = el("b"), pct = el("span", "pct");
    head.append(title, pct);
    const bar = el("div", "bar"), fill = el("i"); bar.append(fill);
    const step = el("div", "step"), detail = el("div", "detail"), log = el("div", "log");
    card.append(head, bar, step, detail, log);
    return { card, title, pct, bar, fill, step, detail, log };
  }
  function fillCard(c, t, now) {
    const cls = "task " + t.status;
    if (c.card.className !== cls) c.card.className = cls;
    setText(c.title, t.title);
    setText(c.pct, t.overall == null ? STATUS_WORD[t.status] || t.status : `${Math.round(t.overall)}%`);
    const barCls = "bar" + (t.overall == null && t.status === "running" ? " busy" : "");
    if (c.bar.className !== barCls) c.bar.className = barCls;
    const width = t.overall != null ? `${t.overall}%` : "";
    if (c.fill.style.width !== width) c.fill.style.width = width;
    const stepText = (t.steps ? `Step ${Math.min(t.step + 1, t.steps)} of ${t.steps}: ` : "") + (t.step_name || STATUS_WORD[t.status] || "");
    const spent = now - t.started;
    let left = "";
    if ((t.status === "running") && t.overall != null && t.overall >= 3 && t.overall < 100) {
      left = ` · about ${took(spent * (100 - t.overall) / t.overall)} left`;
    }
    setText(c.step, `${stepText} · ${took(spent)} spent${left}`);
    setText(c.detail, t.detail || ""); c.detail.hidden = !t.detail;
    const log = t.log && t.log.length ? t.log.slice(-3).join("\n") : "";
    setText(c.log, log); c.log.hidden = !log;
  }
  const feedBox = el("div", "feed");
  async function pollActivity() {
    try {
      const a = await api("/orb/api/activity");
      const running = a.tasks.filter((t) => t.status === "running" || t.status === "waiting").length;
      setText($("actToggle"), running ? `Activity (${running} running)` : "Activity");
      const shown = a.tasks.slice(0, 4);
      const keep = new Set(shown.map((t) => t.id));
      for (const [id, c] of cards) if (!keep.has(id)) { c.card.remove(); cards.delete(id); }
      let after = null;   // put cards in order by moving them, which does not restart animations
      for (const t of shown) {
        let c = cards.get(t.id);
        if (!c) { c = makeCard(); cards.set(t.id, c); }
        fillCard(c, t, a.now);
        const want = after ? after.nextSibling : actBody.firstChild;
        if (c.card !== want) actBody.insertBefore(c.card, want);
        after = c.card;
      }
      feedBox.replaceChildren();   // the small feed is just text: rebuilding it costs nothing
      for (const f of a.feed.slice(-5)) { const line = el("span"); line.append(el("em", null, clockText(f.at)), document.createTextNode(f.text)); feedBox.append(line); }
      if (!a.tasks.length && !a.feed.length) feedBox.textContent = "Nothing running. Ask JARVIS for something.";
      feedBox.hidden = !feedBox.childNodes.length;
      if (feedBox.parentNode !== actBody || actBody.lastChild !== feedBox) actBody.append(feedBox);
    } catch { /* FCC restarting */ }
    setTimeout(pollActivity, 1000);
  }
  pollActivity();

  // ---------- JARVIS studies on his own: works on workflows and studies by itself ----------
  const PILOT_WORD = { working: "working", idle: "resting", waiting: "waiting", paused: "paused", starting: "starting" };
  let pilotPaused = false;
  let pilotItem = "";   // what he was on when paused: Cancel sets it aside
  // Set aside (kept until the owner says): Carry on or Delete (it asks first).
  function paintAside(items) {
    const box = $("asideList");
    box.hidden = !items.length;
    const key = JSON.stringify(items);
    if (box.dataset.key === key) return;   // unchanged: leave the buttons as they are
    box.dataset.key = key;
    box.replaceChildren();
    if (!items.length) return;
    const head = document.createElement("div");
    head.textContent = "Set aside (kept until you say):";
    box.append(head);
    for (const it of items) {
      const row = document.createElement("div"); row.className = "asideRow";
      const name = document.createElement("span");
      name.textContent = it.stage ? `${it.title} · ${it.stage}` : it.title;
      name.title = name.textContent;
      const more = document.createElement("button"); more.type = "button"; more.textContent = "Carry on";
      more.onclick = () => asideDo("carry_on", it.run_id);
      const del = document.createElement("button"); del.type = "button"; del.textContent = "Delete";
      del.onclick = () => {
        if (confirm(`Delete ${it.title} and the notes he made for it? It goes to the Recycle Bin.`)) asideDo("delete", it.run_id);
      };
      row.append(name, more, del);
      box.append(row);
    }
  }
  async function asideDo(what, runId) {
    try { await api(`/orb/api/autopilot/${what}`, { run_id: runId }); await showPilot(); }
    catch (err) { $("pilotWhat").textContent = err.message; }
  }
  async function showPilot() {
    try {
      const p = await api("/orb/api/autopilot");
      pilotPaused = p.paused;
      $("pilot").className = "task pilot " + p.state;
      $("pilotState").textContent = `JARVIS studies on his own: ${PILOT_WORD[p.state] || p.state}`;
      $("pilotPause").textContent = p.paused ? "Resume" : "Pause";
      const c = p.current || {};
      pilotItem = p.paused && c.run_id ? c.run_id : "";
      $("pilotCancel").hidden = !pilotItem;
      paintAside(p.set_aside || []);
      let what = "";
      if (p.state === "working" && c.title) {
        what = `${c.kind === "study" ? "Studying" : "Working on"} ${c.workflow || ""}: ${c.title} · ${c.stage || ""}`;
        if (c.last_tool) what += ` · ${c.last_tool.replace(/^.*__/, "")}`;
      } else {
        what = p.why || "Nothing to do. Start a workflow, or it studies when the PC is idle.";
      }
      $("pilotWhat").textContent = what;
      $("away").hidden = !p.summary;
      $("awayText").textContent = p.summary || "";
      const s = p.settings || {};
      const active = document.activeElement;
      if (active !== $("idleMin") && active !== $("studyHours")) {
        $("pilotOn").checked = !!s.enabled; $("studyOn").checked = !!s.study; $("keepGoing").checked = !!s.keep_going_while_used;
        $("plugged").checked = !!s.plugged_in_only; $("useApps").checked = s.use_apps !== false; $("idleMin").value = s.idle_minutes ?? 5; $("studyHours").value = s.study_hours || "";
      }
    } catch { /* FCC restarting */ }
  }
  async function pollPilot() { await showPilot(); setTimeout(pollPilot, 4000); }   // one loop only
  $("pilotPause").onclick = () => api("/orb/api/autopilot/pause", { paused: !pilotPaused }).then(showPilot).catch(() => {});
  $("pilotCancel").onclick = () => { if (pilotItem) asideDo("set_aside", pilotItem); };
  $("awayOk").onclick = () => api("/orb/api/autopilot/summary/dismiss", {}).then(() => { $("away").hidden = true; }).catch(() => {});
  const savePilot = () => api("/orb/api/autopilot", {
    enabled: $("pilotOn").checked, study: $("studyOn").checked, keep_going_while_used: $("keepGoing").checked,
    plugged_in_only: $("plugged").checked, use_apps: $("useApps").checked, idle_minutes: Number($("idleMin").value) || 5, study_hours: $("studyHours").value.trim(),
  }).catch((err) => { $("info").textContent = err.message; });
  for (const id of ["pilotOn", "studyOn", "keepGoing", "plugged", "useApps", "idleMin", "studyHours"]) $(id).onchange = savePilot;
  pollPilot();

  // ---------- AI helpers + APIs ----------
  async function drawHelpers() {
    try {
      const h = await api("/orb/api/helpers");
      const list = $("helperList"); list.replaceChildren();
      if (!h.helpers.length) list.textContent = "None yet.";
      for (const x of h.helpers) {
        const line = el("div", null, `${x.name}: ${x.model}${x.base_url ? " (direct API)" : " (via FCC)"} `);
        const rm = el("button", null, "Remove"); rm.type = "button";
        rm.onclick = () => api("/orb/api/helpers/remove", { name: x.name }).then(drawHelpers).catch((e) => { $("info").textContent = e.message; });
        const test = el("button", null, "Test"); test.type = "button";
        test.onclick = () => { $("info").textContent = "Testing " + x.name + "..."; api("/orb/api/helpers/test", { name: x.name })
          .then((r) => { $("info").textContent = r.answer; }).catch((e) => { $("info").textContent = e.message; }); };
        line.append(test, rm); list.append(line);
      }
      if (h.local_only && h.helpers.length) list.append(el("div", null, "Local only is on: only helpers on this PC are used."));
    } catch { /* FCC restarting */ }
  }
  $("hGithub").onclick = () => { $("hName").value = "GitHub Models"; $("hModel").value = "openai/gpt-4.1-mini"; $("hUrl").value = "https://models.github.ai/inference";
    $("info").textContent = "Paste a GitHub token with Models: read (github.com/settings/personal-access-tokens), then Add helper."; };
  $("hAdd").onclick = () => api("/orb/api/helpers", { name: $("hName").value, model: $("hModel").value, base_url: $("hUrl").value.trim(), key: $("hKey").value })
    .then(() => { $("hKey").value = ""; drawHelpers(); $("info").textContent = "Helper added."; }).catch((e) => { $("info").textContent = e.message; });

  async function drawApis() {
    try {
      const a = await api("/orb/api/apis");
      const box = $("apiList"); box.replaceChildren();
      for (const x of a.apis) {
        const row = el("div", "api");
        const on = document.createElement("input"); on.type = "checkbox"; on.checked = x.enabled; on.title = "On";
        const always = document.createElement("input"); always.type = "checkbox"; always.checked = x.always_allowed; always.title = "Always allowed (no asking)";
        const name = el("label", null, x.name); name.title = x.about; name.prepend(on);
        const al = el("label", null, " always"); al.prepend(always);
        const status = el("span", "hint", x.ready ? "ready" : (x.needs_key && !x.has_key ? "needs a key" : "off"));
        on.onchange = () => api("/orb/api/apis/configure", { api: x.api, enabled: on.checked }).then(drawApis);
        always.onchange = () => api("/orb/api/apis/configure", { api: x.api, always: always.checked }).then(drawApis);
        row.append(name, al, status);
        if (x.needs_key) {
          const key = document.createElement("input"); key.type = "password"; key.className = "key"; key.autocomplete = "off";
          key.placeholder = x.has_key ? "key saved (type to replace)" : `paste the ${x.name} key`;
          key.onchange = () => api("/orb/api/apis/configure", { api: x.api, key: key.value, enabled: true }).then(drawApis);
          row.append(key);
          if (x.api === "google") {
            const cx = document.createElement("input"); cx.className = "key"; cx.placeholder = "search engine id (cx)";
            cx.onchange = () => api("/orb/api/apis/configure", { api: x.api, cx: cx.value }).then(drawApis);
            row.append(cx);
          }
        }
        box.append(row);
      }
      drawAsks(a.pending || []);
    } catch { /* FCC restarting */ }
  }
  function drawAsks(pending) {
    const box = $("asks"); box.replaceChildren();
    for (const p of pending.slice(0, 3)) {
      const card = el("div", "task");
      card.append(el("b", null, `JARVIS wants to use ${p.api}`), el("div", "detail", `Sends: ${p.sends}`));
      const row = el("div", "row");
      for (const [label, decision] of [["Allow once", "once"], ["Always allow", "always"], ["Don't", "no"]]) {
        const b = el("button", null, label); b.type = "button";
        b.onclick = () => api("/orb/api/apis/decide", { id: p.id, decision }).then(drawApis).catch(() => {});
        row.append(b);
      }
      card.append(row); box.append(card);
    }
  }
  // ---------- research settings: questions and tests per kind of research (saved in JARVIS) ----------
  const RS = { rsLightQ: "light_questions", rsLightT: "light_tests", rsNormalQ: "normal_questions", rsNormalT: "normal_tests",
    rsDeepQ: "deep_questions", rsDeepT: "deep_tests", rsPass: "pass_mark" };
  async function loadResearchSettings() {
    try {
      const s = await api("/orb/api/research_settings");
      for (const [id, key] of Object.entries(RS)) $(id).value = s[key];
      $("rsLevel").value = s.light_level || "high"; $("rsLocal").checked = s.local_first !== false;
      $("rsInfo").textContent = "";
    } catch (e) { $("rsInfo").textContent = e.message; }
  }
  $("rsSave").onclick = async () => {
    const body = { light_level: $("rsLevel").value, local_first: $("rsLocal").checked };
    for (const [id, key] of Object.entries(RS)) if ($(id).value !== "") body[key] = Number($(id).value);
    try { const s = await api("/orb/api/research_settings", body); $("rsInfo").textContent = "Saved. " + (s.summary || ""); }
    catch (e) { $("rsInfo").textContent = "Problem: " + e.message; }
  };
  loadResearchSettings();

  // ---------- Add from link: tools and skills wait for the owner's Install; guides and datasets need not ----------
  const mk = (tag, text, cls) => el(tag, cls, text);   // text first, class second
  const KINDS = { mcp: "Tools (MCP server)", knowledge: "Knowledge archive", skills: "Skill pack", dataset: "Dataset",
    program: "Program (saved, not run)", remote_mcp: "Remote tools (MCP server)" };
  async function drawAddons() {
    const box = $("addonList"); box.textContent = "";
    try {
      const s = await api("/orb/api/addons");
      for (const a of s.installed || []) {
        const row = mk("div", undefined, "item"); row.append(mk("span", `${a.title} · ${KINDS[a.kind] || a.kind}`));
        const rm = mk("button", "Remove"); rm.type = "button";
        rm.onclick = () => api("/orb/api/addons/remove", { name: a.name }).then((r) => { $("info").textContent = r.note || "Removed."; drawAddons(); })
          .catch((e) => { $("info").textContent = e.message; });
        row.append(rm); box.append(row);
      }
      // Still installing, or failed (with why): these stay listed so no link goes missing.
      const done = new Set((s.installed || []).map((a) => a.source));
      for (const [id, r] of Object.entries(s.results || {})) {
        if (r.status === "done" || !r.source || done.has(r.source)) continue;
        const row = mk("div", undefined, "item");
        row.append(mk("span", r.status === "installing" ? `Installing: ${r.title}` : `Failed: ${r.title}: ${r.error}`,
          r.status === "failed" ? "need" : "hint"));
        if (r.status === "failed") {
          const again = mk("button", "Try again"); again.type = "button";
          again.onclick = () => { $("addonUrl").value = r.source; $("addonCheck").onclick(); };
          row.append(again);
        }
        box.append(row);
      }
    } catch { /* FCC starting */ }
  }
  function drawPlan(p, holder, autoInstalling) {
    const box = holder || $("addonPlan"); box.textContent = "";
    const card = mk("div", undefined, "card");
    card.append(mk("b", `${p.title} · ${KINDS[p.kind] || p.kind}`));
    if (p.about) card.append(mk("div", p.about));
    const f = p.facts || {};
    const facts = [f.stars != null ? `${f.stars} stars` : "", f.license ? `licence: ${f.license}` : "", f.updated ? `updated ${f.updated}` : ""].filter(Boolean).join(" · ");
    if (facts) card.append(mk("div", facts, "hint"));
    const steps = mk("ol"); for (const s of p.steps || []) steps.append(mk("li", s)); card.append(steps);
    if (p.runs) { const r = mk("div"); r.append(mk("span", "Runs: ")); r.append(mk("code", p.runs.url || [p.runs.command, ...(p.runs.args || [])].join(" "))); card.append(r); }
    for (const w of p.warnings || []) card.append(mk("div", "⚠ " + w, "warn"));
    for (const n of p.needs || []) card.append(mk("div", "Needed first: " + n, "need"));
    const row = mk("div", undefined, "row");
    const go = mk("button", "Install"); go.type = "button"; go.disabled = (p.needs || []).length > 0;
    const no = mk("button", "Cancel"); no.type = "button"; no.onclick = () => { box.textContent = ""; };
    go.onclick = async () => {
      go.disabled = true; go.textContent = "Installing...";
      try {
        await api("/orb/api/addons/install", { plan_id: p.plan_id });
        const wait = setInterval(async () => {
          const s = await api("/orb/api/addons").catch(() => ({}));
          const r = (s.results || {})[p.plan_id];
          const now = (s.installing || {})[p.plan_id];
          if (now) go.textContent = "Installing: " + now;
          if (r && r.status !== "installing") {
            clearInterval(wait);
            box.textContent = "";
            box.append(mk("div", r.status === "done" ? "Done. " + ((r.result || {}).next || "") : "Problem: " + r.error, r.status === "done" ? "hint" : "need"));
            drawAddons();
          }
        }, 2000);
      } catch (e) { go.disabled = false; go.textContent = "Install"; $("info").textContent = e.message; }
    };
    if (autoInstalling) card.append(mk("div", "Getting ready by itself (no code runs). It appears under Added when done.", "hint"));
    else { row.append(go, no); card.append(row); }
    box.append(card);
  }
  let addonPoll = 0;
  function pollAddons() {           // keep the list fresh while anything is installing
    if (addonPoll) return;
    addonPoll = setInterval(async () => {
      await drawAddons();
      const s = await api("/orb/api/addons").catch(() => ({}));
      const busy = Object.values(s.results || {}).some((r) => r.status === "installing");
      if (!busy) { clearInterval(addonPoll); addonPoll = 0; }
    }, 2500);
  }
  async function installMany(ids, note) {
    if (!ids.length) return;
    try { await api("/orb/api/addons/install_many", { plan_ids: ids }); $("addonInfoLine").textContent = note; pollAddons(); }
    catch (e) { $("addonInfoLine").textContent = "Problem: " + e.message; }
  }
  $("addonAuto").checked = store.get("addonAuto", true);
  $("addonAuto").onchange = (e) => store.set("addonAuto", e.target.checked);
  $("addonUrl").addEventListener("paste", () => setTimeout(() => $("addonCheck").onclick(), 60));   // check on paste
  $("addonUpdate").onclick = async () => {
    try { await api("/orb/api/addons/update_all", {}); $("addonUpdate").textContent = "Updating..."; pollAddons();
      setTimeout(() => { $("addonUpdate").textContent = "Update all"; }, 4000); }
    catch (e) { $("info").textContent = e.message; }
  };
  $("addonCheck").onclick = async () => {
    // One link or several (spaces or new lines between them): one card each.
    const urls = [...new Set($("addonUrl").value.split(/\s+/).filter((u) => u.startsWith("http")))];
    if (!urls.length) return;
    const box = $("addonPlan"); box.textContent = "Checking...";
    const cards = [];
    for (const url of urls) {
      try { cards.push(await api("/orb/api/addons/check", { url })); }
      catch (e) { cards.push({ problem: `${url}: ${e.message}` }); }
    }
    box.textContent = "";
    const line = mk("div", "", "hint"); line.id = "addonInfoLine"; box.append(line);
    const auto = $("addonAuto").checked;
    const autoIds = [], waiting = [];
    for (const c of cards) {
      if (c.problem) { box.append(mk("div", "Problem: " + c.problem, "need")); continue; }
      const holder = mk("div"); box.append(holder);
      if (auto && c.auto) { autoIds.push(c.plan_id); drawPlan(c, holder, true); }
      else { drawPlan(c, holder); if (!(c.needs || []).length) waiting.push(c.plan_id); }
    }
    if (waiting.length > 1) {          // several links waiting: one button for all
      const all = mk("button", `Install all ${waiting.length}`); all.type = "button";
      all.onclick = () => { all.disabled = true; installMany(waiting, `Installing ${waiting.length} links, one after another...`); };
      box.insertBefore(all, line.nextSibling);
    }
    installMany(autoIds, `Getting ${autoIds.length} guide/dataset link${autoIds.length > 1 ? "s" : ""} ready by itself...`);
  };
  drawAddons();

  drawHelpers(); drawApis(); setInterval(drawApis, 5000);

  $("sitesBtn").onclick = () => window.open("/orb/sites", "_blank");
  $("libraryBtn").onclick = async () => {
    caption.textContent = "Opening the JARVIS Library...";
    try {
      const r = await api("/orb/api/library/open", {});
      if (r.browser && r.address) window.open(r.address, "_blank");   // his own browser could not start
      caption.textContent = r.browser ? "The Library opened in this browser." : "The Library is open in JARVIS's browser.";
    } catch (e) { caption.textContent = "Library: " + e.message; }
  };
  paintVoiceToggle(); refreshStatus(); setInterval(refreshStatus, 15000); pollInbox();
  caption.textContent = "Click the orb and speak, or type below.";
})();
