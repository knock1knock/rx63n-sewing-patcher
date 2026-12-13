(function () {
  'use strict';

  const Codec = window.SewmodCodec;
  let limits = null;
  let bank = [];
  let activePatIdx = 0;
  let selectedStitchIdx = -1;
  let activePlateId = 'std_7mm';
  let dragIdx = -1;
  let undoStack = [];
  let redoStack = [];

  const el = (id) => document.getElementById(id);

  async function loadLimits() {
    try {
      const resp = await fetch('machine_limits.json', { cache: 'no-store' });
      if (resp.ok) return await resp.json();
    } catch (_) {
      // file:// fallback
    }
    const raw = el('machine-limits-fallback').textContent.trim();
    return JSON.parse(raw);
  }

  function snapshot() {
    undoStack.push(JSON.stringify({ bank, activePatIdx, selectedStitchIdx }));
    if (undoStack.length > 60) undoStack.shift();
    redoStack = [];
    updateUndoButtons();
  }

  function updateUndoButtons() {
    el('btnUndo').disabled = undoStack.length === 0;
    el('btnRedo').disabled = redoStack.length === 0;
  }

  function undo() {
    if (!undoStack.length) return;
    redoStack.push(JSON.stringify({ bank, activePatIdx, selectedStitchIdx }));
    const s = JSON.parse(undoStack.pop());
    bank = s.bank; activePatIdx = s.activePatIdx; selectedStitchIdx = s.selectedStitchIdx;
    renderAll();
  }

  function redo() {
    if (!redoStack.length) return;
    undoStack.push(JSON.stringify({ bank, activePatIdx, selectedStitchIdx }));
    const s = JSON.parse(redoStack.pop());
    bank = s.bank; activePatIdx = s.activePatIdx; selectedStitchIdx = s.selectedStitchIdx;
    renderAll();
  }

  function curPat() {
    return bank[activePatIdx];
  }

  function computeNodeTrace(pat) {
    const pts = [{ k: -1, b: pat.startB, y: 0, db: 0, df: 0 }];
    let curB = pat.startB;
    let curY = 0;
    for (let k = 0; k < pat.stitches.length; k++) {
      const st = pat.stitches[k];
      curB += st.db;
      curY += st.df;
      pts.push({ k, b: curB, y: curY, db: st.db, df: st.df });
    }
    return pts;
  }

  function populateSelectors() {
    const selPlate = el('selPlate');
    selPlate.innerHTML = '';
    for (const p of limits.needle_plates) {
      const opt = document.createElement('option');
      opt.value = p.id;
      opt.textContent = `${p.label} (+-${p.max_safe_steps}st)`;
      selPlate.appendChild(opt);
    }
    selPlate.value = activePlateId;

    const selTens = el('selTension');
    selTens.innerHTML = '';
    for (const t of limits.tension_presets) {
      const opt = document.createElement('option');
      opt.value = String(t.idx);
      opt.textContent = t.label;
      selTens.appendChild(opt);
    }
  }

  function renderBankList() {
    const wrap = el('bankList');
    wrap.innerHTML = '';
    bank.forEach((p, idx) => {
      const meta = Codec.analyzePattern(p, limits, activePlateId);
      const div = document.createElement('div');
      div.className = 'bank-item' + (idx === activePatIdx ? ' active' : '');
      const statusDot = meta.valid ? (meta.warnings.length ? 'WARN' : 'OK') : 'ERR';
      div.innerHTML = `<span><strong>#${idx + 1}</strong> ${Codec.sanitizeName(p.name)}</span>
        <span class="meta">${p.stitches.length}st ${statusDot}</span>`;
      div.addEventListener('click', () => {
        activePatIdx = idx;
        selectedStitchIdx = -1;
        renderAll();
      });
      wrap.appendChild(div);
    });
    el('btnDelPat').disabled = bank.length <= 1;
    el('btnAddPat').disabled = bank.length >= limits.format.max_patterns;
    el('btnDupPat').disabled = bank.length >= limits.format.max_patterns;
  }

  function renderPatFields() {
    const pat = curPat();
    el('inpName').value = pat.name;
    el('inpStartB').value = pat.startB;
    el('selAnchor').value = String(pat.anchor);
    el('inpWMin').value = pat.wMin;
    el('inpWDef').value = pat.wDef;
    el('inpWMax').value = pat.wMax;
    el('inpLMin').value = pat.lMin;
    el('inpLDef').value = pat.lDef;
    el('inpLMax').value = pat.lMax;
    el('selTension').value = String(pat.tensIdx);
    el('chkSingleStop').checked = Boolean(pat.singleStop);
  }

  function renderSramGauge() {
    const fmt = limits.format;
    const total = fmt.header_bytes + fmt.dir_entry_bytes * bank.length +
      bank.reduce((s, p) => s + fmt.native_header_bytes + 2 * p.stitches.length, 0);
    const pct = Math.min(100, Math.round((total / fmt.max_bank_bytes) * 100));
    el('sramUsageText').textContent = `${total} / ${fmt.max_bank_bytes} B (${pct}%)`;
    const fill = el('sramUsageFill');
    fill.style.width = pct + '%';
    fill.style.background = total > fmt.max_bank_bytes ? 'var(--err)' : (pct > 85 ? 'var(--warn)' : 'var(--ok)');
  }

  function renderStatusPills() {
    const wrap = el('statusPills');
    wrap.innerHTML = '';
    const pat = curPat();
    const meta = Codec.analyzePattern(pat, limits, activePlateId);

    const addPill = (cls, msg) => {
      const d = document.createElement('div');
      d.className = 'pill ' + cls;
      d.textContent = msg;
      wrap.appendChild(d);
    };

    for (const err of meta.issues) addPill('err', 'BLOCKER: ' + err);
    for (const w of meta.warnings) addPill('warn', 'WARNING: ' + w);
    if (meta.valid) {
      const twinLbl = meta.maxTwinMm10 > 0 ? `Twin <= ${(meta.maxTwinMm10 / 10).toFixed(1)} mm` : 'Standard 7.0 mm plate only';
      addPill('ok', `Valid RX63N bytecode: ${meta.stitchCount} st, max|B|=${meta.maxAbsBightAtWMax} (+-${(meta.maxAbsBightAtWMax * 0.125).toFixed(2)} mm @ W_max), slew=(${meta.slewMaxBight}, ${meta.slewMaxFeed}), ${twinLbl}`);
    }

    // Export enabled iff every pattern in bank valid + total size <= max
    const allMetas = bank.map((p) => Codec.analyzePattern(p, limits, activePlateId));
    const fmt = limits.format;
    const total = fmt.header_bytes + fmt.dir_entry_bytes * bank.length +
      bank.reduce((s, p) => s + fmt.native_header_bytes + 2 * p.stitches.length, 0);
    el('btnExport').disabled = total > fmt.max_bank_bytes || allMetas.some((m) => !m.valid);
  }

  function renderStitchTable() {
    const pat = curPat();
    el('stitchCountHdr').textContent = `${pat.stitches.length} / ${limits.format.max_stitches_per_pattern}`;
    const tb = el('stitchTbody');
    tb.innerHTML = '';
    let curB = pat.startB;
    pat.stitches.forEach((st, idx) => {
      curB += st.db;
      const tr = document.createElement('tr');
      if (idx === selectedStitchIdx) tr.className = 'sel';
      tr.innerHTML = `<td>${idx + 1}</td><td>${st.db}</td><td>${st.df}</td><td>${(curB * 0.125).toFixed(3)}</td>`;
      tr.addEventListener('click', () => {
        selectedStitchIdx = idx;
        renderEditorCanvas();
        renderStitchTable();
      });
      tb.appendChild(tr);
    });
    el('btnDelStitch').disabled = selectedStitchIdx < 0 || pat.stitches.length <= 1;
  }

  function canvasMetrics(pts, canvas) {
    const m = limits.mechanics;
    const padX = 48, padY = 34;
    const w = canvas.width - 2 * padX;
    const h = canvas.height - 2 * padY;
    const minY = Math.min(-30, ...pts.map((p) => p.y)) - 10;
    const maxY = Math.max(80, ...pts.map((p) => p.y)) + 15;
    const spanY = Math.max(60, maxY - minY);
    const toPxX = (b) => padX + ((b - m.bight_min_steps) / (m.bight_max_steps - m.bight_min_steps)) * w;
    const toPxY = (y) => canvas.height - padY - ((y - minY) / spanY) * h;
    const fromPxX = (px) => Math.round(m.bight_min_steps + ((px - padX) / w) * (m.bight_max_steps - m.bight_min_steps));
    const fromPxY = (py) => Math.round(minY + ((canvas.height - padY - py) / h) * spanY);
    return { padX, padY, w, h, minY, maxY, toPxX, toPxY, fromPxX, fromPxY };
  }

  function drawArrow(ctx, x1, y1, x2, y2, color) {
    ctx.strokeStyle = color;
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.lineTo(x2, y2);
    ctx.stroke();
    const ang = Math.atan2(y2 - y1, x2 - x1);
    const len = 7;
    ctx.beginPath();
    ctx.moveTo(x2, y2);
    ctx.lineTo(x2 - len * Math.cos(ang - 0.45), y2 - len * Math.sin(ang - 0.45));
    ctx.lineTo(x2 - len * Math.cos(ang + 0.45), y2 - len * Math.sin(ang + 0.45));
    ctx.closePath();
    ctx.fillStyle = color;
    ctx.fill();
  }

  function renderEditorCanvas() {
    const cv = el('editorCanvas');
    const ctx = cv.getContext('2d');
    const pat = curPat();
    const m = limits.mechanics;
    const pts = computeNodeTrace(pat);
    const gm = canvasMetrics(pts, cv);

    ctx.clearRect(0, 0, cv.width, cv.height);

    // Step grid
    ctx.strokeStyle = '#1b2432';
    ctx.lineWidth = 1;
    for (let b = -28; b <= 28; b += 4) {
      const x = gm.toPxX(b);
      ctx.beginPath(); ctx.moveTo(x, gm.padY); ctx.lineTo(x, cv.height - gm.padY); ctx.stroke();
    }
    const yStep = 20;
    for (let y = Math.ceil(gm.minY / yStep) * yStep; y <= gm.maxY; y += yStep) {
      const py = gm.toPxY(y);
      ctx.beginPath(); ctx.moveTo(gm.padX, py); ctx.lineTo(cv.width - gm.padX, py); ctx.stroke();
    }

    // Center axis
    ctx.strokeStyle = '#36475e';
    ctx.setLineDash([4, 4]);
    ctx.beginPath(); ctx.moveTo(gm.toPxX(0), gm.padY); ctx.lineTo(gm.toPxX(0), cv.height - gm.padY); ctx.stroke();

    // Throat plate walls (+-28 steps = +-3.5mm)
    ctx.strokeStyle = '#e74c3c';
    ctx.lineWidth = 1.5;
    for (const wall of [-28, 28]) {
      const x = gm.toPxX(wall);
      ctx.beginPath(); ctx.moveTo(x, gm.padY); ctx.lineTo(x, cv.height - gm.padY); ctx.stroke();
    }
    ctx.setLineDash([]);

    // Active plate / twin-needle safe corridor
    const plate = limits.needle_plates.find((p) => p.id === activePlateId);
    if (plate && plate.max_safe_steps < 28) {
      const lx = gm.toPxX(-plate.max_safe_steps);
      const rx = gm.toPxX(plate.max_safe_steps);
      ctx.fillStyle = 'rgba(74, 163, 255, 0.08)';
      ctx.fillRect(lx, gm.padY, rx - lx, gm.h);
      ctx.strokeStyle = '#4aa3ff';
      ctx.beginPath();
      ctx.moveTo(lx, gm.padY); ctx.lineTo(lx, cv.height - gm.padY);
      ctx.moveTo(rx, gm.padY); ctx.lineTo(rx, cv.height - gm.padY);
      ctx.stroke();
    }

    // Segments with reverse vs forward color coding
    for (let i = 1; i < pts.length; i++) {
      const a = pts[i - 1], b = pts[i];
      const x1 = gm.toPxX(a.b), y1 = gm.toPxY(a.y);
      const x2 = gm.toPxX(b.b), y2 = gm.toPxY(b.y);
      const color = b.df < 0 ? '#f39c12' : '#4aa3ff';
      drawArrow(ctx, x1, y1, x2, y2, color);
    }

    // Wrap-around loop dashed preview for repeating patterns
    if (!pat.singleStop && pts.length > 1) {
      const last = pts[pts.length - 1];
      const nextB = last.b + pat.stitches[0].db;
      const nextY = last.y + pat.stitches[0].df;
      ctx.strokeStyle = 'rgba(46, 204, 113, 0.65)';
      ctx.setLineDash([5, 4]);
      ctx.beginPath();
      ctx.moveTo(gm.toPxX(last.b), gm.toPxY(last.y));
      ctx.lineTo(gm.toPxX(nextB), gm.toPxY(nextY));
      ctx.stroke();
      ctx.setLineDash([]);
    }

    // Nodes + stitch numbers
    ctx.font = '11px monospace';
    for (let i = 0; i < pts.length; i++) {
      const pt = pts[i];
      const px = gm.toPxX(pt.b), py = gm.toPxY(pt.y);
      const isSel = (i - 1) === selectedStitchIdx;
      ctx.fillStyle = i === 0 ? '#2ecc71' : (isSel ? '#ff6b6b' : '#ffffff');
      ctx.beginPath();
      ctx.arc(px, py, isSel ? 6 : 4.5, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = '#d8e3f0';
      ctx.fillText(i === 0 ? 'S' : String(i), px + 6, py - 4);
    }
  }

  function renderTiledPreview() {
    const cv = el('previewCanvas');
    const ctx = cv.getContext('2d');
    const pat = curPat();
    const meta = Codec.analyzePattern(pat, limits, activePlateId);
    const feedLut = limits.mechanics.feed_calibration_lut;
    ctx.clearRect(0, 0, cv.width, cv.height);

    // Fabric strip background
    ctx.fillStyle = '#1b2634';
    ctx.fillRect(0, 18, cv.width, cv.height - 36);
    ctx.strokeStyle = '#33455d';
    ctx.setLineDash([3, 3]);
    ctx.beginPath(); ctx.moveTo(0, cv.height / 2); ctx.lineTo(cv.width, cv.height / 2); ctx.stroke();
    ctx.setLineDash([]);

    const scaleFeed = (df) => {
      const idx = Math.min(50, Math.abs(df));
      const cal = feedLut[idx];
      const scaled = (cal * pat.lDef) / 50.0;
      return df < 0 ? -scaled : scaled;
    };

    const repeats = pat.singleStop ? 1 : 4;
    let xPos = 18;
    const midY = cv.height / 2;
    const pxPerMm = 3.2;
    const pts = [];

    let curB = pat.startB;
    const b0 = meta.anchorRef + Codec.scaleBightDeltaAtWMax(curB - meta.anchorRef, pat.wDef);
    pts.push({ x: xPos, y: midY - b0 * 0.125 * pxPerMm * 4 });

    for (let r = 0; r < repeats; r++) {
      let bAcc = pat.startB;
      for (let k = 0; k < pat.stitches.length; k++) {
        const st = pat.stitches[k];
        bAcc += st.db;
        xPos += scaleFeed(st.df) * 0.1 * pxPerMm * 2.2;
        const bScaled = meta.anchorRef + Codec.scaleBightDeltaAtWMax(bAcc - meta.anchorRef, pat.wDef);
        pts.push({ x: xPos, y: midY - bScaled * 0.125 * pxPerMm * 4 });
      }
    }

    ctx.strokeStyle = '#ffd166';
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    pts.forEach((p, idx) => idx === 0 ? ctx.moveTo(p.x, p.y) : ctx.lineTo(p.x, p.y));
    ctx.stroke();
  }

  function renderAll() {
    renderBankList();
    renderPatFields();
    renderSramGauge();
    renderStatusPills();
    renderEditorCanvas();
    renderTiledPreview();
    renderStitchTable();
    updateUndoButtons();
  }

  function bindCanvasEvents() {
    const cv = el('editorCanvas');

    cv.addEventListener('mousedown', (ev) => {
      const rect = cv.getBoundingClientRect();
      const mx = (ev.clientX - rect.left) * (cv.width / rect.width);
      const my = (ev.clientY - rect.top) * (cv.height / rect.height);
      const pat = curPat();
      const pts = computeNodeTrace(pat);
      const gm = canvasMetrics(pts, cv);

      for (let i = 1; i < pts.length; i++) {
        const px = gm.toPxX(pts[i].b), py = gm.toPxY(pts[i].y);
        if (Math.hypot(mx - px, my - py) <= 10) {
          selectedStitchIdx = i - 1;
          dragIdx = i - 1;
          snapshot();
          renderAll();
          return;
        }
      }

      if (pat.stitches.length >= limits.format.max_stitches_per_pattern) return;
      const last = pts[pts.length - 1];
      let targetB = Math.max(-28, Math.min(28, gm.fromPxX(mx)));
      let targetY = gm.fromPxY(my);
      let db = Math.max(-56, Math.min(56, targetB - last.b));
      if (db === -128) db = -56;
      const df = Math.max(-50, Math.min(50, targetY - last.y));
      snapshot();
      pat.stitches.push({ db, df });
      selectedStitchIdx = pat.stitches.length - 1;
      renderAll();
    });

    window.addEventListener('mousemove', (ev) => {
      if (dragIdx < 0) return;
      const rect = cv.getBoundingClientRect();
      const mx = (ev.clientX - rect.left) * (cv.width / rect.width);
      const my = (ev.clientY - rect.top) * (cv.height / rect.height);
      const pat = curPat();
      const pts = computeNodeTrace(pat);
      const gm = canvasMetrics(pts, cv);
      const prev = pts[dragIdx];
      const newB = Math.max(-28, Math.min(28, gm.fromPxX(mx)));
      const newY = gm.fromPxY(my);
      let db = Math.max(-56, Math.min(56, newB - prev.b));
      if (db === -128) db = -56;
      const df = Math.max(-50, Math.min(50, newY - prev.y));
      const oldAbsB = prev.b + pat.stitches[dragIdx].db;
      const deltaB = (prev.b + db) - oldAbsB;
      pat.stitches[dragIdx].db = db;
      pat.stitches[dragIdx].df = df;
      // Preserve downstream bight deltas smoothly if possible
      if (dragIdx + 1 < pat.stitches.length) {
        const nextDb = pat.stitches[dragIdx + 1].db - deltaB;
        if (nextDb >= -56 && nextDb <= 56 && nextDb !== -128) {
          pat.stitches[dragIdx + 1].db = nextDb;
        }
      }
      renderAll();
    });

    window.addEventListener('mouseup', () => { dragIdx = -1; });
  }

  function bindControls() {
    el('btnUndo').addEventListener('click', undo);
    el('btnRedo').addEventListener('click', redo);

    el('selPlate').addEventListener('change', (e) => {
      activePlateId = e.target.value;
      renderAll();
    });

    el('inpName').addEventListener('change', (e) => {
      snapshot();
      curPat().name = Codec.sanitizeName(e.target.value);
      renderAll();
    });

    const bindNum = (id, key, min, max) => {
      el(id).addEventListener('change', (e) => {
        snapshot();
        curPat()[key] = Math.max(min, Math.min(max, Math.trunc(Number(e.target.value) || 0)));
        renderAll();
      });
    };
    bindNum('inpStartB', 'startB', -28, 28);
    bindNum('inpWMin', 'wMin', 0, 28);
    bindNum('inpWDef', 'wDef', 0, 28);
    bindNum('inpWMax', 'wMax', 0, 28);
    bindNum('inpLMin', 'lMin', 0, 50);
    bindNum('inpLDef', 'lDef', 0, 50);
    bindNum('inpLMax', 'lMax', 0, 50);

    el('selAnchor').addEventListener('change', (e) => { snapshot(); curPat().anchor = Number(e.target.value); renderAll(); });
    el('selTension').addEventListener('change', (e) => { snapshot(); curPat().tensIdx = Number(e.target.value); renderAll(); });
    el('chkSingleStop').addEventListener('change', (e) => { snapshot(); curPat().singleStop = e.target.checked; renderAll(); });

    el('btnAddPat').addEventListener('click', () => {
      if (bank.length >= limits.format.max_patterns) return;
      snapshot();
      bank.push({
        name: `CUSTOM_${bank.length + 1}`,
        startB: 0, anchor: 0,
        wMin: 4, wDef: 16, wMax: 28,
        lMin: 10, lDef: 25, lMax: 45,
        tensIdx: 2, da7Lo: 4, b11Lo: 2, singleStop: false,
        stitches: [{ db: 8, df: 8 }, { db: -8, df: 8 }, { db: -8, df: 8 }, { db: 8, df: 8 }],
      });
      activePatIdx = bank.length - 1;
      selectedStitchIdx = -1;
      renderAll();
    });

    el('btnDupPat').addEventListener('click', () => {
      if (bank.length >= limits.format.max_patterns) return;
      snapshot();
      const copy = JSON.parse(JSON.stringify(curPat()));
      copy.name = Codec.sanitizeName(copy.name + '_2');
      bank.push(copy);
      activePatIdx = bank.length - 1;
      renderAll();
    });

    el('btnResetSamples').addEventListener('click', () => {
      snapshot();
      bank = Codec.createSampleMotifs();
      activePatIdx = 0;
      selectedStitchIdx = -1;
      renderAll();
    });

    el('btnDelPat').addEventListener('click', () => {
      if (bank.length <= 1) return;
      snapshot();
      bank.splice(activePatIdx, 1);
      activePatIdx = Math.max(0, activePatIdx - 1);
      selectedStitchIdx = -1;
      renderAll();
    });

    el('btnAddStitch').addEventListener('click', () => {
      const pat = curPat();
      if (pat.stitches.length >= limits.format.max_stitches_per_pattern) return;
      snapshot();
      pat.stitches.push({ db: 0, df: 8 });
      selectedStitchIdx = pat.stitches.length - 1;
      renderAll();
    });

    el('btnDelStitch').addEventListener('click', () => {
      const pat = curPat();
      if (selectedStitchIdx < 0 || pat.stitches.length <= 1) return;
      snapshot();
      pat.stitches.splice(selectedStitchIdx, 1);
      selectedStitchIdx = Math.min(selectedStitchIdx, pat.stitches.length - 1);
      renderAll();
    });

    el('btnMirrorH').addEventListener('click', () => {
      snapshot();
      const pat = curPat();
      pat.startB = -pat.startB;
      pat.stitches.forEach((s) => { s.db = -s.db; });
      renderAll();
    });

    el('btnMirrorV').addEventListener('click', () => {
      snapshot();
      curPat().stitches.forEach((s) => { s.df = -s.df; });
      renderAll();
    });

    el('btnScaleWidth').addEventListener('click', () => {
      snapshot();
      const pat = curPat();
      pat.startB = Math.round(pat.startB * 0.8);
      pat.stitches.forEach((s) => { s.db = Math.round(s.db * 0.8); });
      renderAll();
    });

    el('btnCloseLoop').addEventListener('click', () => {
      const pat = curPat();
      let curB = pat.startB;
      pat.stitches.forEach((s) => { curB += s.db; });
      const diff = pat.startB - curB;
      if (diff === 0) return;
      snapshot();
      if (Math.abs(diff) <= 56 && diff !== -128 && pat.stitches.length < limits.format.max_stitches_per_pattern) {
        pat.stitches.push({ db: diff, df: 6 });
      }
      renderAll();
    });

    el('btnExport').addEventListener('click', () => {
      try {
        const res = Codec.encodeSewmodBank(bank, limits);
        const blob = new Blob([res.bytes], { type: 'application/octet-stream' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = 'SEWMOD.BIN';
        a.click();
        URL.revokeObjectURL(url);
      } catch (err) {
        alert('Export blocked: ' + err.message);
      }
    });

    el('btnImport').addEventListener('click', () => el('fileImport').click());
    el('fileImport').addEventListener('change', async (e) => {
      const file = e.target.files[0];
      if (!file) return;
      try {
        const buf = new Uint8Array(await file.arrayBuffer());
        const decoded = Codec.decodeSewmodBank(buf, limits);
        snapshot();
        bank = decoded.patterns;
        activePatIdx = 0;
        selectedStitchIdx = -1;
        renderAll();
      } catch (err) {
        alert('Import error: ' + err.message);
      }
      e.target.value = '';
    });
  }

  async function init() {
    limits = await loadLimits();
    bank = Codec.createSampleMotifs();
    populateSelectors();
    bindCanvasEvents();
    bindControls();
    renderAll();
  }

  init();
})();
