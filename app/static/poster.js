/* /static/poster.js: deterministic poster renderer.
   Input: poster state (content + style) and page settings (mm). Output: the rendered page,
   a WCAG contrast report, and PNG / print-PDF exports. Talks to the chat page via postMessage. */
(function () {
  const ORIGIN = window.location.origin;
  const PX_PER_MM = 96 / 25.4;
  const MAX_EXPORT_PIXELS = 110e6;   // stay well inside browser canvas limits

  const $ = id => document.getElementById(id);
  const poster = $('poster'), stage = $('stage'), page = $('page');
  const el = {
    logo: $('logo'), orgName: $('orgName'), hero: $('hero'), title: $('title'), subtitle: $('subtitle'),
    metaDate: $('metaDate'), metaTime: $('metaTime'), metaLocation: $('metaLocation'), desc: $('desc'),
    cta: $('cta'), ctaText: $('ctaText'), contrastMsg: $('contrastMsg'), alertBanner: $('alertBanner'),
    guides: $('guides'), guideTrim: $('guideTrim'), guideSafe: $('guideSafe'),
  };

  let data = {};
  let uShrink = 1;   // < 1 when content had to be scaled down to fit the page
  let settings = { width_mm: 210, height_mm: 297, bleed_mm: 3, safe_mm: 5, dpi: 300, guides: true };

  const TEMPLATE_CLASS = {
    minimal: 'template--event', modern: 'template--workshop', vibrant: 'template--alert',
    corporate: 'template--recruitment', government: 'template--government', dark_mode: 'template--dark',
    // legacy names
    event: 'template--event', workshop: 'template--workshop', alert: 'template--alert', recruitment: 'template--recruitment',
  };
  // Legacy palette tokens from the FYP's /generate API
  const TOKEN_PALETTES = {
    govuk_default: { background: '#ffffff', foreground: '#0b0c0c', accent: '#1d70b8' },
    govuk_high_contrast: { background: '#ffffff', foreground: '#0b0c0c', accent: '#0b0c0c' },
    dark_mode: { background: '#0f1012', foreground: '#f2f2f2', accent: '#7cf2c4' },
  };

  /* ---------- formatting ---------- */
  const MONTHS = ['January','February','March','April','May','June','July','August','September','October','November','December'];
  const DAYS = ['Sunday','Monday','Tuesday','Wednesday','Thursday','Friday','Saturday'];
  function parseISO(s) {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s || '');
    return m ? new Date(Date.UTC(+m[1], +m[2] - 1, +m[3])) : null;
  }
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
    let h = +m[1]; const min = m[2];
    const ampm = h >= 12 ? 'pm' : 'am';
    h = h % 12 || 12;
    return { text: min === '00' ? `${h}` : `${h}.${min}`, ampm };
  }
  function fmtTime(start, end) {
    const a = fmtClock(start);
    if (!a.ampm) return start || '';
    const b = fmtClock(end);
    if (!b.ampm) return a.text + a.ampm;
    return a.ampm === b.ampm ? `${a.text}–${b.text}${b.ampm}` : `${a.text}${a.ampm} – ${b.text}${b.ampm}`;
  }

  /* ---------- colour + WCAG contrast over every rendered text element ---------- */
  function isHex(x) { return typeof x === 'string' && /^#[0-9a-fA-F]{6}$/.test(x); }
  function toS(c) { c /= 255; return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4); }
  function parseRGB(str) {
    const m = /rgba?\(([^)]+)\)/.exec(str || '');
    if (!m) return null;
    const p = m[1].split(/[\s,\/]+/).filter(Boolean).map(Number);
    return { r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1 };
  }
  function lum(c) { return 0.2126 * toS(c.r) + 0.7152 * toS(c.g) + 0.0722 * toS(c.b); }
  function ratio(a, b) { const L1 = lum(a), L2 = lum(b); return (Math.max(L1, L2) + 0.05) / (Math.min(L1, L2) + 0.05); }
  function effectiveBg(node) {
    for (let n = node; n; n = n.parentElement) {
      const c = parseRGB(getComputedStyle(n).backgroundColor);
      if (c && c.a >= 0.5) return c;
    }
    return { r: 255, g: 255, b: 255, a: 1 };
  }
  const TEXT_SELECTORS = '#orgName, #alertBanner, #title, #subtitle, .meta-item strong, .meta-item span, #desc, #ctaText, .cta .arrow';
  function enforceContrastAll() {
    const report = { checked: 0, adjusted: 0, failed: 0 };
    poster.querySelectorAll(TEXT_SELECTORS).forEach(n => {
      n.style.removeProperty('color');
      if (n.getClientRects().length === 0 || !n.textContent.trim()) return;
      const cs = getComputedStyle(n);
      const fg = parseRGB(cs.color), bg = effectiveBg(n);
      if (!fg) return;
      const px = parseFloat(cs.fontSize) / currentU(), bold = parseInt(cs.fontWeight, 10) >= 700;
      const target = (px >= 24 || (bold && px >= 18.66)) ? 3.0 : 4.5;   // sizes judged at A4 scale
      report.checked++;
      if (ratio(fg, bg) >= target) return;
      const black = { r: 0, g: 0, b: 0 }, white = { r: 255, g: 255, b: 255 };
      const useBlack = ratio(black, bg) >= ratio(white, bg);
      n.style.color = useBlack ? '#000000' : '#ffffff';
      report.adjusted++;
      if (ratio(useBlack ? black : white, bg) < target) report.failed++;
    });
    el.contrastMsg.style.display = report.adjusted ? 'block' : 'none';
    poster.dataset.contrastChecked = report.checked;
    poster.dataset.contrastAdjusted = report.adjusted;
    return report;
  }

  /* ---------- page geometry ---------- */
  function currentU() { return parseFloat(poster.style.getPropertyValue('--u')) || 1; }
  function geometry() {
    const w = settings.width_mm, h = settings.height_mm, b = settings.bleed_mm || 0, s = settings.safe_mm || 0;
    const trimW = w * PX_PER_MM, trimH = h * PX_PER_MM, bleed = b * PX_PER_MM;
    // 1u == 1px on A4 portrait. Scale by overall page size (so tall roller banners get big type),
    // but never more than 1.3x the narrow side's ratio (so wide banners don't overflow vertically).
    const wr = trimW / 794, hr = trimH / 1123;
    const u = Math.min(Math.sqrt(wr * hr), 1.3 * Math.min(wr, hr)) * (uShrink || 1);
    const pad = bleed + Math.max(s * PX_PER_MM, 46 * u);           // content stays inside the safe area
    return { trimW, trimH, bleed, safe: s * PX_PER_MM, u, pad, fullW: trimW + 2 * bleed, fullH: trimH + 2 * bleed };
  }
  function layoutPage() {
    const g = geometry();
    poster.style.width = g.fullW + 'px';
    poster.style.height = g.fullH + 'px';
    poster.style.setProperty('--u', g.u + 'px');
    poster.style.setProperty('--pad', g.pad + 'px');
    page.style.width = g.fullW + 'px';
    page.style.height = g.fullH + 'px';
    Object.assign(el.guideTrim.style, { left: g.bleed + 'px', top: g.bleed + 'px', width: g.trimW + 'px', height: g.trimH + 'px' });
    const inset = g.bleed + g.safe;
    Object.assign(el.guideSafe.style, { left: inset + 'px', top: inset + 'px', width: (g.fullW - 2 * inset) + 'px', height: (g.fullH - 2 * inset) + 'px' });
    el.guides.style.display = settings.guides ? '' : 'none';
    el.guideSafe.style.display = g.safe > 0 ? '' : 'none';
    fitToFrame();
  }
  function fitToFrame() {
    const g = geometry(), pad = 14;
    const s = Math.max(Math.min((innerWidth - pad * 2) / g.fullW, (innerHeight - pad * 2) / g.fullH), 0.02);
    page.style.transform = `scale(${s})`;
    stage.style.width = g.fullW * s + 'px';
    stage.style.height = g.fullH * s + 'px';
    stage.style.marginTop = Math.max(pad, (innerHeight - g.fullH * s) / 2) + 'px';
  }
  addEventListener('resize', fitToFrame);

  /* ---------- render ---------- */
  async function proxied(src) { return /^https?:\/\//i.test(src || '') ? `/img-proxy?url=${encodeURIComponent(src)}` : (src || ''); }

  function applyStyle() {
    Object.values(TEMPLATE_CLASS).forEach(c => poster.classList.remove(c));
    poster.classList.add(TEMPLATE_CLASS[(data.template || '').toLowerCase()] || 'template--event');
    ['font-serif', 'font-sans', 'font-display', 'align-center'].forEach(c => poster.classList.remove(c));
    if (['serif', 'sans', 'display'].includes(data.font)) poster.classList.add('font-' + data.font);
    if (data.align === 'center') poster.classList.add('align-center');
    poster.style.setProperty('--title-scale', String(Math.min(1.6, Math.max(0.6, Number(data.title_scale) || 1))));
    let scheme = data.colour_scheme || data.color_scheme || {};
    if (typeof scheme === 'string') scheme = TOKEN_PALETTES[scheme] || {};
    ['--bg', '--fg', '--accent'].forEach(v => poster.style.removeProperty(v));
    if (isHex(scheme.background)) poster.style.setProperty('--bg', scheme.background);
    if (isHex(scheme.foreground)) poster.style.setProperty('--fg', scheme.foreground);
    if (isHex(scheme.accent)) poster.style.setProperty('--accent', scheme.accent);
  }

  /* Shrink the title until no word overflows its column and it uses at most ~45% of the page height:
     words never break mid-word, whatever the format or title length. */
  function fitTitle() {
    el.title.style.removeProperty('font-size');
    const g = geometry();
    let size = parseFloat(getComputedStyle(el.title).fontSize);
    const minSize = 18 * g.u;
    for (let i = 0; i < 60 && size > minSize; i++) {
      const tooWide = el.title.scrollWidth > el.title.clientWidth + 1;
      const tooTall = el.title.offsetHeight > g.trimH * 0.45;
      if (!tooWide && !tooTall) break;
      size *= 0.95;
      el.title.style.fontSize = size + 'px';
    }
  }

  /* Never clip: if the content overflows the safe area (long descriptions, small formats),
     scale all typography down step by step. */
  function fitContent() {
    const content = poster.querySelector('.content');
    uShrink = 1;
    layoutPage();
    fitTitle();
    for (let i = 0; i < 25 && content.scrollHeight > content.clientHeight + 1; i++) {
      uShrink *= 0.94;
      layoutPage();
      fitTitle();
    }
    poster.dataset.shrink = uShrink.toFixed(2);
  }

  function show(node, on) { node.style.display = on ? '' : 'none'; }

  async function render() {
    applyStyle();
    const d = data;
    el.orgName.textContent = d.organisation_name || '';
    show(el.orgName.parentElement, d.organisation_name || d.logo_url);
    el.alertBanner.textContent = d.alert_text || '';
    el.alertBanner.style.display = d.alert_text ? 'block' : 'none';
    el.title.textContent = d.event_title || 'Your event';
    el.subtitle.textContent = d.tagline || '';
    show(el.subtitle, d.tagline);
    el.metaDate.textContent = fmtDate(d.date, d.end_date) || 'To be confirmed';
    el.metaTime.textContent = fmtTime(d.time, d.end_time) || 'To be confirmed';
    el.metaLocation.textContent = d.location || 'To be confirmed';
    el.desc.textContent = d.event_description || '';
    show(el.desc, d.event_description);

    if (d.logo_url) { el.logo.src = await proxied(d.logo_url); el.logo.style.display = 'block'; } else el.logo.style.display = 'none';
    if (d.image_url) { el.hero.src = await proxied(d.image_url); el.hero.alt = d.image_alt || ''; el.hero.style.display = 'block'; }
    else el.hero.style.display = 'none';

    let href = '', fallback = '';
    if (d.cta_url) { href = /^https?:\/\//i.test(d.cta_url) ? d.cta_url : `https://${d.cta_url}`; fallback = 'Find out more'; }
    else if (d.cta_phone) { href = `tel:${String(d.cta_phone).replace(/[^\d+]/g, '')}`; fallback = `Call ${d.cta_phone}`; }
    else if (d.cta_email) { href = `mailto:${d.cta_email}`; fallback = `Email ${d.cta_email}`; }
    if (href) {
      let text = d.call_to_action || fallback;
      // On paper a button can't be clicked: show where to go as well
      if (d.cta_url && !/\./.test(text)) text += ` · ${d.cta_url.replace(/^https?:\/\/(www\.)?/i, '').replace(/\/$/, '')}`;
      else if (d.cta_phone && !text.includes(d.cta_phone)) text += ` · ${d.cta_phone}`;
      else if (d.cta_email && !text.includes(d.cta_email)) text += ` · ${d.cta_email}`;
      el.ctaText.textContent = text;
      el.cta.href = href;
      el.cta.style.display = 'inline-flex';
    } else if (d.call_to_action) {
      el.ctaText.textContent = d.call_to_action; el.cta.removeAttribute('href'); el.cta.style.display = 'inline-flex';
    } else el.cta.style.display = 'none';

    await document.fonts.ready;
    fitContent();
    const report = enforceContrastAll();
    post('updated', { contrast: report });
  }

  /* ---------- export ---------- */
  function exportScale(dpi) {
    const g = geometry();
    const wanted = (dpi || 300) / 96;
    const cap = Math.sqrt(MAX_EXPORT_PIXELS / (g.fullW * g.fullH));
    return Math.min(wanted, cap);
  }
  async function capture(dpi) {
    await document.fonts.ready;
    const g = geometry(), scale = exportScale(dpi);
    const prev = page.style.transform;
    page.style.transform = 'none';
    el.contrastMsg.style.visibility = 'hidden';
    try {
      const canvas = await html2canvas(poster, { useCORS: true, backgroundColor: null, scale,
        width: g.fullW, height: g.fullH, windowWidth: Math.ceil(g.fullW), windowHeight: Math.ceil(g.fullH) });
      return { canvas, effectiveDpi: Math.round(scale * 96) };
    } finally {
      page.style.transform = prev;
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
    const slug = b + 8;                                     // room outside the bleed for crop marks
    const W = w + 2 * slug, H = h + 2 * slug;
    const pdf = new window.jspdf.jsPDF({ unit: 'mm', format: [W, H], orientation: W > H ? 'landscape' : 'portrait', compress: true });
    pdf.addImage(canvas.toDataURL('image/jpeg', 0.95), 'JPEG', slug - b, slug - b, w + 2 * b, h + 2 * b, undefined, 'FAST');
    // Crop (cut) marks: hairlines in the slug, offset beyond the bleed so they never touch the artwork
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
      note: `Print PDF: ${w} × ${h} mm trim + ${b} mm bleed with crop marks, ${effectiveDpi} dpi (RGB raster; a vector CMYK PDF is on the roadmap).` });
  }

  /* ---------- messaging ---------- */
  function post(type, payload) { window.parent.postMessage({ type, payload }, ORIGIN); }
  addEventListener('message', async event => {
    if (event.origin !== ORIGIN) return;
    const { type, payload } = event.data || {};
    try {
      if (type === 'updatePoster') {
        data = { ...(payload || {}) };
        if (payload && payload.template_override) data.template = payload.template_override;
        await render();
      } else if (type === 'setPage') {
        settings = { ...settings, ...(payload || {}) };
        layoutPage();
        await render();
      } else if (type === 'exportRequest') {
        const fmt = (payload && payload.format) || 'png';
        if (fmt === 'pdf') await exportPDF(payload.dpi); else await exportPNG(payload && payload.dpi);
      }
    } catch (e) {
      console.error(e);
      if (type === 'exportRequest') post('exportError', { message: 'Export failed: ' + (e.message || e) });
    }
  });

  layoutPage();
  render().then(() => post('ready', {}));
})();
