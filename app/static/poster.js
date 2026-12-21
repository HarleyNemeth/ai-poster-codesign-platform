/* /static/poster.js: deterministic renderer for the design document.
   Input: the document (content fields + design choices + per-element overrides + custom elements),
   page settings (mm) and image assets. Output: the rendered page, a WCAG contrast report, the element
   list (for selection), and PNG / print-PDF exports. Direct manipulation (select, drag, double-click to
   edit text) is reported back to the chat page, which owns the document and its undo history. */
(function () {
  const ORIGIN = window.location.origin;
  const PX_PER_MM = 96 / 25.4;
  const MAX_EXPORT_PIXELS = 110e6;

  const $ = id => document.getElementById(id);
  const poster = $('poster'), stage = $('stage'), page = $('page'), content = $('content');
  const el = {
    logo: $('logo'), orgName: $('orgName'), brandBar: $('brandBar'), hero: $('hero'), heroBlock: $('heroBlock'),
    title: $('title'), subtitle: $('subtitle'), details: $('details'), when: $('when'),
    metaDate: $('metaDate'), metaTime: $('metaTime'), metaLocation: $('metaLocation'), desc: $('desc'),
    cta: $('cta'), ctaText: $('ctaText'), contrastMsg: $('contrastMsg'), alertBanner: $('alertBanner'),
    guides: $('guides'), guideTrim: $('guideTrim'), guideSafe: $('guideSafe'), menu: $('menu'), menuFoot: $('menuFoot'),
    legend: $('legend'), footer: $('footer'), dateBig: $('dateBig'), dateBigDay: $('dateBigDay'), dateBigMonth: $('dateBigMonth'),
    bgImg: $('bgImg'), bgOverlay: $('bgOverlay'), decorFrame: $('decorFrame'),
  };

  let data = {};
  let assets = {};
  let selected = null;
  let uShrink = 1;
  let settings = { width_mm: 210, height_mm: 297, bleed_mm: 3, safe_mm: 5, dpi: 300, guides: true };
  let CAT = null;

  const LEGACY_PALETTES = {
    govuk_default: { background: '#ffffff', foreground: '#0b0c0c', accent: '#1d70b8' },
    govuk_high_contrast: { background: '#ffffff', foreground: '#0b0c0c', accent: '#0b0c0c' },
    dark_mode: { background: '#0f1012', foreground: '#f2f2f2', accent: '#7cf2c4' },
  };
  const LEGACY_TEMPLATES = { event: 'minimal', workshop: 'modern', alert: 'vibrant', recruitment: 'corporate' };
  // Kept for tests and older saved posters: the class of each original template
  const PRESET_CLASS = { minimal: 'template--event', modern: 'template--workshop', vibrant: 'template--alert',
    corporate: 'template--recruitment', government: 'template--government', dark_mode: 'template--dark' };
  const ROLE_FIELD = { title: 'event_title', tagline: 'tagline', description: 'event_description', org: 'organisation_name',
    cta: 'call_to_action', footer: 'footer_note', alert: 'alert_text', venue: 'location' };

  async function catalog() {
    if (!CAT) CAT = await (await fetch('/static/catalog.json')).json();
    return CAT;
  }

  /* ---------- formatting ---------- */
  const MONTHS = ['January','February','March','April','May','June','July','August','September','October','November','December'];
  const DAYS = ['Sunday','Monday','Tuesday','Wednesday','Thursday','Friday','Saturday'];
  function parseISO(s) { const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s || ''); return m ? new Date(Date.UTC(+m[1], +m[2] - 1, +m[3])) : null; }
  function fmtDate(start, end) {
    const a = parseISO(start);
    if (!a) return start || '';
    const b = parseISO(end);
    const one = d => `${DAYS[d.getUTCDay()].slice(0, 3)} ${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
    if (!b || b <= a) return one(a);
    if (a.getUTCFullYear() === b.getUTCFullYear() && a.getUTCMonth() === b.getUTCMonth())
      return `${a.getUTCDate()}–${b.getUTCDate()} ${MONTHS[a.getUTCMonth()]} ${a.getUTCFullYear()}`;
    return `${one(a)} – ${one(b)}`;
  }
  function fmtClock(t) {
    const m = /^(\d{1,2}):(\d{2})$/.exec(t || '');
    if (!m) return { text: t || '', ampm: '' };
    let h = +m[1]; const min = m[2]; const ampm = h >= 12 ? 'pm' : 'am'; h = h % 12 || 12;
    return { text: min === '00' ? `${h}` : `${h}.${min}`, ampm };
  }
  function fmtTime(start, end) {
    const a = fmtClock(start);
    if (!a.ampm) return start || '';
    const b = fmtClock(end);
    if (!b.ampm) return a.text + a.ampm;
    return a.ampm === b.ampm ? `${a.text}–${b.text}${b.ampm}` : `${a.text}${a.ampm} – ${b.text}${b.ampm}`;
  }
  function fmtPrice(p, currency) {
    if (p === undefined || p === null || p === '') return '';
    const s = String(p).trim();
    if (/^\d+(\.\d+)?$/.test(s)) {
      const n = Number(s);
      const txt = Number.isInteger(n) && !s.includes('.') ? String(n) : n.toFixed(2);
      return (currency || '') + txt;
    }
    return s;
  }

  /* ---------- colour + WCAG contrast ---------- */
  const isHex = x => typeof x === 'string' && /^#[0-9a-fA-F]{6}$/.test(x);
  function toS(c) { c /= 255; return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4); }
  function parseRGB(str) {
    const m = /rgba?\(([^)]+)\)/.exec(str || '');
    if (!m) return null;
    const p = m[1].split(/[\s,\/]+/).filter(Boolean).map(Number);
    return { r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1 };
  }
  function hexRGB(h) { return { r: parseInt(h.slice(1, 3), 16), g: parseInt(h.slice(3, 5), 16), b: parseInt(h.slice(5, 7), 16), a: 1 }; }
  function lum(c) { return 0.2126 * toS(c.r) + 0.7152 * toS(c.g) + 0.0722 * toS(c.b); }
  function ratio(a, b) { const L1 = lum(a), L2 = lum(b); return (Math.max(L1, L2) + 0.05) / (Math.min(L1, L2) + 0.05); }

  // What is really behind a piece of text: its own (or an ancestor's) opaque background, otherwise the page
  // background sampled under the text (colour, gradient, picture, overlay and shapes).
  let sampler = null;
  function effectiveBg(node) {
    for (let n = node; n && n !== content; n = n.parentElement) {
      const c = parseRGB(getComputedStyle(n).backgroundColor);
      if (c && c.a >= 0.5) return c;
    }
    return sampleUnder(node) || parseRGB(getComputedStyle(poster).backgroundColor) || { r: 255, g: 255, b: 255 };
  }
  function posterRect(node) {
    const s = currentScale(), pr = poster.getBoundingClientRect(), r = node.getBoundingClientRect();
    return { x: (r.left - pr.left) / s, y: (r.top - pr.top) / s, w: r.width / s, h: r.height / s };
  }
  function sampleUnder(node) {
    if (!sampler) return null;
    const r = posterRect(node), k = sampler.k;
    const x = Math.max(0, Math.floor(r.x * k)), y = Math.max(0, Math.floor(r.y * k));
    const w = Math.max(1, Math.min(sampler.w - x, Math.ceil(r.w * k))), h = Math.max(1, Math.min(sampler.h - y, Math.ceil(r.h * k)));
    if (w <= 0 || h <= 0) return null;
    const d = sampler.ctx.getImageData(x, y, w, h).data;
    let R = 0, G = 0, B = 0, n = 0;
    for (let i = 0; i < d.length; i += 16) { R += d[i]; G += d[i + 1]; B += d[i + 2]; n++; }
    return n ? { r: R / n, g: G / n, b: B / n, a: 1 } : null;
  }
  async function buildSampler(bgSpec, imgURL) {
    const g = geometry(), k = Math.min(1, 400 / Math.max(g.fullW, g.fullH));
    const w = Math.max(1, Math.round(g.fullW * k)), h = Math.max(1, Math.round(g.fullH * k));
    const c = document.createElement('canvas'); c.width = w; c.height = h;
    const ctx = c.getContext('2d', { willReadFrequently: true });
    ctx.fillStyle = getComputedStyle(poster).backgroundColor; ctx.fillRect(0, 0, w, h);
    if (bgSpec.gradient) {
      const [a, b] = bgSpec.gradient, ang = ((bgSpec.angle ?? 180) - 90) * Math.PI / 180;
      const cx = w / 2, cy = h / 2, L = Math.abs(w * Math.cos(ang)) / 2 + Math.abs(h * Math.sin(ang)) / 2;
      const gr = ctx.createLinearGradient(cx - Math.cos(ang) * L, cy - Math.sin(ang) * L, cx + Math.cos(ang) * L, cy + Math.sin(ang) * L);
      gr.addColorStop(0, a); gr.addColorStop(1, b); ctx.fillStyle = gr; ctx.fillRect(0, 0, w, h);
    }
    if (imgURL) {
      try {
        const img = await loadImage(imgURL);
        ctx.globalAlpha = bgSpec.opacity ?? 1;
        const fit = bgSpec.fit === 'contain' ? Math.min : Math.max;
        const s = fit(w / img.width, h / img.height);
        ctx.drawImage(img, (w - img.width * s) / 2, (h - img.height * s) / 2, img.width * s, img.height * s);
        ctx.globalAlpha = 1;
      } catch (e) { /* unreadable image: fall back to colour */ }
    }
    if (bgSpec.overlay) {
      ctx.globalAlpha = bgSpec.overlay; ctx.fillStyle = bgSpec.overlay_colour || '#000000'; ctx.fillRect(0, 0, w, h); ctx.globalAlpha = 1;
    }
    // shapes sit under text: include them
    content.querySelectorAll('.custom-shape').forEach(n => {
      const r = posterRect(n); ctx.fillStyle = getComputedStyle(n).backgroundColor;
      if (n.classList.contains('round')) { ctx.beginPath(); ctx.ellipse((r.x + r.w / 2) * k, (r.y + r.h / 2) * k, r.w / 2 * k, r.h / 2 * k, 0, 0, 7); ctx.fill(); }
      else ctx.fillRect(r.x * k, r.y * k, r.w * k, r.h * k);
    });
    sampler = { ctx, k, w, h };
  }
  const TEXT_SELECTORS = '#orgName, #alertBanner, #title, #subtitle, .meta-item strong, .meta-item span, .when, #desc, #ctaText, .cta .arrow, ' +
    '.datebig__day, .datebig__month, .menu-section__title, .menu-section__note, .menu-item__row, .menu-item__desc, .menu-item__tags, ' +
    '.legend, #footer, .custom-text, .custom-badge';
  function enforceContrastAll() {
    const report = { checked: 0, adjusted: 0, failed: 0 };
    poster.querySelectorAll(TEXT_SELECTORS).forEach(n => {
      if (n.dataset.userColour) n.style.color = n.dataset.userColour; else n.style.removeProperty('color');
      n.style.removeProperty('text-shadow');
      if (n.getClientRects().length === 0 || !n.textContent.trim()) return;
      const cs = getComputedStyle(n);
      const fg = parseRGB(cs.color), bg = effectiveBg(n);
      if (!fg) return;
      const px = parseFloat(cs.fontSize) / currentU(), bold = parseInt(cs.fontWeight, 10) >= 700;
      const target = (px >= 24 || (bold && px >= 18.66)) ? 3.0 : 4.5;
      report.checked++;
      if (ratio(fg, bg) >= target) return;
      const black = { r: 0, g: 0, b: 0 }, white = { r: 255, g: 255, b: 255 };
      const useBlack = ratio(black, bg) >= ratio(white, bg);
      n.style.color = useBlack ? '#000000' : '#ffffff';
      report.adjusted++;
      if (ratio(useBlack ? black : white, bg) < target) {
        // busy picture behind: add a soft halo so the text stays readable in print
        n.style.textShadow = `0 0 ${currentU() * 8}px ${useBlack ? 'rgba(255,255,255,.9)' : 'rgba(0,0,0,.85)'}`;
        report.failed++;
      }
    });
    el.contrastMsg.style.display = report.adjusted ? 'block' : 'none';
    poster.dataset.contrastChecked = report.checked;
    poster.dataset.contrastAdjusted = report.adjusted;
    return report;
  }

  /* ---------- page geometry ---------- */
  function currentU() { return parseFloat(poster.style.getPropertyValue('--u')) || 1; }
  function currentScale() { const m = /scale\(([\d.]+)\)/.exec(page.style.transform || ''); return m ? +m[1] : 1; }
  function geometry() {
    const w = settings.width_mm, h = settings.height_mm, b = settings.bleed_mm || 0, s = settings.safe_mm || 0;
    const trimW = w * PX_PER_MM, trimH = h * PX_PER_MM, bleed = b * PX_PER_MM;
    const wr = trimW / 794, hr = trimH / 1123;
    const u = Math.min(Math.sqrt(wr * hr), 1.3 * Math.min(wr, hr)) * (uShrink || 1);
    const uFull = Math.min(Math.sqrt(wr * hr), 1.3 * Math.min(wr, hr));
    const pad = bleed + Math.max(s * PX_PER_MM, 46 * uFull);
    return { trimW, trimH, bleed, safe: s * PX_PER_MM, u, pad, fullW: trimW + 2 * bleed, fullH: trimH + 2 * bleed };
  }
  function layoutPage() {
    const g = geometry();
    poster.style.width = g.fullW + 'px'; poster.style.height = g.fullH + 'px';
    poster.style.setProperty('--u', g.u + 'px'); poster.style.setProperty('--pad', g.pad + 'px');
    page.style.width = g.fullW + 'px'; page.style.height = g.fullH + 'px';
    poster.classList.toggle('wide', g.trimW / g.trimH > 1.35);
    Object.assign(el.guideTrim.style, { left: g.bleed + 'px', top: g.bleed + 'px', width: g.trimW + 'px', height: g.trimH + 'px' });
    const inset = g.bleed + g.safe;
    Object.assign(el.guideSafe.style, { left: inset + 'px', top: inset + 'px', width: (g.fullW - 2 * inset) + 'px', height: (g.fullH - 2 * inset) + 'px' });
    el.guides.style.display = settings.guides ? '' : 'none';
    el.guideSafe.style.display = g.safe > 0 ? '' : 'none';
    const fi = g.bleed + (g.pad - g.bleed) * 0.45;
    Object.assign(el.decorFrame.style, { left: fi + 'px', top: fi + 'px', right: fi + 'px', bottom: fi + 'px' });
    fitToFrame();
  }
  function fitToFrame() {
    const g = geometry(), pad = 14;
    const s = Math.max(Math.min((innerWidth - pad * 2) / g.fullW, (innerHeight - pad * 2) / g.fullH), 0.02);
    page.style.transform = `scale(${s})`;
    stage.style.width = g.fullW * s + 'px'; stage.style.height = g.fullH * s + 'px';
    stage.style.marginTop = Math.max(pad, (innerHeight - g.fullH * s) / 2) + 'px';
  }
  addEventListener('resize', fitToFrame);

  /* ---------- fonts (loaded on demand from Google Fonts, all OFL/Apache) ---------- */
  const loadedFonts = new Set();
  function ensureFont(family) {
    if (!family || loadedFonts.has(family) || !CAT.fonts[family]) return;
    loadedFonts.add(family);
    const l = document.createElement('link'); l.rel = 'stylesheet';
    l.href = `https://fonts.googleapis.com/css2?family=${encodeURIComponent(family).replace(/%20/g, '+')}:wght@${CAT.fonts[family].weights}&display=block`;
    document.head.appendChild(l);
  }
  async function fontsReady(families) {
    await Promise.all([...families].filter(Boolean).map(f => document.fonts.load(`700 20px "${f}"`).catch(() => null)));
    await document.fonts.ready;
  }
  const stack = f => `'${f}', ${CAT.fonts[f] && CAT.fonts[f].category === 'serif' ? 'Georgia, serif' : 'Arial, sans-serif'}`;

  /* ---------- design resolution: preset -> layout + palette + font pairing, then overrides ---------- */
  function resolveDesign(d) {
    const kind = d.kind === 'menu' || (d.menu && (d.menu.sections || []).length && d.kind !== 'poster') ? 'menu' : 'poster';
    let presetId = LEGACY_TEMPLATES[(d.template || '').toLowerCase()] || (d.template || '').toLowerCase();
    if (!CAT.presets[presetId]) presetId = kind === 'menu' ? 'menu_classic' : 'minimal';
    const preset = CAT.presets[presetId];
    let layout = CAT.layouts[d.layout] ? d.layout : preset.layout;
    if (kind === 'menu' && CAT.layouts[layout].kind === 'poster') layout = 'menu-classic';
    if (kind === 'poster' && CAT.layouts[layout].kind === 'menu') layout = 'stack';
    const palette = { ...CAT.palettes[CAT.palettes[d.palette] ? d.palette : preset.palette] };
    let scheme = d.colour_scheme || d.color_scheme || {};
    if (typeof scheme === 'string') scheme = LEGACY_PALETTES[scheme] || {};
    if (isHex(scheme.background)) { palette.bg = scheme.background; }
    if (isHex(scheme.foreground)) { palette.fg = scheme.foreground; palette.muted = scheme.foreground; }
    if (isHex(scheme.accent)) { palette.accent = scheme.accent; palette.cta_bg = scheme.accent; palette.panel = scheme.accent; palette.cta_fg = ''; palette.panel_fg = ''; }
    if (isHex(scheme.panel)) palette.panel = scheme.panel;
    const pairing = { ...CAT.pairings[CAT.pairings[d.fonts] ? d.fonts : preset.fonts] };
    if (d.font && CAT.fonts[d.font]) pairing.display = d.font;                // a named heading font
    else if (d.font === 'serif') { pairing.display = 'Cormorant Garamond'; pairing.dw = 600; pairing.case = 'none'; }
    else if (d.font === 'sans') { pairing.display = 'Inter'; pairing.dw = 800; pairing.case = 'none'; }
    else if (d.font === 'display') { pairing.display = 'Anton'; pairing.dw = 400; pairing.case = 'uppercase'; }
    if (d.body_font && CAT.fonts[d.body_font]) pairing.text = d.body_font;
    return { kind, presetId, layout, palette, pairing };
  }
  function readableOn(hex) { const c = hexRGB(hex); return ratio(c, { r: 0, g: 0, b: 0 }) >= ratio(c, { r: 255, g: 255, b: 255 }) ? '#141414' : '#ffffff'; }

  function applyDesign(D, d) {
    [...poster.classList].filter(c => /^(layout--|template--|kind-|font-|align-|details--|has-)/.test(c)).forEach(c => poster.classList.remove(c));
    poster.classList.add('layout--' + D.layout, 'kind-' + D.kind);
    if (PRESET_CLASS[D.presetId]) poster.classList.add(PRESET_CLASS[D.presetId]);
    if (D.kind === 'menu' || D.layout === 'free' || d.details_style === 'lines') poster.classList.add('details--lines');
    if (d.align === 'center') poster.classList.add('align-center');
    const p = D.palette, s = poster.style;
    s.setProperty('--bg', p.bg); s.setProperty('--fg', p.fg); s.setProperty('--muted', p.muted || p.fg); s.setProperty('--accent', p.accent);
    s.setProperty('--cta-bg', p.cta_bg || p.accent); s.setProperty('--cta-fg', p.cta_fg || readableOn(p.cta_bg || p.accent));
    s.setProperty('--panel', p.panel || p.accent); s.setProperty('--panel-fg', p.panel_fg || readableOn(p.panel || p.accent));
    s.setProperty('--rule', p.rule || p.muted || p.fg);
    const f = D.pairing;
    ensureFont(f.display); ensureFont(f.text);
    s.setProperty('--display', stack(f.display)); s.setProperty('--text', stack(f.text));
    s.setProperty('--dw', f.dw); s.setProperty('--dcase', f.case); s.setProperty('--dtrack', f.track); s.setProperty('--dlh', f.lh);
    s.setProperty('--title-scale', String(Math.min(3, Math.max(0.3, Number(d.title_scale) || 1))));
    if (d.align === 'center') { content.style.textAlign = 'center'; content.style.alignItems = 'center'; }
    else if (d.align === 'left') { content.style.textAlign = 'left'; content.style.alignItems = 'stretch'; }
    else { content.style.removeProperty('text-align'); content.style.removeProperty('align-items'); }
    return [f.display, f.text];
  }

  /* ---------- assets / images ---------- */
  function resolveSrc(src) {
    if (!src) return '';
    if (src.startsWith('asset:')) return assets[src.slice(6)] || '';
    if (/^https?:\/\//i.test(src)) return `/img-proxy?url=${encodeURIComponent(src)}`;
    return src.startsWith('data:image/') ? src : '';
  }
  const imageCache = new Map();
  function loadImage(src) {
    if (!imageCache.has(src)) imageCache.set(src, new Promise((res, rej) => { const i = new Image(); i.onload = () => res(i); i.onerror = rej; i.src = src; }));
    return imageCache.get(src);
  }
  const blurCache = new Map();
  async function blurred(src, px) {
    const key = src.length + ':' + src.slice(-64) + ':' + px;
    if (blurCache.has(key)) return blurCache.get(key);
    const img = await loadImage(src);
    const k = Math.min(1, 1600 / Math.max(img.width, img.height));
    const c = document.createElement('canvas'); c.width = img.width * k; c.height = img.height * k;
    const ctx = c.getContext('2d'); ctx.filter = `blur(${px * k}px)`;
    ctx.drawImage(img, -px * 2 * k, -px * 2 * k, c.width + px * 4 * k, c.height + px * 4 * k);
    const out = c.toDataURL('image/jpeg', 0.92);
    blurCache.set(key, out); return out;
  }

  async function applyBackground(d) {
    const b = d.background || {};
    el.bgImg.style.backgroundImage = ''; el.bgImg.style.opacity = ''; el.bgOverlay.style.background = '';
    poster.style.removeProperty('background');
    if (Array.isArray(b.gradient) && b.gradient.length === 2 && b.gradient.every(isHex))
      poster.style.background = `linear-gradient(${b.angle ?? 180}deg, ${b.gradient[0]}, ${b.gradient[1]})`;
    let url = resolveSrc(b.image);
    if (url && b.blur) url = await blurred(url, Math.min(40, b.blur));
    if (url) {
      el.bgImg.style.backgroundImage = `url("${url}")`;
      el.bgImg.style.backgroundSize = b.fit === 'contain' ? 'contain' : 'cover';
      el.bgImg.style.opacity = String(b.opacity ?? 1);
    }
    if (b.overlay) el.bgOverlay.style.background = `${b.overlay_colour || '#000000'}${Math.round(Math.min(0.9, b.overlay) * 255).toString(16).padStart(2, '0')}`;
    return { spec: b, url };
  }

  /* ---------- content ---------- */
  function setText(node, text) { node.textContent = text || ''; node.classList.toggle('is-empty', !text); }

  function renderMenu(d, D) {
    el.menu.innerHTML = '';
    const sections = (d.menu && d.menu.sections) || [];
    const used = new Set();
    sections.forEach((sec, si) => {
      const s = document.createElement('section'); s.className = 'menu-section'; s.dataset.section = si;
      const h = document.createElement('h2'); h.className = 'menu-section__title'; h.textContent = sec.name || ''; s.appendChild(h);
      if (sec.note) { const n = document.createElement('p'); n.className = 'menu-section__note'; n.textContent = sec.note; s.appendChild(n); }
      (sec.items || []).forEach(it => {
        const item = document.createElement('div'); item.className = 'menu-item';
        const row = document.createElement('div'); row.className = 'menu-item__row';
        const name = document.createElement('span'); name.className = 'menu-item__name'; name.textContent = it.name || '';
        const tags = (it.tags || []).filter(t => CAT.dietary_tags[t]);
        tags.forEach(t => used.add(t));
        if (tags.length) { const t = document.createElement('span'); t.className = 'menu-item__tags'; t.textContent = tags.map(x => x.toUpperCase()).join(' '); name.appendChild(t); }
        const lead = document.createElement('span'); lead.className = 'menu-item__leader';
        const price = document.createElement('span'); price.className = 'menu-item__price'; price.textContent = fmtPrice(it.price, d.currency);
        row.append(name, lead, price); item.appendChild(row);
        if (!price.textContent) lead.style.visibility = 'hidden';
        if (it.description) { const p = document.createElement('p'); p.className = 'menu-item__desc'; p.textContent = it.description; item.appendChild(p); }
        s.appendChild(item);
      });
      el.menu.appendChild(s);
    });
    const g = geometry();
    let cols = D.layout === 'menu-columns' ? 2 : 1;
    if (D.layout === 'menu-modern' && sections.length > 2) cols = 2;
    if (g.trimW / g.trimH > 1.2) cols = Math.min(3, Math.max(cols, 2) + 1);
    if (settings.width_mm < 120) cols = 1;
    el.menu.style.columnCount = cols;
    setText(el.legend, [...used].map(t => `${t.toUpperCase()} ${CAT.dietary_tags[t].toLowerCase()}`).join(' · '));
    el.menuFoot.classList.toggle('is-empty', D.kind !== 'menu' || !used.size);
  }

  function renderContent(d, D) {
    setText(el.orgName, d.organisation_name);
    el.brandBar.classList.toggle('is-empty', !d.organisation_name && !d.logo_url);
    setText(el.alertBanner, d.alert_text);
    setText(el.title, d.event_title || (D.kind === 'menu' ? 'Menu' : 'Your event'));
    setText(el.subtitle, d.tagline);
    const date = fmtDate(d.date, d.end_date), time = fmtTime(d.time, d.end_time);
    const menuish = D.kind === 'menu';
    el.metaDate.textContent = date || 'To be confirmed';
    el.metaTime.textContent = time || 'To be confirmed';
    el.metaLocation.textContent = d.location || 'To be confirmed';
    setText(el.when, [date, time].filter(Boolean).join(' · '));
    const metaItems = el.details.querySelectorAll('.meta-item');
    if (menuish || D.layout === 'free') {
      metaItems[2].classList.toggle('is-empty', !d.location);
      el.details.classList.toggle('is-empty', !date && !time && !d.location);
    } else { metaItems.forEach(n => n.classList.remove('is-empty')); el.details.classList.remove('is-empty'); }
    const dt = parseISO(d.date);
    poster.classList.toggle('has-bigdate', !!dt && D.layout === 'big-date');
    setText(el.dateBigDay, dt ? String(dt.getUTCDate()) : '');
    setText(el.dateBigMonth, dt ? MONTHS[dt.getUTCMonth()].slice(0, 3) : '');
    el.dateBig.classList.toggle('is-empty', !dt);
    setText(el.desc, d.event_description);
    setText(el.footer, d.footer_note);

    const logo = resolveSrc(d.logo_url), hero = resolveSrc(d.image_url);
    if (logo) { el.logo.src = logo; el.logo.classList.remove('is-empty'); } else { el.logo.removeAttribute('src'); el.logo.classList.add('is-empty'); }
    if (hero) { el.hero.src = hero; el.hero.alt = d.image_alt || ''; el.hero.classList.remove('is-empty'); } else { el.hero.removeAttribute('src'); el.hero.classList.add('is-empty'); }
    poster.classList.toggle('has-hero', !!hero);

    let href = '', fallback = '';
    if (d.cta_url) { href = /^https?:\/\//i.test(d.cta_url) ? d.cta_url : `https://${d.cta_url}`; fallback = 'Find out more'; }
    else if (d.cta_phone) { href = `tel:${String(d.cta_phone).replace(/[^\d+]/g, '')}`; fallback = `Call ${d.cta_phone}`; }
    else if (d.cta_email) { href = `mailto:${d.cta_email}`; fallback = `Email ${d.cta_email}`; }
    if (href || d.call_to_action) {
      let text = d.call_to_action || fallback;
      if (d.cta_url && !/\./.test(text)) text += ` · ${d.cta_url.replace(/^https?:\/\/(www\.)?/i, '').replace(/\/$/, '')}`;
      else if (d.cta_phone && !text.includes(d.cta_phone)) text += ` · ${d.cta_phone}`;
      else if (d.cta_email && !text.includes(d.cta_email)) text += ` · ${d.cta_email}`;
      el.ctaText.textContent = text;
      if (href) el.cta.href = href; else el.cta.removeAttribute('href');
      el.cta.classList.remove('is-empty');
    } else el.cta.classList.add('is-empty');
    renderMenu(d, D);
  }

  /* ---------- custom elements ---------- */
  let qrLib = null;
  async function qrDataURL(text) {
    if (!qrLib) { await loadScript('https://cdn.jsdelivr.net/npm/qrcode-generator@1.4.4/qrcode.js'); qrLib = window.qrcode; }
    const q = qrLib(0, 'M'); q.addData(text); q.make();
    const svg = q.createSvgTag({ cellSize: 8, margin: 0, scalable: true });
    return 'data:image/svg+xml;base64,' + btoa(svg);
  }
  async function renderCustom(d) {
    content.querySelectorAll('.custom').forEach(n => n.remove());
    const els = d.elements || {};
    for (const [id, e] of Object.entries(els)) {
      if (!e || !e.type) continue;
      let n;
      if (e.type === 'text') { n = document.createElement('div'); n.className = 'custom custom-text'; n.textContent = e.text || ''; }
      else if (e.type === 'badge') { n = document.createElement('div'); n.className = 'custom custom-badge'; n.textContent = e.text || ''; }
      else if (e.type === 'shape') {
        n = document.createElement('div'); n.className = 'custom custom-shape' + (e.shape === 'circle' ? ' round' : '');
        if (e.shape === 'circle') n.style.borderRadius = '50%';
      }
      else if (e.type === 'line') { n = document.createElement('div'); n.className = 'custom custom-line'; }
      else if (e.type === 'qr') {
        const text = e.text || d.cta_url || '';
        if (!text) continue;
        n = document.createElement('img'); n.className = 'custom custom-qr'; n.alt = 'QR code';
        try { n.src = await qrDataURL(/^https?:/i.test(text) || !/\./.test(text) ? text : 'https://' + text); } catch (err) { continue; }
      }
      else if (e.type === 'image') {
        const src = resolveSrc(e.src); if (!src) continue;
        n = document.createElement('img'); n.className = 'custom custom-image'; n.alt = e.alt || ''; n.src = src;
      } else continue;
      n.dataset.el = id; n.dataset.custom = e.type;
      content.appendChild(n);
    }
    await Promise.all([...content.querySelectorAll('img.custom')].map(i => i.complete ? null : new Promise(r => { i.onload = i.onerror = r; })));
  }

  /* ---------- per-element overrides ---------- */
  const PLACE = {
    'top-left': ['left', 'top'], 'top': ['center', 'top'], 'top-right': ['right', 'top'],
    'left': ['left', 'middle'], 'center': ['center', 'middle'], 'right': ['right', 'middle'],
    'bottom-left': ['left', 'bottom'], 'bottom': ['center', 'bottom'], 'bottom-right': ['right', 'bottom'],
  };
  const WEIGHT = { light: 300, regular: 400, medium: 500, bold: 700, black: 900 };
  const SPACING = { tight: '-0.03em', normal: '0', wide: '0.08em', wider: '0.18em' };
  const nodesFor = id => [...poster.querySelectorAll(`[data-el="${CSS.escape(id)}"]`)];

  function clearOverrides() {
    poster.querySelectorAll('[data-el]').forEach(n => {
      ['position', 'left', 'top', 'width', 'height', 'transform', 'opacity', 'z-index', 'font-family', 'font-weight', 'letter-spacing',
        'text-align', 'align-self', 'margin', 'font-size', 'line-height', 'background', 'background-color', 'color', 'max-width',
        'border-radius', 'padding', 'display'].forEach(p => n.style.removeProperty(p));
      n.style.removeProperty('--s'); n.style.removeProperty('--fx-c');
      n.classList.remove('fx-shadow', 'fx-outline', 'fx-highlight', 'case-upper', 'case-normal', 'case-title', 'is-locked', 'is-hidden-el');
      delete n.dataset.userColour; delete n.dataset.placed;
    });
  }
  function applyOverrides(d) {
    const g = geometry();
    for (const [id, e] of Object.entries(d.elements || {})) {
      if (!e) continue;
      nodesFor(id).forEach(n => {
        if (e.hidden) { n.style.display = 'none'; return; }
        if (e.scale && e.scale !== 1) n.style.setProperty('--s', String(e.scale));
        if (e.fs) n.style.fontSize = (e.fs * g.trimH) + 'px';                       // exact size from an import
        if (e.font && CAT.fonts[e.font]) { ensureFont(e.font); n.style.fontFamily = stack(e.font); }
        if (e.weight && WEIGHT[e.weight]) n.style.fontWeight = WEIGHT[e.weight];
        if (e.spacing && SPACING[e.spacing] !== undefined) n.style.letterSpacing = SPACING[e.spacing];
        if (e.case) n.classList.add('case-' + e.case);
        if (e.align) { n.style.textAlign = e.align; if (!e.place && e.x === undefined) n.style.alignSelf = { left: 'flex-start', center: 'center', right: 'flex-end' }[e.align]; }
        if (isHex(e.colour)) {
          if (n.dataset.custom === 'shape' || n.dataset.custom === 'line') n.style.background = e.colour;
          else { n.style.color = e.colour; n.dataset.userColour = e.colour; }
        }
        if (isHex(e.fill)) n.style.background = e.fill;
        if (e.effect && e.effect !== 'none') {
          n.classList.add('fx-' + e.effect);
          n.style.setProperty('--fx-c', isHex(e.effect_colour) ? e.effect_colour : (e.effect === 'highlight' ? 'var(--accent)' : 'var(--bg)'));
        }
        if (e.opacity !== undefined) n.style.opacity = String(Math.max(0.05, Math.min(1, e.opacity)));
        if (e.layer === 'front') { n.style.zIndex = '20'; if (!n.dataset.custom) n.style.position = 'relative'; }
        if (e.layer === 'back') { n.style.zIndex = '-1'; if (!n.dataset.custom) n.style.position = 'relative'; }
        if (e.locked) n.classList.add('is-locked');
        if (e.w) n.style.width = (e.w * g.trimW) + 'px';
        if (e.h) n.style.height = (e.h * g.trimH) + 'px';
        if (typeof e.radius === 'number') n.style.borderRadius = (Math.max(0, Math.min(0.5, e.radius)) * g.trimH) + 'px';
        if (n.dataset.custom === 'text' && isHex(e.fill) && e.h) {        // text on a plate (an imported label/button)
          Object.assign(n.style, { display: 'flex', alignItems: 'center', boxSizing: 'border-box', padding: '0 0.45em',
            justifyContent: { left: 'flex-start', center: 'center', right: 'flex-end' }[e.align || 'center'] });
        }
      });
    }
  }
  // Placement runs after fitting, because it needs final sizes.
  function placeElements(d) {
    const g = geometry();
    const cw = content.clientWidth, ch = content.clientHeight;
    const originX = g.pad - g.bleed, originY = g.pad - g.bleed;   // trim origin -> content origin
    const all = { ...(d.elements || {}) };
    content.querySelectorAll('.custom').forEach(n => { if (!all[n.dataset.el]) all[n.dataset.el] = {}; });
    for (const [id, e] of Object.entries(all)) {
      if (!e || e.hidden) continue;
      nodesFor(id).forEach(n => {
        const isCustom = !!n.dataset.custom;
        const placed = isCustom || e.place || (e.x !== undefined && e.y !== undefined);
        if (placed) {
          n.style.position = 'absolute'; n.style.margin = '0';
          if (!e.w && !isCustom) n.style.maxWidth = cw + 'px';
          if (isCustom && e.type === 'shape' && !e.w) n.style.width = (e.shape === 'band' ? g.fullW : 0.3 * g.trimW) + 'px';
          if (isCustom && e.type === 'shape' && !e.h) n.style.height = (e.shape === 'band' ? 0.12 * g.trimH : e.shape === 'circle' ? 0.3 * g.trimW : 0.15 * g.trimH) + 'px';
          if (isCustom && e.type === 'line' && !e.w) n.style.width = (0.4 * g.trimW) + 'px';
          if (isCustom && e.type === 'image' && !e.w) n.style.width = (0.4 * g.trimW) + 'px';
          if (isCustom && e.type === 'text' && !e.w) n.style.maxWidth = cw + 'px';
          const nw = n.offsetWidth, nh = n.offsetHeight;
          let left, top;
          if (e.x !== undefined && e.y !== undefined) { left = e.x * g.trimW - originX; top = e.y * g.trimH - originY; }
          else {
            const [h, v] = PLACE[e.place] || PLACE.center;
            left = h === 'left' ? 0 : h === 'center' ? (cw - nw) / 2 : cw - nw;
            top = v === 'top' ? 0 : v === 'middle' ? (ch - nh) / 2 : ch - nh;
          }
          if (e.type === 'shape' && e.shape === 'band') {                    // bands run edge to edge into the bleed
            left = -g.pad;
            const [, v] = PLACE[e.place] || PLACE.top;
            if (e.y === undefined) top = v === 'top' ? -g.pad : v === 'bottom' ? ch - nh + g.pad : top;
          } else if (!isCustom && e.x === undefined) {
            top = avoidCollisions(n, left, top, nw, nh, (PLACE[e.place] || PLACE.center)[1]);
          }
          n.style.left = left + 'px'; n.style.top = top + 'px';
          n.dataset.placed = '1';
        }
        const t = [];
        if (e.dx || e.dy) t.push(`translate(${(e.dx || 0) * g.trimW}px, ${(e.dy || 0) * g.trimH}px)`);
        if (e.rotate) t.push(`rotate(${e.rotate}deg)`);
        if (t.length) n.style.transform = t.join(' ');
      });
    }
  }

  // A role element placed by name (e.g. "title to the top") should not land on top of other text:
  // slide it away from whatever it would cover, in the direction away from its anchor edge.
  function avoidCollisions(node, left, top, w, h, v) {
    const s = currentScale(), cr = content.getBoundingClientRect();
    const others = [...content.children].filter(n => n !== node && !n.dataset.placed && !n.classList.contains('custom') && n.getClientRects().length)
      .map(n => { const r = n.getBoundingClientRect(); return { x: (r.left - cr.left) / s, y: (r.top - cr.top) / s, w: r.width / s, h: r.height / s }; });
    const gap = 16 * currentU();
    for (let i = 0; i < 6; i++) {
      const hit = others.find(o => left < o.x + o.w && left + w > o.x && top < o.y + o.h && top + h > o.y);
      if (!hit) break;
      top = v === 'bottom' ? hit.y - h - gap : hit.y + hit.h + gap;
    }
    return top;
  }

  /* ---------- fitting ---------- */
  function fitTitle() {
    if (el.title.style.fontSize && (data.elements || {}).title && data.elements.title.fs) return;
    el.title.style.removeProperty('font-size');
    const g = geometry();
    let size = parseFloat(getComputedStyle(el.title).fontSize);
    const minSize = 16 * g.u;
    for (let i = 0; i < 60 && size > minSize; i++) {
      const tooWide = el.title.scrollWidth > el.title.clientWidth + 1;
      const tooTall = el.title.offsetHeight > g.trimH * 0.45;
      if (!tooWide && !tooTall) break;
      size *= 0.95; el.title.style.fontSize = size + 'px';
    }
  }
  function overflowing() {
    // only the flowing content can overflow; placed elements are where the designer put them
    let bottom = 0;
    const top = content.getBoundingClientRect().top;
    [...content.children].forEach(n => {
      if (n.dataset.placed || n.classList.contains('custom') || !n.getClientRects().length) return;
      // negative margins mean the layout bleeds this element to the page edge on purpose
      const mb = Math.min(0, parseFloat(getComputedStyle(n).marginBottom) || 0) * currentScale();
      bottom = Math.max(bottom, n.getBoundingClientRect().bottom + mb - top);
    });
    return bottom / currentScale() > content.clientHeight + 1;
  }
  function contentBottom() {
    let bottom = 0; const top = content.getBoundingClientRect().top;
    [...content.children].forEach(n => {
      if (n.dataset.placed || n.classList.contains('custom') || !n.getClientRects().length || n.id === 'menuFoot' || n.id === 'footer') return;
      bottom = Math.max(bottom, n.getBoundingClientRect().bottom - top);
    });
    return bottom / currentScale();
  }
  function fitContent(d, kind) {
    uShrink = 1;
    const step = () => { layoutPage(); applyOverrides(d); fitTitle(); };
    step();
    for (let i = 0; i < 30 && overflowing(); i++) { uShrink *= 0.94; step(); }
    // menus: grow the type to use the page instead of leaving the bottom half empty
    if (kind === 'menu' && !overflowing()) {
      for (let i = 0; i < 14 && contentBottom() < content.clientHeight * 0.8; i++) {
        const prev = uShrink; uShrink *= 1.06; step();
        if (overflowing() || uShrink > 1.7) { uShrink = prev; step(); break; }
      }
    }
    poster.dataset.shrink = uShrink.toFixed(2);
  }

  /* ---------- render ---------- */
  let renderSeq = 0;
  async function render() {
    const seq = ++renderSeq;
    await catalog();
    const d = data;
    const D = resolveDesign(d);
    const fams = new Set(applyDesign(D, d));
    Object.values(d.elements || {}).forEach(e => { if (e && e.font && CAT.fonts[e.font]) { ensureFont(e.font); fams.add(e.font); } });
    renderContent(d, D);
    const bg = await applyBackground(d);
    await renderCustom(d);
    await fontsReady(fams);
    await Promise.all([el.logo, el.hero].map(i => (!i.getAttribute('src') || i.complete) ? null : new Promise(r => { i.onload = i.onerror = r; })));
    if (seq !== renderSeq) return;
    clearOverrides();
    fitContent(d, D.kind);
    placeElements(d);
    await buildSampler(bg.spec, bg.url);
    const report = enforceContrastAll();
    markSelection();
    post('updated', { contrast: report, elements: listElements(), design: { preset: D.presetId, layout: D.layout, kind: D.kind } });
  }

  function listElements() {
    const out = [];
    poster.querySelectorAll('[data-el]').forEach(n => {
      if (!n.getClientRects().length || n.classList.contains('is-empty')) return;
      const r = posterRect(n);
      out.push({ id: n.dataset.el, type: n.dataset.custom || 'role', x: r.x, y: r.y, w: r.w, h: r.h,
        text: (n.textContent || '').trim().slice(0, 60) });
    });
    return out;
  }

  /* ---------- direct manipulation: select, drag, double-click to edit ---------- */
  function markSelection() {
    poster.querySelectorAll('.is-selected').forEach(n => n.classList.remove('is-selected'));
    if (selected) nodesFor(selected).forEach(n => n.classList.add('is-selected'));
  }
  const pickable = t => t && t.closest && t.closest('[data-el]');
  let drag = null;
  poster.addEventListener('pointerdown', ev => {
    const n = pickable(ev.target);
    if (!n || n.isContentEditable) return;
    // the innermost element is selected (the venue, not the whole details block); a menu click selects the menu
    const target = n;
    const id = target.dataset.el;
    selected = id; markSelection();
    post('selected', { id, text: (target.textContent || '').trim().slice(0, 40) });
    if (target.classList.contains('is-locked')) return;
    ev.preventDefault();
    const e = (data.elements || {})[id] || {};
    drag = { id, node: target, x0: ev.clientX, y0: ev.clientY, dx0: e.dx || 0, dy0: e.dy || 0, moved: false, base: target.style.transform };
    target.setPointerCapture(ev.pointerId);
  });
  poster.addEventListener('pointermove', ev => {
    if (!drag) return;
    const s = currentScale(), g = geometry();
    const ddx = (ev.clientX - drag.x0) / s, ddy = (ev.clientY - drag.y0) / s;
    if (Math.abs(ddx) + Math.abs(ddy) > 3) drag.moved = true;
    if (!drag.moved) return;
    const e = (data.elements || {})[drag.id] || {};
    const t = [`translate(${(drag.dx0 * g.trimW) + ddx}px, ${(drag.dy0 * g.trimH) + ddy}px)`];
    if (e.rotate) t.push(`rotate(${e.rotate}deg)`);
    drag.node.style.transform = t.join(' ');
    drag.last = { dx: drag.dx0 + ddx / g.trimW, dy: drag.dy0 + ddy / g.trimH };
  });
  poster.addEventListener('pointerup', () => {
    if (drag && drag.moved && drag.last) post('elementChanged', { id: drag.id, changes: { dx: +drag.last.dx.toFixed(4), dy: +drag.last.dy.toFixed(4) }, label: 'Moved' });
    drag = null;
  });
  // the button is a real link (for PDFs and accessibility) but in the editor a click must never navigate away
  poster.addEventListener('click', ev => { if (ev.target.closest && ev.target.closest('a')) ev.preventDefault(); });
  poster.addEventListener('dblclick', ev => {
    const n = pickable(ev.target);
    if (!n || n.classList.contains('is-locked')) return;
    const id = n.dataset.el;
    const editable = ROLE_FIELD[id] || ((data.elements || {})[id] && ['text', 'badge'].includes(data.elements[id].type));
    if (!editable) { post('hint', { message: 'Change this one by asking in the chat.' }); return; }
    const node = id === 'cta' ? el.ctaText : id === 'venue' ? el.metaLocation : n;
    const before = node.textContent;
    if (id === 'cta') node.textContent = data.call_to_action || before;
    node.contentEditable = 'true'; node.focus();
    document.getSelection().selectAllChildren(node);
    const done = commit => {
      node.contentEditable = 'false';
      node.removeEventListener('blur', onBlur); node.removeEventListener('keydown', onKey);
      const text = node.innerText.replace(/\s+\n/g, '\n').trim();
      if (commit && text !== before) post('textEdited', { id, text });
      else node.textContent = before;
    };
    const onBlur = () => done(true);
    const onKey = k => { if (k.key === 'Enter' && !k.shiftKey) { k.preventDefault(); node.blur(); } if (k.key === 'Escape') { done(false); } };
    node.addEventListener('blur', onBlur); node.addEventListener('keydown', onKey);
  });
  addEventListener('keydown', ev => {
    if (document.activeElement && document.activeElement.isContentEditable) return;
    const mod = ev.ctrlKey || ev.metaKey;
    if (mod && ev.key.toLowerCase() === 'z') { ev.preventDefault(); post('key', { action: ev.shiftKey ? 'redo' : 'undo' }); return; }
    if (mod && ev.key.toLowerCase() === 'y') { ev.preventDefault(); post('key', { action: 'redo' }); return; }
    if (!selected) return;
    const step = ev.shiftKey ? 0.05 : 0.01;
    const arrows = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
    if (arrows[ev.key]) {
      ev.preventDefault();
      const e = (data.elements || {})[selected] || {};
      post('elementChanged', { id: selected, changes: { dx: +((e.dx || 0) + arrows[ev.key][0]).toFixed(4), dy: +((e.dy || 0) + arrows[ev.key][1]).toFixed(4) }, label: 'Nudged' });
    }
    if (ev.key === 'Delete' || ev.key === 'Backspace') { ev.preventDefault(); post('key', { action: 'delete', id: selected }); }
    if (ev.key === 'Escape') { selected = null; markSelection(); post('selected', { id: null }); }
  });

  /* ---------- export ---------- */
  function exportScale(dpi) {
    const g = geometry();
    return Math.min((dpi || 300) / 96, Math.sqrt(MAX_EXPORT_PIXELS / (g.fullW * g.fullH)));
  }
  async function capture(dpi) {
    await document.fonts.ready;
    const g = geometry(), scale = exportScale(dpi);
    const prev = page.style.transform;
    page.style.transform = 'none';
    poster.classList.add('exporting'); poster.classList.remove('editable');
    el.contrastMsg.style.visibility = 'hidden';
    try {
      const canvas = await html2canvas(poster, { useCORS: true, backgroundColor: null, scale,
        width: g.fullW, height: g.fullH, windowWidth: Math.ceil(g.fullW), windowHeight: Math.ceil(g.fullH) });
      return { canvas, effectiveDpi: Math.round(scale * 96) };
    } finally {
      page.style.transform = prev;
      poster.classList.remove('exporting'); poster.classList.add('editable');
      el.contrastMsg.style.visibility = '';
    }
  }
  function loadScript(src) {
    return new Promise((res, rej) => { const s = document.createElement('script'); s.src = src; s.onload = res; s.onerror = rej; document.head.appendChild(s); });
  }
  async function exportPNG(dpi) {
    const { canvas, effectiveDpi } = await capture(dpi);
    post('exportPNG', { dataURL: canvas.toDataURL('image/png'), width: canvas.width, height: canvas.height,
      note: `PNG ${canvas.width}×${canvas.height}px · ${effectiveDpi} dpi${settings.bleed_mm ? ` · includes ${settings.bleed_mm} mm bleed` : ''}` });
  }
  async function exportPDF(dpi) {
    if (!window.jspdf) await loadScript('https://cdn.jsdelivr.net/npm/jspdf@2.5.2/dist/jspdf.umd.min.js');
    const { canvas, effectiveDpi } = await capture(dpi);
    const w = settings.width_mm, h = settings.height_mm, b = settings.bleed_mm || 0;
    const slug = b + 8, W = w + 2 * slug, H = h + 2 * slug;
    const pdf = new window.jspdf.jsPDF({ unit: 'mm', format: [W, H], orientation: W > H ? 'landscape' : 'portrait', compress: true });
    pdf.addImage(canvas.toDataURL('image/jpeg', 0.95), 'JPEG', slug - b, slug - b, w + 2 * b, h + 2 * b, undefined, 'FAST');
    pdf.setLineWidth(0.25); pdf.setDrawColor(0, 0, 0);
    const off = b + 2, len = 5;
    [[slug, slug], [slug + w, slug], [slug, slug + h], [slug + w, slug + h]].forEach(([x, y], i) => {
      const sx = i % 2 ? 1 : -1, sy = i < 2 ? -1 : 1;
      pdf.line(x + sx * off, y, x + sx * (off + len), y);
      pdf.line(x, y + sy * off, x, y + sy * (off + len));
    });
    pdf.setFontSize(6); pdf.setTextColor(0, 0, 0);
    pdf.text(`Trim ${w} × ${h} mm · bleed ${b} mm · ${effectiveDpi} dpi · RGB`, slug, H - 3);
    pdf.setProperties({ title: data.event_title || 'Poster', creator: 'Poster Co-Designer' });
    post('exportPDF', { dataURL: pdf.output('datauristring'),
      note: `Raster PDF: ${w} × ${h} mm trim + ${b} mm bleed with crop marks, ${effectiveDpi} dpi, RGB.` });
  }

  /* ---------- print snapshot (ADR-005) ----------
     The server builds the print PDF from: (1) an "art layer" rendered with the vectorisable text made transparent,
     and (2) one run per word: its box, baseline, font, weight, size and colour, in CSS px from the bleed corner.
     Text the PDF can't reproduce exactly (rotated, glow/shadow, outline, gradient fill, transparency, a font we
     can't embed) stays in the art layer and is reported, so what prints is what you see. */
  const BLOCKERS = [
    [cs => cs.textShadow && cs.textShadow !== 'none', 'shadow or glow effect'],
    [cs => parseFloat(cs.webkitTextStrokeWidth || '0') > 0, 'outline effect'],
    [cs => (cs.backgroundClip || cs.webkitBackgroundClip) === 'text', 'gradient text'],
    [cs => cs.filter && cs.filter !== 'none', 'filter effect'],
    [cs => cs.mixBlendMode && cs.mixBlendMode !== 'normal', 'blend mode'],
    [cs => cs.writingMode && !cs.writingMode.startsWith('horizontal'), 'vertical text'],
    [cs => cs.fontVariantCaps && cs.fontVariantCaps !== 'normal', 'small caps'],
  ];
  function firstFamily(stackStr) { return (stackStr.split(',')[0] || '').trim().replace(/^["']|["']$/g, ''); }
  function parseColour(c) {
    const m = /rgba?\(([\d.]+),\s*([\d.]+),\s*([\d.]+)(?:,\s*([\d.]+))?/.exec(c || '');
    if (!m) return null;
    return { hex: '#' + [m[1], m[2], m[3]].map(v => Math.round(+v).toString(16).padStart(2, '0')).join(''), a: m[4] === undefined ? 1 : +m[4] };
  }
  // why this text can't be vector text in the PDF (null = it can), and the scale applied by ancestors
  function textBlocker(node) {
    let scale = 1;
    for (let a = node; a && a !== poster.parentElement; a = a.parentElement) {
      const cs = getComputedStyle(a);
      if (parseFloat(cs.opacity) < 0.999) return { why: 'transparency' };
      if (cs.transform && cs.transform !== 'none') {
        const m = /matrix\(([^)]+)\)/.exec(cs.transform);
        if (!m) return { why: 'rotation' };
        const [ma, mb, mc, md] = m[1].split(',').map(Number);
        if (Math.abs(mb) > 1e-3 || Math.abs(mc) > 1e-3 || Math.abs(ma - md) > 1e-3) return { why: 'rotation' };
        scale *= ma;
      }
      if (cs.rotate && cs.rotate !== 'none' && parseFloat(cs.rotate) !== 0) return { why: 'rotation' };
      if (cs.scale && cs.scale !== 'none') scale *= parseFloat(cs.scale) || 1;
      for (const [test, why] of BLOCKERS) if (test(cs)) return { why };
    }
    return { why: null, scale };
  }
  function caseOf(word, tt, atStart) {
    if (tt === 'uppercase') return word.toUpperCase();
    if (tt === 'lowercase') return word.toLowerCase();
    if (tt === 'capitalize' && atStart) return word.charAt(0).toUpperCase() + word.slice(1);
    return word;
  }
  const measureCtx = document.createElement('canvas').getContext('2d');
  async function printSnapshot(dpi) {
    await document.fonts.ready;
    const g = geometry(), scale = exportScale(dpi);
    const prev = page.style.transform;
    page.style.transform = 'none';
    poster.classList.add('exporting'); poster.classList.remove('editable');
    el.contrastMsg.style.visibility = 'hidden';
    const hidden = [];
    try {
      const origin = poster.getBoundingClientRect();
      const runs = [], rasterText = [], images = [];
      const walker = document.createTreeWalker(poster, NodeFilter.SHOW_TEXT);
      const nodes = [];
      while (walker.nextNode()) nodes.push(walker.currentNode);
      const range = document.createRange();
      for (const tn of nodes) {
        const text = tn.nodeValue, pe = tn.parentElement;
        if (!text || !text.trim() || !pe) continue;
        if (pe.closest('.guide, #contrastMsg, script, style')) continue;
        if (pe.checkVisibility && !pe.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) continue;
        const elId = (pe.closest('[data-el]') || {}).dataset?.el || null;
        const cs = getComputedStyle(pe), fam = firstFamily(cs.fontFamily);
        const col = parseColour(cs.color), fill = parseColour(cs.webkitTextFillColor);
        let { why, scale: sc } = textBlocker(pe);
        if (!why && !CAT.fonts[fam]) why = 'a font that can\'t be embedded';
        if (!why && (!col || col.a < 0.999 || (fill && fill.hex !== col.hex))) why = 'transparency';
        if (why) { rasterText.push({ el: elId || '', reason: why }); continue; }
        const sizePx = parseFloat(cs.fontSize) * sc, weight = parseInt(cs.fontWeight, 10) || 400;
        const italic = cs.fontStyle === 'italic' || cs.fontStyle.startsWith('oblique');
        measureCtx.font = `${italic ? 'italic ' : ''}${weight} ${sizePx}px "${fam}"`;
        const fm = measureCtx.measureText('Hg');
        const asc = fm.fontBoundingBoxAscent, desc = fm.fontBoundingBoxDescent;
        const local = [];
        for (const m of text.matchAll(/\S+/g)) {
          range.setStart(tn, m.index); range.setEnd(tn, m.index + m[0].length);
          const rects = [...range.getClientRects()].filter(r => r.width > 0.5 && r.height > 0.5);
          if (!rects.length) continue;
          // a word broken across lines (hyphenation/overflow) is emitted per character
          const pieces = rects.length === 1 ? [[m[0], rects[0], m.index]] : [...m[0]].map((ch, i) => {
            range.setStart(tn, m.index + i); range.setEnd(tn, m.index + i + 1);
            return [ch, range.getBoundingClientRect(), m.index + i];
          });
          for (const [word, r, idx] of pieces) {
            if (r.width <= 0) continue;
            const atStart = idx === 0 || /\s/.test(text[idx - 1]);
            local.push({ t: caseOf(word, cs.textTransform, atStart), x: +(r.left - origin.left).toFixed(2), y: +(r.top - origin.top).toFixed(2),
              w: +r.width.toFixed(2), h: +r.height.toFixed(2), base: +(r.top - origin.top + asc + (r.height - asc - desc) / 2).toFixed(2),
              size: +sizePx.toFixed(3), font: fam, weight, italic, colour: col.hex, el: elId });
          }
        }
        if (!local.length) continue;
        runs.push(...local);
        // knock the text out of the art layer (the PDF draws it as vector text instead)
        const span = document.createElement('span');
        span.style.cssText = 'color:transparent!important;-webkit-text-fill-color:transparent!important;text-decoration-color:transparent!important';
        tn.replaceWith(span); span.appendChild(tn);
        hidden.push(span);
      }
      // placed pictures: their effective resolution at print size
      poster.querySelectorAll('img').forEach(img => {
        if (!img.naturalWidth || (img.checkVisibility && !img.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }))) return;
        const r = img.getBoundingClientRect();
        if (r.width < 4) return;
        // object-fit: contain shows the whole picture inside the box: the drawn width is the limiting one
        const fit = getComputedStyle(img).objectFit, k = img.naturalWidth / img.naturalHeight;
        const drawnW = fit === 'contain' ? Math.min(r.width, r.height * k) : fit === 'cover' ? Math.max(r.width, r.height * k) : r.width;
        images.push({ el: (img.closest('[data-el]') || {}).dataset?.el || null, nat_w: img.naturalWidth, nat_h: img.naturalHeight, w: drawnW, h: drawnW / k });
      });
      const bgUrl = /url\("?(.*?)"?\)$/.exec(el.bgImg.style.backgroundImage || '');
      if (bgUrl) {
        const im = new Image(); im.src = bgUrl[1];
        try { await im.decode(); } catch (_) { /* ignore */ }
        if (im.naturalWidth) {
          const r = el.bgImg.getBoundingClientRect(), k = im.naturalWidth / im.naturalHeight;
          const cover = el.bgImg.style.backgroundSize !== 'contain';
          const drawnW = cover ? Math.max(r.width, r.height * k) : Math.min(r.width, r.height * k);
          images.push({ el: 'background', nat_w: im.naturalWidth, nat_h: im.naturalHeight, w: drawnW, h: drawnW / k });
        }
      }
      const canvas = await html2canvas(poster, { useCORS: true, backgroundColor: '#ffffff', scale,
        width: g.fullW, height: g.fullH, windowWidth: Math.ceil(g.fullW), windowHeight: Math.ceil(g.fullH) });
      return { art: canvas.toDataURL('image/jpeg', 0.93), art_dpi: Math.round(scale * 96), css_w: g.fullW, css_h: g.fullH,
        runs, images, raster_text: rasterText, title: data.event_title || data.menu_title || 'Design',
        width_mm: settings.width_mm, height_mm: settings.height_mm, bleed_mm: settings.bleed_mm || 0, safe_mm: settings.safe_mm || 0 };
    } finally {
      for (const span of hidden) span.replaceWith(...span.childNodes);
      page.style.transform = prev;
      poster.classList.remove('exporting'); poster.classList.add('editable');
      el.contrastMsg.style.visibility = '';
    }
  }

  /* ---------- messaging ---------- */
  function post(type, payload) { window.parent.postMessage({ type, payload }, ORIGIN); }
  addEventListener('message', async event => {
    if (event.origin !== ORIGIN) return;
    const { type, payload } = event.data || {};
    try {
      if (type === 'updatePoster') {
        const p = payload || {};
        if (p.doc) { data = { ...p.doc }; if (p.assets) assets = p.assets; if ('selected' in p) selected = p.selected; }
        else { data = { ...p }; if (p.template_override) data.template = p.template_override; }
        await render();
      } else if (type === 'select') {
        selected = payload && payload.id; markSelection();
      } else if (type === 'setPage') {
        settings = { ...settings, ...(payload || {}) };
        layoutPage(); await render();
      } else if (type === 'exportRequest') {
        const fmt = (payload && payload.format) || 'png';
        if (fmt === 'pdf') await exportPDF(payload.dpi);
        else if (fmt === 'print') post('printSnapshot', { ...(await printSnapshot(payload.dpi)), purpose: payload.purpose || 'pdf' });
        else await exportPNG(payload && payload.dpi);
      }
    } catch (e) {
      console.error(e);
      if (type === 'exportRequest') post('exportError', { message: 'Export failed: ' + (e.message || e) });
    }
  });

  layoutPage();
  render().then(() => post('ready', {}));
})();
