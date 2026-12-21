// chat.js: thin client for the conversation engine (POST /chat, see app/assistant.py).
// The FYP's client-side state machine (regex refine detection, forced government question,
// whole-conversation re-extraction) was replaced; the server now interprets each message.
// The dissertation-faithful version is preserved at the v0.1-prototype tag.
(function () {
  const ORIGIN = window.location.origin;
  const STORE_KEY = "pcd.poster.v1";
  const SETTINGS_KEY = "pcd.settings.v1";
  const FORMATS = { A6: [105, 148], A5: [148, 210], A4: [210, 297], A3: [297, 420], A2: [420, 594], A1: [594, 841],
                    DL: [99, 210], SQ: [200, 200], RB: [850, 2000], BN: [3000, 1000] };
  const $ = id => document.getElementById(id);
  const ui = {
    chatLog: $("chatLog"), form: $("chatForm"), input: $("msgInput"), send: $("btnSend"), chips: $("chips"),
    download: $("btnDownload"), pdf: $("btnPdf"), status: $("statusText"), frame: $("posterFrame"),
    btnNew: $("btnNew"), fmt: $("fmtSelect"), orient: $("orientSelect"), bleed: $("bleedInput"), safe: $("safeInput"),
    dpi: $("dpiSelect"), guides: $("guidesToggle"), custom: $("customSize"), customW: $("customW"), customH: $("customH"),
    note: $("exportNote"),
  };

  let poster = load(STORE_KEY) || {};
  let lastAssistant = "";
  let exportTimer = null;

  function load(k) { try { return JSON.parse(localStorage.getItem(k) || "null"); } catch (_) { return null; } }
  function save(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (_) { /* private mode */ } }

  /* ---------- chat UI ---------- */
  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  function appendToChat(role, text) {
    const li = document.createElement("li");
    li.className = `msg msg--${role}`;
    const body = escapeHtml(text).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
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
  function setBusy(b) { ui.send.disabled = b; ui.input.disabled = b; ui.chips.querySelectorAll("button").forEach(x => x.disabled = b); }

  /* ---------- renderer bridge ---------- */
  function post(type, payload) {
    try { ui.frame.contentWindow.postMessage({ type, payload: payload || {} }, ORIGIN); } catch (e) { console.warn(e); }
  }
  function pushPoster() { post("updatePoster", poster); }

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
      dpi: Number(ui.dpi.value) || 300, guides: ui.guides.checked,
    };
  }
  function applySettingsToForm(s) {
    if (!s) return;
    ui.fmt.value = s.format || "A4"; ui.orient.value = s.orientation || "portrait";
    ui.bleed.value = s.bleed_mm ?? 3; ui.safe.value = s.safe_mm ?? 5; ui.dpi.value = String(s.dpi || 300);
    ui.guides.checked = s.guides !== false;
    if (s.format === "custom") { ui.customW.value = s.width_mm; ui.customH.value = s.height_mm; }
  }
  function pushSettings() {
    const s = readSettings();
    ui.custom.hidden = s.format !== "custom";
    ui.frame.style.aspectRatio = `${s.width_mm + 2 * s.bleed_mm} / ${s.height_mm + 2 * s.bleed_mm}`;
    save(SETTINGS_KEY, s);
    post("setPage", s);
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
      a.download = type === "exportPDF" ? "poster-print.pdf" : "poster.png";
      document.body.appendChild(a); a.click(); a.remove();
      setStatus("");
      ui.note.textContent = payload.note || "";
    } else if (type === "exportError") {
      clearTimeout(exportTimer); setStatus("");
      appendToChat("assistant", payload.message || "Export failed. Please try again.");
    }
  });

  function requestExport(format) {
    clearTimeout(exportTimer);
    setStatus(format === "pdf" ? "Preparing the print PDF…" : "Preparing the PNG…");
    exportTimer = setTimeout(() => { setStatus(""); appendToChat("assistant", "The export didn't finish. Please try again."); }, 60000);
    post("exportRequest", { format, dpi: readSettings().dpi });
  }

  /* ---------- conversation ---------- */
  async function chat(message) {
    let res;
    try {
      res = await fetch("/chat", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message, poster, last_assistant: lastAssistant }) });
    } catch (_) { throw new Error("I couldn't reach the server. Check your connection and try again."); }
    let data = null;
    try { data = await res.json(); } catch (_) { /* below */ }
    if (res.status === 429) throw new Error(data?.detail || "The free AI quota is busy. Please wait a minute and try again.");
    if (res.status === 503) throw new Error("The AI service isn't configured right now. Please try again later.");
    if (res.status === 502) throw new Error("The AI service had a hiccup. Please send that again.");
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
      const data = await chat(text);
      poster = data.poster || {};
      save(STORE_KEY, poster);
      pushPoster();
      appendToChat("assistant", data.reply);
      setChips(data.suggestions);
      if (data.action === "export") requestExport("pdf");
    } catch (err) {
      appendToChat("assistant", err.message || String(err));
    } finally {
      setBusy(false); setStatus(""); ui.input.focus();
    }
  }

  function greet() {
    if (Object.keys(poster).length) {
      appendToChat("assistant", "Welcome back. Your last poster is restored. Ask for any change, or start a new poster.");
      setChips(["Make the title larger", "Try a dark version", "Write a short description for me"]);
    } else {
      appendToChat("assistant", "Tell me about your event: what it is, when and where. I'll suggest a design and build " +
        "the poster with you. You can change anything by asking, like \"use a navy accent\" or \"make the title bigger\".");
      setChips(["A Friday jazz night at a café", "A charity bake sale at the community centre", "A beginners' pottery workshop"]);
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
  ui.btnNew.addEventListener("click", () => {
    poster = {}; save(STORE_KEY, poster); pushPoster();
    ui.chatLog.innerHTML = ""; lastAssistant = ""; greet();
  });
  document.getElementById("docSettings").addEventListener("change", pushSettings);
  document.getElementById("docSettings").addEventListener("submit", e => e.preventDefault());
  applySettingsToForm(load(SETTINGS_KEY));
  ui.custom.hidden = ui.fmt.value !== "custom";

  waitForServer();
})();
