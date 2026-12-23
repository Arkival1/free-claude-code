/* FCC's gold core orb, shared by Studio's HUD and the Orb edition's page. */
(() => {
  "use strict";

  /* A living gold core: a sphere of glowing filaments that breathes, swirls,
     and answers to voice. Pure canvas, so it runs on phones and old GPUs. */
  const ORB_STATES = {
    idle: { spin: 0.14, swirl: 0.0, heat: 0.75, spread: 0.02, streak: 0.25 },
    thinking: { spin: 0.55, swirl: 0.9, heat: 1.0, spread: 0.04, streak: 0.8 },
    listening: { spin: 0.2, swirl: 0.15, heat: 0.95, spread: 0.1, streak: 0.35 },
    hearing: { spin: 0.4, swirl: 0.5, heat: 1.05, spread: 0.06, streak: 0.6 },
    speaking: { spin: 0.28, swirl: 0.25, heat: 1.1, spread: 0.12, streak: 0.55 },
    offline: { spin: 0.04, swirl: 0.0, heat: 0.3, spread: 0.0, streak: 0.05 },
  };

  /* Breathing: in for about 40% of each breath, out for 55%, a short rest. Calm at
     rest (about 10 breaths a minute), quicker while thinking or listening. 0..1. */
  const BREATH_SECONDS = { idle: 6.2, thinking: 3.6, listening: 3.2, hearing: 3.2, speaking: 4.2, offline: 9, error: 5 };
  function breath(t, mood) {
    const period = BREATH_SECONDS[mood] || BREATH_SECONDS.idle;
    const p = (t % period) / period;
    const ease = (x) => 0.5 - 0.5 * Math.cos(Math.PI * x);
    if (p < 0.4) return ease(p / 0.4);
    if (p < 0.95) return 1 - ease((p - 0.4) / 0.55);
    return 0;
  }
  window.jarvisBreath = breath;

  // Depth and flicker are rounded into a few shades so thousands of particles are drawn
  // with a few dozen canvas calls instead of one call each (that was the lag).
  const NEAR_STEPS = 5;
  const FLICKER_STEPS = 3;

  function createCoreOrb(canvas, options = {}) {
    const ctx = canvas.getContext("2d");
    // "calm": still alive (breathing, slow turn) but less movement. Used when Windows asks
    // for fewer animations, so the orb never freezes.
    let calm = options.calm ?? window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const resting = options.resting ?? (() => false);   // nobody looks at it now: four pictures a second will do
    const small = Math.min(window.innerWidth, window.innerHeight) < 700;
    const modest = small || (navigator.hardwareConcurrency || 4) <= 4;
    // 30 frames a second is smooth for a breathing orb, and leaves the GPU and CPU for the AI.
    const frameGap = () => (resting() ? 250 : 1000 / (calm ? 20 : 30));
    let lastFrame = 0;
    const count = small ? 700 : modest ? 1000 : 1500;
    const golden = Math.PI * (3 - Math.sqrt(5));
    const points = Array.from({ length: count }, (_, i) => {
      const y = 1 - (i / (count - 1)) * 2;
      const r = Math.sqrt(1 - y * y);
      const theta = golden * i;
      const shell = Math.random() < 0.22 ? 0.25 + Math.random() * 0.6 : 0.86 + Math.random() * 0.18;
      return {
        x: Math.cos(theta) * r,
        y,
        z: Math.sin(theta) * r,
        shell,
        size: 0.6 + Math.random() * 1.5,
        phase: Math.random() * Math.PI * 2,
        streak: Math.random() < 0.22,
      };
    });
    const rings = [0.35, -0.6, 1.1].map((tilt, index) => ({
      tilt,
      speed: 0.25 + index * 0.18,
      radius: 1.08 + index * 0.07,
      dots: Array.from({ length: small ? 60 : 100 }, (_, i) => ({
        angle: (i / (small ? 60 : 100)) * Math.PI * 2,
        jitter: Math.random() * 0.05,
      })),
    }));
    const filaments = Array.from({ length: small ? 16 : 24 }, () => ({
      tilt: Math.random() * Math.PI,
      turn: Math.random() * Math.PI * 2,
      radius: 0.55 + Math.random() * 0.5,
      length: 0.8 + Math.random() * 2.2,
      offset: Math.random() * Math.PI * 2,
      speed: (Math.random() - 0.5) * 0.9,
    }));
    const state = { name: "idle", current: { ...ORB_STATES.idle }, level: 0, burst: 0, tiltX: 0, tiltY: 0, targetX: 0, targetY: 0 };
    let width = 0;
    let height = 0;
    let frame = 0;
    let last = performance.now();
    let spin = 0;
    let visible = true;
    // Shade buckets, reused every frame (no garbage, no per-particle colour strings).
    const buckets = Array.from({ length: NEAR_STEPS * FLICKER_STEPS }, () => ({ dots: [], streaks: [] }));
    const shade = buckets.map((_, k) => {
      const near = (Math.floor(k / FLICKER_STEPS) + 0.5) / NEAR_STEPS;
      const flicker = 0.55 + 0.45 * ((k % FLICKER_STEPS) / (FLICKER_STEPS - 1) * 2 - 1);
      return { near, flicker, color: `rgb(255, ${170 + Math.round(near * 70)}, ${60 + Math.round(near * 90)})` };
    });

    const resize = () => {
      const box = canvas.getBoundingClientRect();
      const dpr = Math.min(1.25, window.devicePixelRatio || 1);
      width = Math.max(1, box.width);
      height = Math.max(1, box.height);
      lastBox = null;
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    const sizer = new ResizeObserver(resize);
    sizer.observe(canvas);
    const watcher = new IntersectionObserver((entries) => {
      visible = entries.some((entry) => entry.isIntersecting);
    });
    watcher.observe(canvas);
    const onPointer = (event) => {
      const box = canvas.getBoundingClientRect();
      state.targetX = ((event.clientY - box.top) / box.height - 0.5) * 0.6;
      state.targetY = ((event.clientX - box.left) / box.width - 0.5) * 0.6;
    };
    canvas.addEventListener("pointermove", onPointer);

    // Rotation for this frame, computed once (not once per particle).
    let cosY = 1, sinY = 0, cosX = 1, sinX = 0;
    const q = { px: 0, py: 0, depth: 0, scale: 1 };
    function project(x, y, z, radius, cx, cy, out = q) {
      const x1 = x * cosY + z * sinY;
      const z1 = -x * sinY + z * cosY;
      const y2 = y * cosX - z1 * sinX;
      const z2 = y * sinX + z1 * cosX;
      const scale = 2.6 / (2.6 + z2);
      out.px = cx + x1 * radius * scale;
      out.py = cy + y2 * radius * scale;
      out.depth = z2;
      out.scale = scale;
      return out;
    }
    const tail = { px: 0, py: 0, depth: 0, scale: 1 };
    const prev = { px: 0, py: 0, depth: 0, scale: 1 };

    // The two glows are painted once into small images and stamped each frame (painting
    // big gradients every frame was most of the remaining cost).
    function sprite(paint) {
      const size = 256, img = document.createElement("canvas");
      img.width = img.height = size;
      const g = img.getContext("2d");
      paint(g, size / 2);
      return img;
    }
    const haloImg = sprite((g, r) => {
      const grad = g.createRadialGradient(r, r, r * (0.6 / 1.7), r, r, r);
      grad.addColorStop(0, "rgba(255, 170, 60, 1)");
      grad.addColorStop(1, "rgba(255, 140, 20, 0)");
      g.fillStyle = grad; g.fillRect(0, 0, r * 2, r * 2);
    });
    const glowImg = sprite((g, r) => {
      const grad = g.createRadialGradient(r, r, 0, r, r, r);
      grad.addColorStop(0, "rgba(255, 250, 230, 1)");
      grad.addColorStop(0.12, "rgba(255, 214, 130, 0.7)");
      grad.addColorStop(0.45, "rgba(230, 140, 40, 0.24)");
      grad.addColorStop(1, "rgba(120, 50, 0, 0)");
      g.fillStyle = grad; g.fillRect(0, 0, r * 2, r * 2);
    });
    function stamp(img, cx, cy, reach, alpha) {
      ctx.globalAlpha = Math.max(0, Math.min(1, alpha));
      ctx.drawImage(img, cx - reach, cy - reach, reach * 2, reach * 2);
    }
    let lastBox = null;   // what was drawn last frame: only that area is cleared

    function draw(time) {
      const t = time / 1000;
      const motion = calm ? 0.45 : 1;
      const goal = ORB_STATES[state.name] || ORB_STATES.idle;
      for (const key of Object.keys(goal)) {
        state.current[key] += (goal[key] - state.current[key]) * 0.08;
      }
      const c = state.current;
      const speakPulse = state.name === "speaking" ? 0.35 + 0.35 * Math.abs(Math.sin(t * 8.5)) * (0.6 + 0.4 * Math.sin(t * 2.3)) : 0;
      const level = Math.max(state.level, speakPulse);
      state.burst *= 0.9;
      state.tiltX += (state.targetX - state.tiltX) * 0.06;
      state.tiltY += (state.targetY - state.tiltY) * 0.06;
      const cx = width / 2 + Math.sin(t * 0.37) * width * 0.035 * motion + state.tiltY * width * 0.05;
      const cy = height / 2 + Math.cos(t * 0.29) * height * 0.03 * motion + state.tiltX * height * 0.05;
      const base = Math.min(width, height) * 0.34;
      const br = breath(t, state.name);
      const breathe = 1 + 0.05 * br + level * 0.18 + state.burst * 0.25;
      const radius = base * breathe;
      const ay = spin + state.tiltY, ax = 0.35 + state.tiltX;
      cosY = Math.cos(ay); sinY = Math.sin(ay); cosX = Math.cos(ax); sinX = Math.sin(ax);

      if (lastBox) ctx.clearRect(lastBox[0], lastBox[1], lastBox[2], lastBox[3]);
      else ctx.clearRect(0, 0, width, height);
      const reach = radius * 1.8 + 6;
      lastBox = [cx - reach, cy - reach, reach * 2, reach * 2];
      ctx.globalCompositeOperation = "lighter";

      stamp(haloImg, cx, cy, radius * 1.7, 0.1 * c.heat * (0.75 + 0.6 * br));
      stamp(glowImg, cx, cy, radius * (0.8 + level * 0.3), 0.85 * c.heat * (0.88 + 0.18 * br));

      // Energy filaments: each strand in 3 pieces, one stroke per piece.
      ctx.strokeStyle = "rgb(255, 210, 90)";
      for (const f of filaments) {
        f.offset += f.speed * 0.024 * motion * (1 + c.swirl * 3);
        const steps = 18;
        const cosT = Math.cos(f.tilt), sinT = Math.sin(f.tilt);
        const cosF = Math.cos(f.turn), sinF = Math.sin(f.turn);
        for (let piece = 0; piece < 3; piece += 1) {
          const from = piece * 6, to = from + 6;
          let nearSum = 0;
          ctx.beginPath();
          for (let i = from; i <= to; i += 1) {
            const a = f.offset + (i / steps) * f.length;
            const wave = 1 + 0.05 * Math.sin(a * 5 + t * 2) + level * 0.1;
            const x0 = Math.cos(a) * f.radius * wave;
            const y0 = Math.sin(a) * f.radius * wave;
            project(x0 * cosF - y0 * sinT * sinF, y0 * cosT, x0 * sinF + y0 * sinT * cosF, radius, cx, cy, prev);
            nearSum += (1 - prev.depth) / 2;
            if (i === from) ctx.moveTo(prev.px, prev.py); else ctx.lineTo(prev.px, prev.py);
          }
          const near = nearSum / 7;
          const fade = Math.sin(((piece + 0.5) / 3) * Math.PI);
          ctx.globalAlpha = Math.min(1, (0.05 + near * 0.3) * fade * c.heat + level * 0.1);
          ctx.lineWidth = 0.6 + near * 0.9;
          ctx.stroke();
        }
      }

      // Shell particles, sorted into shade buckets.
      for (const b of buckets) { b.dots.length = 0; b.streaks.length = 0; }
      const swirlBase = c.swirl * 0.6;
      const showStreaks = c.streak > 0.1;
      for (const p of points) {
        const wobble = 1 + c.spread * Math.sin(t * 3 + p.phase) + level * 0.12 * Math.sin(t * 11 + p.phase * 3);
        const swirl = swirlBase * Math.sin(t * 0.8 + p.y * 3);
        const cs = Math.cos(swirl), sn = Math.sin(swirl);
        const s = p.shell * wobble;
        const x = (p.x * cs - p.z * sn) * s;
        const z = (p.x * sn + p.z * cs) * s;
        project(x, p.y * s, z, radius, cx, cy);
        const near = (1 - q.depth) / 2;
        const flick = Math.sin(t * 2.2 + p.phase);
        const n = Math.min(NEAR_STEPS - 1, Math.max(0, Math.floor(near * NEAR_STEPS)));
        const f = Math.min(FLICKER_STEPS - 1, Math.floor((flick + 1) / 2 * FLICKER_STEPS));
        const bucket = buckets[n * FLICKER_STEPS + f];
        const size = p.size * q.scale * (1 + level * 0.6);
        if (p.streak && showStreaks) {
          project(x * 0.94, p.y * s * 0.94, z * 0.94, radius, cx, cy, tail);
          bucket.streaks.push(q.px, q.py, q.px + (q.px - tail.px) * c.streak * 3, q.py + (q.py - tail.py) * c.streak * 3);
        } else {
          bucket.dots.push(q.px - size / 2, q.py - size / 2, size);
        }
      }
      for (let k = 0; k < buckets.length; k += 1) {
        const b = buckets[k], sh = shade[k];
        const alpha = Math.min(1, (0.2 + sh.near * 0.85) * sh.flicker * c.heat);
        if (alpha <= 0.01) continue;
        ctx.globalAlpha = alpha;
        if (b.dots.length) {
          ctx.fillStyle = sh.color;
          ctx.beginPath();
          for (let i = 0; i < b.dots.length; i += 3) ctx.rect(b.dots[i], b.dots[i + 1], b.dots[i + 2], b.dots[i + 2]);
          ctx.fill();
        }
        if (b.streaks.length) {
          ctx.strokeStyle = sh.color;
          ctx.lineWidth = (0.6 + sh.near) * (1 + level * 0.6);
          ctx.beginPath();
          for (let i = 0; i < b.streaks.length; i += 4) { ctx.moveTo(b.streaks[i], b.streaks[i + 1]); ctx.lineTo(b.streaks[i + 2], b.streaks[i + 3]); }
          ctx.stroke();
        }
      }

      // Orbital rings: near and far halves, one fill each.
      ctx.fillStyle = "rgb(255, 200, 110)";
      for (const ring of rings) {
        const turn = t * ring.speed * motion * (1 + c.swirl);
        const sinR = Math.sin(ring.tilt), cosR = Math.cos(ring.tilt);
        for (const half of [0, 1]) {
          ctx.beginPath();
          for (const dot of ring.dots) {
            const a = dot.angle + turn;
            const rx = Math.cos(a) * ring.radius, rz = Math.sin(a) * ring.radius;
            project(rx, rz * sinR + dot.jitter, rz * cosR, radius, cx, cy);
            if ((q.depth < 0) !== (half === 0)) continue;
            ctx.rect(q.px, q.py, 1.4 * q.scale, 1.4 * q.scale);
          }
          ctx.globalAlpha = (half === 0 ? 0.35 : 0.12) * c.heat;
          ctx.fill();
        }
      }
      ctx.globalAlpha = 1;
      ctx.globalCompositeOperation = "source-over";
    }

    function loop(now) {
      frame = requestAnimationFrame(loop);
      if (!visible || document.hidden) return;
      if (now - lastFrame < frameGap()) return;
      lastFrame = now;
      const dt = Math.min(0.08, (now - last) / 1000);
      last = now;
      spin += dt * (state.current.spin * (calm ? 0.5 : 1) + state.burst * 2);
      draw(now);
    }
    resize();
    frame = requestAnimationFrame(loop);

    return {
      setState(name) {
        state.name = name;
      },
      setLevel(value) {
        state.level = Math.max(0, Math.min(1, value || 0));
      },
      setCalm(on) {
        calm = !!on;
      },
      burst() {
        state.burst = 1;
      },
      destroy() {
        cancelAnimationFrame(frame);
        sizer.disconnect();
        watcher.disconnect();
        canvas.removeEventListener("pointermove", onPointer);
      },
    };
  }

  window.FCCCoreOrb = { ORB_STATES, createCoreOrb };
})();
