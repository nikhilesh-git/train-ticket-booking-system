"use strict";
/* ============================================================ helpers */
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const fmt = (n, d = 0) => Number(n).toLocaleString("en-IN", { maximumFractionDigits: d, minimumFractionDigits: d });
async function api(path, opts) {
  const r = await fetch(path, opts);
  if (!r.ok) { let m = r.statusText; try { m = (await r.json()).detail || m; } catch (e) {} throw new Error(typeof m === "string" ? m : JSON.stringify(m)); }
  return r.json();
}
const post = (p, b) => api(p, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b || {}) });
function toast(m) { const t = $("#toast"); t.textContent = m; t.hidden = false; clearTimeout(toast.t); toast.t = setTimeout(() => t.hidden = true, 4000); }
const mmss = s => { s = Math.max(0, Math.round(s)); return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); };
const hm = m => m == null ? "" : Math.floor(m / 60) + "h " + String(m % 60).padStart(2, "0") + "m";
const BERTH = { LB: "Lower", MB: "Middle", UB: "Upper", SL: "Side lower", SU: "Side upper" };
const MODES = ["queue", "direct_hold", "naive"];
const MCOL = { queue: "#1f5fbf", direct_hold: "#d98a00", naive: "#c62f2f" };
const MNAME = { queue: "Virtual queue", direct_hold: "No queue, seat locked", naive: "No queue, no lock" };
const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;

/* ============================================================ tabs */
const TABS = ["book", "live", "race", "experiments", "explain"];
function show(tab) {
  if (!TABS.includes(tab)) tab = "book";
  $$(".tab").forEach(s => s.classList.toggle("on", s.id === tab));
  $$("#tabs a").forEach(a => a.classList.toggle("on", a.dataset.tab === tab));
  Live.leave();
  if (tab === "live") Live.enter();
  if (tab === "race") Race.enter();
  if (tab === "experiments") Exp.enter();
  if (tab === "explain") Explain.enter();
  window.scrollTo(0, 0);
}
addEventListener("hashchange", () => show(location.hash.slice(1)));

/* ============================================================ BOOK */
const Book = {
  cards: {},
  init() {
    const d = new Date(Date.now() + 86400000);
    $("#date").value = d.toISOString().slice(0, 10);
    this.auto($("#from"), $("#sugFrom"));
    this.auto($("#to"), $("#sugTo"));
    $("#searchForm").addEventListener("submit", e => { e.preventDefault(); this.search(); });
    $("#results").addEventListener("click", e => this.joinClick(e));
    $("#featured").addEventListener("click", e => { const b = e.target.closest("[data-feat]"); if (b) this.openSetup(this.cards[b.dataset.feat], "SL"); });
    document.addEventListener("click", e => { if (!e.target.closest(".fld")) $$(".suggest").forEach(s => s.innerHTML = ""); });
    this.loadFeatured();
    $("#sRank").addEventListener("input", () => this.estimate());
    $("#sCrowd").addEventListener("input", () => this.crowdChanged());
    $("#sGw").addEventListener("input", () => this.estimate());
    $("#sPay").addEventListener("input", () => this.estimate());
    $("#setup").addEventListener("close", () => { if ($("#setup").returnValue === "go") this.start(); });
    $("#demoStart").addEventListener("click", () => this.demo());
  },
  auto(input, box) {
    let t;
    input.addEventListener("input", () => {
      input.dataset.code = "";
      clearTimeout(t);
      t = setTimeout(async () => {
        if (input.value.trim().length < 2) { box.innerHTML = ""; return; }
        const r = await api("/api/stations?q=" + encodeURIComponent(input.value)).catch(() => []);
        box.innerHTML = r.map(s => `<div role="option" data-code="${esc(s.code)}" data-name="${esc(s.name)}">${esc(s.name)} <small>${esc(s.code)} · ${s.trains} trains</small></div>`).join("");
      }, 140);
    });
    box.addEventListener("click", e => {
      const d = e.target.closest("[data-code]"); if (!d) return;
      input.value = d.dataset.name; input.dataset.code = d.dataset.code; box.innerHTML = "";
    });
  },
  async resolve(input) {
    if (input.dataset.code) return input.dataset.code;
    const r = await api("/api/stations?q=" + encodeURIComponent(input.value));
    const hit = r.find(s => s.name.toUpperCase() === input.value.trim().toUpperCase()) || r[0];
    if (!hit) throw new Error("No station matches “" + input.value + "”");
    input.value = hit.name; input.dataset.code = hit.code;
    return hit.code;
  },
  async search() {
    const msg = $("#searchMsg"); msg.textContent = "Searching…";
    try {
      const [a, b] = [await this.resolve($("#from")), await this.resolve($("#to"))];
      this.frm = a; this.to = b;
      const r = await api(`/api/search?frm=${a}&to=${b}&date=${$("#date").value}`);
      r.trains.forEach(t => this.cards[t.number] = { ...t, frm: a, to: b });
      msg.textContent = r.trains.length ? `${r.trains.length} trains from ${$("#from").value} to ${$("#to").value}` : "No direct train between these stations. Try another pair, for example Nagpur to Pune Jn.";
      $("#results").innerHTML = r.trains.map(t => this.card(t)).join("");
    } catch (e) { msg.textContent = e.message; }
  },
  card(t) {
    const days = "SMTWTFS".split("").map((d, i) => `<i class="${t.days[i] === "1" ? "on" : ""}" title="${["Sun","Mon","Tue","Wed","Thu","Fri","Sat"][i]}">${d}</i>`).join("");
    const cls = t.classes.map(c => `<div class="ctile"><div class="t1"><b>${c.cls}</b><span>${esc(c.label)}</span></div>
      <div class="t2">${fmt(c.seats)} seats · about ${fmt(c.users)} people expected</div>
      <div class="meter" title="${c.ratio} people per seat"><i style="width:${Math.min(100, c.ratio / 6 * 100)}%"></i></div>
      <div class="t2">${c.ratio} people per seat</div>
      <button class="btn primary" data-join="${t.number}" data-cls="${c.cls}">Join sale</button></div>`).join("");
    return `<article class="tcard ${t.runs_on_date === false ? "off" : ""}">
      <div class="tc-top"><span class="no">${t.number}</span><span class="nm">${esc(t.name)}</span><span class="badge ${t.type}">${t.type_name}</span>
      ${t.runs_on_date === false ? '<span class="muted">Does not run on this date</span>' : ""}<span class="days" aria-label="Runs on">${days}</span></div>
      <div class="tc-route"><div><b>${esc(t.dep)}</b><small>${esc(t.from)}</small></div>
      <div class="mid"><span>${hm(t.duration)} · ${t.km} km${t.day_offset ? " · +" + t.day_offset + " day" : ""}</span></div>
      <div style="text-align:right"><b>${esc(t.arr)}</b><small>${esc(t.to)}</small></div></div>
      <div class="classes">${cls}</div></article>`;
  },
  async loadFeatured() {
    const r = await api("/api/featured");
    $("#featured").innerHTML = r.trains.map(t => {
      this.cards[t.number] = t;
      const c = t.classes.find(x => x.cls === "SL");
      return `<button class="fcard" data-feat="${t.number}"><b>${t.number} ${esc(t.name)}</b><span>${esc(t.from)} to ${esc(t.to)} · ${t.km} km</span><span>${t.type_name} · ${fmt(c.seats)} Sleeper seats, about ${fmt(c.users)} people</span></button>`;
    }).join("");
    this.featured = r.trains;
  },
  joinClick(e) {
    const b = e.target.closest("[data-join]"); if (!b) return;
    this.openSetup(this.cards[b.dataset.join], b.dataset.cls);
  },
  openSetup(t, cls) {
    const c = t.classes.find(x => x.cls === cls) || t.classes[0];
    this.cur = { t, c };
    $("#sTitle").textContent = `${t.number} ${t.name}, ${c.label}`;
    $("#sSub").textContent = `${t.from} to ${t.to} · ${fmt(c.seats)} berths · modelled demand ${c.ratio} people per seat`;
    $("#sCrowd").value = c.users;
    $("#sRank").max = c.users + 1;
    $("#sRank").value = Math.max(1, Math.round(c.users * 0.35));
    $("#sPref").value = ""; $("#sFail").checked = false;
    this.estimate();
    $("#setup").showModal();
  },
  crowdChanged() {
    const n = Math.max(2, +$("#sCrowd").value || 2);
    $("#sRank").max = n + 1;
    if (+$("#sRank").value > n + 1) $("#sRank").value = n + 1;
    this.estimate();
  },
  est() {
    const c = this.cur.c, gw = +$("#sGw").value || 1, pay = +$("#sPay").value || 2, rank = +$("#sRank").value;
    const rate = gw / (pay * 1.09) * 0.97;                    // payments finished per second
    const wait = rank / rate;
    const cutoff = Math.round(c.seats / 0.87);               // people who can usually still get a seat
    return { wait, cutoff, rank, speed: [1, 5, 20, 60].find(s => wait / s <= 40) || 60 };
  },
  estimate() {
    if (!this.cur) return;
    const e = this.est(), c = this.cur.c;
    $("#sRankNote").textContent = `you arrive as person #${e.rank}`;
    $("#sEst").innerHTML = `${fmt(c.seats)} seats and about 13% of payments failing: people after roughly place ${fmt(e.cutoff)} will usually find it sold out. ` +
      (e.rank > e.cutoff ? `<b>At #${e.rank} you will probably be told sold out.</b>` : `Expected wait about ${mmss(e.wait)} of sale time, shown at ${e.speed}× speed.`);
  },
  async start(over) {
    const { t, c } = this.cur;
    const e = this.est();
    const body = { train: t.number, cls: c.cls, frm: t.from_code || null, to: t.to_code || null,
      gateways: +$("#sGw").value, mean_pay: +$("#sPay").value, crowd: +$("#sCrowd").value, my_rank: +$("#sRank").value,
      pref: $("#sPref").value || null, me_fails: $("#sFail").checked, speed: e.speed };
    try {
      const r = await post("/api/live/start", { ...body, ...(over || {}) });
      Live.begin(r.meta);
      location.hash = "#live";
    } catch (err) { toast(err.message); }
  },
  async demo() {
    const t = (this.featured || [])[0] || (await api("/api/featured")).trains[0];
    this.cards[t.number] = t;
    this.cur = { t, c: t.classes.find(x => x.cls === "SL") };
    $("#sGw").value = 5; $("#sPay").value = 2; $("#sCrowd").value = Math.min(this.cur.c.users, 700);
    $("#sRank").max = +$("#sCrowd").value + 1; $("#sRank").value = Math.round(+$("#sCrowd").value * 0.3);
    $("#sPref").value = "LB"; $("#sFail").checked = false;
    await this.start();
  },
};

/* ============================================================ LIVE */
const Crowd = {
  dots: new Map(), gw: [], meIdx: -1, raf: 0, last: 0, geo: {},
  init() {
    this.cv = $("#crowd"); this.ctx = this.cv.getContext("2d");
    this.resize(); addEventListener("resize", () => this.resize());
  },
  resize() {
    const r = this.cv.getBoundingClientRect(); this.dpr = devicePixelRatio || 1;
    this.W = r.width; this.H = r.height;
    this.cv.width = Math.round(this.W * this.dpr); this.cv.height = Math.round(this.H * this.dpr);
  },
  reset() { this.dots.clear(); },
  dot(idx) {
    let d = this.dots.get(idx);
    if (!d) { d = { x: 6, y: this.H - 18, tx: 0, ty: 0, kind: "q", leaving: false, a: 1, color: "#6f86a6" }; this.dots.set(idx, d); }
    return d;
  },
  set(s) {
    const rc = this.cv.getBoundingClientRect();
    if (Math.abs(rc.width - this.W) > 1 || Math.abs(rc.height - this.H) > 1) this.resize();
    const N = s.gateways.length;
    const boothW = Math.min(200, this.W * 0.3), gx = this.W - boothW - 10, right = gx - 28, dx = 9;
    const cols = Math.max(8, Math.floor((right - 14) / dx));
    const rows = Math.ceil(s.queue.length / cols), dy = Math.min(10, (this.H - 44) / Math.max(1, rows));
    const boothH = Math.min(50, (this.H - 16) / N - 4);
    this.geo = { gx, boothW, boothH, right };
    this.gw = s.gateways; this.meIdx = s.me && s.me.idx != null ? s.me.idx : -1;
    this.mePos = s.me && s.me.position;
    const recent = new Map(s.recent || []);
    const soldOut = s.counts.AVAILABLE + s.counts.HELD === 0;
    const seen = new Set();
    s.queue.forEach((idx, p) => {
      const d = this.dot(idx); seen.add(idx);
      d.kind = "q"; d.leaving = false; d.a = 1; d.color = "#6f86a6";
      d.tx = right - (p % cols) * dx; d.ty = this.H - 18 - Math.floor(p / cols) * dy;
    });
    s.gateways.forEach((g, i) => {
      if (g.idx == null) return;
      const d = this.dot(g.idx); seen.add(g.idx);
      d.kind = "g"; d.leaving = false; d.a = 1; d.color = "#f0a81a";
      d.tx = gx + 18; d.ty = 8 + i * (boothH + 4) + boothH / 2;
    });
    for (const [idx, d] of this.dots) {
      if (seen.has(idx) || d.leaving) continue;
      d.leaving = true; d.kind = "x";
      const r = recent.get(idx);
      d.color = r === "C" ? "#188a5b" : (r === "F" || r === "S" || soldOut) ? "#cf3a2f" : "#9aa8b8";
      d.tx = gx + boothW + 30; d.ty = d.y;
    }
    if (!this.raf) this.loop();
  },
  loop() {
    const step = t => {
      const dt = Math.min(0.1, (t - (this.last || t)) / 1000); this.last = t;
      this.draw(dt);
      this.raf = $("#live").classList.contains("on") ? requestAnimationFrame(step) : 0;
    };
    this.raf = requestAnimationFrame(step);
  },
  draw(dt) {
    const c = this.ctx, k = reduce ? 1 : 1 - Math.exp(-dt * 9);
    c.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    c.clearRect(0, 0, this.W, this.H);
    const { gx, boothW, boothH, right } = this.geo;
    // painted safety line before the gateways
    c.strokeStyle = "#e0a000"; c.lineWidth = 2; c.setLineDash([8, 6]);
    c.beginPath(); c.moveTo(gx - 12, 6); c.lineTo(gx - 12, this.H - 6); c.stroke(); c.setLineDash([]);
    c.font = "600 12px Barlow, system-ui, sans-serif"; c.fillStyle = "#6a7a8e";
    c.fillText("back of queue", 8, this.H - 4); c.textAlign = "right"; c.fillText("front", gx - 18, this.H - 4); c.textAlign = "left";
    // booths
    this.gw.forEach((g, i) => {
      const y = 8 + i * (boothH + 4), mine = g.idx === this.meIdx && g.idx != null;
      c.fillStyle = "#fff"; c.strokeStyle = mine ? "#1f5fbf" : "#b5c1d0"; c.lineWidth = mine ? 2.5 : 1;
      c.beginPath(); c.roundRect(gx, y, boothW, boothH, 6); c.fill(); c.stroke();
      c.fillStyle = "#14202e"; c.font = "700 15px 'Barlow Condensed', Barlow, sans-serif";
      c.fillText("G" + (g.id + 1), gx + 34, y + Math.min(19, boothH * .45));
      c.font = "500 12.5px Barlow, sans-serif"; c.fillStyle = "#5d6b7c";
      if (g.user) {
        c.fillText((g.user === "YOU" ? "you" : g.user) + (g.seat ? " · seat " + g.seat : ""), gx + 62, y + Math.min(19, boothH * .45));
        if (boothH > 26) {
          c.fillStyle = "#e8edf3"; c.fillRect(gx + 34, y + boothH - 11, boothW - 46, 5);
          c.fillStyle = "#f0a81a"; c.fillRect(gx + 34, y + boothH - 11, (boothW - 46) * Math.min(1, g.progress), 5);
        }
      } else c.fillText("free", gx + 62, y + Math.min(19, boothH * .45));
    });
    // dots
    let me = null;
    for (const [idx, d] of this.dots) {
      d.x += (d.tx - d.x) * k; d.y += (d.ty - d.y) * k;
      if (d.leaving) { d.a -= dt * (reduce ? 20 : 1.6); if (d.a <= 0) { this.dots.delete(idx); continue; } }
      if (idx === this.meIdx) { me = d; continue; }
      c.globalAlpha = Math.max(0, d.a);
      c.fillStyle = d.kind === "g" ? "#f0a81a" : d.color;
      c.beginPath(); c.arc(d.x, d.y, d.kind === "q" ? 3.2 : 6, 0, 6.3); c.fill();
    }
    c.globalAlpha = 1;
    if (me) {
      c.fillStyle = "#fff"; c.strokeStyle = "#1f5fbf"; c.lineWidth = 3;
      c.beginPath(); c.arc(me.x, me.y, 6.5, 0, 6.3); c.fill(); c.stroke();
      const label = this.mePos ? "You · #" + this.mePos : "You";
      c.font = "700 13px Barlow, sans-serif"; const w = c.measureText(label).width + 12;
      const lx = Math.min(Math.max(4, me.x - w / 2), this.W - w - 4), ly = Math.max(4, me.y - 30);
      c.fillStyle = "#1f5fbf"; c.beginPath(); c.roundRect(lx, ly, w, 20, 5); c.fill();
      c.fillStyle = "#fff"; c.fillText(label, lx + 6, ly + 14.5);
    }
  },
};

const Live = {
  timer: 0, meta: null, startPos: 0, hist: [], coach: -1, lastClock: -1, coachBuilt: "", seats: [], sawSeat: false,
  init() {
    Crowd.init();
    $("#speedSeg").addEventListener("click", e => { const b = e.target.closest("[data-s]"); if (b) post("/api/live/control", { speed: +b.dataset.s }); });
    $("#pauseBtn").addEventListener("click", () => post("/api/live/control", { paused: $("#pauseBtn").textContent === "Pause" }));
    $("#endBtn").addEventListener("click", async () => { await post("/api/live/reset"); this.meta = null; this.render({ active: false }); });
    $("#coachTabs").addEventListener("click", e => { const b = e.target.closest("[data-c]"); if (b) { this.coach = +b.dataset.c; this.coachBuilt = ""; this.lastSeatMap = null; this.paintSeats(this.last); } });
  },
  begin(meta) { this.meta = meta; this.startPos = 0; this.hist = []; this.coach = -1; this.coachBuilt = ""; this.sawSeat = false; Crowd.reset(); },
  enter() { Crowd.resize(); this.poll(); },
  leave() { clearInterval(this.timer); this.timer = 0; },
  async poll() {
    clearInterval(this.timer);
    let s;
    try { s = await api("/api/live/state"); } catch (e) { return; }
    this.render(s);
    if ($("#live").classList.contains("on")) this.timer = setTimeout(() => this.poll(), s.finished ? 1500 : 220);
  },
  render(s) {
    $("#liveEmpty").hidden = !!s.active; $("#liveMain").hidden = !s.active;
    if (!s.active) return;
    if (!this.meta || this.meta.inv !== s.meta.inv) { this.meta = s.meta; Crowd.reset(); }
    this.last = s; const m = s.meta;
    $("#bTrain").textContent = `${m.train} ${m.name}`;
    $("#bRoute").textContent = `${m.from} to ${m.to} · ${m.cls_label} · ${m.gateways} payment gateways`;
    $("#cWait").textContent = fmt(s.queue_len); $("#cBusy").textContent = s.busy + "/" + m.gateways;
    $("#cBooked").textContent = s.counts.BOOKED + "/" + m.seats; $("#cSold").textContent = fmt(s.sold_out); $("#cClock").textContent = mmss(s.clock);
    $$("#speedSeg button").forEach(b => b.classList.toggle("on", +b.dataset.s === s.speed));
    $("#pauseBtn").textContent = s.paused ? "Resume" : "Pause";
    $("#queueNote").textContent = `${fmt(m.crowd + 1)} people want ${fmt(m.seats)} berths`;
    Crowd.set(s);
    this.renderMe(s);
    this.paintSeats(s);
    this.renderInv(s);
    if (s.clock !== this.lastClock) { this.hist.push([s.clock, s.queue_len]); this.lastClock = s.clock; if (this.hist.length > 900) this.hist = this.hist.filter((_, i) => i % 2 === 0); this.spark(); }
  },
  pnr(m, seat) { let h = 7; for (const ch of `${m.train}-${m.cls}-${seat}`) h = (h * 31 + ch.charCodeAt(0)) >>> 0; return "4" + String(h).padStart(9, "0").slice(-9); },
  renderMe(s) {
    const m = s.meta, me = s.me || { state: "NOT_YET" }, box = $("#me");
    const stage = { NOT_YET: 0, QUEUED: 1, PAYING: 2, CONFIRMED: 3, FAILED: 3, SOLD_OUT: 3 }[me.state] ?? 0;
    const steps = ["Joined", "Waiting", "At a gateway", "Result"].map((t, i) => `<i class="${i < stage ? "done" : i === stage ? "on" : ""}">${t}</i>`).join("");
    let body = "";
    if (me.state === "NOT_YET") body = `<p>The crowd is arriving. You join as person #${m.rank}.</p>`;
    if (me.state === "QUEUED") {
      this.startPos = Math.max(this.startPos, me.position);
      const pct = this.startPos ? Math.round((1 - me.position / this.startPos) * 100) : 0;
      body = `<div class="bignum">${fmt(me.position)}<small> in line</small></div>
        <div class="bar" role="progressbar" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100"><i style="width:${pct}%"></i></div>
        <p>${fmt(me.ahead_total)} people are ahead of you. Estimated wait <b>${mmss(me.eta)}</b> of sale time.</p>
        <div class="note">No seat is held for you yet. A seat is held only at the moment you reach a gateway, so people standing in line never lock seats.</div>`;
    }
    if (me.state === "PAYING") {
      const p = Math.round(Math.min(1, me.progress) * 100);
      body = `<div class="bignum">G${me.gateway + 1}<small> paying</small></div>
        <div class="bar pay"><i style="width:${p}%"></i></div>
        <p>Seat <b>${me.seat}</b> is held for you while payment runs. It becomes booked only if the payment succeeds.</p>`;
    }
    if (me.state === "CONFIRMED") {
      this.sawSeat = true;
      const si = me.seat_info, dt = ($("#date").value ? new Date($("#date").value + "T00:00") : new Date()).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short", year: "numeric" });
      const prefTxt = m.pref ? (me.honored ? `${m.pref} requested, ${m.pref} given` : `${m.pref} was gone, auto-assigned ${si.type}`) : "No preference";
      body = `<div class="ticket"><div class="tk-h"><span>${esc(m.train)} ${esc(m.name)}</span><span>CNF</span></div>
        <div class="tk-b"><div><small>From</small><b>${esc(m.from)}</b></div><div><small>To</small><b>${esc(m.to)}</b></div>
        <div><small>Class</small><b>${esc(m.cls)} ${esc(m.cls_label)}</b></div><div><small>Date</small><b>${dt}</b></div>
        <div class="wide"><small>Coach / berth</small><b>${si.coach} / ${si.berth} / ${si.type} (${BERTH[si.type]})</b></div></div>
        <div class="tk-f"><span>PNR ${this.pnr(m, me.seat)}</span><span>Passenger: you</span></div></div>
        <h3>Queue receipt</h3>
        <ul class="receipt">
          <li><span>Arrived as</span><b>#${me.rank} of ${fmt(m.crowd + 1)}</b></li>
          <li><span>Waited in the queue</span><b>${(me.t_start - me.t_join).toFixed(1)} s</b></li>
          <li><span>Gateway, payment time</span><b>G${me.gateway + 1}, ${(me.t_end - me.t_start).toFixed(1)} s</b></li>
          <li><span>Seat held from</span><b>${me.t_start.toFixed(1)} s, on reaching the gateway</b></li>
          <li><span>Berth preference</span><b>${prefTxt}</b></li></ul>
        <div class="note">Everyone who joined before you reached a gateway before you. The checks on the right show no seat was given twice.</div>`;
    }
    if (me.state === "FAILED") body = `<div class="bignum" style="color:var(--bad)">Not charged</div><p>Your payment ${esc((me.reason || "").replace("payment ", ""))}. The held seat went back to the pool and the next person in line took the gateway.</p><div class="note warn">That is the rule at work: a failed payment never keeps a seat.</div>`;
    if (me.state === "SOLD_OUT") body = `<div class="bignum" style="color:var(--bad)">Sold out</div><p>You were person #${me.rank}. All ${fmt(m.seats)} berths were booked by the time your turn came${me.t_start != null ? " (" + (me.t_start - me.t_join).toFixed(0) + " s in line)" : ""}.</p>
      <div class="note warn">Demand (${fmt(m.crowd + 1)}) is higher than supply (${fmt(m.seats)}). The queue decided by arrival order, not by who refreshed the page fastest. Start another sale with an earlier place to book.</div>`;
    box.innerHTML = `<h2>Your booking</h2><div class="steps">${steps}</div>${body}
      ${s.finished ? '<button class="btn" id="again" style="margin-top:12px">Run another sale</button>' : ""}`;
    const a = $("#again"); if (a) a.onclick = () => { location.hash = "#book"; };
  },
  paintSeats(s) {
    if (!s || !s.active) return;
    const m = s.meta, per = m.berths, coaches = Math.round(m.seats / per);
    if (this.coach < 0 || (!this.sawSeatCoach && s.me && s.me.seat)) {
      this.coach = s.me && s.me.seat ? Math.floor((s.me.seat - 1) / per) : Math.max(0, this.coach);
      if (s.me && s.me.seat) this.sawSeatCoach = true; if (this.coach < 0) this.coach = 0;
      this.coachBuilt = "";
    }
    const prefix = { SL: "S", "3A": "B", "2A": "A" }[m.cls];
    $("#coachTabs").innerHTML = Array.from({ length: coaches }, (_, c) => {
      const avail = [...s.seat_map.slice(c * per, (c + 1) * per)].filter(x => x === "A").length;
      return `<button data-c="${c}" class="${c === this.coach ? "on" : ""}" role="tab">${prefix}${c + 1}<small>${avail} free</small></button>`;
    }).join("");
    if (this.coachBuilt !== m.inv + ":" + this.coach) {
      const rows = m.pattern.includes("MB") ? 3 : 2, main = m.per_bay - 2, half = main / 2, bays = per / m.per_bay;
      let h = "";
      for (let b = 0; b < bays; b++) {
        let cells = "";
        for (let p = 0; p < m.per_bay; p++) {
          const type = m.pattern[p], n = this.coach * per + b * m.per_bay + p + 1;
          const col = p < main ? (p < half ? 1 : 2) : 4;
          const row = type === "UB" ? 1 : type === "MB" ? 2 : type === "LB" ? rows : type === "SU" ? (rows === 3 ? 2 : 1) : rows;
          cells += `<div class="seat" data-n="${n}" data-t="${type}" style="grid-column:${col};grid-row:${row}" title="${BERTH[type]} berth ${b * m.per_bay + p + 1}">${b * m.per_bay + p + 1}<small>${type}</small></div>`;
        }
        h += `<div class="bay" style="grid-template-columns:30px 30px 9px 30px;grid-template-rows:repeat(${rows},27px)">${cells}</div>`;
      }
      $("#coachMap").innerHTML = h; this.coachBuilt = m.inv + ":" + this.coach;
      this.seatEls = $$("#coachMap .seat");
    }
    const mine = s.me && s.me.seat;
    this.seatEls.forEach(el => {
      const n = +el.dataset.n, ch = s.seat_map[n - 1];
      el.className = "seat" + (ch !== "A" ? " " + ch : "") + (n === mine && (ch === "H" || ch === "B") ? " mine" : "") + (ch === "A" && m.pref && el.dataset.t === m.pref ? " pref" : "");
    });
  },
  renderInv(s) {
    const a = s.audit, m = s.meta, q = s.queue;
    const heldWaiting = Math.max(0, s.counts.HELD - s.busy);
    const fifo = q.every((v, i) => i === 0 || q[i - 1] < v);
    const rows = [
      [s.max_busy <= m.gateways, "Payments at once never exceed the gateways", `max ${s.max_busy} of ${m.gateways}`],
      [heldWaiting === 0, "Seats held by people still waiting", String(heldWaiting)],
      [a.extra_bookings === 0 && a.double_booked_seats === 0, "Seats allocated twice", String(a.extra_bookings)],
      [a.available + a.held + a.booked === a.total, "Available + held + booked = total seats", `${a.available} + ${a.held} + ${a.booked}`],
      [a.db_matches_users, "Database bookings match confirmed users", `${a.db_rows} rows`],
      [fifo, "Queue is in arrival order", fifo ? "FIFO" : "broken"],
    ];
    $("#invList").innerHTML = rows.map(([ok, t, v]) => `<li><span class="tick ${ok ? "" : "x"}">${ok ? "✓" : "✕"}</span><span>${t}</span><b>${v}</b></li>`).join("");
  },
  spark() {
    const cv = $("#spark"), r = cv.getBoundingClientRect(), dpr = devicePixelRatio || 1;
    cv.width = r.width * dpr; cv.height = 90 * dpr;
    const c = cv.getContext("2d"); c.setTransform(dpr, 0, 0, dpr, 0, 0); c.clearRect(0, 0, r.width, 90);
    const h = this.hist; if (h.length < 2) return;
    const xmax = Math.max(1, h[h.length - 1][0]), ymax = Math.max(...h.map(p => p[1]), 1);
    c.beginPath(); h.forEach(([x, y], i) => { const px = 4 + x / xmax * (r.width - 8), py = 82 - y / ymax * 72; i ? c.lineTo(px, py) : c.moveTo(px, py); });
    c.strokeStyle = "#1f5fbf"; c.lineWidth = 2; c.stroke();
    c.lineTo(r.width - 4, 82); c.lineTo(4, 82); c.fillStyle = "rgba(31,95,191,.12)"; c.fill();
    c.fillStyle = "#5d6b7c"; c.font = "12px Barlow, sans-serif"; c.fillText("peak " + fmt(ymax), 6, 12); c.textAlign = "right"; c.fillText(mmss(xmax), r.width - 6, 12); c.textAlign = "left";
  },
};

/* ============================================================ RACE */
const Race = {
  data: null, st: {}, t: 0, playing: true, speed: 1, raf: 0, last: 0, built: false,
  init() {
    $("#raceForm").addEventListener("submit", e => { e.preventDefault(); this.run(); });
    $("#rPlay").addEventListener("click", () => { this.playing = !this.playing; $("#rPlay").textContent = this.playing ? "Pause" : "Play"; });
    $("#rScrub").addEventListener("input", e => { this.seek(+e.target.value / 1000 * this.data.end); });
    $("#rSpeed").addEventListener("click", e => { const b = e.target.closest("[data-s]"); if (b) { this.speed = +b.dataset.s; this.markSpeed(); } });
    $("#threadGo").addEventListener("click", () => this.threads());
  },
  enter() { if (!this.built) { this.build(); this.built = true; } },
  build() {
    $("#raceCols").innerHTML = MODES.map(m => `<div class="rcol" style="--c:${MCOL[m]}" id="col-${m}">
      <h2>${MNAME[m]}</h2><div class="sub">${{ queue: "One FIFO line. A seat is held only when a gateway is reached. Confirmed only after payment.", direct_hold: "Everyone hits the gateways at once and retries. The seat is locked on arrival and kept while retrying.", naive: "Everyone hits the gateways at once and retries. The seat map is read, payment runs, then the booking is written." }[m]}</div>
      <div class="rgrid" id="grid-${m}"></div>
      <div class="stats" id="stats-${m}"></div><div class="audit idle" id="audit-${m}">Run the race to see the audit.</div></div>`).join("");
    this.markSpeed();
  },
  markSpeed() { $$("#rSpeed button").forEach(b => b.classList.toggle("on", +b.dataset.s === this.speed)); },
  async run() {
    const btn = $("#raceGo"); btn.disabled = true; btn.textContent = "Running…";
    try {
      this.data = await post("/api/race", { users: +$("#rUsers").value, seats: +$("#rSeats").value, gateways: +$("#rGw").value, mean_pay: +$("#rPay").value, fail_rate: +$("#rFail").value / 100 });
      const n = this.data.params.seats, cols = n <= 60 ? 10 : n <= 120 ? 15 : n <= 200 ? 20 : 25;
      MODES.forEach(m => { $("#grid-" + m).style.setProperty("--cols", cols); $("#grid-" + m).innerHTML = "<i></i>".repeat(n); });
      this.cells = Object.fromEntries(MODES.map(m => [m, $$("#grid-" + m + " i")]));
      this.speed = [0.5, 1, 2, 4].find(x => this.data.end / (6 * x) <= 22) || 4; this.markSpeed();
      $("#racePlay").hidden = false; $("#raceVerdict").hidden = true; this.playing = true; $("#rPlay").textContent = "Pause";
      this.seek(0); this.last = 0; if (!this.raf) this.loop();
    } catch (e) { toast(e.message); }
    btn.disabled = false; btn.textContent = "Run the race";
  },
  fresh() {
    const p = this.data.params, o = {};
    MODES.forEach(m => o[m] = { seat: new Uint8Array(p.seats + 1), claims: new Map(), owners: new Uint16Array(p.seats + 1), u: new Uint8Array(this.data.modes[m].n_users + 1), wait: 0, rej: 0, paid: 0, dups: 0, valid: 0, failed: 0, sold: 0, i: 0 });
    return o;
  },
  seek(t) { this.st = this.fresh(); this.t = 0; this.advance(t); },
  advance(t) {
    this.t = t;
    MODES.forEach(m => { const s = this.st[m], ev = this.data.modes[m].events; while (s.i < ev.length && ev[s.i][0] <= t) this.apply(s, ev[s.i++]); });
    this.paint();
  },
  apply(s, [, code, uid, a, b]) {
    const claim = (seat, u, add) => { let c = s.claims.get(seat); if (!c) { if (!add) return; c = new Set(); s.claims.set(seat, c); } add ? c.add(u) : c.delete(u); if (!c.size) s.claims.delete(seat); };
    switch (code) {
      case 0: s.u[uid] = 1; s.wait++; break;
      case 1: s.seat[a] = 1; break;
      case 2: s.u[uid] = 1; claim(a, uid, true); s.pick = s.pick || {}; s.pick[uid] = a; break;
      case 3: if (s.u[uid] === 1) s.wait--; s.u[uid] = 2; break;
      case 4: s.rej++; break;
      case 5: s.paid++; s.seat[a] = 2; s.owners[a]++; if (s.owners[a] === 1) s.valid++; else s.dups++;
        if (s.pick && s.pick[uid]) { claim(s.pick[uid], uid, false); delete s.pick[uid]; } break;
      case 6: s.seat[a] = 0; break;
      case 7: if (s.u[uid] === 1) s.wait--;
        s.failed++; if (s.pick && s.pick[uid]) { claim(s.pick[uid], uid, false); delete s.pick[uid]; } break;
      case 8: if (s.u[uid] === 1) s.wait--; s.sold++; break;
    }
  },
  paint() {
    const end = this.data.end;
    $("#rTime").textContent = this.t.toFixed(1) + " s"; $("#rScrub").value = Math.round(this.t / end * 1000);
    MODES.forEach(m => {
      const s = this.st[m], cells = this.cells[m];
      for (let n = 1; n < s.seat.length; n++) {
        const el = cells[n - 1], c = s.claims.get(n);
        let cls = "";
        if (s.owners[n] >= 2) cls = "D"; else if (s.owners[n] === 1) cls = "B";
        else if (s.seat[n] === 1) cls = "H"; else if (c && c.size >= 2) cls = "C"; else if (c) cls = "P";
        if (el.className !== cls) el.className = cls;
        if (cls === "D") el.title = "Seat " + n + " booked by " + s.owners[n] + " people";
      }
      const finished = s.i >= this.data.modes[m].events.length;
      $("#stats-" + m).innerHTML = [
        ["Waiting", s.wait, ""], ["Rejected", fmt(s.rej), ""], ["Paid", s.paid, ""],
        ["Valid seats", s.valid, "good"], ["Duplicates", s.dups, s.dups ? "hot" : "good"], ["Gave up/failed", s.failed, ""],
      ].map(([l, v, c]) => `<div class="stat ${c}"><i>${l}</i><b>${v}</b></div>`).join("");
      const au = $("#audit-" + m);
      if (finished) {
        const sm = this.data.modes[m].summary;
        au.className = "audit " + (sm.seat_conflicts ? "bad" : "ok");
        au.textContent = sm.seat_conflicts ? `Audit failed: ${sm.double_booked_seats} seats booked twice, ${sm.refunds_due} people paid for no seat` : `Audit passed: 0 seats allocated twice`;
      } else { au.className = "audit idle"; au.textContent = "Running…"; }
    });
    if (MODES.every(m => this.st[m].i >= this.data.modes[m].events.length)) this.verdict();
  },
  verdict() {
    const v = $("#raceVerdict"); if (!v.hidden) return;
    const S = Object.fromEntries(MODES.map(m => [m, this.data.modes[m].summary]));
    v.hidden = false;
    v.innerHTML = `<h3>What the race shows</h3>
      <p><b style="color:#fff">${MNAME.naive}:</b> ${S.naive.valid_tickets} seats sold, but ${S.naive.double_booked_seats} seats were sold to two or more people. ${S.naive.refunds_due} people paid and have no seat, after ${fmt(S.naive.gateway_rejections)} gateway rejections.</p>
      <p><b style="color:#fff">${MNAME.direct_hold}:</b> no double booking, but ${fmt(S.direct_hold.gateway_rejections)} rejections, only ${S.direct_hold.valid_tickets} of ${S.direct_hold.seats_total} seats sold, and ${S.direct_hold.sold_out} people were turned away while seats sat locked by others.</p>
      <p><b style="color:#fff">${MNAME.queue}:</b> ${S.queue.valid_tickets} of ${S.queue.seats_total} seats sold, ${S.queue.duplicates} duplicates, ${S.queue.gateway_rejections} rejections, strict arrival order. The cost is waiting: ${S.queue.avg_wait.toFixed(0)} s on average, ${S.queue.p95_wait.toFixed(0)} s at the 95th percentile.</p>`;
  },
  loop() {
    const step = t => {
      const dt = Math.min(0.1, (t - (this.last || t)) / 1000); this.last = t;
      if (this.playing && this.data && this.t < this.data.end + 1 && $("#race").classList.contains("on")) this.advance(this.t + dt * this.speed * 6 / 1);
      this.raf = $("#race").classList.contains("on") ? requestAnimationFrame(step) : 0;
    };
    this.raf = requestAnimationFrame(step);
  },
  async threads() {
    const b = $("#threadGo"), o = $("#threadOut"); b.disabled = true; o.textContent = "Running 300 real threads…";
    try {
      const r = await api("/api/race/threads?users=150&seats=40", { method: "POST" });
      const box = (t, x, cls) => `<div class="tbox ${cls}"><small>${t}</small><br><b>${x.duplicates}</b> duplicate bookings<br><small>${x.confirmed} confirmed for ${x.seats} seats, ${x.double_booked_seats} seats double-booked</small></div>`;
      o.innerHTML = box("Check, pay, write (no lock)", r.naive, "bad") + box("Atomic hold, then confirm", r.atomic, "good");
    } catch (e) { o.textContent = e.message; }
    b.disabled = false;
  },
};

/* ============================================================ EXPERIMENTS */
function lineChart(title, sweep, key, opts = {}) {
  const W = 380, H = 230, m = { l: 46, r: 14, t: 10, b: 36 };
  const rows = sweep.rows, xs = rows.map(r => r.value);
  const xmin = Math.min(...xs), xmax = Math.max(...xs);
  let ymax = 0; rows.forEach(r => MODES.forEach(md => { ymax = Math.max(ymax, r.modes[md][key] + (r.modes[md][key + "_ci"] || 0)); }));
  let step = 0.25;
  if (opts.max) { ymax = opts.max; step = ymax / 4; } else { step = niceStep((ymax <= 0 ? 1 : ymax) / 4); ymax = Math.ceil((ymax <= 0 ? 1 : ymax) / step - 1e-9) * step; }
  const X = x => m.l + (xmax === xmin ? .5 : (x - xmin) / (xmax - xmin)) * (W - m.l - m.r), Y = y => H - m.b - y / ymax * (H - m.t - m.b);
  let g = "";
  for (let i = 0; i <= Math.round(ymax / step); i++) { const v = i * step; g += `<line x1="${m.l}" x2="${W - m.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="#e3e8ef"/><text x="${m.l - 6}" y="${Y(v) + 4}" text-anchor="end" font-size="11" fill="#5d6b7c">${opts.pct ? Math.round(v * 100) + "%" : fmt(v, step < 1 ? (step < .1 ? 2 : 1) : 0)}</text>`; }
  xs.forEach(x => g += `<text x="${X(x)}" y="${H - m.b + 15}" text-anchor="middle" font-size="11" fill="#5d6b7c">${sweep.param === "fail_rate" ? Math.round(x * 100) + "%" : x}</text>`);
  g += `<text x="${(m.l + W - m.r) / 2}" y="${H - 6}" text-anchor="middle" font-size="12" fill="#34455a">${esc(sweep.label)}</text>`;
  MODES.forEach(md => {
    const pts = rows.map(r => [X(r.value), Y(r.modes[md][key])]);
    g += `<polyline fill="none" stroke="${MCOL[md]}" stroke-width="2.2" points="${pts.map(p => p.join(",")).join(" ")}"/>`;
    rows.forEach(r => {
      const v = r.modes[md][key], ci = r.modes[md][key + "_ci"] || 0, x = X(r.value);
      if (ci > 0) g += `<line x1="${x}" x2="${x}" y1="${Y(Math.max(0, v - ci))}" y2="${Y(v + ci)}" stroke="${MCOL[md]}" stroke-width="1.2" opacity=".6"/>`;
      g += `<circle cx="${x}" cy="${Y(v)}" r="3.4" fill="${MCOL[md]}"><title>${MNAME[md]}: ${fmt(v, 2)}</title></circle>`;
    });
  });
  return `<div class="chart"><h3>${esc(title)}</h3><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(title)}">${g}</svg></div>`;
}
function niceStep(v) { const p = Math.pow(10, Math.floor(Math.log10(v))), f = v / p; return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * p; }

const Exp = {
  res: null, cur: "gateways", loaded: false,
  PANELS: [["valid_tickets", "Valid tickets sold"], ["duplicates", "Duplicate bookings"], ["avg_wait", "Average wait to reach a gateway (s)"],
    ["p95_wait", "95th percentile wait (s)"], ["gateway_rejections", "Gateway rejections"], ["reached_pct", "Share of users who ever reached a gateway", { pct: true, max: 1 }],
    ["inversion_ratio", "Order inversions (0 means strict first come, first served)", { max: 0.6 }], ["useful_utilization", "Gateway time spent on tickets that stuck", { pct: true, max: 1 }]],
  async init() {
    $("#tgt").addEventListener("input", () => this.sizing());
    $("#sweepSeg").addEventListener("click", e => { const b = e.target.closest("[data-p]"); if (b) { this.cur = b.dataset.p; this.draw(this.res.sweeps[this.cur]); } });
    $("#liveSweep").addEventListener("click", () => this.live());
  },
  async enter() {
    if (this.loaded) return;
    try { this.res = await api("/api/results"); } catch (e) { $("#charts").innerHTML = `<p class="muted">${esc(e.message)}</p>`; return; }
    this.loaded = true;
    const names = { gateways: "Gateways", mean_pay: "Payment time", fail_rate: "Failure rate", users: "Burst size", rate: "Arrival rate" };
    $("#sweepSeg").innerHTML = Object.keys(this.res.sweeps).map(p => `<button data-p="${p}">${names[p] || p}</button>`).join("");
    this.draw(this.res.sweeps[this.cur]); this.sizing(); this.tables();
    const figs = [["e1_core_comparison", "E1 core comparison"], ["e2_gateways", "E2 gateways"], ["e3_payment_time", "E3 payment time"], ["e4_failure_rate", "E4 failure rate"], ["e5_burst_size", "E5 burst size"], ["e6_arrival_rate", "E6 Poisson arrivals"], ["e7_train_demand", "E7 real train demand"], ["e8_time_series", "E8 queue over time"], ["e0_thread_race", "E0 real threads"]];
    $("#figs").innerHTML = figs.map(([f, c]) => `<figure${f === "e0_thread_race" ? ' class="small"' : ""}><img loading="lazy" src="/results/${f}.png" alt="${c}"><figcaption>${c}</figcaption></figure>`).join("");
  },
  draw(sw) {
    $$("#sweepSeg button").forEach(b => b.classList.toggle("on", b.dataset.p === sw.param));
    const leg = `<div class="cl" style="grid-column:1/-1">${MODES.map(m => `<span><i style="background:${MCOL[m]}"></i>${MNAME[m]}</span>`).join("")}<span>${sw.seeds} paired seeds per point</span></div>`;
    $("#charts").innerHTML = leg + this.PANELS.map(([k, t, o]) => lineChart(t, sw, k, o)).join("");
    $("#sweepRead").innerHTML = this.read(sw);
  },
  read(sw) {
    const r0 = sw.rows[0], r1 = sw.rows[sw.rows.length - 1], q = "queue", n = "naive";
    const lab = v => sw.param === "fail_rate" ? Math.round(v * 100) + "%" : v;
    const qd = Math.max(...sw.rows.map(r => r.modes[q].duplicates)), hd = Math.max(...sw.rows.map(r => r.modes.direct_hold.duplicates));
    const nd = sw.rows.map(r => r.modes[n].duplicates);
    return `<b>${esc(sw.label)} from ${lab(r0.value)} to ${lab(r1.value)}.</b> Virtual queue: average wait ${fmt(r0.modes[q].avg_wait)} s to ${fmt(r1.modes[q].avg_wait)} s, tickets sold ${fmt(r0.modes[q].valid_tickets)} to ${fmt(r1.modes[q].valid_tickets)}, duplicates never above ${fmt(qd, 1)}. ` +
      `No queue and no lock: duplicates between ${fmt(Math.min(...nd), 1)} and ${fmt(Math.max(...nd), 1)}, up to ${fmt(Math.max(...sw.rows.map(r => r.modes[n].gateway_rejections)))} rejections. ` +
      `No queue with a lock: duplicates ${fmt(hd, 1)}, but only ${fmt(Math.min(...sw.rows.map(r => r.modes.direct_hold.reached_pct)) * 100)}% to ${fmt(Math.max(...sw.rows.map(r => r.modes.direct_hold.reached_pct)) * 100)}% of users reach a gateway.`;
  },
  sizing() {
    if (!this.res) return;
    const t = +$("#tgt").value; $("#tgtVal").textContent = t + " s";
    const rows = this.res.sweeps.gateways.rows, k = rows.reduce((a, r) => a + r.modes.queue.p95_wait * r.value, 0) / rows.length;
    const ok = rows.find(r => r.modes.queue.p95_wait <= t), est = Math.ceil(k / t);
    const nv = ok ? ok.modes.naive.duplicates : rows[rows.length - 1].modes.naive.duplicates;
    $("#sizeAnswer").innerHTML = ok
      ? `Smallest tested size that meets it: <b>${ok.value} gateways</b> (p95 wait ${fmt(ok.modes.queue.p95_wait)} s). Across the sweep, p95 wait × gateways stays near ${fmt(k)} s, so wait ≈ ${fmt(k)} / N and N ≈ ${est} for this target. A no-lock system at that size would double-book about ${fmt(nv, 0)} seats.`
      : `No tested size meets ${t} s. The rule of thumb wait ≈ ${fmt(k)} / N suggests about ${est} gateways.`;
  },
  async live() {
    const b = $("#liveSweep"), sw = this.res.sweeps[this.cur]; b.disabled = true; b.textContent = "Running…";
    try {
      const r = await post("/api/experiment", { param: sw.param, values: sw.rows.map(x => x.value).filter(v => sw.param !== "users" || v <= 800), seeds: 3, base: { users: Math.min(300, sw.base.users) } });
      this.draw(r); toast("Live sweep drawn from fresh runs (3 seeds).");
    } catch (e) { toast(e.message); }
    b.disabled = false; b.textContent = "Re-run this sweep live";
  },
  tables() {
    const e1 = this.res.e1, d = (v, n = 1) => fmt(v, n);
    const rows = [["Valid tickets (of 100 seats)", "valid_tickets", 1], ["Duplicate bookings", "duplicates", 1, "dup"], ["Seats sold to 2+ people", "double_booked_seats", 1, "dup"], ["Gateway rejections", "gateway_rejections", 0], ["Users who reached a gateway", "reached_pct", 0, "pct"],
      ["Average wait to gateway (s)", "avg_wait", 1], ["95th percentile wait (s)", "p95_wait", 1], ["Average time to a valid ticket (s)", "avg_time_to_ticket", 1], ["Order inversions", "inversion_ratio", 2], ["Useful gateway utilization", "useful_utilization", 2, "pct"]];
    $("#coreTable").innerHTML = `<table><thead><tr><th>Metric (mean of ${this.res.meta.seeds} seeds)</th>${MODES.map(m => `<th>${MNAME[m]}</th>`).join("")}</tr></thead><tbody>` +
      rows.map(([l, k, dec, f]) => `<tr><td>${l}</td>${MODES.map(m => { let v = e1[m][k]; const cls = f === "dup" ? (v > 0.05 ? "bad" : "good") : ""; if (f === "pct") v *= 100; return `<td class="${cls}">${d(v, f === "pct" ? 0 : dec)}${f === "pct" ? "%" : ""}</td>`; }).join("")}</tr>`).join("") + "</tbody></table>";
    $("#trainTable").innerHTML = `<table><thead><tr><th>Train</th><th>Type</th><th>Seats</th><th>Crowd</th><th>Queue: sold</th><th>Queue: avg wait</th><th>Queue: p95</th><th>Queue dup</th><th>No lock: sold</th><th>No lock: dup</th><th>Lock only: sold</th></tr></thead><tbody>` +
      this.res.e7.map(r => { const q = r.modes.queue, n = r.modes.naive, h = r.modes.direct_hold; return `<tr><td class="l">${esc(r.train)}</td><td>${r.type}</td><td>${r.seats}</td><td>${fmt(r.users)}</td><td>${d(q.valid_tickets, 0)}</td><td>${d(q.avg_wait, 0)} s</td><td>${d(q.p95_wait, 0)} s</td><td class="good">${d(q.duplicates, 0)}</td><td>${d(n.valid_tickets, 0)}</td><td class="${n.duplicates > .05 ? "bad" : "good"}">${d(n.duplicates, 1)}</td><td>${d(h.valid_tickets, 0)}</td></tr>`; }).join("") + "</tbody></table>";
    const agg = m => { const x = this.res.e0.filter(r => r.mode === m); const a = k => x.reduce((s, r) => s + r[k], 0) / x.length; return { n: x.length, conf: a("confirmed"), dup: a("duplicates"), ds: a("double_booked_seats") }; };
    const nv = agg("naive"), at = agg("atomic");
    $("#threadTable").innerHTML = `<table><thead><tr><th>Real SQLite, 200 threads, 50 seats</th><th>Runs</th><th>Confirmed bookings</th><th>Duplicate bookings</th><th>Seats booked twice</th></tr></thead><tbody>
      <tr><td>Read, pay, then write (no lock)</td><td>${nv.n}</td><td>${d(nv.conf, 0)}</td><td class="bad">${d(nv.dup, 0)}</td><td class="bad">${d(nv.ds, 0)}</td></tr>
      <tr><td>Atomic hold, then confirm</td><td>${at.n}</td><td>${d(at.conf, 0)}</td><td class="good">${d(at.dup, 0)}</td><td class="good">${d(at.ds, 0)}</td></tr></tbody></table>`;
  },
};

/* ============================================================ EXPLAIN */
const Explain = {
  done: false,
  enter() {
    if (this.done) return; this.done = true;
    const steps = [
      ["State the question and the claim", "present", "About 30 seconds. “When far more people want seats than exist, what does a virtual queue give you? Same crowd, three systems. Only the queue gives all of these at once: no duplicate seats, no gateway rejections, first-come order and a sold-out train. Its price is waiting, and I will show how many gateways buy that down.”", "Do not open with a ticket. A booked ticket is a by-product."],
      ["Show the mechanism on the live queue", "live", "Start a demo sale. Point at the crowd of hundreds funnelling into the gateways and at your own dot counting down. “Waiting users hold no seat. A seat is held only when a gateway frees up and takes the head of the queue. Confirmed only after payment.” Then read the live checks on the right.", "Your ticket at the end is the receipt for being in that queue: arrival rank, wait, gateway, seat."],
      ["Prove it against baselines", "race", "Run the race. Left: no queue, no lock. Red cells are seats sold to two people. Middle: no queue but locked seats. Safe, but thousands of rejections and seats stuck behind people who give up. Right: the queue. Then press the thread button: real threads on SQLite reproduce the double booking, and the atomic version gives zero.", "This is the main evidence. Spend the most time here."],
      ["Size the gateways", "experiments", "Open the gateway sweep. “Average wait falls roughly as 1 over N. Duplicates stay at zero in the queue, while without a lock they grow as more payments overlap.” Drag the sizing slider to answer: how many gateways for a 60 second p95 wait.", "Then flip to payment time, failure rate and burst size. Each shows what changes waiting and fairness."],
      ["Show that demand comes from real trains", "experiments", "Scroll to the train table. Each row sets the crowd from that train's seats and modelled demand. Longer, faster trains draw bigger crowds and longer queues.", "Say plainly that demand per seat is a model, because the dataset has no booking counts. Offer the trace replay for real logs."],
      ["Close with limits", "explain", "Payments are simulated, one process, no abandonment. The invariants are enforced by SQL conditions and checked by an independent audit, and the real-thread test supports them.", "Invite the viva questions below."],
    ];
    $("#script").innerHTML = steps.map(([t, go, say, tip]) => `<li><b>${t}</b><p class="say">${say}</p><p class="muted">${tip}</p>${go === "present" || go === "explain" ? "" : `<button class="btn go" data-go="${go}">Open ${{ live: "Live queue", race: "Why a queue", experiments: "Experiments" }[go]}</button>`}</li>`).join("");
    $("#script").addEventListener("click", e => { const b = e.target.closest("[data-go]"); if (b && b.dataset.go !== "present") location.hash = "#" + b.dataset.go; });
    const req = [
      ["Fixed number of payment gateways", "N gateway slots in the engine; never more than N payments at once", "Live: booths and the first live check; test_never_more_busy_gateways_than_N"],
      ["One queue with all users", "Single FIFO deque", "Live: the crowd canvas and the arrival-order check"],
      ["Next user moves to a freed gateway", "_dispatch() runs on every payment completion", "Live: booths refill instantly; test_fifo_order_one_gateway"],
      ["Seat confirmed only after successful payment", "AVAILABLE → HELD (at gateway) → BOOKED on success, released on failure", "Live: held seats while paying; test_seat_confirmed_only_after_payment"],
      ["Transaction consistency, no duplicate allocation", "BEGIN IMMEDIATE, conditional UPDATE, owner-checked confirm, UNIQUE constraint, independent audit", "Why a queue: audit lines and the real-thread test"],
      ["Evaluate against a baseline", "Same trace through three systems", "Why a queue and the core comparison table"],
      ["Wait (average, p95), throughput, utilization, failed, sold out, duplicates", "summary() in the engine", "Experiments: charts and tables"],
      ["Vary gateways, payment time, failure rate, burst size", "app/experiments.py sweeps with paired seeds", "Experiments: sweep buttons and the sizing slider"],
      ["Use the train data", "8,490 trains, search by station, demand model per class", "Book tab and the real-train table"],
      ["Replay real logs if available", "python -m sim.run_experiments --trace log.csv", "README"],
    ];
    $("#reqTable").innerHTML = `<table class="left"><thead><tr><th>Brief says</th><th>Implemented as</th><th>Where you can see it</th></tr></thead><tbody>${req.map(r => `<tr><td class="l">${r[0]}</td><td class="l">${r[1]}</td><td class="l">${r[2]}</td></tr>`).join("")}</tbody></table>`;
    const qa = [
      ["Why can't two users get the same seat?", "Choosing the seat and marking it HELD is one transaction with a conditional UPDATE (WHERE status = AVAILABLE). Confirm only works for the same holder. The bookings table has UNIQUE(train, seat). An audit then compares user records with the database. The real-thread test shows the same SQL without those conditions double-books."],
      ["Why hold the seat only at the gateway?", "So people who are only waiting never lock seats. The lock-only baseline holds on arrival and loses seats to users who never get to pay."],
      ["Does adding gateways always help?", "It cuts waiting roughly in proportion to 1/N, but sales are capped by seats. Without a lock, more gateways mean more overlapping payments and more double bookings."],
      ["Where does demand come from?", "A transparent model: seats × base demand per type × a distance factor × a class factor. The dataset holds timetables only. The trace option replays real arrival logs instead."],
      ["Isn't FIFO unfair to some users?", "It is fair by arrival order and is the sub-theme's discipline. The unfairness metric counts order inversions: 0 for the queue, about 0.45 without it, where retry luck decides."],
      ["Why do the no-queue systems show short waits?", "Wait is counted only for users who reached a gateway. Most never do, which the share-reached chart shows. Short wait there is not a good result."],
      ["What happens on failure or timeout?", "The seat is released to AVAILABLE and the next user takes the gateway. A timeout also keeps the gateway busy for 8 simulated seconds."],
      ["What if someone leaves the queue?", "Not modelled. A claim timeout that skips absent users would handle it."],
    ];
    $("#viva").innerHTML = qa.map(([q, a]) => `<details><summary>${q}</summary><p>${a}</p></details>`).join("");
    $("#limits").innerHTML = ["Payments are simulated: latency 0.5 to 1.5 times the mean, 10% failures and 3% timeouts by default, drawn once per user so every system sees identical outcomes.",
      "Demand per seat is modelled from train type, distance and class. Coach counts per train are synthetic because the dataset has no composition.",
      "The no-queue users retry every 0.2 to 1.0 s for 60 s; the naive system picks a random free seat when it reaches a gateway. These are modelling choices, and the patience sweep is available in the API.",
      "Time is simulated by a discrete-event clock, so experiments run in milliseconds and are exactly repeatable. The live view plays the same clock at 1× to 60×.",
      "One process and one database. Scaling out needs a shared queue and row-level locking. The thread test already exercises real concurrent writers on SQLite."].map(x => `<li>${x}</li>`).join("");
  },
};

/* ============================================================ boot */
Book.init(); Live.init(); Race.init(); Exp.init();
show(location.hash.slice(1) || "book");
