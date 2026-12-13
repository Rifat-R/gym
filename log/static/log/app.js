// Small amount of plain JS on top of the server-rendered pages:
//  - outbox: a set is saved on the phone first and sent when there is signal
//  - the session's figures, the rest timer and the sheet that ends a session
//  - prefill and +/- buttons for the weight and reps boxes
//  - the exercise search box on a session page
//  - CSRF header for htmx, service worker registration
(function () {
  "use strict";

  const QUEUE = "gym-outbox";
  const REJECTED = "gym-rejected";
  const FINISHED = "gym-finished"; // when "Finish session" was last confirmed
  const PAGE_CACHE = "gym-pages-v1";
  const body = document.body;

  const read = (key) => {
    try { return JSON.parse(localStorage.getItem(key)) || []; } catch (e) { return []; }
  };
  const write = (key, value) => localStorage.setItem(key, JSON.stringify(value));
  const cookie = (name) => {
    const hit = document.cookie.split("; ").find((c) => c.startsWith(name + "="));
    return hit ? decodeURIComponent(hit.slice(name.length + 1)) : "";
  };
  const pad = (n) => String(n).padStart(2, "0");
  const dayOf = (ms) => {
    const d = new Date(ms);
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  };
  const localDay = () => dayOf(Date.now());
  // The day being logged: the one picked in the date box, otherwise the
  // phone's own date (a saved offline copy of the page may be from yesterday).
  const pageDay = () => (body.dataset.explicit ? body.dataset.day : localDay());
  const label = (it) => `${it.weight ? it.weight + "kg" : "BW"} × ${it.reps || "?"}`;

  function uuid() {
    if (crypto.randomUUID) return crypto.randomUUID();
    const b = crypto.getRandomValues(new Uint8Array(16));
    b[6] = (b[6] & 0x0f) | 0x40;
    b[8] = (b[8] & 0x3f) | 0x80;
    const h = Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
    return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
  }

  // ---- outbox -------------------------------------------------------------

  let state = "idle"; // idle | offline | login | error
  let busy = false;
  const LAND_MS = 240; // --m-slide, the time a logged set takes to land
  let landing = null; // the set just logged: { id, at }
  const SENDING_GRACE = 1500;
  let graceTimer = null;

  function renderPending() {
    const queue = read(QUEUE);
    const day = pageDay();
    document.querySelectorAll("ul.pending").forEach((ul) => {
      ul.textContent = "";
      queue.filter((it) => it.exercise === ul.dataset.exercise && it.date === day).forEach((it) => {
        const li = document.createElement("li");
        li.append(label(it) + (it.note ? " " + it.note : ""));
        const small = document.createElement("small");
        small.textContent = "not sent yet";
        const undo = document.createElement("button");
        undo.type = "button";
        undo.className = "link";
        undo.textContent = "×";
        undo.setAttribute("aria-label", "Remove this unsent set");
        undo.addEventListener("click", () => {
          write(QUEUE, read(QUEUE).filter((x) => x.id !== it.id));
          renderPending();
        });
        li.append(small, undo);
        ul.append(li);
      });
      if (ul.children.length) ul.closest("details").open = true;
    });
    updateCards();
    renderStatus();
  }

  // ---- card summaries ---------------------------------------------------------

  const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
  const short = (w, r) => `${w || "BW"}×${r || "?"}`;

  const totals = { exercises: 0, sets: 0 };
  let settled = false; // the page has shown what it loaded with; changes after that are the user's

  // Play a one-off CSS animation on an element, from the start each time.
  function play(el, name) {
    if (!settled) return;
    el.classList.remove(name);
    void el.offsetWidth;
    el.classList.add(name);
    el.addEventListener("animationend", () => el.classList.remove(name), { once: true });
  }
  // Write a figure, and let it tick over if that changed it.
  function show(el, text) {
    if (el.textContent === text) return;
    el.textContent = text;
    play(el, "tick");
  }

  // The closed card says what was done today; the page head adds it all up.
  function updateCards() {
    const day = pageDay();
    const queue = read(QUEUE);
    let exercises = 0;
    let sets = 0;
    document.querySelectorAll("details.card[data-exercise]").forEach((card) => {
      const id = card.dataset.exercise;
      const done = Array.from(card.querySelectorAll(".today li[data-w]"), (li) => short(li.dataset.w, li.dataset.r))
        .concat(queue.filter((it) => it.exercise === id && it.date === day).map((it) => short(it.weight, it.reps)));
      const badge = card.querySelector(".badge");
      const last = card.querySelector(".last");
      const setno = card.querySelector("[data-setno]");
      card.classList.toggle("done", done.length > 0);
      const counted = plural(done.length, "set");
      if (done.length && badge.hidden) badge.textContent = ""; // so a first set ticks in too
      badge.hidden = !done.length;
      if (done.length) show(badge, counted);
      last.textContent = done.length ? "Today " + done.join(" · ") : last.dataset.last;
      if (setno) setno.textContent = String(done.length + 1);
      if (done.length) { exercises += 1; sets += done.length; }
    });
    totals.exercises = exercises;
    totals.sets = sets;
    const shown = document.getElementById("session-sets");
    if (shown) {
      show(shown, String(sets));
      show(document.getElementById("session-exercises"), String(exercises));
    }
    updateRest();
  }

  // ---- rest timer -------------------------------------------------------------

  const dock = document.getElementById("rest");
  const restTime = document.getElementById("rest-time");
  const restLast = document.getElementById("rest-last");
  let lastSet = 0; // when the last set of today was logged; 0 hides the timer

  // When each set on this page was logged: the saved ones and the unsent ones.
  function setTimes(everyRoutine) {
    const day = pageDay();
    const here = (it) => everyRoutine || document.querySelector(`details.card[data-exercise="${it.exercise}"]`);
    return Array.from(document.querySelectorAll(".today li[data-at]"), (li) => Number(li.dataset.at))
      .concat(read(QUEUE).filter((it) => it.at && it.date === day && here(it)).map((it) => it.at));
  }

  // Rest counts from the last set of today, whichever routine it was in, and
  // stops when the session is finished. A day logged afterwards has no rest.
  function updateRest() {
    if (!dock) return;
    const today = localDay();
    const before = lastSet;
    lastSet = 0;
    if (pageDay() === today) {
      const times = setTimes(true).concat(Number(body.dataset.lastAt) || 0).filter((at) => dayOf(at) === today);
      const last = Math.max(0, ...times);
      if (last > (Number(localStorage.getItem(FINISHED)) || 0)) lastSet = last;
    }
    if (settled && lastSet > before) {
      dock.classList.add("fresh");
      setTimeout(() => dock.classList.remove("fresh"), 1500);
    }
    renderRest();
  }

  const setText = (el, text) => { if (el.textContent !== text) el.textContent = text; };

  function renderRest() {
    if (!dock) return;
    const arriving = dock.hidden && lastSet;
    dock.hidden = !lastSet;
    if (!lastSet) return;
    if (arriving) play(dock, "arriving");
    const s = Math.max(0, Math.floor((Date.now() - lastSet) / 1000));
    const hours = Math.floor(s / 3600);
    setText(restTime, (hours ? `${hours}:${pad(Math.floor(s / 60) % 60)}` : String(Math.floor(s / 60))) + ":" + pad(s % 60));
    setText(restLast, new Date(lastSet).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }));
  }
  if (dock) setInterval(renderRest, 250);

  // ---- finishing ---------------------------------------------------------------

  // "Finish session" asks first, showing what the session came to. With
  // nothing logged there is nothing to lose, so it just leaves.
  const finish = document.getElementById("finish");
  const sheet = document.getElementById("finish-sheet");
  if (finish && sheet) {
    const figure = (name) => sheet.querySelector(`[data-finish="${name}"]`);
    const finished = () => localStorage.setItem(FINISHED, String(Date.now()));
    finish.addEventListener("click", (event) => {
      if (!totals.sets || !sheet.showModal) { finished(); return; }
      event.preventDefault();
      figure("exercises").textContent = String(totals.exercises);
      figure("sets").textContent = String(totals.sets);
      // First set to last. A day typed in afterwards has no such time.
      const times = pageDay() === localDay() ? setTimes(false) : [];
      const minutes = Math.round((Math.max(...times) - Math.min(...times)) / 60000);
      figure("time").parentElement.hidden = times.length < 2;
      figure("time").textContent = minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${pad(minutes % 60)} min`;
      sheet.showModal();
    });
    document.getElementById("finish-confirm").addEventListener("click", finished);
    // A tap on the dimmed page behind the sheet keeps going.
    sheet.addEventListener("click", (event) => {
      const box = sheet.getBoundingClientRect();
      const inside = event.clientX >= box.left && event.clientX <= box.right && event.clientY >= box.top && event.clientY <= box.bottom;
      if (event.target === sheet && !inside) sheet.close();
    });
  }

  function renderStatus() {
    const box = document.getElementById("sync");
    if (!box) return;
    let queue = read(QUEUE);
    const rejected = read(REJECTED);
    // A set on its way says nothing unless the sending drags on: a notice
    // that comes and goes with every set only shoves the page down and back.
    if (state === "idle" && queue.every((it) => it.at && Date.now() - it.at < SENDING_GRACE)) {
      if (queue.length) { clearTimeout(graceTimer); graceTimer = setTimeout(renderStatus, SENDING_GRACE); }
      queue = [];
    }
    box.textContent = "";
    box.hidden = !queue.length && !rejected.length;
    box.className = "banner warn";
    if (queue.length) {
      const n = queue.length;
      const what = `${n} set${n === 1 ? "" : "s"} saved on this phone`;
      const p = document.createElement("div");
      if (state === "login") {
        p.append(`${what}. `);
        const a = document.createElement("a");
        a.href = "/login/?next=" + encodeURIComponent(location.pathname + location.search);
        a.textContent = "Log in to send them";
        p.append(a, ".");
      } else if (state === "error") {
        p.textContent = `${what}. The server had a problem; trying again shortly.`;
      } else if (state === "offline") {
        p.textContent = `${what}, waiting for signal.`;
      } else {
        p.textContent = `${what}, sending…`;
      }
      box.append(p);
    }
    if (rejected.length) {
      const p = document.createElement("div");
      const why = (r) => String(r.reason || "refused").replace(/[.\s]+$/, "").toLowerCase();
      p.textContent = "Not saved: " + rejected.map((r) => `${label(r)} (${why(r)})`).join(", ") + ".";
      const ok = document.createElement("button");
      ok.type = "button";
      ok.textContent = "Dismiss";
      ok.addEventListener("click", () => { write(REJECTED, []); renderStatus(); });
      p.append(ok);
      box.append(p);
    }
  }

  function showSaved(item, html) {
    const box = document.getElementById("today-" + item.exercise);
    if (!box || box.dataset.date !== item.date) return;
    box.innerHTML = html;
    if (window.htmx) window.htmx.process(box);
    // With signal the answer is back before the chip has finished landing:
    // the saved chip takes over the same motion where the unsent one left it.
    const gone = landing && landing.id === item.id ? performance.now() - landing.at : LAND_MS;
    const saved = box.querySelector("li:last-child");
    if (saved && gone < LAND_MS) {
      saved.style.animationDelay = `-${Math.round(gone)}ms`;
      play(saved, "landed");
    }
    updateCards();
  }

  // Keep the offline copy of this page in step with what the server now has,
  // so a reload without signal still shows the sets that were sent.
  let refreshTimer = null;
  function refreshSavedCopy() {
    if (!window.caches || !navigator.serviceWorker || !navigator.serviceWorker.controller) return;
    clearTimeout(refreshTimer);
    refreshTimer = setTimeout(async () => {
      try {
        const response = await fetch(location.href, { credentials: "same-origin" });
        if (response.ok && !response.redirected) {
          (await caches.open(PAGE_CACHE)).put(location.href, response);
        }
      } catch (err) { /* no signal: the old copy stays */ }
    }, 1000);
  }

  async function send(item) {
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), 15000);
    try {
      return await fetch("/sets/", {
        method: "POST",
        credentials: "same-origin",
        redirect: "manual",
        signal: ctl.signal,
        headers: { "X-CSRFToken": cookie("csrftoken") },
        body: new URLSearchParams({
          client_id: item.id,
          exercise: item.exercise,
          date: item.date,
          at: item.at || "",
          weight: item.weight,
          reps: item.reps,
          note: item.note,
        }),
      });
    } finally {
      clearTimeout(timer);
    }
  }

  async function flush() {
    if (busy) return;
    busy = true;
    try {
      for (;;) {
        const item = read(QUEUE)[0];
        if (!item) { state = "idle"; break; }
        let response;
        try {
          response = await send(item);
        } catch (err) {
          state = "offline";
          break;
        }
        // Bounced to the login page, or the CSRF cookie is gone.
        if (response.type === "opaqueredirect" || response.status === 401 || response.status === 403) {
          state = "login";
          break;
        }
        if (response.status >= 500) { state = "error"; break; }
        write(QUEUE, read(QUEUE).filter((x) => x.id !== item.id));
        if (response.ok) {
          showSaved(item, await response.text());
          refreshSavedCopy();
        } else {
          // The server understood and refused (bad number, deleted exercise).
          // Retrying will not help, so tell the user instead of looping.
          const reason = (await response.text()).slice(0, 80) || "refused";
          write(REJECTED, read(REJECTED).concat([{ ...item, reason }]));
        }
        state = "idle";
        renderPending();
      }
    } finally {
      busy = false;
      renderPending();
    }
  }

  // ---- weight / reps boxes --------------------------------------------------

  function countLogged(exercise) {
    const box = document.getElementById("today-" + exercise);
    const saved = box ? box.querySelectorAll("li[data-w]").length : 0;
    const waiting = read(QUEUE).filter((it) => it.exercise === exercise && it.date === pageDay()).length;
    return saved + waiting;
  }

  // Set n of today starts from set n of last time.
  function prefill(form, justAdded) {
    const last = JSON.parse(form.dataset.last || "[]");
    const match = last[countLogged(form.dataset.exercise)];
    if (match) {
      form.elements.weight.value = match[0];
      form.elements.reps.value = match[1];
      return;
    }
    if (justAdded) return; // keep what was just typed
    const box = document.getElementById("today-" + form.dataset.exercise);
    const done = box ? box.querySelectorAll("li[data-w]") : [];
    const from = done.length
      ? [done[done.length - 1].dataset.w, done[done.length - 1].dataset.r]
      : last[last.length - 1];
    if (from) {
      form.elements.weight.value = from[0];
      form.elements.reps.value = from[1];
    }
  }

  const number = (text) => parseFloat(String(text).replace(",", "."));
  const isNumberOrEmpty = (text) => /^\d*([.,]\d+)?$/.test(text.trim());

  document.addEventListener("click", (event) => {
    const button = event.target.closest("button.step");
    if (!button) return;
    const form = button.closest("form");
    const input = form.elements[button.dataset.field];
    const dir = Number(button.dataset.dir);
    const value = number(input.value) || 0;
    if (button.dataset.field === "reps") {
      input.value = String(Math.max(0, value + dir));
      return;
    }
    // Step through the weights this exercise has actually used; machines
    // rarely move in tidy 2.5kg steps.
    const ladder = JSON.parse(form.dataset.ladder || "[]").map(Number);
    let next = dir > 0
      ? ladder.find((w) => w > value + 1e-9)
      : ladder.slice().reverse().find((w) => w < value - 1e-9);
    if (next === undefined) next = Math.max(0, value + dir * 2.5);
    input.value = String(Math.round(next * 100) / 100);
  });

  document.addEventListener("submit", (event) => {
    const form = event.target.closest("form.add-set");
    if (!form) return;
    event.preventDefault();
    const weight = form.elements.weight;
    const reps = form.elements.reps;
    const empty = !weight.value.trim() && !reps.value.trim();
    weight.classList.toggle("bad", !isNumberOrEmpty(weight.value));
    reps.classList.toggle("bad", !isNumberOrEmpty(reps.value) || empty);
    const wrong = form.querySelector(".bad");
    [weight, reps].forEach((box) => box.setAttribute("aria-invalid", String(box.classList.contains("bad"))));
    const error = form.querySelector(".set-error");
    error.textContent = empty ? "Enter the reps, or a weight." : wrong ? "Weight and reps must be numbers, like 42.5 and 8." : "";
    error.hidden = !wrong;
    if (wrong) { wrong.focus(); return; }
    landing = { id: uuid(), at: performance.now() };
    write(QUEUE, read(QUEUE).concat([{
      id: landing.id,
      exercise: form.dataset.exercise,
      date: pageDay(),
      at: Date.now(),
      weight: weight.value.trim().replace(",", "."),
      reps: reps.value.trim().replace(",", "."),
      note: form.elements.note.value.trim(),
    }]));
    form.elements.note.value = "";
    form.querySelector("details.note").open = false; // a note is for one set
    state = navigator.onLine === false ? "offline" : "idle";
    renderPending();
    const logged = form.parentElement.querySelector(".pending li:last-child");
    if (logged) play(logged, "landed");
    prefill(form, true);
    flush();
  });

  // Typing in a box that was refused clears the complaint.
  document.addEventListener("input", (event) => {
    const form = event.target.closest && event.target.closest("form.add-set");
    if (!form || !event.target.classList.contains("bad")) return;
    event.target.classList.remove("bad");
    event.target.removeAttribute("aria-invalid");
    if (!form.querySelector(".bad")) form.querySelector(".set-error").hidden = true;
  });

  // ---- page start -------------------------------------------------------------

  document.addEventListener("htmx:configRequest", (event) => {
    event.detail.headers["X-CSRFToken"] = cookie("csrftoken");
  });
  document.addEventListener("htmx:afterRequest", (event) => {
    if (event.detail.successful && event.detail.requestConfig.verb !== "get") refreshSavedCopy();
  });
  document.addEventListener("htmx:afterSettle", (event) => {
    updateCards();
    markPicked();
    // The day may open below the calendar, out of sight; "nearest" scrolls
    // only when it is not already in view.
    const target = event.detail.target;
    if (target && target.id === "day") {
      const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
      target.scrollIntoView({ block: "nearest", behavior: reduced ? "auto" : "smooth" });
    }
  });
  document.addEventListener("htmx:sendError", (event) => {
    const target = event.detail.target;
    if (!target || target.id !== "day") return;
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = "No connection. The day will show here when there is signal.";
    target.replaceChildren(p);
    markPicked();
  });

  // ---- month grid -------------------------------------------------------------

  // The calendar marks the day that is open; after every swap, since a month
  // arrow can bring that day's month back.
  function markPicked() {
    const open = document.querySelector("#day [data-day]");
    const day = open ? open.dataset.day : "";
    document.querySelectorAll(".cell[data-date]").forEach((cell) => {
      const picked = cell.dataset.date === day;
      cell.classList.toggle("picked", picked);
      if (picked) cell.setAttribute("aria-current", "true");
      else cell.removeAttribute("aria-current");
    });
  }
  markPicked();

  // ---- opening and closing an exercise card -------------------------------------

  // A details element opens in one step, so the drawer motion is done here:
  // the card grows open or folds shut, the card it replaces folds shut at the
  // same time, and the page scrolls along with them when the card would
  // otherwise end up under the header or low on the screen. Heights and
  // scroll are set together each frame, then handed back to CSS. Under
  // reduced motion a card opens in one step, as the browser does it.
  const DRAWER_MS = 280;
  const drawerEase = (t) => 1 - Math.pow(1 - t, 4); // ease-out, no overshoot
  const moving = new WeakSet(); // cards opened here: their toggle needs no scroll of its own
  let settleDrawer = null; // jumps the motion that is running to its end
  const outOfView = (top) => top < 64 || top > window.innerHeight * 0.6;

  document.addEventListener("click", (event) => {
    const summary = event.target.closest("details.card > summary");
    if (!summary || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    event.preventDefault();
    if (settleDrawer) settleDrawer(); // a second tap mid-way starts from where the first one ends
    const card = summary.parentElement;
    const height = (el) => el.getBoundingClientRect().height;
    const folded = (el) => {
      const style = getComputedStyle(el);
      return height(el.querySelector("summary")) + parseFloat(style.borderTopWidth) + parseFloat(style.borderBottomWidth);
    };
    const opening = !card.open;
    const name = opening ? card.getAttribute("name") : null;
    const other = name
      ? Array.from(document.querySelectorAll("details.card[open]")).find((d) => d.getAttribute("name") === name)
      : null;
    const heights = new Map(); // card -> [from, to]
    const scrollFrom = window.scrollY;
    let scrollBy = 0;
    if (opening) {
      const top = card.getBoundingClientRect().top;
      const shut = height(card);
      // Without its name the card can open while the other one is still folding.
      if (name) card.removeAttribute("name");
      card.open = true;
      heights.set(card, [shut, height(card)]);
      let shrink = 0;
      let above = 0;
      if (other) {
        heights.set(other, [height(other), folded(other)]);
        shrink = height(other) - folded(other);
        if (other.compareDocumentPosition(card) & Node.DOCUMENT_POSITION_FOLLOWING) above = shrink;
      }
      const landed = top - above; // where the card ends up if the page stays put
      if (outOfView(landed)) {
        const margin = parseFloat(getComputedStyle(card).scrollMarginTop) || 0;
        const most = document.documentElement.scrollHeight - shrink - window.innerHeight;
        scrollBy = Math.max(0, Math.min(scrollFrom + landed - margin, most)) - scrollFrom;
      }
    } else {
      heights.set(card, [height(card), folded(card)]);
    }

    const closing = opening ? (other ? [other] : []) : [card];
    closing.forEach((el) => el.classList.add("closing"));
    if (opening) moving.add(card);
    const root = document.documentElement;
    root.style.overflowAnchor = "none"; // the scroll below is the only one
    for (const [el, [from]] of heights) {
      el.style.height = `${from}px`;
      el.style.overflow = "clip";
    }

    let done = false;
    const settle = () => {
      if (done) return;
      done = true;
      settleDrawer = null;
      for (const el of heights.keys()) {
        el.style.height = "";
        el.style.overflow = "";
      }
      closing.forEach((el) => { el.open = false; el.classList.remove("closing"); });
      if (name) card.setAttribute("name", name);
      root.style.overflowAnchor = "";
      if (scrollBy) window.scrollTo(0, scrollFrom + scrollBy);
      moving.delete(card);
    };
    settleDrawer = settle;
    const start = performance.now();
    const frame = (now) => {
      if (done) return;
      const t = Math.min(1, Math.max(0, (now - start) / DRAWER_MS));
      const e = drawerEase(t);
      for (const [el, [from, to]] of heights) el.style.height = `${from + (to - from) * e}px`;
      if (scrollBy) window.scrollTo(0, scrollFrom + scrollBy * e);
      if (t < 1) requestAnimationFrame(frame);
      else settle();
    };
    requestAnimationFrame(frame);
  });

  // ---- picking an exercise ------------------------------------------------------

  const find = document.getElementById("find");
  if (find) {
    const box = find.elements.name;
    const add = document.getElementById("add-exercise");
    const addNew = document.getElementById("add-new"); // the button and the note box above it
    const noteWrap = document.getElementById("new-note-wrap");
    const status = document.getElementById("find-status");
    const cards = Array.from(document.querySelectorAll("details.card[data-name]"));
    const say = (text) => { status.textContent = text; status.hidden = !text; };

    const apply = () => {
      const typed = box.value.trim().replace(/\s+/g, " ");
      const words = typed.toLowerCase().split(" ").filter(Boolean);
      let shown = 0;
      let exact = false;
      cards.forEach((card) => {
        const hit = words.every((w) => card.dataset.name.includes(w));
        card.hidden = !hit;
        if (hit) shown += 1;
        if (card.dataset.name === typed.toLowerCase()) exact = true;
      });
      addNew.hidden = !typed || exact;
      // The note box only shows when nothing matches, so that searching the
      // list is not pushed down by it. Otherwise the note is added afterwards.
      noteWrap.hidden = shown > 0;
      noteWrap.querySelector("input").disabled = shown > 0;
      add.querySelector("span").textContent = typed.charAt(0).toUpperCase() + typed.slice(1);
      say(typed && !shown ? "Nothing in this day matches yet." : "");
      return shown;
    };
    box.addEventListener("input", apply);
    box.addEventListener("search", apply); // the clear button of a search box

    // Enter in the box picks: one match opens it, no match adds what was typed.
    // Adding next to partial matches takes a tap on the button, so a slip of
    // the thumb never makes a new exercise.
    box.addEventListener("keydown", (event) => {
      if (event.key !== "Enter") return;
      event.preventDefault();
      const visible = cards.filter((card) => !card.hidden);
      apply();
      if (!box.value.trim()) return;
      if (visible.length === 1) {
        visible[0].open = true;
        box.blur();
      } else if (!visible.length) {
        find.requestSubmit();
      } else {
        box.blur(); // several matches: put the keyboard away so they can be seen
      }
    });

    find.addEventListener("submit", async (event) => {
      event.preventDefault();
      apply();
      if (addNew.hidden) return;
      add.disabled = true;
      try {
        const response = await fetch(find.action, { method: "POST", body: new FormData(find), credentials: "same-origin" });
        if (!response.ok) throw new Error(String(response.status));
        location.assign(response.url);
      } catch (err) {
        add.disabled = false;
        say("Could not add it: a new exercise needs a connection. Try again when you have signal.");
      }
    });

    // A card opened in one step (by search, or under reduced motion): keep it
    // in view, since the one that was open above it has just closed. A tapped
    // card scrolls with its own motion, above.
    cards.forEach((card) => {
      card.addEventListener("toggle", () => {
        if (!card.open || moving.has(card)) return;
        if (outOfView(card.getBoundingClientRect().top)) {
          card.scrollIntoView({ block: "start", behavior: "auto" });
        }
      });
    });
    const opened = cards.find((card) => card.open);
    if (/[?&]open=/.test(location.search)) {
      if (opened) opened.scrollIntoView({ block: "start" });
      // "open" has done its job. Left in the address it would reopen this
      // card on every reload, even after moving on to another exercise.
      const url = new URL(location.href);
      url.searchParams.delete("open");
      history.replaceState(null, "", url.pathname + url.search);
    }
  }

  // Save the session pages while there is signal (at home, at the door), so
  // they open in the gym even if they have never been visited on this phone.
  // The service worker does the fetching, so leaving this page does not stop it.
  function warm() {
    const urls = Array.from(document.querySelectorAll("a[data-warm]"), (a) => a.href);
    if (!urls.length || !navigator.serviceWorker) return;
    if (navigator.onLine === false || (navigator.connection && navigator.connection.saveData)) return;
    navigator.serviceWorker.ready.then((registration) => {
      if (registration.active) registration.active.postMessage({ warm: urls });
    });
  }
  setTimeout(warm, 500);

  // A saved copy shown offline may have been rendered on an earlier day.
  if (body.dataset.day && !body.dataset.explicit && body.dataset.day !== localDay()) {
    document.querySelectorAll(".today").forEach((box) => {
      box.textContent = "";
      box.dataset.date = localDay();
    });
    const stale = document.getElementById("stale");
    stale.hidden = false;
    stale.className = "banner warn";
    stale.textContent = `This copy of the page was saved on ${body.dataset.day}. "Last time" may be out of date until you have signal.`;
    const shownDay = document.getElementById("session-day");
    if (shownDay) {
      const now = new Date();
      const days = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
      const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
      shownDay.textContent = `${days[now.getDay()]} ${now.getDate()} ${months[now.getMonth()]}`;
      const dayLabel = document.getElementById("session-day-label"); // not in a copy saved by an older version
      if (dayLabel) dayLabel.textContent = "Today";
    }
  }

  renderPending();
  settled = true;
  document.querySelectorAll("form.add-set").forEach((form) => prefill(form, false));
  flush();
  window.addEventListener("online", flush);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) flush(); });
  setInterval(flush, 30000);

  const logout = document.getElementById("logout");
  if (logout) {
    logout.addEventListener("submit", () => {
      if (window.caches) caches.delete(PAGE_CACHE);
    });
  }

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }
})();
