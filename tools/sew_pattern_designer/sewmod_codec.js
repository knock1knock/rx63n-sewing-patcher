(function (root, factory) {
  if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.SewmodCodec = factory();
  }
}(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  function crc32(bytes, limitLen) {
    const len = limitLen !== undefined ? limitLen : bytes.length;
    let crc = 0xFFFFFFFF >>> 0;
    for (let i = 0; i < len; i++) {
      crc ^= (bytes[i] & 0xFF);
      for (let b = 0; b < 8; b++) {
        crc = (crc & 1) ? ((crc >>> 1) ^ 0xEDB88320) >>> 0 : (crc >>> 1) >>> 0;
      }
    }
    return (crc ^ 0xFFFFFFFF) >>> 0;
  }

  function scaleBightDeltaAtWMax(bRel, wMax) {
    const ratio = Math.floor((wMax * 1000) / 28);
    const prod = bRel * ratio;
    const neg = prod < 0;
    const aprod = Math.abs(prod);
    let q = Math.floor(aprod / 1000);
    const rem = aprod - q * 1000;
    if (rem >= 500) q += 1;
    return neg ? -q : q;
  }

  function maxTwinMm10FromSteps(maxAbsSteps) {
    if (maxAbsSteps <= 4) return 60;
    if (maxAbsSteps <= 12) return 40;
    if (maxAbsSteps <= 16) return 30;
    if (maxAbsSteps <= 18) return 25;
    if (maxAbsSteps <= 20) return 20;
    if (maxAbsSteps <= 21) return 16;
    return 0;
  }

  function sanitizeName(raw) {
    const clean = String(raw || 'PATTERN')
      .replace(/[^\x20-\x7E]/g, '')
      .trim()
      .slice(0, 11);
    return clean.length > 0 ? clean : 'PATTERN';
  }

  function analyzePattern(pat, limits, activePlateId) {
    const m = limits.mechanics;
    const fmt = limits.format;
    const issues = [];
    const warnings = [];

    const name = sanitizeName(pat.name);
    const startB = Math.trunc(Number(pat.startB || 0));
    const anchor = Math.trunc(Number(pat.anchor || 0));
    const wMin = Math.trunc(Number(pat.wMin ?? 0));
    const wDef = Math.trunc(Number(pat.wDef ?? 20));
    const wMax = Math.trunc(Number(pat.wMax ?? 28));
    const lMin = Math.trunc(Number(pat.lMin ?? 0));
    const lDef = Math.trunc(Number(pat.lDef ?? 25));
    const lMax = Math.trunc(Number(pat.lMax ?? 50));
    const tensIdx = Math.trunc(Number(pat.tensIdx ?? 2));
    const singleStop = Boolean(pat.singleStop);
    const da7Lo = (pat.da7Lo === 0 || pat.da7Lo === 4 || pat.da7Lo === 6) ? pat.da7Lo : 4;
    const b11Lo = (pat.b11Lo === 0 || pat.b11Lo === 2) ? pat.b11Lo : 2;
    const stitches = Array.isArray(pat.stitches) ? pat.stitches : [];

    if (stitches.length < 1 || stitches.length > fmt.max_stitches_per_pattern) {
      issues.push(`Stitch count must be 1..${fmt.max_stitches_per_pattern} (got ${stitches.length}).`);
    }
    if (startB < m.bight_min_steps || startB > m.bight_max_steps) {
      issues.push(`Start bight (${startB}) outside [${m.bight_min_steps}, ${m.bight_max_steps}].`);
    }
    if (!(wMin >= 0 && wMin <= wDef && wDef <= wMax && wMax <= m.w_max_limit)) {
      issues.push(`Width range W_min<=W_def<=W_max<=28 violated (${wMin}, ${wDef}, ${wMax}).`);
    }
    if (!(lMin >= 0 && lMin <= lDef && lDef <= lMax && lMax <= m.l_max_limit)) {
      issues.push(`Length range L_min<=L_def<=L_max<=50 violated (${lMin}, ${lDef}, ${lMax}).`);
    }
    const validTens = limits.tension_presets.map((t) => t.idx);
    if (!validTens.includes(tensIdx)) {
      issues.push(`Tension preset ${tensIdx} is invalid (allowed: ${validTens.join(', ')}).`);
    }

    let curB = startB;
    let minB = startB;
    let maxB = startB;
    let cumFeed = 0;
    let minCumFeed = 0;
    let maxBightJump = 0;
    let maxFeedSwing = 0;
    let denseStacks = 0;
    let prevDf = 0;
    const bPositions = [startB];
    const slewEvents = [];

    for (let k = 0; k < stitches.length; k++) {
      const st = stitches[k];
      const db = Math.trunc(Number(st.db || 0));
      const df = Math.trunc(Number(st.df || 0));
      if (db === m.forbidden_db_opcode) {
        issues.push(`Stitch #${k + 1}: db=-128 (0x80) control escape forbidden.`);
      }
      if (db < -m.max_db_per_stitch || db > m.max_db_per_stitch) {
        issues.push(`Stitch #${k + 1}: bight delta ${db} exceeds +-56.`);
      }
      if (df < m.feed_min_units || df > m.feed_max_units) {
        issues.push(`Stitch #${k + 1}: feed ${df} exceeds [-50, +50].`);
      }
      curB += db;
      bPositions.push(curB);
      if (curB < m.bight_min_steps || curB > m.bight_max_steps) {
        issues.push(`Stitch #${k + 1}: cumulative bight ${curB} hits throat plate limit +-28 (+-3.5 mm).`);
      }
      if (curB < minB) minB = curB;
      if (curB > maxB) maxB = curB;

      const absDb = Math.abs(db);
      if (absDb > maxBightJump) maxBightJump = absDb;
      if (absDb > m.slew_bight_threshold) {
        slewEvents.push(`Stitch #${k + 1} wide bight swing |db|=${absDb} > 46`);
      }
      if (k > 0) {
        const dSwing = Math.abs(df - prevDf);
        if (dSwing > maxFeedSwing) maxFeedSwing = dSwing;
        if (dSwing > m.slew_feed_threshold) {
          slewEvents.push(`Stitch #${k} -> #${k + 1} feed swing ${dSwing} > 90`);
        }
      }
      prevDf = df;
      cumFeed += df;
      if (cumFeed < minCumFeed) minCumFeed = cumFeed;

      const stepDistMm = Math.hypot(db * m.bight_mm_per_step, df * m.feed_mm_per_unit);
      if (stepDistMm < m.dense_stack_warn_mm) {
        denseStacks++;
      }
    }

    if (!singleStop && stitches.length > 0) {
      if (curB !== startB) {
        issues.push(`Repeating pattern must close back to startB (${curB} != ${startB}).`);
      }
      const first = stitches[0];
      const last = stitches[stitches.length - 1];
      const wrapDf = Math.abs(Math.trunc(first.df) - Math.trunc(last.df));
      const wrapDb = Math.abs(Math.trunc(first.db) - Math.trunc(last.db));
      if (wrapDf > maxFeedSwing) maxFeedSwing = wrapDf;
      if (wrapDb > maxBightJump) maxBightJump = wrapDb;
      if (wrapDf > m.slew_feed_threshold) {
        slewEvents.push(`Loop wrap feed swing |df0-dfLast|=${wrapDf} > 90`);
      }
      if (wrapDb > m.slew_bight_threshold) {
        slewEvents.push(`Loop wrap bight delta |db0-dbLast|=${wrapDb} > 46`);
      }
    }

    const anchorRef = anchor === 1 ? minB : (anchor === 2 ? maxB : 0);
    let maxAbsBightAtWMax = 0;
    const scaledAtDef = [];
    for (let i = 0; i < bPositions.length; i++) {
      const b = bPositions[i];
      const sMax = anchorRef + scaleBightDeltaAtWMax(b - anchorRef, wMax);
      if (sMax < m.bight_min_steps || sMax > m.bight_max_steps) {
        issues.push(`Scaled bight at W_max (${sMax}) outside +-28 steps.`);
      }
      const absMax = Math.abs(sMax);
      if (absMax > maxAbsBightAtWMax) maxAbsBightAtWMax = absMax;
      scaledAtDef.push(anchorRef + scaleBightDeltaAtWMax(b - anchorRef, wDef));
    }

    const slewMaxBight = Math.min(m.slew_bight_clamp_max, maxBightJump);
    const slewMaxFeed = Math.min(m.slew_feed_clamp_max, maxFeedSwing);
    const maxTwinMm10 = maxTwinMm10FromSteps(maxAbsBightAtWMax);
    const straightPlateOk = maxAbsBightAtWMax === 0;

    if (slewEvents.length > 0) {
      warnings.push(`Hardware slew speed cap engages (${slewEvents[0]}).`);
    }
    if (minCumFeed * m.feed_mm_per_unit < -m.reverse_drift_warn_mm || (!singleStop && cumFeed < 0)) {
      warnings.push(`Net reverse feed excursion (${(Math.min(minCumFeed, cumFeed) * m.feed_mm_per_unit).toFixed(1)} mm) may cause fabric bunching.`);
    }
    if (denseStacks >= 2) {
      warnings.push(`${denseStacks} tight stitch drops (< ${m.dense_stack_warn_mm} mm) may stack thread.`);
    }
    if (activePlateId) {
      const plate = limits.needle_plates.find((p) => p.id === activePlateId);
      if (plate && maxAbsBightAtWMax > plate.max_safe_steps) {
        warnings.push(`${plate.label} clearance (+-${(plate.max_safe_steps * m.bight_mm_per_step).toFixed(2)} mm) exceeded by pattern (+-${(maxAbsBightAtWMax * m.bight_mm_per_step).toFixed(2)} mm at W_max); firmware will block activation.`);
      }
    }

    return {
      name,
      stitchCount: stitches.length,
      startB,
      endB: curB,
      anchor,
      anchorRef,
      wMin, wDef, wMax,
      lMin, lDef, lMax,
      tensIdx,
      da7Lo,
      b11Lo,
      singleStop,
      maxAbsBightAtWMax,
      maxTwinMm10,
      straightPlateOk,
      slewMaxBight,
      slewMaxFeed,
      cumFeedMm: cumFeed * m.feed_mm_per_unit,
      scaledAtDef,
      recordBytes: fmt.native_header_bytes + 2 * stitches.length,
      issues,
      warnings,
      valid: issues.length === 0,
    };
  }

  function encodeNativeRecord(pat, meta, limits) {
    const m = limits.mechanics;
    const buf = new Uint8Array(22 + 2 * pat.stitches.length);
    const dv = new DataView(buf.buffer);
    const da9 = meta.singleStop ? 3 : 2;

    buf[0] = 0;
    buf[1] = 1;
    buf[2] = 2;

    const u16Def = ((meta.da7Lo & 7) << 13) | ((meta.lDef & 0x3F) << 7) | (meta.wDef & 0x7F);
    dv.setUint16(3, u16Def, false);

    const u24Len =
      ((meta.lMin & 0x3F) << 18) |
      ((meta.lMax & 0x3F) << 12) |
      ((m.l_base & 0x3F) << 6) |
      (m.l_thresh_fixed & 0x3F);
    buf[5] = (u24Len >>> 16) & 0xFF;
    buf[6] = (u24Len >>> 8) & 0xFF;
    buf[7] = u24Len & 0xFF;

    buf[8] = m.de1_fixed;

    const u32Wid =
      (((meta.wMin & 0x7F) << 25) >>> 0) |
      ((meta.wMax & 0x7F) << 18) |
      ((m.w_base & 0x7F) << 11) |
      ((m.w_step & 0x0F) << 7) |
      ((meta.anchor & 0x03) << 5) |
      ((da9 & 0x03) << 1);
    dv.setUint32(9, u32Wid >>> 0, false);

    dv.setInt8(13, meta.startB);
    dv.setUint16(14, m.df0_dd9_u16_be, false);
    buf[16] = ((meta.tensIdx & 0x1F) << 3) | (meta.b11Lo & 0x07);
    buf[17] = m.de3_fixed;
    dv.setUint16(18, 2 * pat.stitches.length + 2, false);
    buf[20] = m.de4_fixed;
    buf[21] = m.de5_fixed;

    for (let k = 0; k < pat.stitches.length; k++) {
      dv.setInt8(22 + 2 * k, Math.trunc(pat.stitches[k].db));
      dv.setInt8(23 + 2 * k, Math.trunc(pat.stitches[k].df));
    }
    return buf;
  }

  function encodeSewmodBank(patterns, limits) {
    const fmt = limits.format;
    if (!Array.isArray(patterns) || patterns.length < 1 || patterns.length > fmt.max_patterns) {
      throw new Error(`Pattern bank must have 1..${fmt.max_patterns} patterns.`);
    }
    const metas = patterns.map((p) => analyzePattern(p, limits));
    for (let i = 0; i < metas.length; i++) {
      if (!metas[i].valid) {
        throw new Error(`Pattern '${metas[i].name}' invalid: ${metas[i].issues[0]}`);
      }
    }
    const records = patterns.map((p, idx) => encodeNativeRecord(p, metas[idx], limits));
    const dirEnd = fmt.header_bytes + fmt.dir_entry_bytes * patterns.length;
    const totalBytes = dirEnd + records.reduce((s, r) => s + r.length, 0);
    if (totalBytes > fmt.max_bank_bytes) {
      throw new Error(`Bank size ${totalBytes} B exceeds High-SRAM cap ${fmt.max_bank_bytes} B.`);
    }

    const out = new Uint8Array(totalBytes);
    const dv = new DataView(out.buffer);
    dv.setUint32(0, fmt.magic_u32 >>> 0, true);
    out[4] = fmt.version;
    out[5] = patterns.length;
    dv.setUint16(6, 0, true);
    dv.setUint32(8, totalBytes >>> 0, true);
    dv.setUint32(12, 0, true);

    let cursor = dirEnd;
    for (let i = 0; i < patterns.length; i++) {
      const dirOff = fmt.header_bytes + i * fmt.dir_entry_bytes;
      const meta = metas[i];
      const rec = records[i];
      for (let c = 0; c < meta.name.length; c++) {
        out[dirOff + c] = meta.name.charCodeAt(c);
      }
      dv.setUint16(dirOff + 12, cursor, true);
      dv.setUint16(dirOff + 14, rec.length, true);
      dv.setUint16(dirOff + 16, meta.stitchCount, true);
      out[dirOff + 18] = meta.maxAbsBightAtWMax;
      out[dirOff + 19] = meta.maxTwinMm10;
      out[dirOff + 20] = meta.slewMaxBight;
      out[dirOff + 21] = meta.slewMaxFeed;
      out[dirOff + 22] = (meta.singleStop ? 1 : 0) | (meta.straightPlateOk ? 2 : 0);
      out[dirOff + 23] = 0;
      out.set(rec, cursor);
      cursor += rec.length;
    }

    const sum = crc32(out, totalBytes);
    dv.setUint32(12, sum >>> 0, true);
    return { bytes: out, totalBytes, crc32: sum, metas };
  }

  function decodeSewmodBank(rawBytes, limits) {
    const bytes = rawBytes instanceof Uint8Array ? rawBytes : new Uint8Array(rawBytes);
    const fmt = limits.format;
    const m = limits.mechanics;
    if (bytes.length < fmt.header_bytes || bytes.length > fmt.max_bank_bytes) {
      throw new Error(`Invalid file size ${bytes.length} B (must be 16..${fmt.max_bank_bytes}).`);
    }
    const dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    const magic = dv.getUint32(0, true);
    if ((magic >>> 0) !== (fmt.magic_u32 >>> 0)) {
      throw new Error(`Invalid magic 0x${magic.toString(16).toUpperCase()}.`);
    }
    const version = bytes[4];
    const count = bytes[5];
    const flags = dv.getUint16(6, true);
    const totalBytes = dv.getUint32(8, true);
    const expectedCrc = dv.getUint32(12, true);
    if (version !== fmt.version || count < 1 || count > fmt.max_patterns || flags !== 0) {
      throw new Error(`Invalid header fields: ver=${version} count=${count} flags=${flags}.`);
    }
    if (totalBytes !== bytes.length || totalBytes < fmt.header_bytes + fmt.dir_entry_bytes * count) {
      throw new Error(`Length mismatch: total_bytes=${totalBytes}, file_len=${bytes.length}.`);
    }
    const scratch = new Uint8Array(bytes);
    scratch[12] = scratch[13] = scratch[14] = scratch[15] = 0;
    const actualCrc = crc32(scratch, totalBytes);
    if (actualCrc !== expectedCrc) {
      throw new Error(`CRC32 mismatch: expected 0x${expectedCrc.toString(16)}, got 0x${actualCrc.toString(16)}.`);
    }

    const patterns = [];
    for (let i = 0; i < count; i++) {
      const dirOff = fmt.header_bytes + i * fmt.dir_entry_bytes;
      let name = '';
      for (let c = 0; c < 12; c++) {
        const ch = bytes[dirOff + c];
        if (ch === 0) break;
        name += String.fromCharCode(ch);
      }
      const dataOff = dv.getUint16(dirOff + 12, true);
      const dataLen = dv.getUint16(dirOff + 14, true);
      const n = dv.getUint16(dirOff + 16, true);
      if (dataOff + dataLen > totalBytes || dataLen !== 22 + 2 * n) {
        throw new Error(`Pattern ${i} offset/length mismatch.`);
      }
      const rdv = new DataView(bytes.buffer, bytes.byteOffset + dataOff, dataLen);
      const u16Def = rdv.getUint16(3, false);
      const da7Lo = (u16Def >> 13) & 7;
      const lDef = (u16Def >> 7) & 0x3F;
      const wDef = u16Def & 0x7F;
      const u24Len = (bytes[dataOff + 5] << 16) | (bytes[dataOff + 6] << 8) | bytes[dataOff + 7];
      const lMin = (u24Len >> 18) & 0x3F;
      const lMax = (u24Len >> 12) & 0x3F;
      const u32Wid = rdv.getUint32(9, false);
      const wMin = (u32Wid >>> 25) & 0x7F;
      const wMax = (u32Wid >>> 18) & 0x7F;
      const anchor = (u32Wid >>> 5) & 3;
      const da9 = (u32Wid >>> 1) & 7;
      const startB = rdv.getInt8(13);
      const b16 = bytes[dataOff + 16];
      const tensIdx = b16 >> 3;
      const b11Lo = b16 & 7;
      const stitches = [];
      for (let k = 0; k < n; k++) {
        const db = rdv.getInt8(22 + 2 * k);
        const df = rdv.getInt8(23 + 2 * k);
        if (db === m.forbidden_db_opcode) throw new Error(`Pattern ${name} contains 0x80 opcode.`);
        stitches.push({ db, df });
      }
      const pat = {
        name,
        startB,
        anchor,
        wMin, wDef, wMax,
        lMin, lDef, lMax,
        tensIdx,
        da7Lo,
        b11Lo,
        singleStop: (da9 & 1) !== 0,
        stitches,
      };
      const meta = analyzePattern(pat, limits);
      if (!meta.valid) throw new Error(`Pattern ${name} invalid: ${meta.issues[0]}`);
      if (bytes[dirOff + 18] !== meta.maxAbsBightAtWMax ||
          bytes[dirOff + 19] !== meta.maxTwinMm10 ||
          bytes[dirOff + 20] !== meta.slewMaxBight ||
          bytes[dirOff + 21] !== meta.slewMaxFeed) {
        throw new Error(`Directory metadata mismatch for ${name}.`);
      }
      patterns.push(pat);
    }
    return { version, totalBytes, crc32: actualCrc, patterns };
  }

  function createSampleMotifs() {
    // Strictly original hand-authored geometric motifs (no stock ROM dumps)
    return [
      {
        name: 'DIAMOND_WAV',
        startB: 0,
        anchor: 0,
        wMin: 4, wDef: 20, wMax: 28,
        lMin: 10, lDef: 25, lMax: 45,
        tensIdx: 2,
        da7Lo: 4,
        b11Lo: 2,
        singleStop: false,
        // Repeat wrap |db0 - db11| = |10 - (-5)| = 15, sum(db) == 0, peak +-20 steps (+-2.5mm)
        stitches: [
          { db: 10, df: 6 },  { db: 10, df: 6 },
          { db: -10, df: 6 }, { db: -10, df: 6 },
          { db: -10, df: 6 }, { db: -10, df: 6 },
          { db: 10, df: 6 },  { db: 10, df: 6 },
          { db: 5, df: 5 },   { db: 5, df: 5 },
          { db: -5, df: 5 },  { db: -5, df: 5 },
        ],
      },
      {
        name: 'STAR_MOTIF',
        startB: 0,
        anchor: 0,
        wMin: 8, wDef: 24, wMax: 28,
        lMin: 15, lDef: 30, lMax: 50,
        tensIdx: 3,
        da7Lo: 4,
        b11Lo: 2,
        singleStop: true, // Single-cycle auto stop (da9 bit 0 = 1)
        stitches: [
          { db: 8, df: 16 },  { db: 16, df: -6 },
          { db: -12, df: -10 },{ db: 6, df: -14 },
          { db: -12, df: 8 }, { db: -12, df: -8 },
          { db: 6, df: 14 },  { db: -12, df: 10 },
          { db: 16, df: 6 },  { db: -4, df: 10 },
        ],
      },
      {
        name: 'TWIN_RAIL',
        startB: 0,
        anchor: 0,
        wMin: 4, wDef: 16, wMax: 28,
        lMin: 10, lDef: 25, lMax: 40,
        tensIdx: 1,
        da7Lo: 4,
        b11Lo: 2,
        singleStop: false,
        // Narrow +-4 steps (+-0.5mm): safe even with 6.0 mm Twin Needle (DAT_0001c6c4[5]=10 -> +-4 steps)
        stitches: [
          { db: 4, df: 8 }, { db: 0, df: 8 },
          { db: -4, df: 8 }, { db: -4, df: 8 },
          { db: 0, df: 8 }, { db: 4, df: 8 },
        ],
      },
    ];
  }

  return {
    crc32,
    scaleBightDeltaAtWMax,
    maxTwinMm10FromSteps,
    sanitizeName,
    analyzePattern,
    encodeNativeRecord,
    encodeSewmodBank,
    decodeSewmodBank,
    createSampleMotifs,
  };
}));
