/* ============================================================
   Multi-Core Password Cracker — front-end (premium UI)
   Connects to the Flask SSE stream, animates one card per worker
   (odometer / word readout + slice progress + live rate), drives
   the live speed control, the race speedup panel, and the
   strong-scaling chart. Backend SSE contract is unchanged.
   ============================================================ */

const DEFAULT_CHARSET = "abcdefghijklmnopqrstuvwxyz0123456789!@#_-";

const el  = (id) => document.getElementById(id);
const fmt = (n) => Math.round(n).toLocaleString();

// --- DOM refs ---------------------------------------------------------
const targetEl   = el("target");
const charsetEl  = el("charset");
const workersEl  = el("workers");
const modeEl     = el("mode");
const algoEl     = el("algo");
const attackEl   = el("attack");
const speedEl    = el("speed");
const speedVal   = el("speed-val");
const speedField = el("speed-field");
const startBtn   = el("start");
const stopBtn    = el("stop");
const scalingBtn = el("scaling-btn");
const grid       = el("worker-grid");

const liveChip   = el("live-chip");
const liveLabel  = el("live-label");

const hashPanel  = el("hash-panel");
const hashAlgoEl = el("hash-algo"), hashPlainEl = el("hash-plain"), hashDigestEl = el("hash-digest");

const scalingPanel  = el("scaling-panel");
const scalingStatus = el("scaling-status");
const scalingChart  = el("scaling-chart");
const scalingTable  = el("scaling-table");
const scalingNote   = el("scaling-note");

const statSpace   = el("stat-space");
const statChecked = el("stat-checked");
const statElapsed = el("stat-elapsed");
const statStatus  = el("stat-status");

const speedupPanel = el("speedup-panel");
const barSeq = el("bar-seq"), barPar = el("bar-par");
const seqTimeEl = el("seq-time"), parTimeEl = el("par-time"), speedupValEl = el("speedup-val");

const winnerBanner = el("winner-banner");
const winnerText   = el("winner-text");

charsetEl.value = DEFAULT_CHARSET;

// --- runtime state ----------------------------------------------------
let source = null;
let cards = [];
let charset = "", length = 0, attack = "brute";
let totalSpace = 0;
let checkedByWorker = [];
let running = false;
let timer = null, startedAt = 0;
let checkedAnim = { cur: 0, target: 0, raf: null };
let winnerTimeout = null;

// ─── slider fill + live speed ─────────────────────────────────────────
function paintSlider() {
  const min = +speedEl.min, max = +speedEl.max, v = +speedEl.value;
  speedEl.style.setProperty("--fill", ((v - min) / (max - min) * 100) + "%");
}
paintSlider();

speedEl.addEventListener("input", () => {
  speedVal.textContent = speedEl.value;
  paintSlider();
  if (running) {
    fetch("/speed", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ value: Number(speedEl.value) }),
    }).catch(() => {});
  }
});

// race mode has no slow-mo throttle → grey out the slider
modeEl.addEventListener("change", () => {
  const race = modeEl.value === "race";
  speedField.style.opacity = race ? 0.4 : 1;
  speedEl.disabled = race;
});

startBtn.addEventListener("click", start);
stopBtn.addEventListener("click", stop);
scalingBtn.addEventListener("click", runScalingStudy);
targetEl.addEventListener("keydown", (e) => { if (e.key === "Enter" && !running) start(); });

// ─── live chip ────────────────────────────────────────────────────────
function setLive(label, cls) {
  liveLabel.textContent = label;
  liveChip.className = "live-chip" + (cls ? " " + cls : "");
}

// ─── start / stop ─────────────────────────────────────────────────────
function start() {
  if (running) return;
  const target = targetEl.value;
  if (!target) { flashStatus("type a password"); targetEl.focus(); return; }

  const params = new URLSearchParams({
    target,
    charset: charsetEl.value,
    workers: workersEl.value,
    mode: modeEl.value,
    speed: speedEl.value,
    algo: algoEl.value,
    attack: attackEl.value,
  });

  resetView();
  running = true;
  startBtn.disabled = true;
  stopBtn.disabled = false;
  statStatus.textContent = "spawning";
  setLive("spawning", "active");
  startedAt = performance.now();
  timer = setInterval(tickElapsed, 100);

  source = new EventSource("/stream?" + params.toString());
  source.addEventListener("init", onInit);
  source.addEventListener("progress", onProgress);
  source.addEventListener("baseline", onBaseline);
  source.addEventListener("complete", onComplete);
  source.addEventListener("error", onServerError);
  source.onerror = () => { /* network drop / normal stream end */ };
}

function stop() {
  fetch("/stop", { method: "POST" }).catch(() => {});
  finish("stopped");
  setLive("stopped", "error");
}

function finish(statusText) {
  running = false;
  if (source) { source.close(); source = null; }
  if (timer) { clearInterval(timer); timer = null; }
  startBtn.disabled = false;
  stopBtn.disabled = true;
  if (statusText) statStatus.textContent = statusText;
}

// ─── SSE handlers ─────────────────────────────────────────────────────
function onServerError(e) {
  const d = JSON.parse(e.data);
  flashStatus("error");
  setLive("error", "error");
  finish("error");
  banner("⚠ " + d.message, "nomatch");
}

function onInit(e) {
  const d = JSON.parse(e.data);
  charset = d.charset;
  length = d.length;
  attack = d.attack || "brute";
  totalSpace = d.total;
  checkedByWorker = new Array(d.workers).fill(0);

  countTo(statSpace, d.total, attack === "dict" ? " words" : "");
  statStatus.textContent = d.mode === "race" ? "racing" : "cracking";
  setLive(d.mode === "race" ? "racing" : "cracking", "active");

  hashPanel.hidden = false;
  hashAlgoEl.textContent = d.algo;
  hashPlainEl.textContent = "•".repeat(d.length);
  hashDigestEl.textContent = d.targetHash;

  buildCards(d.slices);
}

function onProgress(e) {
  const m = JSON.parse(e.data);
  const card = cards[m.id];
  if (!card) return;
  checkedByWorker[m.id] = m.checked;

  if (m.candidate != null) {
    if (card.kind === "dict") setWord(card, m.candidate);
    else setReels(card, m.candidate);
  }
  card.checkedEl.textContent = fmt(m.checked);

  // live per-worker rate (candidates/sec)
  const now = performance.now();
  if (card.lastT != null) {
    const dt = (now - card.lastT) / 1000;
    const dc = m.checked - card.lastC;
    if (dt > 0.12 && dc >= 0) {
      const rate = dc / dt;
      card.rateEl.textContent = (rate >= 1000 ? (rate / 1000).toFixed(1) + "k" : Math.round(rate)) + "/s";
      card.lastT = now; card.lastC = m.checked;
    }
  } else { card.lastT = now; card.lastC = m.checked; }

  const pct = Math.min(100, (m.checked / card.size) * 100);
  card.barEl.style.width = pct.toFixed(1) + "%";

  setLed(card, m.status);
  if (m.status === "found") markFound(card, m.candidate);
  else if (m.status === "stopped") card.root.classList.add("stopped");
  else if (m.status === "done") card.root.classList.add("done");

  updateChecked();
}

function onBaseline() {
  statStatus.textContent = "timing baseline";
  setLive("timing baseline", "active");
}

function onComplete(e) {
  const d = JSON.parse(e.data);
  updateChecked();
  if (d.speedup != null) showSpeedup(d.seqTime, d.parTime, d.speedup);

  if (d.winner != null) {
    const pw = cards[d.winner] ? cards[d.winner].lastGuess : targetEl.value;
    banner(`Cracked “${pw}” — worker #${d.winner} in ${d.parTime.toFixed(3)}s`);
    finish("cracked");
    setLive("cracked", "done");
  } else {
    banner("Search space exhausted — no match", "nomatch");
    finish("no match");
    setLive("no match", "done");
  }
}

// ─── card construction / animation ────────────────────────────────────
function buildCards(slices) {
  grid.innerHTML = "";
  cards = [];
  const unit = attack === "dict" ? "words" : "idx";
  slices.forEach((slice, i) => {
    const root = document.createElement("div");
    root.className = "card";
    root.style.animationDelay = (i * 55) + "ms";
    const faceHtml = attack === "dict"
      ? `<div class="word-display">—</div>`
      : `<div class="odometer"></div><div class="guess-line">trying <b>—</b></div>`;
    root.innerHTML = `
      <div class="card-head">
        <span class="card-id">worker #${i}</span>
        <span class="led"></span>
      </div>
      ${faceHtml}
      <div class="card-bar"><div></div></div>
      <div class="card-meta">
        <span>${unit} ${fmt(slice.start)}–${fmt(slice.end)}</span>
        <span><span class="card-rate">0/s</span> · <span class="checked">0</span></span>
      </div>`;
    grid.appendChild(root);

    const card = {
      root, kind: attack,
      size: Math.max(1, slice.size),
      led: root.querySelector(".led"),
      barEl: root.querySelector(".card-bar > div"),
      checkedEl: root.querySelector(".checked"),
      rateEl: root.querySelector(".card-rate"),
      lastGuess: "", lastT: null, lastC: 0,
    };

    if (attack === "dict") {
      card.wordEl = root.querySelector(".word-display");
    } else {
      const odo = root.querySelector(".odometer");
      const reels = [];
      for (let c = 0; c < length; c++) {
        const r = document.createElement("div");
        r.className = "reel";
        r.textContent = charset[0];
        odo.appendChild(r);
        reels.push(r);
      }
      card.reels = reels;
      card.guessEl = root.querySelector(".guess-line b");
      card.prev = new Array(length).fill(null);
    }
    cards.push(card);
  });
}

function setWord(card, word) {
  card.lastGuess = word;
  card.wordEl.textContent = word;
  card.wordEl.classList.remove("roll");
  void card.wordEl.offsetWidth;
  card.wordEl.classList.add("roll");
}

function setReels(card, candidate) {
  card.lastGuess = candidate;
  card.guessEl.textContent = candidate;
  card.guessEl.parentElement.classList.remove("flicker");
  void card.guessEl.offsetWidth;
  card.guessEl.parentElement.classList.add("flicker");
  for (let i = 0; i < card.reels.length; i++) {
    const ch = candidate[i];
    if (ch !== card.prev[i]) {
      const reel = card.reels[i];
      reel.textContent = ch;
      reel.classList.remove("roll");
      void reel.offsetWidth;
      reel.classList.add("roll");
      card.prev[i] = ch;
    }
  }
}

function setLed(card, status) { card.led.className = "led " + status; }

function markFound(card, candidate) {
  card.root.classList.add("found");
  if (card.kind === "dict") card.wordEl.textContent = candidate;
  else card.guessEl.textContent = candidate;
  card.barEl.style.width = "100%";
}

// ─── stats / count-up ─────────────────────────────────────────────────
function updateChecked() {
  const total = checkedByWorker.reduce((a, b) => a + b, 0);
  checkedAnim.target = total;
  if (!checkedAnim.raf) stepChecked();
}
function stepChecked() {
  const a = checkedAnim;
  a.cur += (a.target - a.cur) * 0.25;
  if (Math.abs(a.target - a.cur) < 1) { a.cur = a.target; statChecked.textContent = fmt(a.cur); a.raf = null; return; }
  statChecked.textContent = fmt(a.cur);
  a.raf = requestAnimationFrame(stepChecked);
}

function countTo(node, value, suffix) {
  const t0 = performance.now(), dur = 700;
  (function frame(now) {
    const p = Math.min(1, (now - t0) / dur);
    const e = 1 - Math.pow(1 - p, 3);
    node.textContent = fmt(value * e) + (suffix || "");
    if (p < 1) requestAnimationFrame(frame);
  })(t0);
}

function tickElapsed() {
  statElapsed.textContent = ((performance.now() - startedAt) / 1000).toFixed(1) + "s";
}

function showSpeedup(seq, par, factor) {
  speedupPanel.hidden = false;
  const max = Math.max(seq, par) || 1;
  requestAnimationFrame(() => {
    barSeq.style.width = (seq / max * 100) + "%";
    barPar.style.width = (par / max * 100) + "%";
  });
  seqTimeEl.textContent = seq.toFixed(3) + "s";
  parTimeEl.textContent = par.toFixed(3) + "s";
  speedupValEl.textContent = factor.toFixed(2) + "×";
  speedupPanel.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

// ─── misc UI ──────────────────────────────────────────────────────────
function resetView() {
  grid.innerHTML = `<div class="placeholder"><div class="ph-mark"><span></span><span></span><span></span><span></span></div><p>initialising workers…</p></div>`;
  speedupPanel.hidden = true;
  winnerBanner.hidden = true;
  if (winnerTimeout) { clearTimeout(winnerTimeout); winnerTimeout = null; }
  checkedAnim = { cur: 0, target: 0, raf: null };
  statChecked.textContent = "0";
  statElapsed.textContent = "0.0s";
}

function banner(text, cls) {
  winnerText.textContent = text;
  winnerBanner.className = "winner-banner" + (cls ? " " + cls : "");
  winnerBanner.hidden = false;
  if (winnerTimeout) clearTimeout(winnerTimeout);
  winnerTimeout = setTimeout(() => { winnerBanner.hidden = true; }, 7000);
}

function flashStatus(text) { statStatus.textContent = text; }

// ─── scaling study ────────────────────────────────────────────────────
async function runScalingStudy() {
  if (running) { flashStatus("stop the run first"); return; }
  scalingBtn.disabled = true;
  scalingPanel.hidden = false;
  scalingStatus.textContent = "running sweep — timing a fixed hash workload at each core count…";
  scalingChart.innerHTML = "";
  scalingTable.innerHTML = "";
  scalingNote.textContent = "";
  scalingPanel.scrollIntoView({ behavior: "smooth", block: "nearest" });

  const params = new URLSearchParams({
    charset: charsetEl.value,
    algo: algoEl.value,
    length: String((targetEl.value || "xxxx").length),
  });
  try {
    const res = await fetch("/scaling?" + params.toString());
    const d = await res.json();
    if (!d.ok) { scalingStatus.textContent = "error: " + (d.error || "failed"); scalingBtn.disabled = false; return; }
    renderScaling(d);
    scalingStatus.textContent =
      `done · hashed ${fmt(d.work)} candidates per run · ${d.algo.toUpperCase()} · ${d.cores} cores`;
  } catch (err) {
    scalingStatus.textContent = "error: " + err;
  }
  scalingBtn.disabled = false;
}

function renderScaling(d) {
  const r = d.results;
  const maxW = r[r.length - 1].workers;
  const f = d.serialFraction;

  const W = 560, H = 320, m = { l: 50, r: 18, t: 20, b: 46 };
  const pw = W - m.l - m.r, ph = H - m.t - m.b;
  const X = (w) => m.l + ((w - 1) / (maxW - 1 || 1)) * pw;
  const Y = (s) => m.t + ph - (s / (maxW || 1)) * ph;
  const path = (arr) => arr.map(([w, s], i) => `${i ? "L" : "M"}${X(w).toFixed(1)} ${Y(s).toFixed(1)}`).join(" ");

  const ideal = [[1, 1], [maxW, maxW]];
  const amd = [];
  for (let w = 1; w <= maxW; w++) amd.push([w, 1 / (f + (1 - f) / w)]);
  const meas = r.map((x) => [x.workers, x.speedup]);

  // measured length for draw animation
  let len = 0;
  for (let i = 1; i < meas.length; i++) {
    const dx = X(meas[i][0]) - X(meas[i - 1][0]);
    const dy = Y(meas[i][1]) - Y(meas[i - 1][1]);
    len += Math.hypot(dx, dy);
  }
  const areaPath = path(meas) + ` L${X(meas[meas.length - 1][0]).toFixed(1)} ${(m.t + ph).toFixed(1)} L${X(meas[0][0]).toFixed(1)} ${(m.t + ph).toFixed(1)} Z`;

  let grid = "", yticks = "";
  const step = maxW <= 4 ? 1 : maxW <= 8 ? 2 : 4;
  for (let s = 0; s <= maxW; s += step) {
    const y = Y(s);
    grid += `<line x1="${m.l}" y1="${y}" x2="${W - m.r}" y2="${y}" class="grid"/>`;
    yticks += `<text x="${m.l - 9}" y="${y + 4}" class="tick ytick">${s}×</text>`;
  }
  let xticks = "";
  r.forEach((x) => { xticks += `<text x="${X(x.workers)}" y="${H - m.b + 20}" class="tick xtick">${x.workers}</text>`; });

  const dots = meas.map(([w, s], i) =>
    `<circle cx="${X(w).toFixed(1)}" cy="${Y(s).toFixed(1)}" r="5" class="dot pop" style="animation-delay:${900 + i * 70}ms"><title>${w} workers: ${s.toFixed(2)}×</title></circle>`).join("");

  scalingChart.innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" class="scaling-svg" role="img" aria-label="Speedup versus workers">
      <defs>
        <linearGradient id="measGrad" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0%" stop-color="#22d3ee"/><stop offset="55%" stop-color="#8b5cf6"/><stop offset="100%" stop-color="#a855f7"/>
        </linearGradient>
        <linearGradient id="areaGrad" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="rgba(139,92,246,.35)"/><stop offset="100%" stop-color="rgba(139,92,246,0)"/>
        </linearGradient>
      </defs>
      ${grid}
      <line x1="${m.l}" y1="${m.t}" x2="${m.l}" y2="${H - m.b}" class="axis"/>
      <line x1="${m.l}" y1="${H - m.b}" x2="${W - m.r}" y2="${H - m.b}" class="axis"/>
      ${yticks}${xticks}
      <text x="${m.l + pw / 2}" y="${H - 8}" class="axis-label">workers (processes)</text>
      <text transform="translate(15,${m.t + ph / 2}) rotate(-90)" class="axis-label">speedup</text>
      <path d="${areaPath}" class="area-meas"/>
      <path d="${path(ideal)}" class="line-ideal"/>
      <path d="${path(amd)}" class="line-amdahl"/>
      <path d="${path(meas)}" class="line-meas draw" style="--len:${len.toFixed(1)}"/>
      ${dots}
    </svg>
    <div class="legend">
      <span><i class="sw meas"></i>measured</span>
      <span><i class="sw ideal"></i>ideal (linear)</span>
      <span><i class="sw amdahl"></i>Amdahl's law</span>
    </div>`;

  let rows = "<tr><th>Workers</th><th>Time</th><th>Speedup</th><th>Efficiency</th></tr>";
  r.forEach((x) => {
    rows += `<tr><td>${x.workers}</td><td>${x.time.toFixed(3)}s</td>` +
            `<td>${x.speedup.toFixed(2)}×</td><td>${(x.efficiency * 100).toFixed(0)}%</td></tr>`;
  });
  scalingTable.innerHTML = rows;

  const maxTheo = f > 0 ? (1 / f).toFixed(1) + "×" : "∞";
  scalingNote.innerHTML =
    `Estimated serial fraction <b>f ≈ ${(f * 100).toFixed(1)}%</b>. ` +
    `By Amdahl's law the speedup ceiling (infinite cores) is <b>${maxTheo}</b>. ` +
    `Efficiency falls as workers grow because process-spawn and queue overhead ` +
    `is a fixed serial cost spread over less work per core.`;
}
