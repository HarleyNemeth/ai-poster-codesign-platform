// chat.js
// Port of the FYP Wix page code (legacy/Wix_code/wix_frontend.page.js) and Wix backend
// module (legacy/Wix_code/PosterAPI.jsw) to plain browser JavaScript.
// Workflow is unchanged: PLAN -> GOV CHECK -> COLLECT -> REFINE.
(function () {
  const ORIGIN = window.location.origin;
  const TEMPLATES = ["government", "modern", "minimal", "vibrant", "corporate", "dark_mode"];
  const TEMPLATE_RE = "government|modern|minimal|vibrant|corporate|dark_mode|dark mode";
  const CONTENT_FIELDS = [
    "event_title", "event_description", "date", "time", "location",
    "organisation_name", "call_to_action", "cta_url", "cta_phone", "cta_email"
  ];

  const ui = {
    chatLog: document.getElementById("chatLog"),
    form: document.getElementById("chatForm"),
    input: document.getElementById("msgInput"),
    send: document.getElementById("btnSend"),
    download: document.getElementById("btnDownload"),
    status: document.getElementById("statusText"),
    frame: document.getElementById("posterFrame"),
  };

  let conversation = [];
  let currentPosterData = null;
  let lastDownloadTimer = null;
  let iframeIsReady = false;

  let state = "plan";
  let templateChosen = false;
  let govMode = false;
  let tipShown = false;
  let suggestionsApplied = false; // ensures suggestions apply only once

  /* ---------- UI helpers (replace Wix $w elements) ---------- */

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
  }

  function setStatus(t) { ui.status.textContent = t || ""; }

  function setBusy(busy) {
    ui.send.disabled = busy;
    ui.input.disabled = busy;
  }

  function safePostToIframe(obj) {
    if (!obj.payload) obj.payload = {};
    try { ui.frame.contentWindow.postMessage(obj, ORIGIN); } catch (e) { console.warn("postMessage failed", e); }
  }

  /* ---------- Pure helpers (unchanged from Wix page code) ---------- */

  function mergePosterData(base, incoming) {
    const out = { ...(base || {}) };
    if (incoming && typeof incoming === "object") {
      Object.keys(incoming).forEach(k => {
        const v = incoming[k];
        if (v !== undefined && v !== null && String(v).trim() !== "") out[k] = v;
      });
    }
    return out;
  }

  function extractTemplate(text) {
    if (!text) return "";
    const lower = text.toLowerCase().trim().replace("dark mode", "dark_mode");
    if (TEMPLATES.includes(lower)) return lower;
    const loose = lower.match(/\b(government|modern|minimal|vibrant|corporate|dark_mode)\b/);
    return loose ? loose[1] : "";
  }

  function detectRefineIntent(text) {
    return /\b(bigger|smaller|move|reorder|hide|show|spacing|closer|further|below|above)\b/i.test(text);
  }

  function isYes(text) { return /\b(yes|yeah|yep|sure|ok|okay|of course|affirmative)\b/i.test(text); }
  function isNo(text) { return /\b(no|nope|nah|not really)\b/i.test(text); }

  function changedFields(before, after) {
    return CONTENT_FIELDS.filter(k => (before || {})[k] !== (after || {})[k]);
  }

  /* ---------- API wrapper (port of PosterAPI.jsw) ---------- */

  function normalizeConversation(originalConv = [], latestUserText = "") {
    const conv = Array.isArray(originalConv) ? [...originalConv] : [];
    const u = (latestUserText || "").toLowerCase();
    const injected = [];

    const templateRegex = new RegExp(
      `\\b(?:template|change\\s+template\\s+(?:to|into)|use)\\s*(?:[:=])?\\s*(${TEMPLATE_RE})\\b`, "i");
    const tMatch = u.match(templateRegex);
    if (tMatch && tMatch[1]) injected.push({ role: "user", content: `template=${tMatch[1].trim().replace(" ", "_")}` });

    const colorMatch =
      u.match(/\bcolou?r(?:_scheme)?(?:\s*[:=])?\s*([#a-z0-9_\-]+)\b/i) ||
      u.match(/\bpalette(?:\s*[:=])?\s*([#a-z0-9_\-]+)\b/i);
    if (colorMatch && colorMatch[1]) injected.push({ role: "user", content: `colour_scheme=${colorMatch[1].trim()}` });

    // Hints below use the original text so URLs/emails keep their case.
    const raw = latestUserText || "";
    const ctaMatch = raw.match(/\b(call to action|cta)\s*[:=]\s*([^,]+)$/i);
    if (ctaMatch && ctaMatch[2]) injected.push({ role: "user", content: `call_to_action=${ctaMatch[2].trim()}` });

    const urlMatch = raw.match(/\b(https?:\/\/[^\s]+)/i);
    if (urlMatch && urlMatch[1]) injected.push({ role: "user", content: `cta_url=${urlMatch[1].trim()}` });

    const emailMatch = raw.match(/\b([\w.+-]+@[\w-]+\.[\w.-]+)\b/);
    if (emailMatch && emailMatch[1]) injected.push({ role: "user", content: `cta_email=${emailMatch[1]}` });

    const telMatch = raw.match(/(\+?\d[\d\s\-]{6,}\d)/);
    if (telMatch && telMatch[1]) injected.push({ role: "user", content: `cta_phone=${telMatch[1].replace(/\s+/g, "")}` });

    if (injected.length) conv.push(...injected);
    return conv;
  }

  function keepOnlyRequiredFollowUp(data) {
    if (!data || !Array.isArray(data.follow_up)) return data;
    const REQUIRED = new Set(["template", "event_title", "event_description", "date", "time", "location"]);
    return { ...data, follow_up: data.follow_up.filter(f => REQUIRED.has(f)) };
  }

  async function generatePosterData(conv, prevData, mode = "plan") {
    const lastUserMsg = [...conv].reverse().find(m => m && m.role === "user");
    const body = JSON.stringify({
      conversation: normalizeConversation(conv, lastUserMsg?.content || ""),
      prev_data: prevData || null,
      mode,
    });

    let res;
    try {
      res = await fetch("/generate", { method: "POST", headers: { "Content-Type": "application/json" }, body });
    } catch (err) {
      throw new Error("I couldn't reach the server. Check your connection and try again.");
    }

    const raw = await res.text();
    let data = null;
    try { data = JSON.parse(raw); } catch (_) { /* handled below */ }

    if (res.status === 429) throw new Error(data?.detail || "The free AI quota is busy. Please wait a minute and try again.");
    if (res.status === 503) throw new Error("The AI service isn't configured right now. Please try again later.");
    if (res.status === 502) throw new Error("The free AI service is busy or slow right now. Please send that message again.");
    if (!res.ok) throw new Error(`Something went wrong (HTTP ${res.status}). Please try again.`);
    if (!data) throw new Error("The server returned an unexpected response.");

    return keepOnlyRequiredFollowUp(data);
  }

  /* ---------- Iframe messages ---------- */

  window.addEventListener("message", event => {
    if (event.origin !== ORIGIN || event.source !== ui.frame.contentWindow) return;
    const data = event.data;
    if (!data || typeof data !== "object") return;
    const { type, payload } = data;

    if (lastDownloadTimer && type === "exportPNG") { clearTimeout(lastDownloadTimer); lastDownloadTimer = null; }

    if (type === "boot") {
      safePostToIframe({ type: "init" });
    } else if (type === "ready") {
      iframeIsReady = true;
      safePostToIframe({ type: "init" });
      if (currentPosterData) safePostToIframe({ type: "updatePoster", payload: currentPosterData });
    } else if (type === "updated") {
      setStatus("Poster updated.");
      setTimeout(() => setStatus(""), 800);
      // Only prompt for details while none have been given yet (R8)
      const hasDetails = currentPosterData && ["event_title", "event_description", "date", "time", "location"]
        .some(k => currentPosterData[k]);
      if (!tipShown && templateChosen && state === "collect" && !hasDetails) {
        tipShown = true;
        appendToChat("assistant", "Great! Now add the event details: title, description, date, time and location.");
      }
    } else if (type === "exportPNG") {
      const dataURL = payload?.dataURL;
      if (!dataURL) { appendToChat("assistant", "Error generating PNG."); return; }
      const a = document.createElement("a");
      a.href = dataURL;
      a.download = "poster.png";
      document.body.appendChild(a);
      a.click();
      a.remove();
      appendToChat("assistant", "Your poster has been downloaded as poster.png.");
    } else if (type === "error") {
      console.debug("[renderer]", payload?.message);
    }
  });

  /* ---------- Send handler (PLAN, GOV CHECK, COLLECT, REFINE) ---------- */

  function finish() {
    setBusy(false);
    ui.input.value = "";
    ui.input.focus();
    setStatus("");
  }

  async function handleSend() {
    const text = (ui.input.value || "").trim();
    if (!text) return;

    appendToChat("user", text);
    conversation.push({ role: "user", content: text });
    setBusy(true);
    setStatus("Thinking…");

    try {
      // REFINE mode (known limitation: layout ops are not applied by the renderer yet)
      if (state !== "plan" && state !== "govCheck" && detectRefineIntent(text)) {
        state = "refine";
        const data = await generatePosterData(conversation, currentPosterData, "refine");
        const ops = data.layout_ops || [];
        if (ops.length > 0) {
          safePostToIframe({ type: "applyLayoutOps", payload: ops });
          appendToChat("assistant", "Okay! Adjusting layout...");
        } else {
          appendToChat("assistant", "No layout change needed.");
        }
        return;
      }

      // GOV check
      if (state === "govCheck") {
        if (isYes(text)) {
          govMode = true;
          templateChosen = true;
          currentPosterData = mergePosterData(currentPosterData, { template: "government", colour_scheme: "govuk_default" });
          safePostToIframe({ type: "updatePoster", payload: currentPosterData });
          appendToChat("assistant", "Government guidelines enabled.\nNow tell me your event details.");
          state = "collect";
        } else if (isNo(text)) {
          appendToChat("assistant", "Great! Now tell me your event details.");
          state = "collect";
        } else {
          appendToChat("assistant", "Please answer yes or no.");
        }
        return;
      }

      // PLAN
      if (state === "plan") {
        const data = await generatePosterData(conversation, currentPosterData, "plan");
        const t = data.template_suggestion;
        const p = data.palette_suggestion;
        if (t) {
          templateChosen = true;
          currentPosterData = mergePosterData(currentPosterData, { template: t, colour_scheme: p });
          safePostToIframe({ type: "updatePoster", payload: currentPosterData });
          appendToChat("assistant", `I recommend the **${t.replace("_", " ")}** template.\nReason: ${data.template_rationale || ""}`);
        }
        if (data.ask_government_guidelines) {
          appendToChat("assistant", "Should this follow **Government guidelines**? (yes/no)");
          state = "govCheck";
        } else {
          appendToChat("assistant", "Now tell me your event details.");
          state = "collect";
        }
        return;
      }

      // COLLECT (also used for "refine" state messages without layout keywords, as before)
      const data = await generatePosterData(conversation, currentPosterData, "collect");
      const missing = Array.isArray(data.follow_up) ? data.follow_up : [];
      const extracted = {};
      CONTENT_FIELDS.forEach(k => { if (data[k] !== undefined) extracted[k] = data[k]; });

      const before = currentPosterData;
      currentPosterData = mergePosterData(currentPosterData, extracted);

      if (!missing.length && !suggestionsApplied) {
        const mapped = {
          event_title: data.suggested_title || currentPosterData.event_title,
          event_description: data.suggested_description || currentPosterData.event_description,
          call_to_action: data.suggested_cta_text || currentPosterData.call_to_action,
          alt_text_hero: data.suggested_alt_text_hero,
          alt_text_logo: data.suggested_alt_text_logo,
        };
        const hadSuggestions = Object.keys(data).some(k => k.startsWith("suggested_"));
        currentPosterData = mergePosterData(currentPosterData, mapped);
        suggestionsApplied = true;
        if (hadSuggestions) appendToChat("assistant", "I've improved your text for clarity and accessibility!");
      }

      const changed = changedFields(before, currentPosterData);
      if (changed.length) safePostToIframe({ type: "updatePoster", payload: currentPosterData });

      if (missing.length) {
        const pretty = missing.map(f => f.replace(/_/g, " ").replace("event ", "")).join(", ");
        appendToChat("assistant", `${changed.length ? "Got it, I've added that to the poster. " : ""}Still missing: ${pretty}.`);
      } else if (changed.length) {
        appendToChat("assistant", "Poster updated with your details! Click **Download PNG** when you're happy.");
      } else {
        appendToChat("assistant", "I couldn't find any new event details in that message. Could you rephrase, e.g. \"Date: 12 March, 2pm at the Town Hall\"?");
      }
    } catch (err) {
      appendToChat("assistant", err.message || String(err));
    } finally {
      finish();
    }
  }

  /* ---------- Download ---------- */

  function handleDownload() {
    if (lastDownloadTimer) clearTimeout(lastDownloadTimer);
    lastDownloadTimer = setTimeout(() => {
      appendToChat("assistant", "I didn't receive the image. Please try again.");
    }, 6000);
    safePostToIframe({ type: "exportRequest" });
  }

  /* ---------- Startup: wake the (free-tier) server, then greet ---------- */

  async function waitForServer() {
    setBusy(true);
    const started = Date.now();
    for (let attempt = 0; attempt < 30; attempt++) {
      try {
        const res = await fetch(`/health?ts=${Date.now()}`, { cache: "no-store" });
        if (res.ok) {
          const h = await res.json();
          setStatus("");
          appendToChat("assistant", "Tell me about the poster you want to create.\nI will suggest a template based on what you describe.");
          if (!h.llm_configured) appendToChat("assistant", "Note: the AI service isn't configured on this server, so replies will fail.");
          setBusy(false);
          ui.input.focus();
          return;
        }
      } catch (_) { /* server still waking */ }
      if (Date.now() - started > 3000) setStatus("Waking up the server, this can take up to a minute…");
      await new Promise(r => setTimeout(r, 3000));
    }
    setStatus("");
    appendToChat("assistant", "The server isn't responding right now. Please refresh the page to try again.");
  }

  ui.form.addEventListener("submit", e => { e.preventDefault(); handleSend(); });
  ui.input.addEventListener("keydown", e => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ui.form.requestSubmit(); }
  });
  ui.download.addEventListener("click", handleDownload);
  ui.frame.addEventListener("load", () => setTimeout(() => safePostToIframe({ type: "init" }), 100));

  waitForServer();
})();
