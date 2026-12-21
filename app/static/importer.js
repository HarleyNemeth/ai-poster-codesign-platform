/* importer.js: turn a reference image (an old poster, a client's AI mock-up, a menu photo) into editable parts.
   Everything runs in the browser: the image never leaves the user's machine. Only the recognised text, its
   positions and sampled colours are sent to the server, which asks the model to label each block.

   Pipeline v2 (docs/adr/004-reference-image-import.md, measured by tests/e2e/import_bench.py):
     1. Text detection with PaddleOCR PP-OCRv5 mobile det (Apache-2.0, 4.8 MB ONNX, onnxruntime-web MIT): a
        differentiable-binarisation network that finds text lines on busy, photographic or illustrated backgrounds
        where Tesseract's own page layout misses them. Lines are deskewed (rotated stickers) before reading.
     2. Recognition with Tesseract.js (Apache-2.0) per line, on a colour-normalised crop: each pixel becomes its
        distance from the local background colour, so pink-on-orange or neon-on-purple reads like black on white.
     3. Glyph masks, not boxes: per line, ink and background colours are separated (2-means, checked against the
        ring around the line), and only the letter shapes plus their glow/shadow are removed. The rest of the box
        keeps its original pixels, so textures survive.
     4. Inpainting with MI-GAN (MIT code and weights, 28 MB ONNX pipeline) region by region at full resolution,
        long lines in chunks so nothing is upscaled from a thumbnail. Falls back to a diffusion fill.
     5. Lettering that can't be read confidently (script, distressed or 3D type) is kept as a cut-out picture of the
        original letters, still isolated and movable, instead of being retyped wrongly.
     6. On flat backgrounds, non-text shapes are cut out as separate transparent images.
   Models are downloaded once from the Hugging Face CDN and kept in the browser's Cache Storage.            */
(function () {
  const TESSERACT = 'https://cdn.jsdelivr.net/npm/tesseract.js@7/dist/tesseract.min.js';
  const ORT_VER = '1.31.1';
  const ORT = `https://cdn.jsdelivr.net/npm/onnxruntime-web@${ORT_VER}/dist/ort.min.js`;
  const MODELS = {
    det: 'https://huggingface.co/PaddlePaddle/PP-OCRv5_mobile_det_onnx/resolve/main/inference.onnx',
    migan: 'https://huggingface.co/andraniksargsyan/migan/resolve/main/migan_pipeline_v2.onnx',
  };
  const MAX_SIDE = 2000;
  const DEFAULTS = { detector: 'paddle', inpaint: 'migan', mask: 'glyph' };

  function loadScript(src) {
    return new Promise((res, rej) => { const s = document.createElement('script'); s.src = src; s.onload = res; s.onerror = rej; document.head.appendChild(s); });
  }
  function canvas(w, h) { const c = document.createElement('canvas'); c.width = Math.max(1, Math.round(w)); c.height = Math.max(1, Math.round(h)); return c; }
  const ctx2d = c => c.getContext('2d', { willReadFrequently: true });
  const hex = (r, g, b) => '#' + [r, g, b].map(v => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, '0')).join('');
  const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
  const lum = c => 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2];
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

  async function fileToCanvas(file) {
    const bmp = await createImageBitmap(file);
    const k = Math.min(1, MAX_SIDE / Math.max(bmp.width, bmp.height));
    const c = canvas(bmp.width * k, bmp.height * k);
    c.getContext('2d').drawImage(bmp, 0, 0, c.width, c.height);
    return c;
  }

  /* ---------- models (onnxruntime-web, cached) ---------- */
  let ortP = null;
  async function ort() {
    if (!ortP) ortP = (async () => {
      if (!window.ort) await loadScript(ORT);
      window.ort.env.wasm.wasmPaths = `https://cdn.jsdelivr.net/npm/onnxruntime-web@${ORT_VER}/dist/`;
      window.ort.env.wasm.numThreads = self.crossOriginIsolated ? Math.min(4, navigator.hardwareConcurrency || 2) : 1;
      return window.ort;
    })();
    return ortP;
  }
  const sessions = {};
  async function modelBytes(url, onProgress, label) {
    let cache = null;
    try { cache = await caches.open('pcd-models-v1'); const hit = await cache.match(url); if (hit) return new Uint8Array(await hit.arrayBuffer()); } catch (_) { cache = null; }
    onProgress && onProgress(`Downloading the ${label} model (first time only)…`);
    const res = await fetch(url, { mode: 'cors' });
    if (!res.ok) throw new Error(`model download failed (${res.status})`);
    const buf = await res.arrayBuffer();
    try { if (cache) await cache.put(url, new Response(buf.slice(0))); } catch (_) { /* quota: fine, just not cached */ }
    return new Uint8Array(buf);
  }
  async function session(name, onProgress) {
    if (!sessions[name]) sessions[name] = (async () => {
      const o = await ort();
      const bytes = await modelBytes(MODELS[name], onProgress, name === 'det' ? 'text detection' : 'background clean-up');
      return o.InferenceSession.create(bytes, { executionProviders: ['wasm'], graphOptimizationLevel: 'all' });
    })().catch(e => { delete sessions[name]; throw e; });
    return sessions[name];
  }

  /* ---------- pixel helpers ---------- */
  function pixels(ctx, x0, y0, x1, y1, max = 6000) {
    x0 = Math.max(0, Math.floor(x0)); y0 = Math.max(0, Math.floor(y0));
    const w = Math.max(1, Math.min(ctx.canvas.width - x0, Math.ceil(x1 - x0))), h = Math.max(1, Math.min(ctx.canvas.height - y0, Math.ceil(y1 - y0)));
    if (w <= 0 || h <= 0 || x0 >= ctx.canvas.width || y0 >= ctx.canvas.height) return [];
    const d = ctx.getImageData(x0, y0, w, h).data, out = [];
    const step = Math.max(1, Math.floor(Math.sqrt(w * h / max)));
    for (let y = 0; y < h; y += step) for (let x = 0; x < w; x += step) { const i = (y * w + x) * 4; out.push([d[i], d[i + 1], d[i + 2]]); }
    return out;
  }
  const mean = ps => { const s = [0, 0, 0]; ps.forEach(p => { s[0] += p[0]; s[1] += p[1]; s[2] += p[2]; }); return ps.length ? s.map(v => v / ps.length) : [255, 255, 255]; };
  function std(ps) { const m = mean(ps); return Math.sqrt(ps.reduce((a, p) => a + dist(p, m) ** 2, 0) / Math.max(1, ps.length)); }
  function ring(ctx, b, pad) {
    return [...pixels(ctx, b.x0 - pad, b.y0 - pad, b.x1 + pad, b.y0, 1500), ...pixels(ctx, b.x0 - pad, b.y1, b.x1 + pad, b.y1 + pad, 1500),
            ...pixels(ctx, b.x0 - pad, b.y0, b.x0, b.y1, 800), ...pixels(ctx, b.x1, b.y0, b.x1 + pad, b.y1, 800)];
  }
  // 2-means in RGB; the cluster further from the surrounding ring is the ink
  function inkAndPaper(ps, ringPs, edgePs) {
    if (!ps.length) return { ink: [0, 0, 0], paper: [255, 255, 255], inkShare: 0 };
    const L = ps.map(lum); let a = ps[L.indexOf(Math.min(...L))], b = ps[L.indexOf(Math.max(...L))];
    let ga = [], gb = [];
    for (let it = 0; it < 8; it++) {
      ga = []; gb = []; ps.forEach(p => (dist(p, a) <= dist(p, b) ? ga : gb).push(p));
      if (!ga.length || !gb.length) break; a = mean(ga); b = mean(gb);
    }
    let inkFirst;
    if (edgePs && edgePs.length > 8) {
      let na = 0; edgePs.forEach(p => { if (dist(p, a) <= dist(p, b)) na++; });
      inkFirst = na / edgePs.length < 0.5;
    } else if (ringPs && ringPs.length) { const r = mean(ringPs); inkFirst = dist(a, r) > dist(b, r); }
    else inkFirst = ga.length < gb.length;
    const [ink, paper, n] = inkFirst ? [a, b, ga.length] : [b, a, gb.length];
    return { ink, paper, inkShare: n / ps.length };
  }
  function edgeOf(ctx, b) {
    const t = Math.max(1, Math.min(3, (b.y1 - b.y0) * 0.06));
    return [...pixels(ctx, b.x0, b.y0, b.x1, b.y0 + t, 600), ...pixels(ctx, b.x0, b.y1 - t, b.x1, b.y1, 600),
            ...pixels(ctx, b.x0, b.y0, b.x0 + t, b.y1, 300), ...pixels(ctx, b.x1 - t, b.y0, b.x1, b.y1, 300)];
  }
  function borderColour(ctx) {
    const W = ctx.canvas.width, H = ctx.canvas.height, r = Math.max(4, Math.round(Math.min(W, H) * 0.03));
    const ps = [...pixels(ctx, 0, 0, W, r), ...pixels(ctx, 0, H - r, W, H), ...pixels(ctx, 0, 0, r, H), ...pixels(ctx, W - r, 0, W, H)];
    const med = k => ps.map(p => p[k]).sort((a, b) => a - b)[ps.length >> 1];
    return { colour: [med(0), med(1), med(2)], std: std(ps) };
  }
  function iou(a, b) {
    const ix = Math.max(0, Math.min(a.x1, b.x1) - Math.max(a.x0, b.x0)), iy = Math.max(0, Math.min(a.y1, b.y1) - Math.max(a.y0, b.y0));
    const inter = ix * iy, ua = (a.x1 - a.x0) * (a.y1 - a.y0) + (b.x1 - b.x0) * (b.y1 - b.y0) - inter;
    return ua > 0 ? inter / ua : 0;
  }
  function components(mask, w, h, label = new Int32Array(w * h)) {
    const comps = []; let next = 1;
    for (let i = 0; i < w * h; i++) {
      if (!mask[i] || label[i]) continue;
      const stack = [i]; label[i] = next; let n = 0, x0 = w, y0 = h, x1 = 0, y1 = 0;
      while (stack.length) {
        const j = stack.pop(), x = j % w, y = (j / w) | 0; n++;
        if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
        if (x > 0 && mask[j - 1] && !label[j - 1]) { label[j - 1] = next; stack.push(j - 1); }
        if (x < w - 1 && mask[j + 1] && !label[j + 1]) { label[j + 1] = next; stack.push(j + 1); }
        if (y > 0 && mask[j - w] && !label[j - w]) { label[j - w] = next; stack.push(j - w); }
        if (y < h - 1 && mask[j + w] && !label[j + w]) { label[j + w] = next; stack.push(j + w); }
      }
      comps.push({ id: next, n, x0, y0, x1, y1 }); next++;
    }
    return { label, comps };
  }
  // square dilation by r (separable running max), O(n) per pass
  function dilate(mask, w, h, r) {
    if (r <= 0) return mask;
    const tmp = new Uint8Array(w * h), out = new Uint8Array(w * h);
    for (let y = 0; y < h; y++) {
      let last = -1e9;
      for (let x = 0; x < w; x++) { if (mask[y * w + x]) last = x; if (x - last <= r) tmp[y * w + x] = 1; }
      last = 1e9;
      for (let x = w - 1; x >= 0; x--) { if (mask[y * w + x]) last = x; if (last - x <= r) tmp[y * w + x] = 1; }
    }
    for (let x = 0; x < w; x++) {
      let last = -1e9;
      for (let y = 0; y < h; y++) { if (tmp[y * w + x]) last = y; if (y - last <= r) out[y * w + x] = 1; }
      last = 1e9;
      for (let y = h - 1; y >= 0; y--) { if (tmp[y * w + x]) last = y; if (last - y <= r) out[y * w + x] = 1; }
    }
    return out;
  }
  function erode(mask, w, h, r) {
    const inv = new Uint8Array(mask.length); for (let i = 0; i < mask.length; i++) inv[i] = mask[i] ? 0 : 1;
    const d = dilate(inv, w, h, r); const o = new Uint8Array(mask.length); for (let i = 0; i < mask.length; i++) o[i] = d[i] ? 0 : 1;
    return o;
  }

  /* ---------- 1. text detection (PP-OCRv5 DB) ---------- */
  async function detectLines(src, onProgress) {
    const sess = await session('det', onProgress);
    onProgress && onProgress('Finding the text…');
    const W = src.width, H = src.height, limit = 1280;
    const k = Math.min(limit / Math.max(W, H), 2.5);
    const w = Math.max(32, Math.round(W * k / 32) * 32), h = Math.max(32, Math.round(H * k / 32) * 32);
    const c = canvas(w, h), cx = ctx2d(c); cx.drawImage(src, 0, 0, w, h);
    const d = cx.getImageData(0, 0, w, h).data, n = w * h, t = new Float32Array(3 * n);
    const mean_ = [0.485, 0.456, 0.406], std_ = [0.229, 0.224, 0.225];
    for (let i = 0; i < n; i++) {                       // BGR order, as PaddleOCR reads images with OpenCV
      t[i] = (d[i * 4 + 2] / 255 - mean_[0]) / std_[0];
      t[n + i] = (d[i * 4 + 1] / 255 - mean_[1]) / std_[1];
      t[2 * n + i] = (d[i * 4] / 255 - mean_[2]) / std_[2];
    }
    const o = await ort();
    const out = await sess.run({ x: new o.Tensor('float32', t, [1, 3, h, w]) });
    const prob = out[Object.keys(out)[0]].data;
    const bit = new Uint8Array(n); for (let i = 0; i < n; i++) bit[i] = prob[i] > 0.3 ? 1 : 0;
    const { label, comps } = components(bit, w, h);
    const sx = W / w, sy = H / h, boxes = [];
    for (const cp of comps) {
      const bw = cp.x1 - cp.x0 + 1, bh = cp.y1 - cp.y0 + 1;
      if (cp.n < 12 || Math.min(bw, bh) < 3) continue;
      // score, plus the principal axis of the region (rotated text)
      let s = 0, mx = 0, my = 0;
      for (let y = cp.y0; y <= cp.y1; y++) for (let x = cp.x0; x <= cp.x1; x++) { const i = y * w + x; if (label[i] === cp.id) { s += prob[i]; mx += x; my += y; } }
      if (s / cp.n < 0.6) continue;
      mx /= cp.n; my /= cp.n;
      let sxx = 0, syy = 0, sxy = 0;
      for (let y = cp.y0; y <= cp.y1; y++) for (let x = cp.x0; x <= cp.x1; x++) {
        if (label[y * w + x] !== cp.id) continue; const dx = x - mx, dy = y - my; sxx += dx * dx; syy += dy * dy; sxy += dx * dy;
      }
      let angle = 0.5 * Math.atan2(2 * sxy, sxx - syy) * 180 / Math.PI;
      if (Math.abs(angle) > 45 || bw < bh * 1.6 || cp.n < 400) angle = 0;   // vertical, near-square or tiny regions: don't guess
      // unclip (DB shrinks text regions): offset = area * ratio / perimeter
      const rad = Math.abs(angle) * Math.PI / 180;
      const len = Math.abs(angle) > 2 ? (bw - bh * Math.sin(rad)) / Math.max(0.3, Math.cos(rad)) : bw;
      const thick = Math.abs(angle) > 2 ? cp.n / Math.max(len, 1) : bh;
      const off = (len * thick * 1.6) / (2 * (len + thick));
      boxes.push({ x0: Math.max(0, (cp.x0 - off) * sx), y0: Math.max(0, (cp.y0 - off) * sy),
                   x1: Math.min(W, (cp.x1 + 1 + off) * sx), y1: Math.min(H, (cp.y1 + 1 + off) * sy),
                   angle: Math.abs(angle) > 6 ? angle : 0, score: s / cp.n, thick: (thick + 2 * off) * sy });
    }
    return boxes;
  }
  // words of one line arrive as separate regions when the spacing is wide: join them
  function joinLine(boxes) {
    const sameLine = (l, b) => {
      const hl = l.y1 - l.y0, hb = b.y1 - b.y0, h = Math.min(hl, hb);
      return !l.angle && !b.angle && Math.min(l.y1, b.y1) - Math.max(l.y0, b.y0) > 0.6 * h
        && Math.max(hl, hb) / h < 1.5 && b.x0 - l.x1 < 1.2 * h && l.x0 - b.x1 < 1.2 * h;
    };
    let lines = boxes.map(b => ({ ...b, parts: 1 })), merged = true;
    while (merged) {                        // repeat: groups that grew can now touch each other
      merged = false;
      outer: for (let i = 0; i < lines.length; i++) for (let j = i + 1; j < lines.length; j++) {
        const a = lines[i], b = lines[j];
        if (!sameLine(a, b)) continue;
        lines[i] = { ...a, x0: Math.min(a.x0, b.x0), y0: Math.min(a.y0, b.y0), x1: Math.max(a.x1, b.x1), y1: Math.max(a.y1, b.y1),
                     score: Math.max(a.score || 0, b.score || 0), thick: Math.max(a.thick || 0, b.thick || 0), parts: a.parts + b.parts };
        lines.splice(j, 1); merged = true; break outer;
      }
    }
    return lines.sort((a, b) => a.y0 - b.y0 || a.x0 - b.x0);
  }

  /* ---------- 2. recognition ---------- */
  let workerP = null;
  async function worker() {
    if (!window.Tesseract) await loadScript(TESSERACT);
    if (!workerP) workerP = window.Tesseract.createWorker('eng');
    return workerP;
  }
  const JUNK = /^[^A-Za-z0-9£$€&@#("'“‘]+|[^A-Za-z0-9£$€%!?.)"'”’:]+$/g;
  // A crop of one line, deskewed, upscaled to ~56 px tall, with every pixel replaced by its distance from the background
  function lineCrop(sctx, b, ink, paper) {
    const pad = (b.y1 - b.y0) * 0.12, x0 = Math.max(0, b.x0 - pad), y0 = Math.max(0, b.y0 - pad);
    const x1 = Math.min(sctx.canvas.width, b.x1 + pad), y1 = Math.min(sctx.canvas.height, b.y1 + pad);
    let cw = x1 - x0, ch = y1 - y0;
    const lineH = b.angle ? b.thick : ch;
    const s = clamp(56 / Math.max(lineH, 1), 0.35, 4);
    const c = canvas(cw * s, ch * s), cx = ctx2d(c);
    cx.fillStyle = `rgb(${paper.map(Math.round).join(',')})`; cx.fillRect(0, 0, c.width, c.height);
    if (b.angle) { cx.translate(c.width / 2, c.height / 2); cx.rotate(-b.angle * Math.PI / 180); cx.translate(-c.width / 2, -c.height / 2); }
    cx.drawImage(sctx.canvas, x0, y0, cw, ch, 0, 0, c.width, c.height);
    cx.setTransform(1, 0, 0, 1, 0, 0);
    const im = cx.getImageData(0, 0, c.width, c.height), d = im.data, full = Math.max(dist(ink, paper), 30);
    for (let i = 0; i < d.length; i += 4) {
      const p = [d[i], d[i + 1], d[i + 2]];
      const v = 255 - clamp(255 * (dist(p, paper) / full) * 1.15, 0, 255);
      d[i] = d[i + 1] = d[i + 2] = v;
    }
    cx.putImageData(im, 0, 0);
    // a white margin helps Tesseract with tight crops
    const m = canvas(c.width + 24, c.height + 24), mx = m.getContext('2d');
    mx.fillStyle = '#fff'; mx.fillRect(0, 0, m.width, m.height); mx.drawImage(c, 12, 12);
    return m;
  }
  // single-line mode first; if it comes back empty or unsure, raw-line mode (13) often reads what 7 refuses
  async function recognise(crop) {
    const w = await worker();
    let best = { text: '', conf: 0 };
    for (const psm of ['7', '13']) {
      await w.setParameters({ tessedit_pageseg_mode: psm });
      const r = await w.recognize(crop);
      const text = (r.data.text || '').replace(/\s+/g, ' ').replace(JUNK, '').trim();
      const conf = text ? r.data.confidence || 0 : 0;
      if (conf > best.conf) best = { text, conf };
      if (best.conf >= 70) break;
    }
    return best;
  }

  // v1 path (kept as a fallback when the detector can't load): Tesseract's own layout on two scales
  function variant(src, scale) {
    const c = canvas(src.width * scale, src.height * scale);
    const x = c.getContext('2d'); x.filter = 'grayscale(1) contrast(1.15)'; x.drawImage(src, 0, 0, c.width, c.height);
    return c;
  }
  async function ocrLinesTesseract(src, onProgress) {
    const w = await worker();
    const lines = [];
    for (const [scale, psm] of [[1, '3'], [0.5, '11']]) {
      onProgress && onProgress('Reading the text…');
      await w.setParameters({ tessedit_pageseg_mode: psm });
      const r = await w.recognize(variant(src, scale), {}, { blocks: true });
      for (const bl of r.data.blocks || []) for (const pa of bl.paragraphs || []) for (const l of pa.lines || []) {
        const text = (l.text || '').replace(/\s+/g, ' ').replace(JUNK, '').trim();
        if (l.confidence < 55 || (text.match(/[A-Za-z0-9]/g) || []).length < 2) continue;
        const b = { x0: l.bbox.x0 / scale, y0: l.bbox.y0 / scale, x1: l.bbox.x1 / scale, y1: l.bbox.y1 / scale, angle: 0 };
        const dup = lines.find(o => iou(o.b, b) > 0.3);
        if (dup) { if (l.confidence > dup.conf + 8) Object.assign(dup, { text, conf: l.confidence, b }); continue; }
        lines.push({ text, conf: l.confidence, b });
      }
    }
    return lines;
  }

  /* ---------- lines -> blocks ---------- */
  function fontPx(l) {
    const h = l.b.angle ? l.b.thick : l.b.y1 - l.b.y0;
    // detector boxes hug ascender..descender plus a margin; Tesseract boxes are cap height..descender
    return l.src === 'det' ? h * 0.78 : h / (/[gjpqy,]/.test(l.text) ? 0.97 : 0.72);
  }
  // date/time lines are their own element (a designer moves "when" and "where" separately)
  const DATEISH = /\b(mon|tue|wed|thu|fri|sat|sun)[a-z]*\b|\b\d{1,2}(st|nd|rd|th)?\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)|\b\d{1,2}([:.]\d{2})?\s?(am|pm)\b|\b20\d\d\b/i;
  function groupBlocks(lines) {
    const blocks = [];
    for (const l of lines.slice().sort((a, b) => a.b.y0 - b.b.y0 || a.b.x0 - b.b.x0)) {
      const fs = fontPx(l);
      const prev = !l.picture && blocks.find(bk => {
        if (bk.picture || Math.abs((bk.angle || 0) - (l.b.angle || 0)) > 4) return false;
        const last = bk.lines[bk.lines.length - 1];
        const gap = l.b.y0 - last.b.y1;
        const sizeOk = Math.max(fs, bk.fs) / Math.min(fs, bk.fs) < 1.3;
        const left = Math.abs(l.b.x0 - last.b.x0) < fs * 1.2;
        const centre = Math.abs((l.b.x0 + l.b.x1) / 2 - (last.b.x0 + last.b.x1) / 2) < fs * 1.2;
        const right = Math.abs(l.b.x1 - last.b.x1) < fs * 1.2;
        const overlapX = Math.min(l.b.x1, last.b.x1) > Math.max(l.b.x0, last.b.x0);
        if (bk.angle) return gap < fs * 0.6 && overlapX && sizeOk;   // rotated: boxes overlap vertically
        const sameInk = dist(l.ink, last.ink) < 60;
        if (DATEISH.test(l.text) !== DATEISH.test(last.text)) return false;
        return gap > -fs * 0.3 && gap < fs * 0.6 && sizeOk && overlapX && sameInk && (left || centre || right);
      });
      if (prev) { prev.lines.push(l); prev.fs = (prev.fs * (prev.lines.length - 1) + fs) / prev.lines.length; }
      else blocks.push({ lines: [l], fs, angle: l.b.angle || 0, picture: l.picture });
    }
    return blocks.map(bk => {
      const b = { x0: Math.min(...bk.lines.map(l => l.b.x0)), y0: Math.min(...bk.lines.map(l => l.b.y0)),
                  x1: Math.max(...bk.lines.map(l => l.b.x1)), y1: Math.max(...bk.lines.map(l => l.b.y1)) };
      let align = 'left';
      if (bk.lines.length > 1) {
        const spread = f => { const v = bk.lines.map(f); return Math.max(...v) - Math.min(...v); };
        const sl = spread(l => l.b.x0), sc = spread(l => (l.b.x0 + l.b.x1) / 2), sr = spread(l => l.b.x1);
        align = sc < sl && sc <= sr ? 'center' : sr < sl ? 'right' : 'left';
      }
      return { ...bk, text: bk.lines.map(l => l.text).join(bk.fs > 40 ? ' ' : '\n').replace(/-\n/g, ''), b, align,
               ink: bk.lines[0].ink, paper: bk.lines[0].paper, conf: Math.min(...bk.lines.map(l => l.conf)) };
    });
  }

  // A coloured plate behind text (a button): grow from the text box while the surrounding rows/columns stay plate-coloured
  function plateMask(ctx, rect, colour, mask, W, H, textBox) {
    const pad = (textBox.y1 - textBox.y0) * 2.4, x0 = Math.max(0, rect.x0 - pad | 0), y0 = Math.max(0, rect.y0 - pad | 0);
    const x1 = Math.min(W, Math.ceil(rect.x1 + pad)), y1 = Math.min(H, Math.ceil(rect.y1 + pad)), w = x1 - x0, h = y1 - y0;
    const d = ctx.getImageData(x0, y0, w, h).data, m = new Uint8Array(w * h);
    for (let i = 0; i < w * h; i++) if (dist([d[i * 4], d[i * 4 + 1], d[i * 4 + 2]], colour) < 40) m[i] = 1;
    // keep the plate-coloured region connected to the text box (plus the text inside it)
    const { label, comps } = components(m, w, h);
    const keep = new Set(comps.filter(c => c.x1 + x0 >= rect.x0 && c.x0 + x0 <= rect.x1 && c.y1 + y0 >= rect.y0 && c.y0 + y0 <= rect.y1 && c.n > 20).map(c => c.id));
    const full = new Uint8Array(w * h); let fx0 = 1e9, fy0 = 1e9, fx1 = -1, fy1 = -1;
    for (let i = 0; i < w * h; i++) if (keep.has(label[i]) || (mask[(y0 + ((i / w) | 0)) * W + x0 + (i % w)])) {
      if (!keep.has(label[i]) && !(i % w >= rect.x0 - x0 && i % w <= rect.x1 - x0)) continue;
      full[i] = 1; const x = i % w, y = (i / w) | 0; fx0 = Math.min(fx0, x); fy0 = Math.min(fy0, y); fx1 = Math.max(fx1, x); fy1 = Math.max(fy1, y);
    }
    if (fx1 < 0) return null;
    const r = { x0: x0 + fx0, y0: y0 + fy0, x1: x0 + fx1 + 1, y1: y0 + fy1 + 1 }, th = textBox.y1 - textBox.y0;
    // a button hugs its text: if the colour region runs far beyond it (or off the crop), it's background
    if (r.y0 < textBox.y0 - 2 * th || r.y1 > textBox.y1 + 2 * th || r.x0 < textBox.x0 - 4 * th || r.x1 > textBox.x1 + 4 * th
        || fx0 <= 0 || fy0 <= 0 || fx1 >= w - 1 || fy1 >= h - 1) return null;
    const grown = dilate(full, w, h, 2);
    let area = 0;
    for (let i = 0; i < w * h; i++) { if (full[i]) area++; if (grown[i]) mask[(y0 + ((i / w) | 0)) * W + x0 + (i % w)] = 1; }
    const rw = r.x1 - r.x0, rh = r.y1 - r.y0, fill = area / (rw * rh);
    r.round = rw / rh > 0.8 && rw / rh < 1.25 && fill > 0.7 && fill < 0.84;          // a circle fills ~78.5% of its box
    r.radius = r.round ? 0 : Math.min(rh / 2, Math.max(0, (1 - fill) * 4 * rh));    // rough corner rounding
    return r;
  }
  function findPlate(ctx, b, paper, page) {
    if (dist(paper, page) < 50) return null;
    const pad = (b.y1 - b.y0) * 0.15;
    const rg = [...pixels(ctx, b.x0, b.y0 - pad, b.x1, b.y0), ...pixels(ctx, b.x0, b.y1, b.x1, b.y1 + pad)];
    if (!rg.length || dist(mean(rg), paper) > 40 || std(rg) > 30) return null;
    const r = { ...b }, lim = (b.y1 - b.y0) * 3, W = ctx.canvas.width, H = ctx.canvas.height;
    const same = (x0, y0, x1, y1) => { const ps = pixels(ctx, x0, y0, x1, y1, 400); return ps.length && dist(mean(ps), paper) < 35; };
    for (let i = 0; i < lim && r.x0 > 1 && same(r.x0 - 2, r.y0, r.x0 - 1, r.y1); i++) r.x0 -= 1;
    for (let i = 0; i < lim * 3 && r.x1 < W - 2 && same(r.x1 + 1, r.y0, r.x1 + 2, r.y1); i++) r.x1 += 1;
    for (let i = 0; i < lim && r.y0 > 1 && same(r.x0, r.y0 - 2, r.x1, r.y0 - 1); i++) r.y0 -= 1;
    for (let i = 0; i < lim && r.y1 < H - 2 && same(r.x0, r.y1 + 1, r.x1, r.y1 + 2); i++) r.y1 += 1;
    return { colour: paper, rect: r };
  }

  /* ---------- 3. glyph masks ---------- */
  // Mark the letters of one line (and the glow/shadow touching them) in a full-resolution mask.
  function markGlyphs(sctx, mask, W, H, l, mode) {
    const b = l.b, fs = fontPx(l);
    if (mode === 'box') {
      const g = fs * 0.3;
      for (let y = Math.max(0, b.y0 - g | 0); y < Math.min(H, b.y1 + g); y++) for (let x = Math.max(0, b.x0 - g | 0); x < Math.min(W, b.x1 + g); x++) mask[y * W + x] = 1;
      return;
    }
    const m = Math.round(fs * 0.45);   // letters often poke out of the detector box (descenders, swashes, script)
    const x0 = Math.max(0, Math.floor(b.x0) - m), y0 = Math.max(0, Math.floor(b.y0) - m);
    const x1 = Math.min(W, Math.ceil(b.x1) + m), y1 = Math.min(H, Math.ceil(b.y1) + m), w = x1 - x0, h = y1 - y0;
    if (w < 2 || h < 2) return;
    const d = sctx.getImageData(x0, y0, w, h).data;
    const { ink, paper } = l, v = [ink[0] - paper[0], ink[1] - paper[1], ink[2] - paper[2]];
    const gap = Math.max(Math.hypot(...v), 30), paperStd = l.paperStd || 10;
    const local = new Uint8Array(w * h), halo = new Uint8Array(w * h);
    for (let i = 0; i < w * h; i++) {
      const p = [d[i * 4], d[i * 4 + 1], d[i * 4 + 2]], di = dist(p, ink), dp = dist(p, paper);
      if (di < dp * 1.1 || dp > gap * 0.45) local[i] = 1;                       // the letters (and anti-aliasing)
      // glow / shadow: clearly unlike the background, or shifted from it toward the ink colour
      const q = [p[0] - paper[0], p[1] - paper[1], p[2] - paper[2]];
      const t = (q[0] * v[0] + q[1] * v[1] + q[2] * v[2]) / (gap * gap);
      const perp = Math.hypot(q[0] - t * v[0], q[1] - t * v[1], q[2] - t * v[2]);
      if (dp > Math.max(24, paperStd * 2.2)) halo[i] = 1;
      else if (t > 0.14 && perp < gap * 0.35 + 12) halo[i] = 2;                    // tinted toward the ink: glow
    }
    // keep only ink that belongs to this line: components touching the detector box
    const { label, comps } = components(local, w, h);
    const bx0 = b.x0 - x0, by0 = b.y0 - y0, bx1 = b.x1 - x0, by1 = b.y1 - y0;
    const keep = new Uint8Array(comps.length + 1);
    for (const c of comps) if (c.x1 >= bx0 && c.x0 <= bx1 && c.y1 >= by0 && c.y0 <= by1
        && (c.x1 - c.x0) < (bx1 - bx0) + 2 * m && (c.y1 - c.y0) < (by1 - by0) + 2 * m) keep[c.id] = 1;
    const ink_ = new Uint8Array(w * h); for (let i = 0; i < w * h; i++) if (keep[label[i]]) ink_[i] = 1;
    const near = dilate(ink_, w, h, Math.max(2, Math.round(fs * 0.3)));
    const far = dilate(ink_, w, h, Math.max(3, Math.round(fs * 0.6)));
    const core = dilate(ink_, w, h, Math.max(2, Math.round(fs * 0.06)));
    for (let i = 0; i < w * h; i++) if (core[i] || (near[i] && halo[i]) || (far[i] && halo[i] === 2)) mask[(y0 + ((i / w) | 0)) * W + x0 + (i % w)] = 1;
  }

  /* ---------- 4. inpainting ---------- */
  function diffusionFill(ctx, mask, w, h) {
    const img = ctx.getImageData(0, 0, w, h), d = img.data;
    const known = new Uint8Array(w * h); for (let i = 0; i < w * h; i++) known[i] = mask[i] ? 0 : 1;
    let frontier = true, guard = 0;
    while (frontier && guard++ < 3000) {
      frontier = false; const fill = [];
      for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
        const i = y * w + x; if (known[i]) continue;
        let r = 0, g = 0, b = 0, n = 0;
        for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
          const xx = x + dx, yy = y + dy; if (xx < 0 || yy < 0 || xx >= w || yy >= h) continue;
          const j = yy * w + xx; if (!known[j]) continue; r += d[j * 4]; g += d[j * 4 + 1]; b += d[j * 4 + 2]; n++;
        }
        if (n) { fill.push([i, r / n, g / n, b / n]); frontier = true; }
      }
      fill.forEach(([i, r, g, b]) => { d[i * 4] = r; d[i * 4 + 1] = g; d[i * 4 + 2] = b; known[i] = 1; });
    }
    for (let it = 0; it < 30; it++) for (let y = 1; y < h - 1; y++) for (let x = 1; x < w - 1; x++) {
      const i = y * w + x; if (!mask[i]) continue;
      for (let c = 0; c < 3; c++) d[i * 4 + c] = (d[(i - 1) * 4 + c] + d[(i + 1) * 4 + c] + d[(i - w) * 4 + c] + d[(i + w) * 4 + c]) / 4;
    }
    ctx.putImageData(img, 0, 0);
  }
  // Fill the masked pixels of `plate` region by region. Each region is cropped with context at full resolution
  // (long lines in chunks) so the model never works from a thumbnail of the whole page.
  function tiles(mask, W, H, maxSide) {
    const grown = dilate(mask, W, H, 6);
    const { comps } = components(grown, W, H);
    // long regions are cut into chunks first, then neighbours are merged while the tile stays small
    const parts = [];
    for (const c of comps) {
      const bh = c.y1 - c.y0 + 1, step = Math.max(200, Math.min(maxSide, Math.round(bh * 3)));
      for (let x = c.x0; x <= c.x1; x += step) parts.push({ x0: x, x1: Math.min(c.x1, x + step - 1), y0: c.y0, y1: c.y1 });
    }
    parts.sort((a, b) => a.y0 - b.y0 || a.x0 - b.x0);
    const out = [];
    for (const p of parts) {
      const t = out.find(t => Math.max(t.x1, p.x1) - Math.min(t.x0, p.x0) < maxSide && Math.max(t.y1, p.y1) - Math.min(t.y0, p.y0) < maxSide);
      if (t) Object.assign(t, { x0: Math.min(t.x0, p.x0), y0: Math.min(t.y0, p.y0), x1: Math.max(t.x1, p.x1), y1: Math.max(t.y1, p.y1) });
      else out.push({ ...p });
    }
    return out;
  }
  // mean absolute Laplacian of the known pixels around a hole: ~0 on flat colour and smooth gradients
  function texture(d, cm, w, h) {
    let s = 0, n = 0;
    for (let y = 1; y < h - 1; y += 2) for (let x = 1; x < w - 1; x += 2) {
      const i = y * w + x; if (cm[i] || cm[i - 1] || cm[i + 1] || cm[i - w] || cm[i + w]) continue;
      const g = j => 0.299 * d[j * 4] + 0.587 * d[j * 4 + 1] + 0.114 * d[j * 4 + 2];
      s += Math.abs(4 * g(i) - g(i - 1) - g(i + 1) - g(i - w) - g(i + w)); n++;
    }
    return n ? s / n : 0;
  }
  function knownLumRange(d, cm, w, h) {
    const near = dilate(cm, w, h, 8), L = [];
    for (let i = 0; i < w * h; i += 2) if (near[i] && !cm[i]) L.push(0.299 * d[i * 4] + 0.587 * d[i * 4 + 1] + 0.114 * d[i * 4 + 2]);
    if (!L.length) return [0, 255];
    L.sort((a, b) => a - b);
    return [L[Math.floor(L.length * 0.03)], L[Math.floor(L.length * 0.97)]];
  }
  function knownMean(d, cm, w, h) {
    const near = dilate(cm, w, h, 4), ps = [];
    for (let i = 0; i < w * h; i += 3) if (near[i] && !cm[i]) ps.push([d[i * 4], d[i * 4 + 1], d[i * 4 + 2]]);
    return mean(ps);
  }
  // every hole pixel takes the colour of the nearest known pixel (multi-source BFS), then a light blend at seams
  function nearestFill(ctx, cm, w, h) {
    const img = ctx.getImageData(0, 0, w, h), d = img.data, src = new Int32Array(w * h).fill(-1), q = new Int32Array(w * h);
    let head = 0, tail = 0;
    for (let i = 0; i < w * h; i++) if (!cm[i]) { src[i] = i; q[tail++] = i; }
    while (head < tail) {
      const j = q[head++], x = j % w;
      const nb = [x > 0 ? j - 1 : -1, x < w - 1 ? j + 1 : -1, j - w, j + w];
      for (const k of nb) if (k >= 0 && k < w * h && src[k] < 0) { src[k] = src[j]; q[tail++] = k; }
    }
    for (let i = 0; i < w * h; i++) if (cm[i] && src[i] >= 0) for (let c = 0; c < 3; c++) d[i * 4 + c] = d[src[i] * 4 + c];
    for (let it = 0; it < 2; it++) for (let y = 1; y < h - 1; y++) for (let x = 1; x < w - 1; x++) {
      const i = y * w + x; if (!cm[i]) continue;
      for (let c = 0; c < 3; c++) d[i * 4 + c] = (2 * d[i * 4 + c] + d[(i - 1) * 4 + c] + d[(i + 1) * 4 + c] + d[(i - w) * 4 + c] + d[(i + w) * 4 + c]) / 6;
    }
    ctx.putImageData(img, 0, 0);
  }
  // colour spread of the known pixels next to the hole: low = one tone (or a gentle gradient)
  function knownSpread(d, cm, w, h) {
    const near = dilate(cm, w, h, 4), ps = [];
    for (let i = 0; i < w * h; i += 3) if (near[i] && !cm[i]) ps.push([d[i * 4], d[i * 4 + 1], d[i * 4 + 2]]);
    return std(ps);
  }
  // Fill the masked pixels of `plate` tile by tile at full resolution.
  async function inpaintRegions(plate, mask, W, H, method, onProgress) {
    const pctx = ctx2d(plate), todo = new Uint8Array(mask);
    const jobs = tiles(todo, W, H, 560);
    let sess = null, o = null, tried = false, used = { migan: 0, diffusion: 0 };
    const model = async () => {            // loaded only when a textured area needs it
      if (!tried && method === 'migan') {
        tried = true;
        try { sess = await session('migan', onProgress); o = await ort(); } catch (e) { console.warn('MI-GAN unavailable, using diffusion fill', e); }
      }
      return sess;
    };
    let done = 0;
    for (const j of jobs) {
      onProgress && onProgress(`Cleaning the background (${++done} of ${jobs.length})…`);
      const jw = j.x1 - j.x0 + 1, jh = j.y1 - j.y0 + 1, m = Math.round(clamp(Math.max(jw, jh) * 0.3, 24, 160));
      const cx0 = Math.max(0, j.x0 - m), cy0 = Math.max(0, j.y0 - m), cx1 = Math.min(W, j.x1 + 1 + m), cy1 = Math.min(H, j.y1 + 1 + m);
      const cw = cx1 - cx0, ch = cy1 - cy0;
      const crop = canvas(cw, ch), cctx = ctx2d(crop); cctx.drawImage(plate, cx0, cy0, cw, ch, 0, 0, cw, ch);
      const cm = new Uint8Array(cw * ch); let any = 0;
      for (let y = 0; y < ch; y++) for (let x = 0; x < cw; x++) if (todo[(cy0 + y) * W + cx0 + x]) { cm[y * cw + x] = 1; any = 1; }
      if (!any) continue;
      const d0 = cctx.getImageData(0, 0, cw, ch).data;
      // flat vector-style surroundings (~0) take the exact fills below; anything with texture goes to the model
      const tex = texture(d0, cm, cw, ch), smooth = tex < 1.1;
      let filled = false;
      if (!smooth && await model()) {
        const n = cw * ch, img = new Uint8Array(3 * n), mk = new Uint8Array(n);
        for (let i = 0; i < n; i++) { img[i] = d0[i * 4]; img[n + i] = d0[i * 4 + 1]; img[2 * n + i] = d0[i * 4 + 2]; mk[i] = cm[i] ? 0 : 255; }
        try {
          const out = await sess.run({ image: new o.Tensor('uint8', img, [1, 3, ch, cw]), mask: new o.Tensor('uint8', mk, [1, 1, ch, cw]) });
          const r = out[Object.keys(out)[0]].data, im = cctx.getImageData(0, 0, cw, ch);
          // the pipeline sometimes hands back hole pixels (nearly) unchanged at the edges of its internal crop, which
          // leaves slivers of the old letters: any filled pixel that still looks like the text it replaced is redone
          const left = new Uint8Array(n); let nLeft = 0;
          const bgRef = knownMean(d0, cm, cw, ch), [lo, hi] = knownLumRange(d0, cm, cw, ch);
          for (let i = 0; i < n; i++) if (cm[i]) {
            const orig = [d0[i * 4], d0[i * 4 + 1], d0[i * 4 + 2]], got = [r[i], r[n + i], r[2 * n + i]], L = lum(got);
            // still the old letters, or an invented highlight/shadow outside anything in the surroundings
            if ((dist(got, orig) < 22 && dist(orig, bgRef) > 70) || L < lo - 28 || L > hi + 28) { left[i] = 1; nLeft++; }
            im.data[i * 4] = r[i]; im.data[i * 4 + 1] = r[n + i]; im.data[i * 4 + 2] = r[2 * n + i];
          }
          cctx.putImageData(im, 0, 0);
          if (nLeft) diffusionFill(cctx, dilate(left, cw, ch, 2), cw, ch);
          filled = true; used.migan++;
        } catch (e) { console.warn('MI-GAN failed on a region, using diffusion fill', e); }
      }
      if (!filled) {
        // one tone or a gentle gradient: diffusion; flat shapes of several colours: nearest colour (keeps edges crisp)
        if (!smooth || knownSpread(d0, cm, cw, ch) < 22) { diffusionFill(cctx, cm, cw, ch); used.diffusion++; }
        // (no model available on a textured area: diffusion is the safe fallback)
        else { nearestFill(cctx, cm, cw, ch); used.nearest = (used.nearest || 0) + 1; }
      }
      // write back every filled pixel and mark it done, so later tiles see clean context
      const src = cctx.getImageData(0, 0, cw, ch), dst = pctx.getImageData(cx0, cy0, cw, ch);
      for (let i = 0; i < cw * ch; i++) if (cm[i]) {
        for (let c = 0; c < 3; c++) dst.data[i * 4 + c] = src.data[i * 4 + c];
        todo[(cy0 + ((i / cw) | 0)) * W + cx0 + (i % cw)] = 0;
      }
      pctx.putImageData(dst, cx0, cy0);
    }
    return { regions: jobs.length, model: sess ? 'migan' : tried ? 'diffusion (model unavailable)' : 'exact fills', used };
    // (texture per tile is logged in `used` counts only; see import_bench.py for the measured effect)
  }

  /* ---------- 5. lettering kept as a picture ---------- */
  function letteringPicture(src, mask, W, H, b) {
    const x0 = Math.max(0, Math.floor(b.x0)), y0 = Math.max(0, Math.floor(b.y0)), x1 = Math.min(W, Math.ceil(b.x1)), y1 = Math.min(H, Math.ceil(b.y1));
    const w = x1 - x0, h = y1 - y0;
    const c = canvas(w, h), cx = ctx2d(c); cx.drawImage(src, x0, y0, w, h, 0, 0, w, h);
    const im = cx.getImageData(0, 0, w, h);
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) im.data[(y * w + x) * 4 + 3] = mask[(y0 + y) * W + x0 + x] ? 255 : 0;
    cx.putImageData(im, 0, 0);
    return { dataURL: c.toDataURL('image/png'), x: x0 / W, y: y0 / H, w: w / W, h: h / H };
  }

  function flatShare(src, mask, colour) {
    const W = src.width, H = src.height, k = Math.min(1, 300 / Math.max(W, H)), w = Math.round(W * k), h = Math.round(H * k);
    const c = canvas(w, h), cx = ctx2d(c); cx.drawImage(src, 0, 0, w, h);
    const d = cx.getImageData(0, 0, w, h).data; let n = 0, m = 0;
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
      if (mask[Math.min(H - 1, (y / k) | 0) * W + Math.min(W - 1, (x / k) | 0)]) continue;
      const i = (y * w + x) * 4; n++; if (dist([d[i], d[i + 1], d[i + 2]], colour) < 22) m++;
    }
    return n ? m / n : 0;
  }
  function debugView(src, mask, lines) {
    const W = src.width, H = src.height, c = canvas(W, H), cx = ctx2d(c); cx.drawImage(src, 0, 0);
    const im = cx.getImageData(0, 0, W, H);
    for (let i = 0; i < W * H; i++) if (mask[i]) { im.data[i * 4] = 0; im.data[i * 4 + 1] = 255; im.data[i * 4 + 2] = 0; }
    cx.putImageData(im, 0, 0); cx.lineWidth = 2;
    lines.forEach(l => { cx.strokeStyle = l.picture ? '#f0f' : '#f00'; cx.strokeRect(l.b.x0, l.b.y0, l.b.x1 - l.b.x0, l.b.y1 - l.b.y0); });
    return c.toDataURL('image/jpeg', 0.85);
  }

  /* ---------- main ---------- */
  async function analyse(file, onProgress, options) {
    const opt = { ...DEFAULTS, ...(options || {}) }, T = {}, t0 = performance.now();
    const tick = k => { T[k] = Math.round(performance.now() - t0); };
    onProgress && onProgress('Loading the image…');
    const src = await fileToCanvas(file);
    const W = src.width, H = src.height, sctx = ctx2d(src);
    const page = borderColour(sctx);

    // 1-2. find and read lines
    let lines = [], detector = opt.detector;
    const debugLines = opt.debug ? [] : null;
    if (detector === 'paddle') {
      try {
        const boxes = joinLine(await detectLines(src, onProgress));
        tick('detect');
        onProgress && onProgress(`Reading ${boxes.length} lines of text…`);
        const hs = boxes.map(b => b.y1 - b.y0).sort((a, c) => a - c), medH = hs[hs.length >> 1] || 0;
        for (const b of boxes) {
          if ((b.y1 - b.y0) < Math.max(H * 0.012, medH * 0.45) && (b.x1 - b.x0) < (b.y1 - b.y0) * 2.5) continue;
          const rg = ring(sctx, b, Math.max(4, (b.y1 - b.y0) * 0.35));
          const ip = inkAndPaper(pixels(sctx, b.x0, b.y0, b.x1, b.y1), rg, edgeOf(sctx, b));
          const r = await recognise(lineCrop(sctx, b, ip.ink, ip.paper));
          const alnum = (r.text.match(/[A-Za-z0-9]/g) || []).length;
          const l = { text: r.text, conf: r.conf, b, src: 'det', ink: ip.ink, paper: ip.paper, paperStd: std(rg) };
          // unreadable or doubtful lettering (script, distressed, 3D type): keep it as a picture of the letters
          const short = r.text.replace(/\s/g, '').length <= 4;
          if (debugLines) debugLines.push({ text: r.text, conf: Math.round(r.conf), box: [b.x0, b.y0, b.x1, b.y1, b.angle].map(Math.round), crop: lineCrop(sctx, b, ip.ink, ip.paper).toDataURL('image/png') });
          if (r.conf < (short ? 40 : 62) || alnum < (short ? 1 : 2)) { if ((b.y1 - b.y0) > H * 0.012 && b.score > 0.7) { l.picture = true; lines.push(l); } continue; }
          lines.push(l);
        }
        tick('read');
      } catch (e) { console.warn('Text detector unavailable, falling back to Tesseract layout', e); detector = 'tesseract'; }
    }
    if (detector === 'tesseract') {
      lines = (await ocrLinesTesseract(src, onProgress)).map(l => {
        const ip = inkAndPaper(pixels(sctx, l.b.x0, l.b.y0, l.b.x1, l.b.y1), ring(sctx, l.b, Math.max(4, (l.b.y1 - l.b.y0) * 0.35)), edgeOf(sctx, l.b));
        return { ...l, src: 'tess', ink: ip.ink, paper: ip.paper, paperStd: 12 };
      });
      tick('read');
    }

    onProgress && onProgress('Separating text, shapes and background…');
    const mask = new Uint8Array(W * H);
    for (const l of lines) markGlyphs(sctx, mask, W, H, l, opt.mask);
    const blocks = groupBlocks(lines.filter(l => !l.picture));
    const out = [], pictures = [];
    for (const bk of blocks) {
      let plate = findPlate(sctx, bk.b, bk.paper, page.colour);
      if (plate) { const r = plateMask(sctx, plate.rect, plate.colour, mask, W, H, bk.b); if (r) plate.rect = r; else plate = null; }
      const box = plate ? plate.rect : bk.b;
      out.push({ text: bk.text, x: box.x0 / W, y: box.y0 / H, w: (box.x1 - box.x0) / W, h: (box.y1 - box.y0) / H,
        size: bk.fs / H, colour: hex(...bk.ink), plate: plate ? hex(...plate.colour) : null, align: bk.align,
        shape: plate ? (plate.rect.round ? 'circle' : plate.rect.radius > 4 ? 'rounded' : 'rect') : null,
        rotate: bk.angle ? Math.round(bk.angle) : 0, conf: Math.round(bk.conf) });
    }
    for (const l of lines.filter(l => l.picture)) {
      const p = letteringPicture(src, dilate(mask, W, H, 1), W, H, l.b);
      pictures.push({ ...p, colour: hex(...l.ink), lettering: true, guess: l.text || '' });
    }
    tick('mask');

    // 6. objects on flat backgrounds (small working copy is enough to find them)
    const objects = [];
    const flat = page.std < 32 && flatShare(src, mask, page.colour) > 0.6;
    if (flat) {
      const k = Math.min(1, 520 / Math.max(W, H)), w = Math.round(W * k), h = Math.round(H * k);
      const wc = canvas(w, h), wctx = ctx2d(wc); wctx.drawImage(src, 0, 0, w, h);
      const small = new Uint8Array(w * h);
      for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) if (mask[Math.min(H - 1, (y / k) | 0) * W + Math.min(W - 1, (x / k) | 0)]) small[y * w + x] = 1;
      const d = wctx.getImageData(0, 0, w, h).data, fg = new Uint8Array(w * h), near = dilate(small, w, h, 3);
      for (let i = 0; i < w * h; i++) if (!near[i] && dist([d[i * 4], d[i * 4 + 1], d[i * 4 + 2]], page.colour) > 55) fg[i] = 1;
      const closed = erode(dilate(fg, w, h, 2), w, h, 2);
      const { label, comps } = components(closed, w, h);
      for (const c of comps) {
        const area = c.n / (w * h), bw = c.x1 - c.x0 + 1, bh = c.y1 - c.y0 + 1;
        if (area < 0.004 || area > 0.4 || bw < 6 || bh < 6) continue;
        const fx0 = c.x0 / k, fy0 = c.y0 / k, fw = bw / k, fh = bh / k;
        const cut = canvas(fw, fh), cx = ctx2d(cut);
        cx.drawImage(src, fx0, fy0, fw, fh, 0, 0, fw, fh);
        const im = cx.getImageData(0, 0, cut.width, cut.height), px = im.data;
        for (let y = 0; y < cut.height; y++) for (let x = 0; x < cut.width; x++) {
          const i = (y * cut.width + x) * 4;
          const lx = Math.min(w - 1, Math.floor(c.x0 + x * k)), ly = Math.min(h - 1, Math.floor(c.y0 + y * k));
          const dd = dist([px[i], px[i + 1], px[i + 2]], page.colour);
          px[i + 3] = label[ly * w + lx] === c.id ? Math.round(255 * clamp((dd - 25) / 40, 0, 1)) : 0;
        }
        cx.putImageData(im, 0, 0);
        objects.push({ dataURL: cut.toDataURL('image/png'), x: fx0 / W, y: fy0 / H, w: fw / W, h: fh / H, colour: hex(...mean(pixels(sctx, fx0, fy0, fx0 + fw, fy0 + fh))) });
        for (let y = Math.floor(fy0); y < Math.min(H, fy0 + fh); y++) for (let x = Math.floor(fx0); x < Math.min(W, fx0 + fw); x++) {
          const lx = Math.min(w - 1, Math.floor(x * k)), ly = Math.min(h - 1, Math.floor(y * k));
          if (label[ly * w + lx] === c.id) mask[y * W + x] = 1;
        }
      }
      objects.sort((a, b) => b.w * b.h - a.w * a.h).splice(12);
    }

    // 4. clean background plate
    onProgress && onProgress('Rebuilding the background without the text…');
    const plateC = canvas(W, H); ctx2d(plateC).drawImage(src, 0, 0);
    const fillMask = dilate(mask, W, H, 1);
    const info = await inpaintRegions(plateC, fillMask, W, H, opt.inpaint, onProgress);
    if (flat) {
      // flat background: anything the fill made close to the page colour becomes exactly the page colour (no ghost boxes)
      const pc = ctx2d(plateC), im = pc.getImageData(0, 0, W, H), q = im.data;
      for (let i = 0; i < W * H; i++) if (fillMask[i] && dist([q[i * 4], q[i * 4 + 1], q[i * 4 + 2]], page.colour) < 28) {
        q[i * 4] = page.colour[0]; q[i * 4 + 1] = page.colour[1]; q[i * 4 + 2] = page.colour[2];
      }
      pc.putImageData(im, 0, 0);
    }
    tick('clean');

    // palette: page colour, the dominant ink, and the most saturated accent we saw
    const fgc = out.slice().sort((a, b) => b.w * b.h - a.w * a.h)[0];
    const sat = c => { const r = parseInt(c.slice(1, 3), 16), g = parseInt(c.slice(3, 5), 16), b = parseInt(c.slice(5, 7), 16); return Math.max(r, g, b) - Math.min(r, g, b); };
    const accents = [...out.map(b => b.plate).filter(Boolean), ...objects.map(o => o.colour), ...out.map(b => b.colour)].filter(c => sat(c) > 60);
    const colours = { background: hex(...page.colour) };
    if (fgc) colours.foreground = fgc.colour;
    if (accents.length) colours.accent = accents.sort((a, b) => sat(b) - sat(a))[0];

    return {
      width: W, height: H, blocks: out, objects: [...objects, ...pictures], colours, flatBackground: flat,
      original: src.toDataURL('image/jpeg', 0.92), plate: plateC.toDataURL('image/jpeg', 0.92),
      timings: { ...T, detector, cleanup: info.model, regions: info.regions, used: info.used },
      debug: opt.debug ? debugView(src, fillMask, lines) : undefined, debugLines: debugLines || undefined,
    };
  }

  window.PCDImport = { analyse, fileToCanvas };
})();
