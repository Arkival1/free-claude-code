"use strict";
// What the Orb and its side panel both show (look: chat.css): the chat, the jobs with their bars, and JARVIS's steps
// and thoughts. What he says, thinks and finds goes in as text, never as HTML.
(() => {
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
  function setText(node, text) { if (node.textContent !== text) node.textContent = text; }
  const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
  const two = (n) => String(n).padStart(2, "0");
  function clock(secs) {   // 4:30, 1:04:30
    const s = Math.max(0, Math.round(secs)), h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60;
    return h ? `${h}:${two(m)}:${two(s % 60)}` : `${m}:${two(s % 60)}`;
  }
  function took(secs) { const s = Math.round(secs); return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`; }

  // The newest words stay in view, unless the owner has scrolled up to read. Call what it returns after every change.
  function followEnd(box) {
    let atEnd = true;
    box.addEventListener("scroll", () => { atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 40; }, { passive: true });
    return () => { if (atEnd) box.scrollTop = box.scrollHeight; };
  }

  // ---------- his steps: the thought, then what he did ----------
  // Changed in place: a thought the owner opened stays open, a text he marked stays marked.
  const LONG = 150;
  function thoughtLine() {
    const node = el("div", "thought");
    const turn = () => { if (node.classList.contains("long")) node.setAttribute("aria-expanded", node.classList.toggle("open")); };
    node.onclick = () => { if (node.ownerDocument.defaultView.getSelection().isCollapsed) turn(); };
    node.onkeydown = (e) => { if (e.key === "Enter") turn(); };
    return node;
  }
  function didLine(d) {
    const node = el("div", "did " + (d.ok === null ? "now" : d.ok ? "ok" : "no"), d.what);
    if (d.why) node.append(el("small", null, d.why));
    return node;
  }
  function createWork() {
    const box = el("div", "work"), doing = el("div", "doing"), rows = [];
    box.append(doing);
    function fill(row, step, isLast) {
      const long = !isLast && step.thought.length > LONG;   // the thought he is in is shown whole
      if (row.at !== step.at) { row.at = step.at; row.thought.classList.remove("open"); }
      setText(row.thought, step.thought); row.thought.hidden = !step.thought;
      row.thought.classList.toggle("long", long);
      row.thought.title = long ? "Click to read all of it" : "";
      if (long) { row.thought.tabIndex = 0; row.thought.setAttribute("role", "button"); }
      setText(row.said, step.said); row.said.hidden = !step.said;
      step.did.forEach((d, i) => {
        const key = JSON.stringify(d), old = row.did[i];
        if (old && old.key === key) return;
        const node = didLine(d);
        if (old) old.node.replaceWith(node); else row.box.append(node);
        row.did[i] = { key, node };
      });
      for (const old of row.did.splice(step.did.length)) old.node.remove();
    }
    function show(steps, now = "") {   // now: what he is at, while he works
      steps.forEach((step, i) => {
        if (!rows[i]) {
          const row = { box: el("div", "step"), thought: thoughtLine(), said: el("div", "said"), did: [] };
          row.box.append(row.thought, row.said);
          box.insertBefore(row.box, doing); rows[i] = row;
        }
        fill(rows[i], step, !!now && i === steps.length - 1);
      });
      for (const old of rows.splice(steps.length)) old.box.remove();
      const last = steps.length ? steps[steps.length - 1].did.at(-1) : null;
      setText(doing, now && !(last && last.ok === null) ? now + "..." : ""); doing.hidden = !doing.textContent;
    }
    return { box, show };
  }

  // ---------- the chat ----------
  function bubble(who, text, extra = {}) {
    const div = el("div", "msg " + who), steps = extra.steps || [];
    div.append(el("div", "text", text));
    for (const src of extra.pictures || []) {   // the owner's own screenshots JARVIS found in their Database
      if (!String(src).startsWith("data:image/")) continue;
      const img = el("img", "pic"); img.src = src; img.alt = "From your Database";
      img.onclick = () => img.classList.toggle("big"); div.append(img);
    }
    if (steps.length || extra.thinking) {
      const fold = el("details"), inside = el("div", null, steps.length ? null : extra.thinking);
      if (steps.length) { const work = createWork(); work.show(steps); inside.append(work.box); }
      fold.append(el("summary", null, steps.length ? `What he did and thought (${plural(steps.length, "step")})` : "Thought"), inside);
      div.append(fold);
    }
    if (!steps.length && extra.tools && extra.tools.length) div.append(el("div", "tools", "Used: " + extra.tools.join(", ")));
    if (extra.at) div.append(el("time", null, extra.at));
    return div;
  }
  // The lines of the chat, above `below`: only a line that changed is made again.
  function createLines(box, below, whenEmpty) {
    const shown = [];
    return (lines) => {
      const all = lines.length ? lines : [{ who: "note", text: whenEmpty }];
      all.forEach((line, i) => {
        const key = JSON.stringify(line), old = shown[i];
        if (old && old.key === key) return;
        const node = bubble(line.who, line.text, line);
        if (old) old.node.replaceWith(node); else box.insertBefore(node, below);
        shown[i] = { key, node };
      });
      for (const old of shown.splice(all.length)) old.node.remove();
    };
  }

  // ---------- Stop: it says "Stopping..." until that message is over ----------
  function wireStop(button, stop) {
    let pressed = null, started = null;
    const paint = () => { const on = pressed !== null && pressed === started; button.disabled = on; setText(button, on ? "Stopping..." : "Stop"); };
    button.onclick = () => { pressed = started; paint(); stop(); };
    return (live) => { started = live.state === "working" ? live.started : null; paint(); };
  }

  // ---------- jobs with their bars ----------
  const STATUS_WORD = { running: "working", waiting: "waiting for you", done: "done", failed: "failed", cancelled: "cancelled", stale: "stopped" };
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
    setText(c.pct, t.overall == null || t.status !== "running" ? STATUS_WORD[t.status] || t.status : `${Math.round(t.overall)}%`);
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
  // Cards are kept between polls and updated in place (keyed by task id), so the "working" bar's
  // animation and the percent bar's glide run smoothly instead of restarting every second.
  function createJobs(box) {
    const cards = new Map();
    return (tasks, now) => {
      const keep = new Set(tasks.map((t) => t.id));
      for (const [id, c] of cards) if (!keep.has(id)) { c.card.remove(); cards.delete(id); }
      let after = null;   // put cards in order by moving them, which does not restart animations
      for (const t of tasks) {
        let c = cards.get(t.id);
        if (!c) { c = makeCard(); cards.set(t.id, c); }
        fillCard(c, t, now);
        const want = after ? after.nextSibling : box.firstChild;
        if (c.card !== want) box.insertBefore(c.card, want);
        after = c.card;
      }
    };
  }

  // ---------- "JARVIS wants to use ...": only the owner's click lets him ----------
  function askCard(p, decide) {
    const card = el("div", "task ask"), row = el("div", "row");
    card.append(el("b", null, `JARVIS wants to use ${p.api}`), el("div", "detail", `Sends: ${p.sends}`), row);
    for (const [label, decision] of [["Allow once", "once"], ["Always allow", "always"], ["Don't", "no"]]) {
      const b = el("button", null, label); b.type = "button";
      b.onclick = () => decide(p.id, decision);
      row.append(b);
    }
    return card;
  }

  window.FCCChat = { el, setText, clock, followEnd, createWork, bubble, createLines, wireStop, createJobs, askCard };
})();
