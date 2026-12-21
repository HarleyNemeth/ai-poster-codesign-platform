/* /static/poster.js */
(function(){
  // The chat page and this renderer are now served from the same origin.
  const allowedParentOrigins = [window.location.origin];

  const poster = document.getElementById('poster');
  const stage = document.getElementById('stage');
  const page = document.getElementById('page');
  const PAGE_W = 794, PAGE_H = 1123;   // A4 portrait at 96 CSS px per inch
  const EXPORT_SCALE = 3;              // 2382x3369 px, about 288 DPI at A4
  const el = {
    logo: document.getElementById('logo'),
    orgName: document.getElementById('orgName'),
    hero: document.getElementById('hero'),
    title: document.getElementById('title'),
    subtitle: document.getElementById('subtitle'),
    metaDate: document.getElementById('metaDate'),
    metaTime: document.getElementById('metaTime'),
    metaLocation: document.getElementById('metaLocation'),
    desc: document.getElementById('desc'),
    cta: document.getElementById('cta'),
    ctaText: document.getElementById('ctaText'),
    contrastMsg: document.getElementById('contrastMsg'),
    alertBanner: document.getElementById('alertBanner')
  };

  const state = {
    data: null,
    azureImgProxy: "/img-proxy",
    ready: false,
    queue: []
  };

  /* 
     Colour palettes
  */
  const TOKEN_PALETTES = {
    govuk_default:       { background:"#ffffff", foreground:"#0b0c0c", accent:"#1d70b8" },
    govuk_high_contrast: { background:"#ffffff", foreground:"#0b0c0c", accent:"#0b0c0c" },
    brand_safe:          { background:"#ffffff", foreground:"#111111", accent:"#005ea5" },
    dark_mode:           { background:"#000000", foreground:"#ffffff", accent:"#ffffff" }
  };

  /* 
     Default palette for each template
  */
  const TEMPLATE_DEFAULT_TOKEN = {
    government: "govuk_default",
    modern:     "brand_safe",
    minimal:    "brand_safe",
    vibrant:    "govuk_high_contrast",
    corporate:  "brand_safe",
    dark_mode:  "dark_mode",

    event:      null,
    workshop:   "brand_safe",
    recruitment:"brand_safe",
    alert:      "govuk_high_contrast"
  };

  /*
     Template name and CSS class mapping
  */
  const TEMPLATE_CLASS_MAP = {
    government: 'template--government',
    modern:     'template--workshop',
    minimal:    'template--event',
    vibrant:    'template--alert',
    corporate:  'template--recruitment',

    // dark template addtitionn
    dark_mode:  'template--dark',

    event:      'template--event',
    workshop:   'template--workshop',
    recruitment:'template--recruitment',
    alert:      'template--alert'
  };

  /*
     Utility helpers
  */
  
  function applyRefinement(refine){
    if (!refine || typeof refine !== 'string') return;

    const r = refine.toLowerCase();

    if (r.includes('bigger title')) {
      el.title.style.fontSize = '58px';
    }

    if (r.includes('compact')) {
      poster.style.padding = '16px';
    }
  }
  function resolvePalette(input){
    if (!input) return TOKEN_PALETTES.brand_safe;
    if (typeof input === "string") {
      const key = input.trim().toLowerCase();
      if (TOKEN_PALETTES[key]) return TOKEN_PALETTES[key];
      if (isHex(key)) return { background:"#ffffff", foreground:"#111111", accent:normHex(key) };
      return TOKEN_PALETTES.brand_safe;
    }
    return {
      background: input.background || "#ffffff",
      foreground: input.foreground || "#111111",
      accent:     input.accent     || "#005ea5"
    };
  }

  function normalizeDateToDDMMYYYY(s) {
    if (!s) return s;
    s = s.trim();
    let m = s.match(/^(\d{4})-(\d{2})-(\d{2})$/);
    if (m) return `${m[3]}/${m[2]}/${m[1]}`;
    m = s.match(/^(\d{4})\/(\d{2})\/(\d{2})$/);
    if (m) return `${m[3]}/${m[2]}/${m[1]}`;
    m = s.match(/^(\d{2})\/(\d{2})\/(\d{4})$/);
    if (m) return s;
    return s;
  }

  function toSRGB(c){ c=c/255; return (c<=0.03928)? c/12.92 : Math.pow((c+0.055)/1.055,2.4); }
  function hexToRGB(hex){ if(!hex) return {r:0,g:0,b:0}; let h=hex.replace('#','').trim(); if(h.length===3) h=h.split('').map(x=>x+x).join(''); const n=parseInt(h,16); return { r:(n>>16)&255, g:(n>>8)&255, b:n&255 }; }
  function relativeLuminance(hex){ const {r,g,b}=hexToRGB(hex); const R=toSRGB(r),G=toSRGB(g),B=toSRGB(b); return 0.2126*R+0.7152*G+0.0722*B; }
  function contrastRatio(a,b){ const L1=relativeLuminance(a), L2=relativeLuminance(b); const lighter=Math.max(L1,L2), darker=Math.min(L1,L2); return (lighter+0.05)/(darker+0.05); }
  function isHex(x){ return typeof x==="string" && /^#?[0-9a-fA-F]{3,6}$/.test(x); }
  function normHex(h,fallback='#000000'){ if(!isHex(h)) return fallback; h=h.startsWith('#')?h:'#'+h; if(h.length===4) h='#'+h[1]+h[1]+h[2]+h[2]+h[3]+h[3]; return h.toLowerCase(); }

  function ensureContrast(bg, fg, large=false){
    const target=large?3.0:4.5;
    bg=normHex(bg,'#ffffff'); fg=normHex(fg,'#111111');
    let ratio=contrastRatio(bg,fg);
    if(ratio>=target) return {bg,fg};
    const cands=['#000','#111','#222','#333','#fff','#fefefe'];
    let best={fg,ratio};
    for(const c of cands){ const r=contrastRatio(bg,c); if(r>best.ratio) best={fg:c,ratio:r}; }
    return {bg,fg:best.fg};
  }

  /* WCAG 2.2 AA over EVERY rendered text element (fixes R1/R2/R9): each element's computed
     colour is checked against its effective background (nearest opaque ancestor background,
     which includes template CSS like banners, meta boxes and the CTA). Failing text is switched
     to black or white, whichever contrasts more. */
  const TEXT_SELECTORS = '#orgName, #alertBanner, #title, #subtitle, .meta-item strong, .meta-item span, #desc, #ctaText';

  function parseRGB(str){
    const m = /rgba?\(([^)]+)\)/.exec(str || '');
    if(!m) return null;
    const p = m[1].split(/[\s,\/]+/).filter(Boolean).map(Number);
    return { r:p[0], g:p[1], b:p[2], a: p.length > 3 ? p[3] : 1 };
  }
  function lumRGB(c){ return 0.2126*toSRGB(c.r)+0.7152*toSRGB(c.g)+0.0722*toSRGB(c.b); }
  function ratioRGB(a,b){ const L1=lumRGB(a), L2=lumRGB(b); return (Math.max(L1,L2)+0.05)/(Math.min(L1,L2)+0.05); }
  function effectiveBg(node){
    for(let n=node; n; n=n.parentElement){
      const c = parseRGB(getComputedStyle(n).backgroundColor);
      if(c && c.a >= 0.5) return c;
    }
    return {r:255,g:255,b:255,a:1};
  }
  function isLargeText(cs){
    const px = parseFloat(cs.fontSize), bold = parseInt(cs.fontWeight, 10) >= 700;
    return px >= 24 || (bold && px >= 18.66);
  }
  function enforceContrastAll(){
    const report = { checked: 0, adjusted: 0, failed: 0, minRatio: Infinity };
    poster.querySelectorAll(TEXT_SELECTORS).forEach(n => {
      n.style.removeProperty('color');
      if(n.getClientRects().length === 0 || !n.textContent.trim()) return;   // hidden or empty
      const cs = getComputedStyle(n);
      const fg = parseRGB(cs.color), bg = effectiveBg(n);
      if(!fg) return;
      const target = isLargeText(cs) ? 3.0 : 4.5;
      let r = ratioRGB(fg, bg);
      report.checked++;
      if(r < target){
        const black={r:0,g:0,b:0}, white={r:255,g:255,b:255};
        const useBlack = ratioRGB(black,bg) >= ratioRGB(white,bg);
        n.style.color = useBlack ? '#000000' : '#ffffff';
        r = ratioRGB(useBlack?black:white, bg);
        report.adjusted++;
        if(r < target) report.failed++;
      }
      report.minRatio = Math.min(report.minRatio, r);
    });
    el.contrastMsg.style.display = report.failed ? 'block' : 'none';
    poster.dataset.contrastChecked = report.checked;
    poster.dataset.contrastAdjusted = report.adjusted;
    poster.dataset.contrastFailed = report.failed;
    return report;
  }

  /* Scale the fixed-size page to fit the frame (fixes R3/R4/R5). */
  function fitToFrame(){
    const pad = 16;
    const s = Math.min((window.innerWidth - pad*2) / PAGE_W, (window.innerHeight - pad*2) / PAGE_H, 1.5);
    const scale = Math.max(s, 0.1);
    page.style.transform = `scale(${scale})`;
    stage.style.width = (PAGE_W*scale) + 'px';
    stage.style.height = (PAGE_H*scale) + 'px';
    stage.style.marginTop = Math.max(pad, (window.innerHeight - PAGE_H*scale)/2) + 'px';
  }
  window.addEventListener('resize', fitToFrame);
  fitToFrame();

  function validateInput(d){
    const errs=[];
    if(!d) errs.push('No data');
    if(!d?.event_title) errs.push('event_title missing');
    if(!d?.event_description) errs.push('event_description missing');
    if(!d?.date) errs.push('date missing');
    if(!d?.time) errs.push('time missing');
    if(!d?.location) errs.push('location missing');
    return errs;
  }

  function applyTemplate(t){
    const all = Object.values(TEMPLATE_CLASS_MAP);
    all.forEach(c => poster.classList.remove(c));
    all.forEach(c => document.body.classList.remove(c));

    const cls = TEMPLATE_CLASS_MAP[(t||'').toLowerCase()] || 'template--event';
    poster.classList.add(cls);
    document.body.classList.add(cls);

  }

  async function maybeProxy(src){
    if(!src) return '';
    if(!state.azureImgProxy) return src;
    if(/^https?:\/\//i.test(src)) return `${state.azureImgProxy}?url=${encodeURIComponent(src)}`;
    return src;
  }

  async function updatePoster(d){
    state.data = d || state.data || {};
	
    state.data = { ...(state.data || {}), ...(d || {}) };

    // allow template switching after initial render
    if (d && d.template_override) {
      state.data.template = d.template_override;
    }

    const errs=validateInput(state.data);
    if(errs.length){ postError('Validation: '+errs.join('; ')); }

    applyTemplate(state.data.template);

    const userScheme = state.data.color_scheme || state.data.colour_scheme || {};
    let paletteInput = userScheme;
    const hasUserObject = typeof userScheme === 'object' && (userScheme.background || userScheme.foreground || userScheme.accent);
    const hasUserToken  = typeof userScheme === 'string' && userScheme.trim() !== '';
    if (!hasUserObject && !hasUserToken) {
      const tplToken = TEMPLATE_DEFAULT_TOKEN[(state.data.template||'').toLowerCase()] || null;
      if (tplToken) paletteInput = tplToken;
    }

    // dark_mode template forces its own palette (its CSS assumes a dark background)
    if ((state.data.template||'').toLowerCase() === 'dark_mode') paletteInput = 'dark_mode';

    const palette = resolvePalette(paletteInput);
    const body=ensureContrast(palette.background, palette.foreground, false);

    poster.style.setProperty('--bg', body.bg);
    poster.style.setProperty('--fg', body.fg);
    poster.style.setProperty('--accent', palette.accent);

    el.orgName.textContent = state.data.organisation_name || '';
    el.title.textContent = state.data.event_title || 'Untitled Event';

    // Hide empty sections instead of rendering placeholders (R6)
    const brandBar = el.orgName.parentElement;
    brandBar.style.display = (state.data.organisation_name || state.data.logo_url) ? '' : 'none';
    const alertText = state.data.alert_text || state.data.banner_text || '';
    el.alertBanner.textContent = alertText;
    el.alertBanner.style.display = alertText ? 'block' : 'none';

    el.desc.textContent = state.data.event_description || '';

    el.metaDate.textContent = normalizeDateToDDMMYYYY(state.data.date || '') || '—';
    el.metaTime.textContent = state.data.time || '—';
    el.metaLocation.textContent = state.data.location || '—';

    if(state.data.logo_url){
      el.logo.src=await maybeProxy(state.data.logo_url);
      el.logo.style.display='block';
    } else el.logo.style.display='none';

    if(state.data.image_url){
      el.hero.src=await maybeProxy(state.data.image_url);
      el.hero.style.display='block';
    } else el.hero.style.display='none';

    // CTA: shown when any contact route is given; text defaults by route type.
    const ctaUrl = state.data.cta_url;
    const ctaPhone = state.data.cta_phone;
    const ctaEmail = state.data.cta_email;
    let ctaHref = '', ctaDefault = '';
    if (ctaUrl) {
      ctaHref = /^https?:\/\//i.test(ctaUrl) ? ctaUrl : `https://${ctaUrl}`;
      ctaDefault = 'Find out more';
    } else if (ctaPhone) {
      ctaHref = `tel:${String(ctaPhone).replace(/[^\d+]/g,'')}`;
      ctaDefault = `Call ${ctaPhone}`;
    } else if (ctaEmail) {
      ctaHref = `mailto:${ctaEmail}`;
      ctaDefault = `Email ${ctaEmail}`;
    }
    const ctaText = state.data.call_to_action || state.data.cta_text || ctaDefault;

    if (ctaHref) {
      el.ctaText.textContent = ctaText;
      el.cta.href = ctaHref;
      el.cta.style.display = 'inline-flex';
    } else {
      el.cta.style.display = 'none';
    }
    // Subtitle: CTA text when there is no button to carry it (org name is already in the brand bar)
    el.subtitle.textContent = (!ctaHref && (state.data.call_to_action || state.data.cta_text)) || '';
    el.subtitle.style.display = el.subtitle.textContent ? '' : 'none';

    const a11y = enforceContrastAll();
    postMessageSafe('updated', { contrast: a11y });
  }

  async function exportPNG(){
    // Capture at 1:1 page size (no preview scaling), then upscale for print resolution.
    const prev = page.style.transform;
    page.style.transform = 'none';
    try {
      const canvas = await html2canvas(poster, { useCORS:true, backgroundColor:null, scale:EXPORT_SCALE,
                                                 width:PAGE_W, height:PAGE_H, windowWidth:PAGE_W, windowHeight:PAGE_H });
      postMessageSafe('exportPNG', { dataURL: canvas.toDataURL('image/png') });
    } finally {
      page.style.transform = prev;
    }
  }

  function isAllowedOrigin(origin){ return allowedParentOrigins.includes(origin); }
  function postMessageSafe(type, payload){ window.parent.postMessage({type, payload}, allowedParentOrigins[0]); }
  function postError(message){ postMessageSafe('error', {message}); }

  window.addEventListener('message', async (event)=>{
    if(!isAllowedOrigin(event.origin)) return;
    const {type, payload} = event.data || {};
    if(type==='init') state.ready=true;
    else if(type==='updatePoster') await updatePoster(payload);
    else if(type==='exportRequest') await exportPNG();
    // 'applyLayoutOps' (refine) is still not handled: known limitation, see docs/LEGACY_AUDIT.md
  });

  // Tell the parent page the renderer is ready (handshake the UI waits for)
  postMessageSafe('ready', {});
})();
