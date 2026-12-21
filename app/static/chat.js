// chat.js: the co-design client. The server interprets each message (POST /chat, app/assistant.py) and returns the
// updated design document; this page owns that document, its undo history, image assets (kept in the browser),
// page settings, the selection made on the preview, and image import (importer.js + POST /import/analyse).
// The dissertation-faithful version is preserved at the v0.1-prototype tag.
(function () {
  const ORIGIN = window.location.origin;
  const STORE_KEY = "pcd.poster.v1";
  const SETTINGS_KEY = "pcd.settings.v1";
  const HISTORY_LIMIT = 60;
  const FORMATS = { A6: [105, 148], A5: [148, 210], A4: [210, 297], A3: [297, 420], A2: [420, 594], A1: [594, 841],
                    DL: [99, 210], SQ: [200, 200], RB: [850, 2000], BN: [3000, 1000] };
  const ROLE_FIELD = { title: "event_title", tagline: "tagline", description: "event_description", org: "organisation_name",
    cta: "call_to_action", footer: "footer_note", alert: "alert_text", venue: "location" };
  const LABELS = { title: "Title", tagline: "Tagline", org: "Organiser", logo: "Logo", alert: "Banner", image: "Picture",
    details: "Event details", date: "Date", time: "Time", venue: "Venue", when: "Date & time", description: "Description",
    cta: "Button", menu: "Menu", footer: "Footer note", datebig: "Big date" };
  const $ = id => document.getElementById(id);
  const ui = {
    chatLog: $("chatLog"), form: $("chatForm"), input: $("msgInput"), send: $("btnSend"), chips: $("chips"),
    download: $("btnDownload"), pdf: $("btnPdf"), status: $("statusText"), frame: $("posterFrame"),
    btnNew: $("btnNew"), fmt: $("fmtSelect"), orient: $("orientSelect"), bleed: $("bleedInput"), safe: $("safeInput"),
    dpi: $("dpiSelect"), colour: $("colourSelect"), guides: $("guidesToggle"), custom: $("customSize"), customW: $("customW"), customH: $("customH"),
    note: $("exportNote"), file: $("fileInput"), attach: $("btnAttach"), selPill: $("selection"), selText: $("selectionText"),
    selClear: $("selectionClear"), undo: $("btnUndo"), redo: $("btnRedo"), drop: $("dropHint"),
  };

  let poster = load(STORE_KEY) || {};
  let lastAssistant = "";
  let exportTimer = null;
  let selected = null;
  let pending = null;            // an uploaded image waiting for "rebuild / background / picture / logo"
  let turn = 0;
  const past = [], future = [];
  let assets = {};               // id -> dataURL (persisted in IndexedDB, never sent to the server)

  function load(k) { try { return JSON.parse(localStorage.getItem(k) || "null"); } catch (_) { return null; } }
  function save(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (_) { /* private mode / full */ } }

  /* ---------- image assets in IndexedDB ---------- */
  const idb = new Promise(res => {
    try {
      const r = indexedDB.open("pcd-assets", 1);
      r.onupgradeneeded = () => r.result.createObjectStore("assets");
      r.onsuccess = () => res(r.result); r.onerror = () => res(null);
    } catch (_) { res(null); }
  });
  async function putAsset(dataURL) {
    const id = Math.random().toString(36).slice(2, 10);
    assets[id] = dataURL;
    const db = await idb;
    if (db) await new Promise(r => { const t = db.transaction("assets", "readwrite"); t.objectStore("assets").put(dataURL, id); t.oncomplete = t.onerror = r; });
    return "asset:" + id;
  }
  async function loadAssets() {
    const ids = new Set(JSON.stringify(poster).match(/asset:[a-z0-9]+/g) || []);
    const db = await idb;
    if (!db) return;
    await Promise.all([...ids].map(ref => new Promise(r => {
      const id = ref.slice(6), q = db.transaction("assets").objectStore("assets").get(id);
      q.onsuccess = () => { if (q.result) assets[id] = q.result; r(); }; q.onerror = r;
    })));
  }
  function usedAssets() {
    const out = {};
    (JSON.stringify(poster).match(/asset:[a-z0-9]+/g) || []).forEach(ref => { const id = ref.slice(6); if (assets[id]) out[id] = assets[id]; });
    return out;
  }

  /* ---------- chat UI ---------- */
  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  function appendToChat(role, text) {
    const li = document.createElement("li");
    li.className = `msg msg--${role}`;
    const body = escapeHtml(text).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>").replace(/\n/g, "<br>");
    li.innerHTML = `<span class="who">${role === "user" ? "You" : "Assistant"}</span>${body}`;
    ui.chatLog.appendChild(li);
    ui.chatLog.scrollTop = ui.chatLog.scrollHeight;
    if (role === "assistant") lastAssistant = text;
  }
  function setChips(list) {
    ui.chips.innerHTML = "";
    (list || []).forEach(t => {
      const b = document.createElement("button");
      b.type = "button"; b.className = "chip"; b.textContent = t;
      b.addEventListener("click", () => { ui.input.value = t; ui.form.requestSubmit(); });
      ui.chips.appendChild(b);
    });
  }
  function setStatus(t) { ui.status.textContent = t || ""; }
  function setBusy(b) {
    ui.send.disabled = b; ui.input.disabled = b; ui.attach.disabled = b;
    ui.chips.querySelectorAll("button").forEach(x => x.disabled = b);
  }

  /* ---------- document + history ---------- */
  function commit(next, label) {
    if (JSON.stringify(next) === JSON.stringify(poster)) return false;
    past.push(poster); if (past.length > HISTORY_LIMIT) past.shift();
    future.length = 0;
    poster = next; save(STORE_KEY, poster); pushPoster(); updateHistoryButtons();
    return true;
  }
  function undo() {
    if (!past.length) return false;
    future.push(poster); poster = past.pop(); save(STORE_KEY, poster); pushPoster(); updateHistoryButtons(); return true;
  }
  function redo() {
    if (!future.length) return false;
    past.push(poster); poster = future.pop(); save(STORE_KEY, poster); pushPoster(); updateHistoryButtons(); return true;
  }
  function updateHistoryButtons() { ui.undo.disabled = !past.length; ui.redo.disabled = !future.length; }

  /* ---------- renderer bridge ---------- */
  function post(type, payload) {
    try { ui.frame.contentWindow.postMessage({ type, payload: payload || {} }, ORIGIN); } catch (e) { console.warn(e); }
  }
  function pushPoster() { post("updatePoster", { doc: poster, assets: usedAssets(), selected }); }

  function readSettings() {
    let [w, h] = ui.fmt.value === "custom"
      ? [Number(ui.customW.value) || 210, Number(ui.customH.value) || 297]
      : FORMATS[ui.fmt.value];
    const landscape = ui.orient.value === "landscape";
    if (ui.fmt.value !== "custom" && (landscape ? w < h : w > h)) [w, h] = [h, w];
    return {
      format: ui.fmt.value, orientation: ui.orient.value, width_mm: w, height_mm: h,
      bleed_mm: Math.max(0, Math.min(10, Number(ui.bleed.value) || 0)),
      safe_mm: Math.max(0, Math.min(50, Number(ui.safe.value) || 0)),
      dpi: Number(ui.dpi.value) || 300, guides: ui.guides.checked, colour: ui.colour.value === "rgb" ? "rgb" : "cmyk",
    };
  }
  function applySettingsToForm(s) {
    if (!s) return;
    ui.fmt.value = s.format || "A4"; ui.orient.value = s.orientation || "portrait";
    ui.bleed.value = s.bleed_mm ?? 3; ui.safe.value = s.safe_mm ?? 5; ui.dpi.value = String(s.dpi || 300);
    ui.guides.checked = s.guides !== false; ui.colour.value = s.colour === "rgb" ? "rgb" : "cmyk";
    if (s.format === "custom") { ui.customW.value = s.width_mm; ui.customH.value = s.height_mm; }
  }
  function pushSettings() {
    const s = readSettings();
    ui.custom.hidden = s.format !== "custom";
    ui.frame.style.aspectRatio = `${s.width_mm + 2 * s.bleed_mm} / ${s.height_mm + 2 * s.bleed_mm}`;
    save(SETTINGS_KEY, s);
    post("setPage", s);
  }
  // Match the page to an imported image's proportions (keep A-sizes when they're close)
  function matchPageTo(width, height) {
    const ratio = height / width, s = readSettings();
    const a = Math.SQRT2;
    if (Math.abs(ratio - a) / a < 0.03 || Math.abs(ratio - 1 / a) / (1 / a) < 0.03) {
      if (s.format === "custom" || !/^A\d$/.test(s.format)) ui.fmt.value = "A4";
      ui.orient.value = ratio > 1 ? "portrait" : "landscape";
    } else {
      ui.fmt.value = "custom"; ui.orient.value = ratio > 1 ? "portrait" : "landscape";
      const base = Math.max(s.width_mm, s.height_mm) >= 297 ? Math.min(s.width_mm, s.height_mm) : 210;
      ui.customW.value = Math.round(ratio >= 1 ? base : base / ratio);
      ui.customH.value = Math.round(ratio >= 1 ? base * ratio : base);
    }
    pushSettings();
  }

  function setSelection(id, text) {
    selected = id || null;
    ui.selPill.hidden = !selected;
    if (selected) {
      const e = (poster.elements || {})[selected];
      const name = LABELS[selected] || (e && e.type === "text" ? "Text" : e && e.type ? e.type[0].toUpperCase() + e.type.slice(1) : "Element");
      ui.selText.textContent = text ? `${name}: “${text.slice(0, 28)}${text.length > 28 ? "…" : ""}”` : name;
      ui.input.placeholder = "Ask for a change to the selection, e.g. “make this bigger”…";
    } else ui.input.placeholder = "Describe your event or menu, or ask for a change…";
  }

  window.addEventListener("message", event => {
    if (event.origin !== ORIGIN || event.source !== ui.frame.contentWindow) return;
    const { type, payload } = event.data || {};
    if (type === "ready") {
      pushSettings();
      if (Object.keys(poster).length) pushPoster();
    } else if (type === "exportPNG" || type === "exportPDF") {
      clearTimeout(exportTimer);
      const a = document.createElement("a");
      a.href = payload.dataURL;
      a.download = type === "exportPDF" ? "design-print.pdf" : "design.png";
      document.body.appendChild(a); a.click(); a.remove();
      setStatus("");
      ui.note.textContent = payload.note || "";
    } else if (type === "printSnapshot") {
      handlePrint(payload);
    } else if (type === "exportError") {
      clearTimeout(exportTimer); setStatus("");
      appendToChat("assistant", payload.message || "Export failed. Please try again.");
    } else if (type === "selected") {
      setSelection(payload.id, payload.text);
    } else if (type === "elementChanged") {
      const next = JSON.parse(JSON.stringify(poster));
      next.elements = next.elements || {};
      next.elements[payload.id] = { ...(next.elements[payload.id] || {}), ...payload.changes };
      commit(next, payload.label);
    } else if (type === "textEdited") {
      const next = JSON.parse(JSON.stringify(poster));
      const field = ROLE_FIELD[payload.id];
      if (field) { if (payload.text) next[field] = payload.text; else delete next[field]; }
      else if (next.elements && next.elements[payload.id]) next.elements[payload.id].text = payload.text;
      commit(next, "Edited text");
    } else if (type === "key") {
      if (payload.action === "undo") undo();
      else if (payload.action === "redo") redo();
      else if (payload.action === "delete" && payload.id) {
        const next = JSON.parse(JSON.stringify(poster));
        next.elements = next.elements || {};
        const e = next.elements[payload.id];
        if (e && e.type) delete next.elements[payload.id];
        else next.elements[payload.id] = { ...(e || {}), hidden: true };
        commit(next, "Deleted"); setSelection(null); post("select", { id: null });
      }
    } else if (type === "hint") {
      setStatus(payload.message); setTimeout(() => setStatus(""), 3500);
    }
  });

  function requestExport(format) {
    clearTimeout(exportTimer);
    setStatus(format === "pdf" ? "Preparing the print PDF…" : "Preparing the PNG…");
    exportTimer = setTimeout(() => { setStatus(""); appendToChat("assistant", "The export didn't finish. Please try again."); }, 120000);
    // the print PDF is built on the server from a snapshot (vector text, CMYK); "raster" is the in-browser fallback
    if (format === "pdf") post("exportRequest", { format: "print", purpose: "pdf", dpi: readSettings().dpi });
    else post("exportRequest", { format, dpi: readSettings().dpi });
  }
  function runPreflight() {
    clearTimeout(exportTimer);
    setStatus("Checking the design the way a printer would…");
    exportTimer = setTimeout(() => { setStatus(""); appendToChat("assistant", "The print check didn't finish. Please try again."); }, 120000);
    post("exportRequest", { format: "print", purpose: "preflight", dpi: 150 });
  }

  /* ---------- print pipeline (ADR-005) ---------- */
  // The rendered design (not your uploads' originals) goes to the server only to build the PDF; nothing is stored.
  async function printApi(path, body) {
    let res, data = null;
    try {
      res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    } catch (_) { throw new Error("couldn't reach the print server"); }
    try { data = await res.json(); } catch (_) { /* below */ }
    if (!res.ok || !data) throw new Error((data && (data.detail || data.error)) || `print server error (HTTP ${res.status})`);
    return data;
  }
  function formatPreflight(rep) {
    if (!rep) return "";
    const icon = { error: "Fix:", warning: "Check:", info: "Note:" };
    const lines = (rep.items || []).filter(i => i.level !== "info").slice(0, 8).map(i => `${icon[i.level]} ${i.message}`);
    const info = (rep.items || []).filter(i => i.level === "info").map(i => `${icon.info} ${i.message}`);
    return [`**Print check:** ${rep.summary}`, ...lines, ...info].join("\n");
  }
  async function handlePrint(snap) {
    const purpose = snap.purpose || "pdf", s = readSettings();
    if (purpose !== "pdf" && purpose !== "preflight") return;      // a snapshot someone else asked for (tests)
    const job = { ...snap, colour: s.colour, marks: true, export_dpi: s.dpi };
    delete job.purpose;
    try {
      if (purpose === "preflight") {
        const rep = await printApi("/print/preflight", job);
        clearTimeout(exportTimer); setStatus("");
        appendToChat("assistant", formatPreflight(rep));
        setChips(["Download the print PDF"]);
        return;
      }
      setStatus("Building the print PDF…");
      const res = await printApi("/print/pdf", job);
      clearTimeout(exportTimer); setStatus("");
      const bytes = Uint8Array.from(atob(res.pdf), c => c.charCodeAt(0));
      const url = URL.createObjectURL(new Blob([bytes], { type: "application/pdf" }));
      const a = document.createElement("a");
      a.href = url; a.download = s.colour === "cmyk" ? "design-print-cmyk.pdf" : "design-print.pdf";
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
      ui.note.textContent = `Print PDF: ${s.width_mm} × ${s.height_mm} mm + ${s.bleed_mm} mm bleed, crop marks, vector text, ` +
        (s.colour === "cmyk" ? "CMYK FOGRA39 (PDF/X-4)." : "RGB.");
      if (res.preflight && res.preflight.status !== "ready") appendToChat("assistant", formatPreflight(res.preflight));
    } catch (err) {
      if (purpose === "preflight") {
        clearTimeout(exportTimer); setStatus("");
        appendToChat("assistant", `I couldn't run the print check (${err.message}). Please try again.`);
        return;
      }
      // fall back to the in-browser raster PDF so a download always happens
      appendToChat("assistant", `The vector print PDF isn't available right now (${err.message}), so I made a raster PDF (RGB, ${s.dpi} dpi) instead.`);
      post("exportRequest", { format: "pdf", dpi: s.dpi });
    }
  }

  /* ---------- server calls ---------- */
  async function api(path, body) {
    let res;
    try {
      res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    } catch (_) { throw new Error("I couldn't reach the server. Check your connection and try again."); }
    let data = null;
    try { data = await res.json(); } catch (_) { /* below */ }
    if (res.status === 429) throw new Error(data?.detail || "The free AI quota is busy. Please wait a minute and try again.");
    if (res.status === 503) throw new Error("The AI service isn't configured right now. Please try again later.");
    if (res.status === 502) throw new Error("The AI service had a hiccup. Please send that again.");
    if (res.status === 413) throw new Error("This design has grown too large to send. Try removing some added elements.");
    if (!res.ok || !data) throw new Error(`Something went wrong (HTTP ${res.status}). Please try again.`);
    return data;
  }

  async function handleSend() {
    const text = (ui.input.value || "").trim();
    if (!text) return;
    appendToChat("user", text);
    ui.input.value = "";
    setBusy(true); setStatus("Thinking…");
    try {
      const data = await api("/chat", { message: text, poster, last_assistant: lastAssistant, selected,
        pending_import: !!pending, turn: turn++ });
      if (data.action === "undo" || data.action === "redo") {
        const ok = data.action === "undo" ? undo() : redo();
        appendToChat("assistant", ok ? data.reply : `Nothing to ${data.action}.`);
      } else if (data.action && data.action.startsWith("import:")) {
        appendToChat("assistant", data.reply);
        await runImport(data.action.slice(7));
      } else {
        const changed = commit(data.poster || {}, text);
        appendToChat("assistant", data.reply);
        if (changed && selected && !JSON.stringify(poster).includes(selected) && !LABELS[selected]) setSelection(null);
      }
      setChips(data.suggestions);
      if (data.action === "export") requestExport("pdf");
      if (data.action === "preflight") runPreflight();
    } catch (err) {
      appendToChat("assistant", err.message || String(err));
    } finally {
      setBusy(false); setStatus(""); ui.input.focus();
    }
  }

  /* ---------- image import ---------- */
  function loadImporter() {
    if (window.PCDImport) return Promise.resolve();
    return new Promise((res, rej) => { const s = document.createElement("script"); s.src = "/static/importer.js"; s.onload = res; s.onerror = rej; document.head.appendChild(s); });
  }
  async function acceptFile(file) {
    if (!file || !/^image\//.test(file.type)) { appendToChat("assistant", "Please choose an image file (JPG, PNG or WebP)."); return; }
    if (file.size > 15 * 1024 * 1024) { appendToChat("assistant", "That image is over 15 MB. Please use a smaller one."); return; }
    pending = file;
    appendToChat("user", `Attached: ${file.name}`);
    appendToChat("assistant", "Got it. What should I do with this image? I can **rebuild it as an editable design** " +
      "(text, shapes and background become separate pieces you can change), use it as the **background**, add it as a " +
      "**picture**, or use it as your **logo**. The image stays in your browser.");
    setChips(["Rebuild it as an editable design", "Use it as the background", "Add it as a picture", "It's our logo"]);
  }
  async function runImport(mode) {
    const file = pending; pending = null;
    if (!file) { appendToChat("assistant", "Please upload the image again with the paperclip."); return; }
    setBusy(true);
    try {
      await loadImporter();
      if (mode === "rebuild") {
        const t0 = performance.now();
        const r = await window.PCDImport.analyse(file, msg => { setStatus(msg); });
        setStatus("Working out what each piece of text is…");
        const plateRef = await putAsset(r.plate), originalRef = await putAsset(r.original);
        const objects = [];
        for (const o of r.objects) objects.push({ src: await putAsset(o.dataURL), x: o.x, y: o.y, w: o.w, h: o.h,
          lettering: !!o.lettering, guess: o.guess || null });
        const data = await api("/import/analyse", { blocks: r.blocks, background: { image: plateRef, original: originalRef },
          objects, colours: r.colours });
        matchPageTo(r.width, r.height);
        commit(data.poster, "Imported");
        appendToChat("assistant", data.reply + ` (${((performance.now() - t0) / 1000).toFixed(1)}s)`);
        const chips = ["Show the original image as the background", "Move the title to the top", "Put the title in a serif font"];
        setChips(chips.slice(0, 4));
      } else {
        const c = await window.PCDImport.fileToCanvas(file);
        const ref = await putAsset(c.toDataURL(file.type === "image/png" ? "image/png" : "image/jpeg", 0.9));
        const next = JSON.parse(JSON.stringify(poster));
        if (!next.template) next.template = "minimal";
        if (mode === "background") {
          next.background = { ...(next.background || {}), image: ref, fit: "cover" };
          if (!poster.template) matchPageTo(c.width, c.height);
        } else if (mode === "logo") next.logo_url = ref;
        else {
          next.elements = next.elements || {};
          let n = 1; while (next.elements[`image-${n}`]) n++;
          next.elements[`image-${n}`] = { type: "image", src: ref, place: "center", w: 0.5 };
        }
        commit(next, "Image");
        const tips = { background: "Ask me to blur it, darken it (“add a 40% overlay”) or fit the whole picture.",
          logo: "It sits with the organiser name; ask me to move or resize it.",
          image: "Drag it where you like, or ask me to resize, rotate or send it to the back." };
        appendToChat("assistant", `Done. ${tips[mode]}`);
        setChips(mode === "background" ? ["Darken the background", "Blur the background a little", "Make the text white"] : ["Make it smaller", "Move it to the top right"]);
      }
    } catch (err) {
      console.error(err);
      appendToChat("assistant", (err && err.message) ? `The import didn't work: ${err.message}` : "The import didn't work. Please try another image.");
    } finally { setBusy(false); setStatus(""); }
  }

  /* ---------- start ---------- */
  function greet() {
    if (Object.keys(poster).length) {
      appendToChat("assistant", "Welcome back. Your last design is restored. Ask for any change, or start a new design.");
      setChips(["What can you do?", "Move the title to the top", "Try a different palette"]);
    } else {
      appendToChat("assistant", "Tell me about your event or menu: what it is, when and where (or the dishes and prices). " +
        "I'll suggest a design and build it with you. You can change anything by asking (“move the title to the top”, " +
        "“use a forest palette”, “add a FREE ENTRY badge”), click anything on the preview to select it, or use the " +
        "paperclip to rebuild a reference image as an editable design.");
      setChips(["A Friday jazz night at a café", "A dinner menu for a small bistro", "A charity bake sale at the community centre", "What can you do?"]);
    }
  }

  async function waitForServer() {
    setBusy(true);
    const started = Date.now();
    for (let i = 0; i < 30; i++) {
      try {
        const res = await fetch(`/health?ts=${Date.now()}`, { cache: "no-store" });
        if (res.ok) {
          const h = await res.json();
          setStatus(""); setBusy(false); greet();
          if (!h.llm_configured) appendToChat("assistant", "Note: the AI service isn't configured on this server, so replies will fail.");
          ui.input.focus();
          return;
        }
      } catch (_) { /* waking */ }
      if (Date.now() - started > 3000) setStatus("Waking up the server, this can take up to a minute…");
      await new Promise(r => setTimeout(r, 3000));
    }
    setStatus("");
    appendToChat("assistant", "The server isn't responding right now. Please refresh the page to try again.");
  }

  /* ---------- wiring ---------- */
  ui.form.addEventListener("submit", e => { e.preventDefault(); handleSend(); });
  ui.input.addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ui.form.requestSubmit(); } });
  ui.download.addEventListener("click", () => requestExport("png"));
  ui.pdf.addEventListener("click", () => requestExport("pdf"));
  ui.undo.addEventListener("click", undo);
  ui.redo.addEventListener("click", redo);
  ui.attach.addEventListener("click", () => ui.file.click());
  ui.file.addEventListener("change", () => { acceptFile(ui.file.files[0]); ui.file.value = ""; });
  ui.selClear.addEventListener("click", () => { setSelection(null); post("select", { id: null }); });
  document.addEventListener("keydown", e => {
    if (e.target === ui.input || e.target.tagName === "INPUT" || e.target.tagName === "SELECT") return;
    const mod = e.ctrlKey || e.metaKey;
    if (mod && e.key.toLowerCase() === "z") { e.preventDefault(); e.shiftKey ? redo() : undo(); }
    if (mod && e.key.toLowerCase() === "y") { e.preventDefault(); redo(); }
  });
  ["dragenter", "dragover"].forEach(t => document.addEventListener(t, e => { e.preventDefault(); ui.drop.hidden = false; }));
  ["dragleave", "drop"].forEach(t => document.addEventListener(t, e => { e.preventDefault(); if (t === "drop" || !e.relatedTarget) ui.drop.hidden = true; }));
  document.addEventListener("drop", e => { const f = e.dataTransfer && e.dataTransfer.files[0]; if (f) acceptFile(f); });
  document.addEventListener("paste", e => {
    const item = [...(e.clipboardData?.items || [])].find(i => i.type.startsWith("image/"));
    if (item) { e.preventDefault(); acceptFile(item.getAsFile()); }
  });
  ui.btnNew.addEventListener("click", () => {
    commit({}, "New"); setSelection(null); pending = null;
    ui.chatLog.innerHTML = ""; lastAssistant = ""; greet();
  });
  document.getElementById("docSettings").addEventListener("change", pushSettings);
  document.getElementById("docSettings").addEventListener("submit", e => e.preventDefault());
  applySettingsToForm(load(SETTINGS_KEY));
  ui.custom.hidden = ui.fmt.value !== "custom";
  updateHistoryButtons();
  setSelection(null);
  loadAssets().then(() => { if (Object.keys(poster).length) pushPoster(); });

  // test hook (used by the browser E2E suite): run an import without the file picker
  window.__pcd = { acceptFile, get poster() { return poster; }, get selected() { return selected; } };

  waitForServer();
})();
