// Voice clone UI. No build step. Design kit: base-design (kit.js).
import { openSheet, closeSheet, toast, slideIn, tabDir, buzz } from "/kit.js";

const $ = (s, r = document) => r.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const cap = (s) => s[0].toUpperCase() + s.slice(1);

// thin outline icons, stroke ≈1.2px at any size (base-design rule)
const I = {
  play: "M7 4v16l13-8z", pause: "M7 5h3v14H7zM14 5h3v14h-3z", wave: "M3 12h2M7 8v8M11 5v14M15 8v8M19 10v4",
  mic: "M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5 11a7 7 0 0 0 14 0M12 18v3",
  download: "M12 3v12M7 10l5 5 5-5M5 21h14", plus: "M12 5v14M5 12h14", x: "M18 6 6 18M6 6l12 12",
  lock: "M6 11h12v10H6zM8 11V7a4 4 0 0 1 8 0v4", "chevron-right": "m9 18 6-6-6-6",
};
const paint = (root = document) => root.querySelectorAll("svg[data-i]").forEach((s) => {
  s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("aria-hidden", "true");
  s.innerHTML = `<path d="${I[s.dataset.i] || ""}"/>`;
});
const setIcon = (btn, name) => { const s = btn?.querySelector("svg[data-i]"); if (s) { s.dataset.i = name; paint(btn); } };
paint();

const api = async (path, opts = {}) => {
  const r = await fetch(path, opts);
  if (!r.ok) { let m = r.statusText; try { m = (await r.json()).detail || m; } catch {} throw new Error(m); }
  return r;
};
const post = (path, body) => api(path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body || {}) });
const fmtDur = (x) => { const s = Math.round(x); return s >= 60 ? `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}` : `${s} s`; };
const fmtWhen = (iso) => {
  if (!iso) return "Time unknown";
  const d = new Date(iso);
  return `${d.toLocaleDateString(undefined, { day: "numeric", month: "short" })}, ${d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}`;
};
const store = { get: (k, d) => { try { return localStorage[k] ?? d; } catch { return d; } }, set: (k, v) => { try { localStorage[k] = v; } catch {} } };

// ---------- tabs ----------
const TABS = ["read", "voice", "recordings"];
let tab = null;
function show(name, animate = true) {
  if (!TABS.includes(name)) name = "read";
  const dir = tab ? tabDir(tab, name, TABS) : 0;
  tab = name;
  for (const t of TABS) $("#" + t).hidden = t !== name;
  document.querySelectorAll("[data-tab]").forEach((b) => (b.dataset.tab === name ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current")));
  if (animate && dir) slideIn($("#" + name), dir);
  if (location.hash.slice(1) !== name) history.replaceState(null, "", "#" + name);
}
document.querySelectorAll("[data-tab]").forEach((b) => (b.onclick = () => { buzz(4); show(b.dataset.tab); scrollTo(0, 0); }));
addEventListener("hashchange", () => show(location.hash.slice(1)));
show(location.hash.slice(1), false);

// ---------- settings: style, delivery, speed ----------
let S = null, style = store.get("style", "natural"), showAll = false;
const knob = { delivery: store.get("delivery", "normal"), speed: store.get("speed", "1") };
const KNOBS = {
  delivery: { title: "Delivery", opts: [["steady", "Steady", "Even and calm"], ["normal", "Normal", "Like the samples"], ["expressive", "Expressive", "More ups and downs, a little less stable"]] },
  speed: { title: "Speed", opts: [["0.9", "Slower", "90 %"], ["1", "Normal", "100 %"], ["1.1", "Faster", "110 %"]] },
};
function paintKnobs() { for (const [k, d] of Object.entries(KNOBS)) $("#v-" + k).textContent = d.opts.find((o) => o[0] === knob[k])?.[1] || ""; }
document.querySelectorAll("[data-knob]").forEach((row) => (row.onclick = () => {
  const k = row.dataset.knob, d = KNOBS[k];
  const s = openSheet({ title: d.title, body: `<div class="group">${d.opts.map(([v, l, h]) =>
    `<button class="li" data-v="${v}"><span class="grow">${l}<small>${h}</small></span>${v === knob[k] ? '<svg class="chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M20 6 9 17l-5-5"/></svg>' : ""}</button>`).join("")}</div>` });
  s.querySelectorAll("[data-v]").forEach((b) => (b.onclick = () => { knob[k] = b.dataset.v; store.set(k, b.dataset.v); player.reset(); paintKnobs(); buzz(4); closeSheet(); }));
}));
paintKnobs();

// ---------- state ----------
async function refresh() {
  try { S = await (await api("/api/state")).json(); } catch (e) { $("#engine").textContent = e.message; return; }
  const e = S.engine, c = S.clone;
  const have = c && e.cloning ? Object.keys(c.styles || {}) : [];
  const voices = [...have, ...(have.length ? [] : ["stock"])];
  if (!voices.includes(style)) style = voices[0];
  $("#engine").textContent = !e.ready ? (e.loading ? "Loading model" : "Model not loaded") : "";
  $("#unlock").hidden = !(e.ready && !e.cloning);

  const seg = $("#styles"); seg.innerHTML = "";
  for (const k of voices) {
    const b = document.createElement("button");
    b.textContent = k === "stock" ? "Stock voice" : cap(k); b.setAttribute("role", "radio");
    b.setAttribute("aria-pressed", String(k === style)); b.setAttribute("aria-checked", String(k === style));
    b.onclick = () => { style = k; store.set("style", k); player.reset(); buzz(4); refresh(); };
    seg.append(b);
  }
  player.ui();
  if (!player.list.length && !player.playing) $("#pstatus").textContent = !e.ready ? "Loading the voice model" : style === "stock" ? (c ? "Unlock to hear your own voice. This is a stock voice." : "Stock voice until you build yours") : "";

  // voice
  $("#voiceempty").hidden = !!c; $("#voicebody").hidden = !c; $("#zip").hidden = !c;
  if (c) {
    $("#nsec").textContent = `${Math.round(c.clean_seconds)} s`;
    const used = c.sources.filter((s) => s.used).length;
    $("#nmeta").textContent = `of clean speech, ${c.clips} phrases from ${used} recording${used === 1 ? "" : "s"}`;
    const refs = $("#refs"); refs.innerHTML = "";
    for (const [k, v] of Object.entries(c.styles)) {
      const d = document.createElement("div"); d.className = "li ref";
      d.innerHTML = `<button class="round" aria-label="Hear the ${k} sample"><svg data-i="play"></svg></button><span class="grow">${cap(k)}<small>${Math.round(v.seconds)} s. ${esc(v.about)}</small></span>`;
      d.querySelector("button").onclick = (ev) => playRef(`/api/clone/ref_${k}.wav`, ev.currentTarget);
      refs.append(d);
    }
    paint(refs);
  }
  $("#skiprow").hidden = !S.skip_before;
  $("#skiplabel").textContent = `Only recordings made after ${S.skip_before}`;
  const run = S.build.running;
  $("#build").textContent = run ? "Stop" : !S.sources.length ? "Add recordings" : c ? "Rebuild" : "Build my voice";
  $("#build").className = `btn btn-lg ${!c || run ? "btn-primary" : "btn-secondary"}`;
  $("#buildbox").hidden = !(run || S.build.error);
  $("#log").textContent = S.build.log.map((l) => l.replace(/^\d\d:\d\d:\d\d /, "")).join("\n") + (S.build.error && !run ? `\n${S.build.error}` : "");
  if (run) $("#log").scrollTop = 1e6;

  // recordings
  const src = S.sources;
  $("#nrec").textContent = src.length ? `${src.length}, ${Math.round(src.reduce((a, s) => a + (s.seconds || 0), 0) / 60)} min` : "";
  $("#recempty").hidden = src.length > 0; $("#reclist").hidden = !src.length;
  $("#inbox").hidden = !S.inbox; $("#inbox").textContent = `Import ${S.inbox} waiting`;
  const list = $("#reclist"); list.innerHTML = "";
  const usedBy = new Map((c?.sources || []).map((s) => [s.id, s]));
  for (const s of showAll ? src : src.slice(0, 12)) {
    const u = usedBy.get(s.id);
    const bits = [fmtWhen(s.recorded_at), fmtDur(s.seconds || 0)];
    if (s.late === false) bits.push(`before ${S.skip_before}`);
    if (u) bits.push(u.used ? `${u.phrases} phrases kept` : u.why);
    const row = document.createElement("div"); row.className = "li rec" + (s.late === false ? " skipped" : "");
    row.innerHTML = `<button class="round" aria-label="Play recording"><svg data-i="play"></svg></button>
      <span class="grow"><span></span><small>${esc(bits.join(", "))}</small></span>
      <button class="x" aria-label="Remove recording"><svg data-i="x"></svg></button>`;
    row.querySelector(".grow > span").textContent = s.name;
    row.querySelector(".round").onclick = (ev) => playRef(`/api/sources/${s.id}/audio`, ev.currentTarget);
    row.querySelector(".x").onclick = async () => {
      await api(`/api/sources/${s.id}`, { method: "DELETE" }); buzz(14); refresh();
      toast("Recording removed", async () => { await api(`/api/sources/${s.id}/restore`, { method: "POST" }); refresh(); });
    };
    list.append(row);
  }
  paint(list);
  $("#more").hidden = src.length <= 12;
  $("#more").textContent = showAll ? "Show fewer" : `Show all ${src.length}`;
}
$("#more").onclick = () => { showAll = !showAll; refresh(); };
setInterval(() => { if (S?.build.running || S?.engine.loading || !S?.engine.ready) refresh(); }, 2500);

// one shared <audio> for samples and recordings
const audio = new Audio(); let audioBtn = null;
function playRef(url, btn) {
  if (audioBtn === btn && !audio.paused) { audio.pause(); return; }
  player.pause(); audio.src = url; audio.play(); setIcon(audioBtn, "play"); audioBtn = btn; setIcon(btn, "pause");
}
audio.onended = audio.onpause = () => setIcon(audioBtn, "play");

// ---------- reader: split text, make sentences ahead, play in order ----------
function chunks(text) {
  const parts = text.replace(/\s+/g, " ").trim().match(/[^.!?…]+[.!?…]+["')\]]*\s*|[^.!?…]+$/g) || [];
  const out = []; let cur = "";
  for (const p of parts) {
    if ((cur + p).length > 380 && cur) { out.push(cur.trim()); cur = ""; }
    cur += p;
    if (cur.length >= 60) { out.push(cur.trim()); cur = ""; }
  }
  if (cur.trim()) out.push(cur.trim());
  return out;
}
const player = {
  ctx: null, list: [], bufs: [], i: 0, playing: false, key: "", src: null, made: 0, took: 0,
  reset() { this.stop(); this.list = []; this.bufs = []; this.key = ""; $("#dl").disabled = true; },
  stop() { try { this.src?.stop(); } catch {} this.src = null; this.playing = false; this.ui(); },
  pause() { if (this.playing) { this.ctx.suspend(); this.playing = false; this.ui(); } },
  async toggle() {
    audio.pause();
    const text = $("#text").value.trim(); if (!text) return;
    const key = [style, knob.delivery, knob.speed, text].join("|");
    if (key !== this.key) { this.reset(); this.key = key; this.list = chunks(text); this.bufs = new Array(this.list.length); this.i = 0; this.made = 0; this.took = 0; }
    this.ctx ||= new AudioContext();
    if (this.playing) return this.pause();
    if (this.ctx.state === "suspended") await this.ctx.resume();
    this.playing = true; this.ui();
    if (!this.src) { if (this.i >= this.list.length) this.i = 0; this.next(); }
    this.fill();
  },
  async make(i) {
    if (this.bufs[i]) return this.bufs[i];
    const key = this.key;
    const p = (async () => {
      const r = await post("/api/speak", { text: this.list[i], style, delivery: knob.delivery, speed: +knob.speed });
      this.took += +r.headers.get("x-render-seconds") || 0;
      const b = await this.ctx.decodeAudioData(await r.arrayBuffer());
      if (key === this.key) { this.made++; this.ui(); }
      return b;
    })();
    this.bufs[i] = p; p.catch(() => { if (this.bufs[i] === p) this.bufs[i] = undefined; });
    return p;
  },
  fill() { for (let j = this.i; j < Math.min(this.list.length, this.i + 3); j++) this.make(j).catch(() => {}); },
  async next() {
    const key = this.key, i = this.i;
    if (i >= this.list.length) { this.stop(); this.i = 0; $("#pstatus").textContent = `Done, ${this.list.length} part${this.list.length === 1 ? "" : "s"}`; return; }
    let buf;
    try { if (!(this.bufs[i] instanceof AudioBuffer)) $("#pstatus").textContent = "Making the first sentence"; buf = await this.make(i); }
    catch (e) { this.stop(); $("#pstatus").textContent = e.message; return; }
    if (key !== this.key || (!this.playing && this.ctx.state !== "suspended")) return;
    this.bufs[i] = buf;
    const s = this.ctx.createBufferSource(); s.buffer = buf; s.connect(this.ctx.destination);
    s.onended = () => { if (this.src !== s) return; this.src = null; this.i++; this.fill(); this.next(); };
    this.src = s; s.start(); this.ui();
  },
  ui() {
    $("#play span").textContent = this.playing ? "Pause" : this.src ? "Resume" : "Play";
    setIcon($("#play"), this.playing ? "pause" : "play");
    if (this.list.length) {
      const sec = this.bufs.filter((b) => b instanceof AudioBuffer).reduce((a, b) => a + b.duration, 0);
      const speed = this.took ? `, made ${(sec / this.took).toFixed(1)}× faster than it plays` : "";
      if (this.playing || this.src) $("#pstatus").textContent = `Part ${Math.min(this.i + 1, this.list.length)} of ${this.list.length}${speed}`;
      $("#dl").disabled = false;
    }
    if (S) $("#play").disabled = !S.engine.ready && !this.playing;
  },
  async download() {
    if (!this.list.length) return;
    this.ctx ||= new AudioContext();
    $("#dl").disabled = true; $("#pstatus").textContent = "Making the rest for the download";
    try {
      const bufs = []; for (let j = 0; j < this.list.length; j++) { bufs.push(await this.make(j)); this.bufs[j] = bufs[j]; }
      const sr = bufs[0].sampleRate, gap = Math.round(sr * 0.15);
      const n = bufs.reduce((a, b) => a + b.length + gap, 0), pcm = new Int16Array(n); let o = 0;
      for (const b of bufs) { const d = b.getChannelData(0); for (let k = 0; k < d.length; k++) pcm[o++] = Math.max(-1, Math.min(1, d[k])) * 32767; o += gap; }
      const head = new DataView(new ArrayBuffer(44)); const w = (p, s) => [...s].forEach((ch, k) => head.setUint8(p + k, ch.charCodeAt(0)));
      w(0, "RIFF"); head.setUint32(4, 36 + n * 2, true); w(8, "WAVEfmt "); head.setUint32(16, 16, true); head.setUint16(20, 1, true); head.setUint16(22, 1, true);
      head.setUint32(24, sr, true); head.setUint32(28, sr * 2, true); head.setUint16(32, 2, true); head.setUint16(34, 16, true); w(36, "data"); head.setUint32(40, n * 2, true);
      const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([head, pcm], { type: "audio/wav" }));
      a.download = `my-voice-${style}-${new Date().toISOString().slice(0, 16).replace(/[:T]/g, "")}.wav`; a.click();
      $("#pstatus").textContent = "Downloaded";
    } catch (e) { $("#pstatus").textContent = e.message; }
    $("#dl").disabled = false;
  },
};
$("#play").onclick = () => { buzz(8); player.toggle(); };
$("#dl").onclick = () => player.download();
$("#text").addEventListener("input", () => { if (!player.playing) player.reset(); });

// ---------- unlock (Pocket TTS cloning weights are gated on Hugging Face) ----------
$("#unlock").onclick = () => {
  const s = openSheet({
    title: "Unlock your voice",
    body: `<ol>
      <li>Open <a href="https://huggingface.co/kyutai/pocket-tts" target="_blank" rel="noopener">kyutai/pocket-tts</a>, sign in and accept the terms.</li>
      <li>Make a token with Read access at <a href="https://huggingface.co/settings/tokens" target="_blank" rel="noopener">Settings, Tokens</a>.</li>
      <li>Paste it here. It is saved on the computer that runs this app, nowhere else.</li></ol>
      <label class="field"><span class="label">Token</span><input id="tok" class="input" type="password" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="hf_..." enterkeyhint="done"></label>`,
    foot: `<button class="btn btn-primary btn-lg btn-block" id="tokgo">Unlock</button>`,
  });
  const go = async () => {
    try { await post("/api/hf-token", { token: $("#tok", s).value }); closeSheet(); toast("Unlocking, this takes about a minute"); }
    catch (err) { toast(err.message); }
    refresh();
  };
  $("#tokgo", s).onclick = go;
  $("#tok", s).onkeydown = (e) => { if (e.key === "Enter") go(); };
};

// ---------- voice ----------
$("#build").onclick = async () => {
  try {
    if (!S.sources.length && !S.build.running) return show("recordings");
    if (S.build.running) await post("/api/build/stop");
    else { await post("/api/build", { after_only: !!S.skip_before && $("#late").checked }); player.reset(); }
  } catch (e) { toast(e.message); }
  refresh();
};
$("#hero").onclick = async () => {
  const c = S.clone, clips = await (await api("/api/clips")).json();
  const drops = Object.entries(c.dropped || {}).sort((a, b) => b[1] - a[1]);
  const fillers = c.sources.reduce((a, s) => a + (s.fillers_cut || 0), 0);
  const srcName = Object.fromEntries(S.sources.map((s) => [s.id, s.name]));
  const row = (k, v) => `<dt>${esc(k)}</dt><dd class="num">${esc(v)}</dd>`;
  const s = openSheet({
    title: "How your voice was made", full: true,
    body: `<div class="made"><p class="label">${fmtWhen(c.finished)}, took ${fmtDur(c.build_seconds)}</p>
      <h3>Kept</h3><dl class="dl2">${row("Clean speech", `${Math.round(c.clean_seconds)} s`)}${row("Phrases", c.clips)}${row("Recordings used", c.sources.filter((x) => x.used).length)}</dl>
      <h3>Cut out</h3><dl class="dl2">${row("Fillers (uh, um)", fillers)}${drops.map(([k, v]) => row(cap(k), v)).join("")}</dl>
      <h3>Recordings</h3><dl class="dl2">${c.sources.map((x) => row(x.name, x.used ? `${x.phrases} kept` : x.why || "")).join("")}</dl>
      <h3>Best phrases</h3><div class="group">${clips.sort((a, b) => b.quality - a.quality).slice(0, 10).map((k) =>
        `<div class="li ref"><button class="round" data-f="${esc(k.file)}" aria-label="Play phrase"><svg data-i="play"></svg></button><span class="grow">${esc(k.text)}<small>${k.seconds} s, ${esc(srcName[k.source] || "")}</small></span></div>`).join("")}</div></div>`,
  });
  paint(s);
  s.querySelectorAll("[data-f]").forEach((b) => (b.onclick = () => playRef(`/api/clone/clips/${b.dataset.f.replace(".wav", "")}.wav`, b)));
};

// ---------- recordings ----------
async function upload(files, origin = "upload", times) {
  const fd = new FormData();
  for (const f of files) fd.append("files", f, f.name);
  fd.append("times", JSON.stringify(times || [...files].map((f) => (f.lastModified ? new Date(f.lastModified).toISOString() : null))));
  fd.append("origin", origin);
  toast(`Adding ${files.length} file${files.length > 1 ? "s" : ""}`);
  try { const r = await (await api("/api/sources", { method: "POST", body: fd })).json(); toast(`Added ${r.added.length}`); }
  catch (e) { toast(e.message); }
  refresh();
}
$("#files").onchange = (e) => { if (e.target.files.length) upload(e.target.files); e.target.value = ""; };
$("#inbox").onclick = async () => { const r = await (await post("/api/inbox/import")).json(); toast(`Imported ${r.added.length}`); refresh(); };

let rec = null;
$("#rec").onclick = async () => {
  if (rec) { rec.stop(); return; }
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } }); }
  catch { toast("Microphone blocked. Allow it in the browser settings."); return; }
  const mr = new MediaRecorder(stream), parts = [], t0 = Date.now(), started = new Date().toISOString();
  mr.ondataavailable = (e) => parts.push(e.data);
  const tick = setInterval(() => ($("#rec span").textContent = `Stop, ${fmtDur((Date.now() - t0) / 1000)}`), 500);
  mr.onstop = () => {
    clearInterval(tick); stream.getTracks().forEach((t) => t.stop()); rec = null;
    $("#rec").classList.remove("on"); $("#rec span").textContent = "Record";
    const type = mr.mimeType || "audio/webm", ext = type.includes("mp4") ? "m4a" : "webm";
    upload([new File(parts, `Recording ${new Date().toLocaleString()}.${ext}`, { type })], "record", [started]);
  };
  mr.start(1000); rec = mr; $("#rec").classList.add("on"); buzz(12);
};

refresh();
