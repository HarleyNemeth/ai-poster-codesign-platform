/* importer.js: turn a reference image (an old poster, a client's AI mock-up, a menu photo) into editable parts.
   Everything runs in the browser: the image never leaves the user's machine. Only the recognised text, its
   positions and sampled colours are sent to the server, which asks the model to label each block.

   Pipeline (docs/adr/004-image-import.md):
     1. OCR with Tesseract.js (Apache-2.0): a full-size greyscale pass for body text plus a half-size sparse pass
        that catches very large display type; lines are merged and filtered by confidence.
     2. Lines are grouped into blocks (similar size, close together, aligned), with font size estimated from the
        line height, alignment from the line edges, and colours sampled from the pixels (text vs local background).
     3. Coloured "plates" behind text (buttons, labels) are detected so they become part of the element.
     4. On flat backgrounds, non-text shapes (logos, illustrations) are cut out as separate transparent images.
     5. Text and cut-out objects are removed from a copy of the image by diffusion inpainting, giving a clean
        background plate to rebuild on.                                                                    */
(function () {
  const TESSERACT = 'https://cdn.jsdelivr.net/npm/tesseract.js@7/dist/tesseract.min.js';
  const MAX_SIDE = 2000;

  function loadScript(src) {
    return new Promise((res, rej) => { const s = document.createElement('script'); s.src = src; s.onload = res; s.onerror = rej; document.head.appendChild(s); });
  }
  function canvas(w, h) { const c = document.createElement('canvas'); c.width = Math.max(1, Math.round(w)); c.height = Math.max(1, Math.round(h)); return c; }
  const hex = (r, g, b) => '#' + [r, g, b].map(v => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, '0')).join('');
  const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
  const lum = c => 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2];

  async function fileToCanvas(file) {
    const bmp = await createImageBitmap(file);
    const k = Math.min(1, MAX_SIDE / Math.max(bmp.width, bmp.height));
    const c = canvas(bmp.width * k, bmp.height * k);
    c.getContext('2d').drawImage(bmp, 0, 0, c.width, c.height);
    return c;
  }

  /* ---------- 1. OCR ---------- */
  let workerP = null;
  async function worker() {
    if (!window.Tesseract) await loadScript(TESSERACT);
    if (!workerP) workerP = window.Tesseract.createWorker('eng');
    return workerP;
  }
  function variant(src, scale) {
    const c = canvas(src.width * scale, src.height * scale);
    const x = c.getContext('2d'); x.filter = 'grayscale(1) contrast(1.15)'; x.drawImage(src, 0, 0, c.width, c.height);
    return c;
  }
  const JUNK = /^[^A-Za-z0-9£$€&@#("'“‘]+|[^A-Za-z0-9£$€%!?.)"'”’:]+$/g;
  async function ocrLines(src, onProgress) {
    const w = await worker();
    const lines = [];
    const passes = [[1, '3'], [0.5, '11']];
    for (let p = 0; p < passes.length; p++) {
      const [scale, psm] = passes[p];
      onProgress && onProgress(`Reading text (pass ${p + 1} of 2)…`);
      await w.setParameters({ tessedit_pageseg_mode: psm });
      const r = await w.recognize(variant(src, scale), {}, { blocks: true });
      for (const bl of r.data.blocks || []) for (const pa of bl.paragraphs || []) for (const l of pa.lines || []) {
        const text = (l.text || '').replace(/\s+/g, ' ').replace(JUNK, '').trim();
        if (l.confidence < 55 || (text.match(/[A-Za-z0-9]/g) || []).length < 2) continue;
        const b = { x0: l.bbox.x0 / scale, y0: l.bbox.y0 / scale, x1: l.bbox.x1 / scale, y1: l.bbox.y1 / scale };
        const dup = lines.find(o => iou(o.b, b) > 0.3);
        if (dup) { if (l.confidence > dup.conf + 8) Object.assign(dup, { text, conf: l.confidence, b }); continue; }
        lines.push({ text, conf: l.confidence, b });
      }
    }
    return lines.sort((a, b) => a.b.y0 - b.b.y0 || a.b.x0 - b.b.x0);
  }
  function iou(a, b) {
    const ix = Math.max(0, Math.min(a.x1, b.x1) - Math.max(a.x0, b.x0)), iy = Math.max(0, Math.min(a.y1, b.y1) - Math.max(a.y0, b.y0));
    const inter = ix * iy, ua = (a.x1 - a.x0) * (a.y1 - a.y0) + (b.x1 - b.x0) * (b.y1 - b.y0) - inter;
    return ua > 0 ? inter / ua : 0;
  }

  /* ---------- 2. lines -> blocks ---------- */
  // Tesseract's line box spans cap height to descender. Estimate the font size from it.
  function fontPx(line) { const h = line.b.y1 - line.b.y0; return h / (/[gjpqy,]/.test(line.text) ? 0.97 : 0.72); }
  function groupBlocks(lines) {
    const blocks = [];
    for (const l of lines) {
      const fs = fontPx(l);
      const prev = blocks.find(bk => {
        const last = bk.lines[bk.lines.length - 1];
        const gap = l.b.y0 - last.b.y1;
        const sizeOk = Math.max(fs, bk.fs) / Math.min(fs, bk.fs) < 1.45;
        const left = Math.abs(l.b.x0 - last.b.x0) < fs * 1.2;
        const centre = Math.abs((l.b.x0 + l.b.x1) / 2 - (last.b.x0 + last.b.x1) / 2) < fs * 1.2;
        const right = Math.abs(l.b.x1 - last.b.x1) < fs * 1.2;
        const overlapX = Math.min(l.b.x1, last.b.x1) > Math.max(l.b.x0, last.b.x0);
        return gap > -fs * 0.3 && gap < fs * 0.75 && sizeOk && overlapX && (left || centre || right);
      });
      if (prev) { prev.lines.push(l); prev.fs = (prev.fs * (prev.lines.length - 1) + fs) / prev.lines.length; }
      else blocks.push({ lines: [l], fs });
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
      return { text: bk.lines.map(l => l.text).join(bk.fs > 40 ? ' ' : '\n').replace(/-\n/g, ''), b, fs: bk.fs, align, lines: bk.lines };
    });
  }

  /* ---------- 3. colours ---------- */
  function pixels(ctx, x0, y0, x1, y1) {
    x0 = Math.max(0, Math.floor(x0)); y0 = Math.max(0, Math.floor(y0));
    const w = Math.max(1, Math.min(ctx.canvas.width - x0, Math.ceil(x1 - x0))), h = Math.max(1, Math.min(ctx.canvas.height - y0, Math.ceil(y1 - y0)));
    const d = ctx.getImageData(x0, y0, w, h).data, out = [];
    const step = Math.max(1, Math.floor(Math.sqrt(w * h / 6000)));
    for (let y = 0; y < h; y += step) for (let x = 0; x < w; x += step) { const i = (y * w + x) * 4; out.push([d[i], d[i + 1], d[i + 2]]); }
    return out;
  }
  const mean = ps => { const s = [0, 0, 0]; ps.forEach(p => { s[0] += p[0]; s[1] += p[1]; s[2] += p[2]; }); return ps.length ? s.map(v => v / ps.length) : [255, 255, 255]; };
  function std(ps) { const m = mean(ps); return Math.sqrt(ps.reduce((a, p) => a + dist(p, m) ** 2, 0) / Math.max(1, ps.length)); }
  // Split a text box into two colour groups by luminance (Otsu). The smaller group is the ink.
  function inkAndPaper(ps) {
    const L = ps.map(lum), hist = new Array(256).fill(0); L.forEach(v => hist[Math.round(v)]++);
    let total = L.length, sum = 0; hist.forEach((c, i) => { sum += i * c; });
    let sumB = 0, wB = 0, best = 0, thr = 128;
    for (let t = 0; t < 256; t++) {
      wB += hist[t]; if (!wB) continue; const wF = total - wB; if (!wF) break;
      sumB += t * hist[t]; const mB = sumB / wB, mF = (sum - sumB) / wF, between = wB * wF * (mB - mF) ** 2;
      if (between > best) { best = between; thr = t; }
    }
    const dark = ps.filter((p, i) => L[i] <= thr), light = ps.filter((p, i) => L[i] > thr);
    const [ink, paper] = dark.length < light.length ? [dark, light] : [light, dark];
    return { ink: mean(ink), paper: mean(paper) };
  }
  function borderColour(ctx) {
    const W = ctx.canvas.width, H = ctx.canvas.height, r = Math.max(4, Math.round(Math.min(W, H) * 0.03));
    const ps = [...pixels(ctx, 0, 0, W, r), ...pixels(ctx, 0, H - r, W, H), ...pixels(ctx, 0, 0, r, H), ...pixels(ctx, W - r, 0, W, H)];
    // median per channel resists stray marks on the edge
    const med = k => ps.map(p => p[k]).sort((a, b) => a - b)[ps.length >> 1];
    return { colour: [med(0), med(1), med(2)], std: std(ps) };
  }
  // A coloured plate behind text (a button): grow from the text box while the surrounding rows/columns stay plate-coloured
  function findPlate(ctx, b, paper, page) {
    if (dist(paper, page) < 60) return null;
    const pad = (b.y1 - b.y0) * 0.6;
    const ring = [...pixels(ctx, b.x0 - pad, b.y0 - pad, b.x1 + pad, b.y0), ...pixels(ctx, b.x0 - pad, b.y1, b.x1 + pad, b.y1 + pad)];
    if (!ring.length || dist(mean(ring), paper) > 40 || std(ring) > 30) return null;
    const r = { ...b }, lim = (b.y1 - b.y0) * 3, W = ctx.canvas.width, H = ctx.canvas.height;
    const same = (x0, y0, x1, y1) => { const ps = pixels(ctx, x0, y0, x1, y1); return ps.length && dist(mean(ps), paper) < 35; };
    for (let i = 0; i < lim && r.x0 > 1 && same(r.x0 - 2, r.y0, r.x0 - 1, r.y1); i++) r.x0 -= 1;
    for (let i = 0; i < lim * 3 && r.x1 < W - 2 && same(r.x1 + 1, r.y0, r.x1 + 2, r.y1); i++) r.x1 += 1;
    for (let i = 0; i < lim && r.y0 > 1 && same(r.x0, r.y0 - 2, r.x1, r.y0 - 1); i++) r.y0 -= 1;
    for (let i = 0; i < lim && r.y1 < H - 2 && same(r.x0, r.y1 + 1, r.x1, r.y1 + 2); i++) r.y1 += 1;
    return { colour: paper, rect: r };
  }

  /* ---------- 4/5. masks, objects and inpainting (on a small working copy) ---------- */
  function workCopy(src, side) {
    const k = Math.min(1, side / Math.max(src.width, src.height));
    const c = canvas(src.width * k, src.height * k); c.getContext('2d').drawImage(src, 0, 0, c.width, c.height);
    return { c, k, ctx: c.getContext('2d', { willReadFrequently: true }) };
  }
  function components(mask, w, h) {
    const label = new Int32Array(w * h), comps = [];
    let next = 1;
    for (let i = 0; i < w * h; i++) {
      if (!mask[i] || label[i]) continue;
      const stack = [i]; label[i] = next; let n = 0, x0 = w, y0 = h, x1 = 0, y1 = 0;
      while (stack.length) {
        const j = stack.pop(), x = j % w, y = (j / w) | 0; n++;
        if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
        for (const k of [j - 1, j + 1, j - w, j + w]) {
          if (k < 0 || k >= w * h || label[k] || !mask[k]) continue;
          if ((k === j - 1 && x === 0) || (k === j + 1 && x === w - 1)) continue;
          label[k] = next; stack.push(k);
        }
      }
      comps.push({ id: next, n, x0, y0, x1, y1 }); next++;
    }
    return { label, comps };
  }
  function dilate(mask, w, h, r) {
    let m = mask;
    for (let s = 0; s < r; s++) {
      const o = new Uint8Array(m);
      for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
        const i = y * w + x; if (m[i]) continue;
        if ((x > 0 && m[i - 1]) || (x < w - 1 && m[i + 1]) || (y > 0 && m[i - w]) || (y < h - 1 && m[i + w])) o[i] = 1;
      }
      m = o;
    }
    return m;
  }
  function erode(mask, w, h, r) {
    const inv = new Uint8Array(mask.length); for (let i = 0; i < mask.length; i++) inv[i] = mask[i] ? 0 : 1;
    const d = dilate(inv, w, h, r); const o = new Uint8Array(mask.length); for (let i = 0; i < mask.length; i++) o[i] = d[i] ? 0 : 1;
    return o;
  }
  // Onion-peel fill from the edges inwards, then smooth: good on flat colour and gradients, soft on photos.
  function inpaint(ctx, mask) {
    const w = ctx.canvas.width, h = ctx.canvas.height, img = ctx.getImageData(0, 0, w, h), d = img.data;
    const known = new Uint8Array(w * h); for (let i = 0; i < w * h; i++) known[i] = mask[i] ? 0 : 1;
    let frontier = true, guard = 0;
    while (frontier && guard++ < 2000) {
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
    for (let it = 0; it < 40; it++) for (let y = 1; y < h - 1; y++) for (let x = 1; x < w - 1; x++) {
      const i = y * w + x; if (!mask[i]) continue;
      for (let c = 0; c < 3; c++) d[i * 4 + c] = (d[(i - 1) * 4 + c] + d[(i + 1) * 4 + c] + d[(i - w) * 4 + c] + d[(i + w) * 4 + c]) / 4;
    }
    ctx.putImageData(img, 0, 0);
  }

  async function analyse(file, onProgress) {
    onProgress && onProgress('Loading the image…');
    const src = await fileToCanvas(file);
    const W = src.width, H = src.height, sctx = src.getContext('2d', { willReadFrequently: true });
    const page = borderColour(sctx);
    const lines = await ocrLines(src, onProgress);
    onProgress && onProgress('Separating text, shapes and background…');
    const blocks = groupBlocks(lines);
    const out = [];
    const rects = [];   // areas to clear from the background (full-res coords)
    for (const bk of blocks) {
      const { ink, paper } = inkAndPaper(pixels(sctx, bk.b.x0, bk.b.y0, bk.b.x1, bk.b.y1));
      const plate = findPlate(sctx, bk.b, paper, page.colour);
      const grow = bk.fs * 0.3;
      bk.lines.forEach(l => rects.push({ x0: l.b.x0 - grow, y0: l.b.y0 - grow, x1: l.b.x1 + grow, y1: l.b.y1 + grow }));
      if (plate) rects.push({ x0: plate.rect.x0 - 2, y0: plate.rect.y0 - 2, x1: plate.rect.x1 + 2, y1: plate.rect.y1 + 2 });
      const box = plate ? plate.rect : bk.b;
      out.push({ text: bk.text, x: box.x0 / W, y: box.y0 / H, w: (box.x1 - box.x0) / W, h: (box.y1 - box.y0) / H,
        size: bk.fs / H, colour: hex(...ink), plate: plate ? hex(...plate.colour) : null, align: bk.align });
    }

    // working copy for masks (fast), full-res composite at the end
    const work = workCopy(src, 520), w = work.c.width, h = work.c.height, k = work.k;
    let mask = new Uint8Array(w * h);
    rects.forEach(r => {
      for (let y = Math.max(0, Math.floor(r.y0 * k)); y < Math.min(h, Math.ceil(r.y1 * k)); y++)
        for (let x = Math.max(0, Math.floor(r.x0 * k)); x < Math.min(w, Math.ceil(r.x1 * k)); x++) mask[y * w + x] = 1;
    });

    const objects = [];
    if (page.std < 32) {      // flat background: anything that isn't background or text is an object
      const d = work.ctx.getImageData(0, 0, w, h).data, fg = new Uint8Array(w * h), near = dilate(mask, w, h, 2);
      for (let i = 0; i < w * h; i++) if (!near[i] && dist([d[i * 4], d[i * 4 + 1], d[i * 4 + 2]], page.colour) > 55) fg[i] = 1;
      const closed = erode(dilate(fg, w, h, 2), w, h, 2);
      const { label, comps } = components(closed, w, h);
      for (const c of comps) {
        const area = c.n / (w * h), bw = c.x1 - c.x0 + 1, bh = c.y1 - c.y0 + 1;
        if (area < 0.004 || area > 0.4 || bw < 6 || bh < 6) continue;
        const fx0 = c.x0 / k, fy0 = c.y0 / k, fw = bw / k, fh = bh / k;
        const cut = canvas(fw, fh), cx = cut.getContext('2d');
        cx.drawImage(src, fx0, fy0, fw, fh, 0, 0, fw, fh);
        const im = cx.getImageData(0, 0, cut.width, cut.height), px = im.data;
        for (let y = 0; y < cut.height; y++) for (let x = 0; x < cut.width; x++) {
          const i = (y * cut.width + x) * 4;
          const lx = Math.min(w - 1, Math.floor(c.x0 + x * k)), ly = Math.min(h - 1, Math.floor(c.y0 + y * k));
          const inComp = label[ly * w + lx] === c.id;
          const dd = dist([px[i], px[i + 1], px[i + 2]], page.colour);
          px[i + 3] = inComp ? Math.round(255 * Math.max(0, Math.min(1, (dd - 25) / 40))) : 0;
        }
        cx.putImageData(im, 0, 0);
        objects.push({ dataURL: cut.toDataURL('image/png'), x: fx0 / W, y: fy0 / H, w: fw / W, h: fh / H, colour: hex(...mean(pixels(sctx, fx0, fy0, fx0 + fw, fy0 + fh))) });
        for (let i = 0; i < w * h; i++) if (label[i] === c.id) mask[i] = 1;
      }
      objects.sort((a, b) => b.w * b.h - a.w * a.h).splice(12);
    }

    onProgress && onProgress('Rebuilding the background without the text…');
    mask = dilate(mask, w, h, 2);
    inpaint(work.ctx, mask);
    if (page.std < 32) {
      // flat background: anything the fill made close to the page colour becomes exactly the page colour (no ghost boxes)
      const im = work.ctx.getImageData(0, 0, w, h), q = im.data;
      for (let i = 0; i < w * h; i++) if (mask[i] && dist([q[i * 4], q[i * 4 + 1], q[i * 4 + 2]], page.colour) < 28) {
        q[i * 4] = page.colour[0]; q[i * 4 + 1] = page.colour[1]; q[i * 4 + 2] = page.colour[2];
      }
      work.ctx.putImageData(im, 0, 0);
    }
    // composite: original everywhere except the masked areas, which come from the (upscaled) inpainted copy
    const m = canvas(w, h), mctx = m.getContext('2d'), mi = mctx.createImageData(w, h);
    for (let i = 0; i < w * h; i++) { mi.data[i * 4 + 3] = mask[i] ? 255 : 0; }
    mctx.putImageData(mi, 0, 0);
    const fill = canvas(W, H), fctx = fill.getContext('2d');
    fctx.imageSmoothingQuality = 'high'; fctx.drawImage(work.c, 0, 0, W, H);
    fctx.globalCompositeOperation = 'destination-in'; fctx.filter = `blur(${Math.max(1, 1.5 / k)}px)`; fctx.drawImage(m, 0, 0, W, H);
    const plate = canvas(W, H), pctx = plate.getContext('2d');
    pctx.drawImage(src, 0, 0); pctx.drawImage(fill, 0, 0);

    // palette: page colour, the dominant ink, and the most saturated accent we saw
    const inks = out.map(b => ({ c: b.colour, a: b.w * b.h }));
    const fgc = inks.sort((a, b) => b.a - a.a)[0];
    const sat = c => { const r = parseInt(c.slice(1, 3), 16), g = parseInt(c.slice(3, 5), 16), b = parseInt(c.slice(5, 7), 16); return Math.max(r, g, b) - Math.min(r, g, b); };
    const accents = [...out.map(b => b.plate).filter(Boolean), ...objects.map(o => o.colour), ...out.map(b => b.colour)].filter(c => sat(c) > 60);
    const colours = { background: hex(...page.colour) };
    if (fgc) colours.foreground = fgc.c;
    if (accents.length) colours.accent = accents.sort((a, b) => sat(b) - sat(a))[0];

    return {
      width: W, height: H, blocks: out, objects, colours, flatBackground: page.std < 32,
      original: src.toDataURL('image/jpeg', 0.9), plate: plate.toDataURL('image/jpeg', 0.9),
    };
  }

  window.PCDImport = { analyse, fileToCanvas };
})();
