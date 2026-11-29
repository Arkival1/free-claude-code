// JARVIS 3D page: a gold particle orb that reshapes as you scroll.
// three.js draws it, GSAP ScrollTrigger reveals the text and tracks scroll.
// Drag (mouse) spins it, a click sends out a pulse, and the Ask demo makes it "talk".
import {
  WebGLRenderer, Scene, PerspectiveCamera, BufferGeometry, BufferAttribute, ShaderMaterial, Points,
  Mesh, IcosahedronGeometry, Group, Vector2, Vector3, Plane, Raycaster, AdditiveBlending, MathUtils,
} from "./vendor/three.min.js";

const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)");
const phone = matchMedia("(max-width: 700px)").matches;
const COUNT = phone ? 3200 : 6500;

// ---------- shapes (each particle has a spot in every shape) ----------
function rand(seed) { // small repeatable random numbers so the shapes look the same every visit
  let s = seed >>> 0;
  return () => ((s = (s * 1664525 + 1013904223) >>> 0) / 4294967296);
}
function sphere(n, r) {
  const out = new Float32Array(n * 3), rnd = rand(1), golden = Math.PI * (3 - Math.sqrt(5));
  for (let i = 0; i < n; i++) {
    const y = 1 - (i / (n - 1)) * 2, rad = Math.sqrt(1 - y * y), t = golden * i;
    const shell = r * (0.92 + rnd() * 0.12);
    out.set([Math.cos(t) * rad * shell, y * shell, Math.sin(t) * rad * shell], i * 3);
  }
  return out;
}
function network(n) { // nodes joined by threads: memory
  const rnd = rand(7), nodes = [];
  for (let i = 0; i < 16; i++) {
    const u = rnd() * 2 - 1, a = rnd() * Math.PI * 2, r = 1.2 + rnd() * 1.1, s = Math.sqrt(1 - u * u);
    nodes.push(new Vector3(Math.cos(a) * s * r, u * r, Math.sin(a) * s * r));
  }
  const edges = [];
  nodes.forEach((p, i) => nodes.map((q, j) => [j, p.distanceTo(q)]).filter(([j]) => j !== i)
    .sort((a, b) => a[1] - b[1]).slice(0, 3).forEach(([j]) => { if (i < j) edges.push([i, j]); }));
  const out = new Float32Array(n * 3), v = new Vector3();
  for (let i = 0; i < n; i++) {
    if (rnd() < 0.35) { // a cloud around a node
      const p = nodes[Math.floor(rnd() * nodes.length)], k = 0.16 * Math.cbrt(rnd());
      v.set(rnd() - 0.5, rnd() - 0.5, rnd() - 0.5).normalize().multiplyScalar(k).add(p);
    } else { // a point along a thread
      const [a, b] = edges[Math.floor(rnd() * edges.length)];
      v.lerpVectors(nodes[a], nodes[b], rnd()).addScalar((rnd() - 0.5) * 0.03);
    }
    out.set([v.x, v.y, v.z], i * 3);
  }
  return out;
}
function waveform(n) { // sound strands: video to notes
  const rnd = rand(3), out = new Float32Array(n * 3), strands = 9;
  for (let i = 0; i < n; i++) {
    const s = i % strands, x = (rnd() * 2 - 1) * 2.6, env = Math.exp(-x * x * 0.28);
    const y = env * Math.sin(x * 3.2 + s * 0.7) * (0.35 + 0.9 * Math.abs(Math.sin(x * 1.3 + s)));
    out.set([x, y + (rnd() - 0.5) * 0.04, (s - (strands - 1) / 2) * 0.16 + (rnd() - 0.5) * 0.03], i * 3);
  }
  return out;
}
function wireframe(n) { // a page layout drawn in dots: websites
  const boxes = [[-2.4, 1.55, 4.8, 0.3], [-2.4, 0.15, 2.7, 1.15], [0.6, 0.15, 1.8, 1.15],
    [-2.4, -1.55, 1.45, 1.45], [-0.725, -1.55, 1.45, 1.45], [0.95, -1.55, 1.45, 1.45]];
  const per = boxes.map(([, , w, h]) => 2 * (w + h)), total = per.reduce((a, b) => a + b, 0);
  const rnd = rand(5), out = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) {
    let pick = rnd() * total, b = 0;
    while (pick > per[b]) pick -= per[b++];
    const [x, y, w, h] = boxes[b];
    let px, py;
    if (pick < w) { px = x + pick; py = y; } else if (pick < w + h) { px = x + w; py = y + pick - w; }
    else if (pick < 2 * w + h) { px = x + w - (pick - w - h); py = y + h; } else { px = x; py = y + h - (pick - 2 * w - h); }
    if (rnd() < 0.18 && b > 0) { px = x + 0.2 + rnd() * w * 0.6; py = y + h * (0.25 + 0.2 * Math.floor(rnd() * 3)); } // "text" lines
    out.set([px * 0.78, (py - 0.3) * 0.78, (rnd() - 0.5) * 0.05], i * 3);
  }
  return out;
}

// ---------- page text animation (works even if WebGL is missing) ----------
const gsap = window.gsap, ScrollTrigger = window.ScrollTrigger;
gsap.registerPlugin(ScrollTrigger);
const title = document.querySelector(".title");
title.innerHTML = [...title.textContent].map((c) => `<span class="ch" aria-hidden="true">${c}</span>`).join("");

const mm = gsap.matchMedia();
mm.add("(prefers-reduced-motion: no-preference)", () => {
  gsap.timeline({ defaults: { ease: "expo.out" } })
    .from(".title .ch", { yPercent: 110, autoAlpha: 0, rotateX: -70, duration: 1.3, stagger: 0.07 }, 0.15)
    .from(".hero .reveal", { y: 24, autoAlpha: 0, duration: 1, stagger: 0.1 }, 0.5)
    .from(".top, .rail", { autoAlpha: 0, duration: 1 }, 0.8);
  const rest = gsap.utils.toArray("section:not(.hero) .reveal");
  gsap.set(rest, { y: 28, autoAlpha: 0 });
  ScrollTrigger.batch(rest, {
    start: "top 88%",
    onEnter: (els) => gsap.to(els, { y: 0, autoAlpha: 1, duration: 0.9, ease: "power3.out", stagger: 0.08, overwrite: true }),
  });
});

// Which section is on screen: rail dots + the shape to show.
const sections = gsap.utils.toArray("main section");
const railLinks = new Map([...document.querySelectorAll(".rail a")].map((a) => [a.dataset.for, a]));
const state = { stage: 0, targetStage: 0 };
let requestRender = () => {};   // replaced once the 3D scene is ready
function stageFromScroll() {
  const mid = scrollY + innerHeight / 2;
  const centers = sections.map((s) => s.offsetTop + s.offsetHeight / 2);
  const stages = sections.map((s) => Number(s.dataset.stage));
  if (mid <= centers[0]) return stages[0];
  for (let i = 1; i < centers.length; i++) {
    if (mid <= centers[i]) {
      const t = (mid - centers[i - 1]) / (centers[i] - centers[i - 1]);
      const eased = MathUtils.smootherstep(t, 0, 1);
      return stages[i - 1] + (stages[i] - stages[i - 1]) * eased;
    }
  }
  return stages[stages.length - 1];
}
ScrollTrigger.create({
  trigger: "main", start: "top top", end: "bottom bottom",
  onUpdate: () => { state.targetStage = stageFromScroll(); requestRender(); },
  onRefresh: () => { state.targetStage = stageFromScroll(); requestRender(); },
});
sections.forEach((s) => ScrollTrigger.create({
  trigger: s, start: "top 55%", end: "bottom 45%",
  onToggle: (self) => { if (self.isActive) railLinks.forEach((a, id) => a.classList.toggle("on", id === s.id)); },
}));

// ---------- 3D scene ----------
let renderer;
try {
  renderer = new WebGLRenderer({ canvas: document.getElementById("scene"), antialias: false, alpha: true, powerPreference: "high-performance" });
} catch {
  document.documentElement.classList.add("no-webgl");
}
if (renderer) {
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  const scene = new Scene();
  const camera = new PerspectiveCamera(42, 1, 0.1, 50);
  camera.position.set(0, 0, 8);

  const shapes = [sphere(COUNT, 1.75), network(COUNT), waveform(COUNT), wireframe(COUNT)];
  const geo = new BufferGeometry();
  geo.setAttribute("position", new BufferAttribute(shapes[0], 3));
  shapes.forEach((arr, i) => geo.setAttribute(`aShape${i}`, new BufferAttribute(arr, 3)));
  const seeds = new Float32Array(COUNT);
  const rs = rand(11);
  for (let i = 0; i < COUNT; i++) seeds[i] = rs();
  geo.setAttribute("aSeed", new BufferAttribute(seeds, 1));

  const uniforms = {
    uTime: { value: 0 }, uStage: { value: 0 }, uPixel: { value: renderer.getPixelRatio() },
    uPointer: { value: new Vector3(99, 99, 0) }, uPush: { value: 0 }, uBurst: { value: 0 }, uTalk: { value: 0 },
    uSize: { value: phone ? 30 : 26 },
  };
  const material = new ShaderMaterial({
    uniforms, transparent: true, depthWrite: false, blending: AdditiveBlending,
    vertexShader: /* glsl */`
      uniform float uTime, uStage, uPixel, uPush, uBurst, uTalk, uSize;
      uniform vec3 uPointer;
      attribute vec3 aShape0, aShape1, aShape2, aShape3;
      attribute float aSeed;
      varying float vGlow, vSeed;
      void main() {
        // stages: 0 sphere, 1 network, 2 waveform, 3 page layout, 4 sphere again
        float s = uStage;
        vec3 p = mix(aShape0, aShape1, smoothstep(0.0, 1.0, s));
        p = mix(p, aShape2, smoothstep(1.0, 2.0, s));
        p = mix(p, aShape3, smoothstep(2.0, 3.0, s));
        p = mix(p, aShape0, smoothstep(3.0, 4.0, s));
        float t = uTime * 0.6 + aSeed * 6.2831;
        vec3 dir = length(p) > 0.001 ? normalize(p) : vec3(0.0, 1.0, 0.0);
        float sphereness = 1.0 - smoothstep(0.0, 0.6, s) + smoothstep(3.4, 4.0, s);
        p += dir * (sin(t * 1.7 + p.y * 3.0) * 0.035 + uTalk * 0.22 * sin(uTime * 9.0 + p.y * 5.0) * sphereness);
        p += dir * uBurst * (0.6 + aSeed * 1.4);
        vec3 away = p - uPointer;                       // particles move out of the pointer's way
        float d = length(away);
        p += normalize(away + 1e-4) * uPush * 0.55 * exp(-d * d * 2.2);
        vec4 mv = modelViewMatrix * vec4(p, 1.0);
        gl_Position = projectionMatrix * mv;
        vGlow = 0.55 + 0.45 * sin(t * 2.0);
        vSeed = aSeed;
        gl_PointSize = uSize * uPixel * (0.45 + aSeed * 0.75) / -mv.z;
      }`,
    fragmentShader: /* glsl */`
      varying float vGlow, vSeed;
      void main() {
        vec2 c = gl_PointCoord - 0.5;
        float a = smoothstep(0.5, 0.0, length(c));
        vec3 gold = mix(vec3(0.91, 0.62, 0.18), vec3(1.0, 0.9, 0.62), vSeed * vSeed);
        gl_FragColor = vec4(gold * (0.6 + 0.6 * vGlow), a * a * 0.85);
      }`,
  });
  const points = new Points(geo, material);

  const coreUniforms = { uTime: uniforms.uTime, uShow: { value: 1 }, uTalk: uniforms.uTalk };
  const core = new Mesh(new IcosahedronGeometry(0.85, 4), new ShaderMaterial({
    uniforms: coreUniforms, transparent: true, depthWrite: false, blending: AdditiveBlending,
    vertexShader: /* glsl */`
      varying vec3 vN, vV;
      void main() {
        vec4 mv = modelViewMatrix * vec4(position, 1.0);
        vN = normalize(normalMatrix * normal); vV = normalize(-mv.xyz);
        gl_Position = projectionMatrix * mv;
      }`,
    fragmentShader: /* glsl */`
      uniform float uTime, uShow, uTalk;
      varying vec3 vN, vV;
      void main() {
        float rim = pow(1.0 - max(dot(vN, vV), 0.0), 2.2);
        float centre = pow(max(dot(vN, vV), 0.0), 3.0) * (0.25 + 0.2 * uTalk);
        float pulse = 0.85 + 0.15 * sin(uTime * 2.0);
        gl_FragColor = vec4(vec3(1.0, 0.72, 0.28) * (rim * 0.9 + centre) * pulse, (rim + centre) * uShow);
      }`,
  }));

  const orb = new Group();          // what you spin
  orb.add(points, core);
  const holder = new Group();       // where it sits on screen
  holder.add(orb);
  scene.add(holder);

  // ----- input -----
  const pointerNdc = new Vector2(0, 0), ray = new Raycaster(), plane = new Plane(new Vector3(0, 0, 1), 0), hit = new Vector3();
  let pointerInside = false, dragging = false, lastX = 0, lastY = 0, spinX = 0, spinY = 0, velX = 0, velY = 0, downAt = 0;
  const interactive = (t) => t.closest("a, button, input, textarea, label, select, .panel, .top, .rail");
  addEventListener("pointermove", (e) => {
    pointerNdc.set((e.clientX / innerWidth) * 2 - 1, -(e.clientY / innerHeight) * 2 + 1);
    pointerInside = e.pointerType !== "touch";
    if (dragging) {
      velY = (e.clientX - lastX) * 0.005; velX = (e.clientY - lastY) * 0.005;
      spinY += velY; spinX = MathUtils.clamp(spinX + velX, -1.1, 1.1);
      lastX = e.clientX; lastY = e.clientY;
    }
    requestRender();
  }, { passive: true });
  document.addEventListener("pointerleave", () => { pointerInside = false; });
  addEventListener("pointerdown", (e) => {
    if (interactive(e.target)) return;
    downAt = performance.now(); lastX = e.clientX; lastY = e.clientY;
    if (e.pointerType === "mouse" || e.pointerType === "pen") { dragging = true; document.body.style.cursor = "grabbing"; }
  });
  addEventListener("pointerup", (e) => {
    const wasClick = performance.now() - downAt < 250 && Math.abs(e.clientX - lastX) + Math.abs(e.clientY - lastY) < 6;
    dragging = false; document.body.style.cursor = "";
    if (downAt && wasClick && !interactive(e.target)) pulse();
    downAt = 0;
  });
  function pulse() {
    if (reduceMotion.matches) return;
    gsap.fromTo(uniforms.uBurst, { value: 0.9 }, { value: 0, duration: 1.4, ease: "expo.out", overwrite: true });
  }

  // ----- layout -----
  function layout() {
    const w = innerWidth, h = innerHeight;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    const narrow = w < 700;
    holder.position.set(narrow ? 0 : Math.min(2.2, 0.9 * camera.aspect), narrow ? 1.1 : 0, 0);
    holder.scale.setScalar(narrow ? 0.55 : 1);
    requestRender();
  }
  addEventListener("resize", layout);

  // ----- loop -----
  let last = performance.now(), running = false;
  const tmp = new Vector3();
  function frame(now) {
    const dt = Math.min((now - last) / 1000, 0.05);
    last = now;
    const moving = !reduceMotion.matches;
    if (moving) uniforms.uTime.value += dt;
    // ease towards the scroll shape (jump straight there when motion is reduced)
    state.stage = moving ? MathUtils.damp(state.stage, state.targetStage, 4, dt) : state.targetStage;
    uniforms.uStage.value = state.stage;
    coreUniforms.uShow.value = MathUtils.clamp(1 - state.stage * 1.6, 0, 1) + MathUtils.clamp((state.stage - 3.5) * 2, 0, 1);

    if (moving && !dragging) { velX *= 0.94; velY *= 0.94; spinY += velY + dt * 0.12; spinX = MathUtils.clamp(spinX + velX, -1.1, 1.1) * 0.995; }
    const tiltX = moving && pointerInside ? pointerNdc.y * -0.12 : 0, tiltY = moving && pointerInside ? pointerNdc.x * 0.18 : 0;
    orb.rotation.x = MathUtils.damp(orb.rotation.x, spinX + tiltX, 6, dt || 1);
    orb.rotation.y = MathUtils.damp(orb.rotation.y, spinY + tiltY, 6, dt || 1);
    // flat shapes face the camera, round ones keep spinning
    const flat = MathUtils.smoothstep(state.stage, 1.6, 2.4) * (1 - MathUtils.smoothstep(state.stage, 3.3, 3.9));
    holder.rotation.y = -orb.rotation.y * flat + (state.stage > 2.5 ? -0.25 * flat : 0);
    holder.rotation.x = -orb.rotation.x * flat;

    // pointer position inside the orb's own space
    if (moving && pointerInside) {
      ray.setFromCamera(pointerNdc, camera);
      if (ray.ray.intersectPlane(plane, hit)) { orb.worldToLocal(tmp.copy(hit)); uniforms.uPointer.value.copy(tmp); }
      uniforms.uPush.value = MathUtils.damp(uniforms.uPush.value, 1, 5, dt);
    } else {
      uniforms.uPush.value = MathUtils.damp(uniforms.uPush.value, 0, 5, dt);
    }
    renderer.render(scene, camera);
    if (!moving) stop();
  }
  function start() {
    if (running || document.hidden) return;
    running = true; last = performance.now();
    renderer.setAnimationLoop(frame);
  }
  function stop() { running = false; renderer.setAnimationLoop(null); }
  requestRender = () => start();
  document.addEventListener("visibilitychange", () => (document.hidden ? stop() : start()));
  reduceMotion.addEventListener("change", () => requestRender());
  layout();
  start();

  // ----- Ask demo makes the orb talk -----
  window.jarvisTalk = (on) => {
    if (reduceMotion.matches) return;
    gsap.to(uniforms.uTalk, { value: on ? 1 : 0, duration: on ? 0.3 : 0.8, ease: "power2.out", overwrite: true });
    requestRender();
  };
}

// ---------- Ask demo (set answers, no model on this page) ----------
const answers = [
  [/hear|voice|talk|speak|mic|listen/i, "Yes. In the real JARVIS your words go through Whisper on your PC, and I answer out loud with the Kokoro voice. Nothing is uploaded."],
  [/remember|memory|forget|recall|note(s)? (about|on) me/i, "I keep what I learn as notes in your Obsidian vault. You can open them, change them or delete them, and I pick up from them next time."],
  [/video|youtube|transcri|notes? from/i, "Paste a link and I download the audio, turn it into text and write tidy notes into Obsidian. The progress bar in the orb shows each step."],
  [/site|website|page|design/i, "Tell me what the business is and I start from a layout, pick colours and fonts, add motion, then check it at phone, tablet and desktop sizes."],
  [/local|cloud|private|privacy|offline|internet/i, "With Local only on, every model I use runs on your PC. Your voice, notes and files stay there."],
  [/^(hi|hello|hey)\b/i, "Hello. Ask me about my voice, my memory, video notes or websites."],
];
const fallback = "On this page I only have a few set answers. The real JARVIS would ask your own model in LM Studio. Try asking about voice, memory, videos or websites.";
const answerBox = document.getElementById("answer"), input = document.getElementById("askInput");
let typing = 0;
function ask(q) {
  q = q.trim();
  if (!q) return;
  const reply = (answers.find(([re]) => re.test(q)) || [null, fallback])[1];
  const run = ++typing;
  answerBox.replaceChildren(Object.assign(document.createElement("span"), { className: "who", textContent: "JARVIS" }));
  const text = document.createTextNode(""), caret = Object.assign(document.createElement("span"), { className: "caret" });
  answerBox.append(text, caret);
  const speak = document.getElementById("speak").checked && "speechSynthesis" in window;
  if (speak) { speechSynthesis.cancel(); speechSynthesis.speak(new SpeechSynthesisUtterance(reply)); }
  window.jarvisTalk?.(true);
  if (reduceMotion.matches) { text.data = reply; caret.remove(); window.jarvisTalk?.(false); return; }
  let i = 0;
  const step = () => {
    if (run !== typing) return;
    i = Math.min(reply.length, i + 2);
    text.data = reply.slice(0, i);
    if (i < reply.length) setTimeout(step, 22);
    else { caret.remove(); window.jarvisTalk?.(false); }
  };
  step();
}
document.getElementById("askForm").addEventListener("submit", (e) => { e.preventDefault(); ask(input.value); input.value = ""; });
document.querySelectorAll(".chips button").forEach((b) => b.addEventListener("click", () => ask(b.dataset.q)));
