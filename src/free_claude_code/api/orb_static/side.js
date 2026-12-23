"use strict";
// The Orb's side panel: the chat, what JARVIS does and thinks, and whether he is done or needs the owner, in a narrow
// window that stays on top of the others (docs/superpowers/specs/2026-12-23-side-panel-design.md). It is the browser's
// own "Document Picture-in-Picture" window: the Orb's page opens and fills it, so it lives as long as the Orb is open.
(() => {
  const { el, setText, clock, followEnd, createWork, createLines, wireStop, createJobs, askCard } = window.FCCChat;
  const WORDS = {
    ready: "Ready", working: "Working", jobs: "Still working", done: "Done", asks: "He asks you something", needs: "He needs you",
    unfinished: "Not finished", stopped: "Stopped", problem: "Something went wrong", gone: "FCC is not answering",
  };
  const CALLS = new Set(["done", "asks", "needs", "unfinished", "problem", "gone"]);   // worth looking up for
  const QUIET = 30 * 60;   // seconds without news from a job: it died with its program
  const EMPTY = "Nothing yet. Tell JARVIS below what to do.";

  const timeOfDay = (at) => new Date(at * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });

  // The top line: one word for how it stands, the time, and what he needs from the owner.
  function headline(live, tasks, pending, now) {
    // Jobs this message began (research, a download) go on after the answer. His studies on his own are not among them.
    const his = live.started ? tasks.filter((t) => t.started >= live.started - 2 && t.started <= (live.ended || now) + 5) : [];
    const job = (status) => his.find((t) => t.status === status && now - t.updated < QUIET);
    const until = Math.max(live.ended || 0, ...his.map((t) => t.updated));
    const spent = live.ended ? `took ${clock(until - live.started)} · at ${timeOfDay(until)}` : "";
    const line = (state, small = spent, ask = live.asks) => ({ state, word: WORDS[state], small, ask });
    const running = live.state === "working"
      ? [clock(now - live.started), live.count ? `step ${live.count}` : "", live.now].filter(Boolean).join(" · ") : spent;
    if (pending.length) return line("needs", running, "");   // its card, with the buttons, is right below
    if (live.state === "working") return line("working", running, "");
    if (live.state === "unfinished") return line("unfinished", spent, "He ran out of steps or time. Say “go on” and he carries on.");
    if (live.state !== "done") return line(live.state);
    const waits = job("waiting"), runs = job("running"), failed = his.find((t) => t.status === "failed");
    if (waits) return line("needs", spent, `${waits.title}: ${waits.detail || "he is waiting for you."}`);
    if (runs) return line("jobs", clock(now - live.started), runs.title + (runs.overall == null ? "" : ` · ${Math.round(runs.overall)}%`));
    if (failed) return line("problem", spent, `${failed.title}: ${failed.detail || "it did not work."}`);
    return line("done", spent, "");
  }

  // store: what the page remembers. button: the Orb's own "Side panel" button. send, stop, decide: what the owner does
  // here. busy: his last message is not answered yet. beat: asks the server for news (once a second). tell: a line in
  // the Orb itself.
  function createSidePanel({ store, button, send, stop, decide, busy, beat, tell }) {
    const pip = window.documentPictureInPicture;
    // The look is fetched beforehand: the window never comes up bare, also when FCC is busy.
    const from = document.querySelector('link[href*="chat.css"]').href;
    const getLook = () => Promise.all([from, from.replace("chat.css", "side.css")].map((url) => fetch(url).then((r) => r.text())));
    let look = getLook(); look.catch(() => {});
    // The same size is asked for each time: then the browser puts it back where the owner had it, as he had it.
    const size = store.get("sideSize", null) || { width: 340, height: Math.round(Math.min(760, screen.availHeight * 0.8)) };
    let win = null, parts = null, opening = false, leaving = false, closedAt = 0, state = "";
    let live = { state: "ready", started: null, ended: null, now: "", asks: "", count: 0, steps: [] };
    let tasks = [], pending = [], now = 0, lines = [], lost = false;
    const jobs = new Map();   // since his last message: one that is over still counts when its card is gone
    const goesOn = (t) => t.status === "running" || t.status === "waiting";

    function build(doc) {
      doc.documentElement.lang = "en"; doc.title = document.title;   // JARVIS knows his window by this name
      look = look.catch(getLook);
      look.then((css) => { doc.head.append(el("style", null, css.join("\n"))); parts.toEnd(); }).catch(() => {});
      const head = el("header"), word = el("b"), time = el("span"), stopBtn = el("button"), ask = el("div");
      word.id = "sideWord"; time.id = "sideTime"; stopBtn.id = "sideStop"; ask.id = "sideAsk";
      word.setAttribute("role", "status"); ask.setAttribute("role", "status"); stopBtn.type = "button";
      head.append(word, time, stopBtn);
      const cards = el("div"), asked = el("div"), running = el("div"); cards.id = "sideJobs"; cards.append(asked, running);
      const log = el("div"), work = createWork(); log.id = "sideLog"; log.append(work.box);
      const form = el("form"), box = el("textarea"), go = el("button", null, "Send"), note = el("div");
      box.id = "sideText"; box.maxLength = 20000; box.placeholder = "Tell JARVIS what to do next...";
      box.setAttribute("aria-label", "Tell JARVIS what to do"); note.id = "sideNote"; note.setAttribute("role", "status");
      form.append(box, go);
      const foot = el("footer"), orb = el("button", null, "Open the Orb"); orb.type = "button";
      foot.append(orb, el("small", null, "Minimise the Orb, don't close it."));
      doc.body.append(head, ask, cards, log, form, note, foot);

      box.onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); } };
      form.onsubmit = (e) => {
        e.preventDefault();
        const text = box.value.trim();
        if (!text) return;
        if (busy()) { say("He is still busy. Your text is kept: press Send when he is done, or press Stop.", true); return; }
        box.value = ""; send(text);
      };
      orb.onclick = () => window.focus();
      parts = { doc, word, time, ask, asked, work, note, stopBtn, toEnd: followEnd(log), paintStop: wireStop(stopBtn, stop),
        paintJobs: createJobs(running), paintLines: createLines(log, work.box, EMPTY) };
      box.focus();
    }
    function colours() {   // the look he chose for the Orb
      const from = document.documentElement.style, to = parts.doc.documentElement.style;
      for (const name of ["--glow", "--bg1", "--bg2"]) to.setProperty(name, from.getPropertyValue(name));
    }
    let passing = false;   // the line below the box: gone when he is done (passing), or with the next message
    function say(text, onlyNow = false) { passing = onlyNow; if (parts) setText(parts.note, text); }

    function paintLines() { if (parts) { parts.paintLines(lines); parts.toEnd(); } }
    function paintAsks() { if (parts) parts.asked.replaceChildren(...pending.slice(0, 3).map((p) => askCard(p, decide))); }
    function paint() {
      if (!parts) return;
      const line = lost ? { state: "gone", word: WORDS.gone, small: "", ask: "This goes away by itself when FCC is back." }
        : headline(live, [...jobs.values()], pending, now);
      const body = parts.doc.body, works = live.state === "working";
      if (line.state !== state) {
        body.dataset.state = line.state;
        body.classList.toggle("new", !!state && CALLS.has(line.state));   // a short flash, not when it has just opened
        if (works || passing) say("");
        state = line.state;
      }
      setText(parts.word, line.word); setText(parts.time, line.small);
      setText(parts.ask, line.ask); parts.ask.hidden = !line.ask;
      parts.stopBtn.hidden = !works || lost; parts.paintStop(live);
      parts.paintJobs([...tasks.filter(goesOn), ...tasks.filter((t) => !goesOn(t))].slice(0, 3), now);
      parts.work.box.hidden = !works; parts.work.show(works ? live.steps : [], works ? live.now : "");
      parts.toEnd();
    }

    function paintButton() { button.setAttribute("aria-pressed", String(!!win)); }
    async function open() {   // why it did not, in the browser's words
      if (win || opening) return "";
      opening = true;
      let refused = "";
      try {
        const made = await pip.requestWindow({ ...size, disallowReturnToOpener: true });
        win = made; state = "";
        build(made.document); colours(); paintLines(); paintAsks(); paint();
        made.addEventListener("pagehide", closed);
        made.addEventListener("resize", () => { store.set("sideSize", { width: made.innerWidth, height: made.innerHeight }); if (parts) parts.toEnd(); });
        made.setInterval(beat, 1000);   // a window that is always in view is never slowed down
      } catch (err) { refused = err.message; }   // it opens one only after a key press or a click in the Orb
      opening = false; paintButton();
      return refused;
    }
    function closed() {
      win = parts = null; paintButton();
      // Closed with its X: he does not want it to come by itself. When the Orb itself goes away, that is not a no.
      if (!leaving) { store.set("sideOn", false); closedAt = Date.now(); }
    }
    for (const name of ["beforeunload", "pagehide"]) window.addEventListener(name, () => {
      leaving = true;
      if (Date.now() - closedAt < 1000) store.set("sideOn", true);   // they went together
    });
    button.hidden = !pip; paintButton();
    button.onclick = async () => {
      if (win) { win.close(); return; }
      store.set("sideOn", true);
      const refused = await open();
      if (refused) tell(`The browser did not open the side panel: ${refused}`);
    };

    return {
      isOpen: () => !!win,
      wake() { if (pip && store.get("sideOn", true)) open(); },   // call it straight from the key press or the click
      look() { if (parts) colours(); },
      say,
      chat(all) { lines = all; paintLines(); },
      asks(all) { pending = all; paintAsks(); paint(); },
      show(a) {
        if (a.live.started !== live.started) jobs.clear();
        for (const [id, t] of jobs) if (goesOn(t)) jobs.delete(id);   // no longer in the list: taken away
        for (const t of a.tasks) jobs.set(t.id, t);
        ({ live, tasks, now } = a); lost = false; paint();
      },
      lose() { lost = true; paint(); },
    };
  }
  window.FCCSidePanel = { createSidePanel, headline };
})();
