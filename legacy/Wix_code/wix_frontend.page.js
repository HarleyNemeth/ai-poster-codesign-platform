// FRONTEND PAGE CODE
// PLAN, GOV CHECK, COLLECT 
// REFINE

import { generatePosterData } from 'backend/PosterAPI.jsw';
import wixLocation from 'wix-location';

const AZURE_ORIGIN = "https://fypapi-hqc4excseffffbez.germanywestcentral-01.azurewebsites.net";
const TEMPLATES = ["government","modern","minimal","vibrant","corporate"];

let conversation = [];
let currentPosterData = null;
let lastDownloadTimer = null;
let iframeIsReady = false;
let firstPosterRendered = false;


let state = "plan"; 
let templateChosen = false;
let govMode = false;
let tipShown = false;
let suggestionsApplied = false;   // ensures suggestions apply only once

$w.onReady(function () {
  if ($w('#chatLog')?.text !== undefined) $w('#chatLog').text = "";
  setStatus("Loading…");

  fetch(`${AZURE_ORIGIN}/coach?ts=${Date.now()}`)
    .then(res => res.ok ? res.json() : Promise.reject())
    .then(() => {
      appendToChat("assistant",
        `Tell me about the poster you want to create.\nI will suggest a template based on what you describe.`);
      setStatus("");
    })
    .catch(() => {
      appendToChat("assistant", `Tell me about the poster you want to create.`);
      setStatus("");
    });

  if ($w('#btnSend')?.onClick) $w('#btnSend').onClick(btnSend_click);
  if ($w('#btnDownload')?.onClick) $w('#btnDownload').onClick(btnDownload_click);

  if ($w('#posterFrame')?.onMessage) {
    $w('#posterFrame').onMessage(event => {
      const data = event.data;
      if (!data || typeof data !== 'object') return;

      const { type, payload } = data;
      if (payload?.origin && payload.origin !== AZURE_ORIGIN) return;

      if (lastDownloadTimer) { clearTimeout(lastDownloadTimer); lastDownloadTimer = null; }

      console.log("[Iframe->Page]", type, payload);

      if (type === "boot") {
        safePostToIframe({ type:"init" });
      }
      else if (type === "ready") {
        iframeIsReady = true;
        if (currentPosterData) safePostToIframe({ type:"updatePoster", payload: currentPosterData });
      }
      else if (type === "updated") {
        firstPosterRendered = true;
        setStatus("Poster updated.");
        setTimeout(() => setStatus(""), 800);

        if (!tipShown && templateChosen && state === "collect") {
          tipShown = true;
          appendToChat("assistant", "Great! Now add missing fields—title, description, date, time, location.");
        }
      }
      else if (type === "exportPNG") {
        const dataURL = payload?.dataURL;
        if (!dataURL) { appendToChat("assistant","Error generating PNG."); return; }
        appendToChat("assistant","Preparing download…");

        fetch(`${AZURE_ORIGIN}/store-png`, {
          method:"POST",
          headers:{"Content-Type":"application/json"},
          body: JSON.stringify({ data_url: dataURL })
        })
        .then(res => res.ok ? res.json() : Promise.reject())
        .then(({ download_url }) => wixLocation.to(download_url))
        .catch(err => {
          console.error("ERROR: store/download:", err);
          appendToChat("assistant","Could not prepare the download.");
        });
      }
      else if (type === "layoutApplied") {
        console.log("Layout ops applied in iframe.");
      }
    });
  }

  setTimeout(() => safePostToIframe({ type:"init" }), 600);
});

function mergePosterData(base, incoming) {
  const out = {...(base || {})};
  if (incoming && typeof incoming === "object") {
    Object.keys(incoming).forEach(k => {
      const v = incoming[k];
      if (v !== undefined && v !== null && String(v).trim() !== "")
        out[k] = v;
    });
  }
  return out;
}

function extractTemplate(text) {
  if (!text) return "";
  const lower = text.toLowerCase().trim();

  if (TEMPLATES.includes(lower)) return lower;

  const loose = lower.match(/\b(government|modern|minimal|vibrant|corporate)\b/);
  if (loose) return loose[1];

  const m = lower.match(/\b(?:template|change\s+template\s+(?:to|into))\s*(?:[:=])?(government|modern|minimal|vibrant|corporate)\b/);
  return m ? m[1] : "";
}

function detectRefineIntent(text){
  return /\b(bigger|smaller|move|reorder|hide|show|spacing|closer|further|below|above)\b/i.test(text);
}

function isYes(text){
  return /\b(yes|yeah|yep|sure|ok|okay|of course|affirmative)\b/i.test(text);
}

function isNo(text){
  return /\b(no|nope|nah|not really)\b/i.test(text);
}

function safePostToIframe(obj){
  if (!obj.payload) obj.payload = {};
  obj.payload.origin = AZURE_ORIGIN;
  try { $w('#posterFrame')?.postMessage(obj); } catch(e){ console.warn("postMessage failed",e); }
}

function setStatus(t){
  const el = $w('#statusText');
  if (el && typeof el.text === 'string') el.text = t || "";
}

function appendToChat(role,text){
  const el = $w('#chatLog');
  if (!el || typeof el.text !== "string") return;
  const prev = el.text || "";
  el.text = prev ? `${prev}\n${role.toUpperCase()}: ${text}` 
                 : `${role.toUpperCase()}: ${text}`;
}


// Send button
export function btnSend_click(event){
  const inputEl = $w('#msgInput');
  const text = (inputEl?.value || "").trim();
  if (!text) return;

  appendToChat("user",text);
  conversation.push({role:"user",content:text});

  try {$w('#btnSend').disable(); $w('#msgInput').disable();} catch(_){}
  setStatus("Thinking…");


  // REFINE mode

  if (state !== "plan" && state !== "govCheck" && detectRefineIntent(text)) {
    state = "refine";
    generatePosterData(conversation, currentPosterData, "refine")
      .then(data => {
        console.log("REFINE response:", data);
        const ops = data.layout_ops || [];
        if (ops.length > 0){
          safePostToIframe({ type:"applyLayoutOps", payload: ops });
          appendToChat("assistant","Okay! Adjusting layout...");
        } else {
          appendToChat("assistant","No layout change needed.");
        }
      })
      .catch(err => {
        appendToChat("assistant", `Error (refine): ${err.message||err}`);
      })
      .finally(finish);
    return;
  }


  // GOV check

  if (state === "govCheck"){
    if (isYes(text)){
      govMode = true;
      templateChosen = true;
      currentPosterData = mergePosterData(currentPosterData,{
        template:"government",
        colour_scheme:"govuk_default"
      });
      safePostToIframe({type:"updatePoster", payload:currentPosterData});
      appendToChat("assistant","Government guidelines enabled.\nNow tell me your event details.");
      state = "collect";
      finish();
      return;
    }
    if (isNo(text)){
      appendToChat("assistant","Great! Now tell me your event details.");
      state="collect";
      finish();
      return;
    }

    appendToChat("assistant","Please answer yes or no.");
    finish();
    return;
  }

  // plan state

  if (state==="plan"){
    generatePosterData(conversation,currentPosterData,"plan")
      .then(data => {
        console.log("PLAN:",data);

        const t = data.template_suggestion;
        const p = data.palette_suggestion;

        if (t){
          templateChosen = true;
          currentPosterData = mergePosterData(currentPosterData,{
            template:t,
            colour_scheme:p
          });
          safePostToIframe({type:"updatePoster",payload:currentPosterData});
          appendToChat("assistant",`I recommend the **${t}** template.\nReason: ${data.template_rationale}`);
        }

        if (data.ask_government_guidelines){
          appendToChat("assistant","Should this follow **Government guidelines**? (yes/no)");
          state = "govCheck";
        } else {
          appendToChat("assistant","Now tell me your event details.");
          state = "collect";
        }
      })
      .catch(err => appendToChat("assistant",`Error (plan): ${err.message||err}`))
      .finally(finish);
    return;
  }


  // collect phase state

  if (state==="collect"){
    generatePosterData(conversation,currentPosterData,"collect")
      .then(data => {
        console.log("COLLECT:",data);

        // in case of missing fields
        if (Array.isArray(data.follow_up) && data.follow_up.length){
          appendToChat("assistant",`Missing: ${data.follow_up.join(", ")}.`);
          finish();
          return;
        }

        // Merge collected fields
        currentPosterData = mergePosterData(currentPosterData,data);

        // Auto applies AI suggestions (only once)
        if (!suggestionsApplied){
          console.log("Applying suggestions...");
          const suggestionFields = [
            "suggested_title",
            "suggested_description",
            "suggested_cta_text",
            "suggested_alt_text_hero",
            "suggested_alt_text_logo"
          ];

          const mapped = {
            event_title: data.suggested_title || currentPosterData.event_title,
            event_description: data.suggested_description || currentPosterData.event_description,
            call_to_action: data.suggested_cta_text || currentPosterData.call_to_action,
            alt_text_hero: data.suggested_alt_text_hero,
            alt_text_logo: data.suggested_alt_text_logo
          };

          currentPosterData = mergePosterData(currentPosterData, mapped);
          suggestionsApplied = true;

          appendToChat("assistant","I've improved your text for clarity and accessibility!");
        }

        safePostToIframe({type:"updatePoster",payload:currentPosterData});
        appendToChat("assistant","Poster updated with your details!");
      })
      .catch(err => appendToChat("assistant",`Error (collect): ${err.message||err}`))
      .finally(finish);
    return;
  }


  // Finish helper
 
  function finish(){
    try {$w('#btnSend').enable();} catch(_){}
    try {$w('#msgInput').enable(); inputEl.value=""; inputEl.focus();} catch(_){}
    setStatus("");
  }
}


// Download PNG

export function btnDownload_click(event){
  if (lastDownloadTimer) clearTimeout(lastDownloadTimer);
  lastDownloadTimer = setTimeout(() => {
    appendToChat("assistant","I didn't receive the image. Try again with pop-ups enabled.");
  },6000);

  safePostToIframe({type:"exportRequest"});
}