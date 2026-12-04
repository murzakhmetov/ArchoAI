/* ArchoAI — concept A "Excavation". All pixel art on this page is drawn here, in code:
   the sunset hero, the strata textures, the test pit and the live camera window. */
(() => {
  'use strict';
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const mqRM = window.matchMedia('(prefers-reduced-motion: reduce)');
  let RM = mqRM.matches;
  const docEl = document.documentElement;

  /* ------------------------------------------------------------------
     scroll reveal ("unearthing"). It runs first, so nothing further down this file can keep
     the page hidden; if this file never runs at all, the head script shows everything after 3 s.
     ------------------------------------------------------------------ */
  const reveals = $$('.reveal');
  if (!docEl.classList.contains('js')) reveals.forEach(el => el.classList.add('dug'));   // arrived after the failsafe gave up: no fade-ins
  docEl.classList.add('js');
  if (RM || !('IntersectionObserver' in window)) reveals.forEach(el => el.classList.add('dug'));
  else {
    const io = new IntersectionObserver(es => es.forEach(e => {
      if (e.isIntersecting) { e.target.classList.add('dug'); io.unobserve(e.target); }
    }), { rootMargin: '0px 0px 8% 0px', threshold: 0.01 });
    reveals.forEach(el => { if (!el.classList.contains('dug')) io.observe(el); });
    window.addEventListener('beforeprint', () => reveals.forEach(el => el.classList.add('dug')));
  }
  // anything that takes keyboard focus is shown at once, even if not yet scrolled into view
  document.addEventListener('focusin', e => { const r = e.target.closest && e.target.closest('.reveal'); if (r) r.classList.add('dug'); });
  window.__dug = true;

  // one feature that fails (an old browser, no canvas memory) must not take the others down with it
  const guard = (name, fn) => { try { fn(); } catch (err) { if (window.console) console.warn('ArchoAI: ' + name + ' is off.', err); } };
  const onResize = (el, fn) => { if ('ResizeObserver' in window) new ResizeObserver(fn).observe(el); else window.addEventListener('resize', fn); };

  /* ------------------------------------------------------------------
     colour + pixel raster helpers
     ------------------------------------------------------------------ */
  const CC = new Map();
  function C(hex) {
    let v = CC.get(hex);
    if (v === undefined) {
      const n = parseInt(hex.slice(1), 16);
      v = ((255 << 24) | ((n & 255) << 16) | (((n >> 8) & 255) << 8) | (n >> 16)) >>> 0;
      CC.set(hex, v);
    }
    return v;
  }
  const rgbOf = h => { const n = parseInt(h.slice(1), 16); return [n >> 16, (n >> 8) & 255, n & 255]; };
  const mix = (a, b, t) => {
    const A = rgbOf(a), B = rgbOf(b);
    return '#' + A.map((v, i) => Math.round(v + (B[i] - v) * t).toString(16).padStart(2, '0')).join('');
  };
  function rng(seed) {
    let a = seed >>> 0;
    return () => {
      a = (a + 0x6D2B79F5) >>> 0;
      let t = a;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  const BAYER = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5];
  const bayer = (x, y) => (BAYER[(y & 3) * 4 + (x & 3)] + 0.5) / 16;

  class Raster {
    constructor(w, h) {
      this.w = w; this.h = h;
      this.cv = document.createElement('canvas');
      this.cv.width = w; this.cv.height = h;
      this.ctx = this.cv.getContext('2d');
      this.im = this.ctx.createImageData(w, h);
      this.b = new Uint32Array(this.im.data.buffer);
    }
    p(x, y, c) {
      x = Math.round(x); y = Math.round(y);
      if (x >= 0 && y >= 0 && x < this.w && y < this.h) this.b[y * this.w + x] = C(c);
    }
    pw(x, y, c) { // wrapped (for seamless tiles)
      x = ((Math.round(x) % this.w) + this.w) % this.w; y = ((Math.round(y) % this.h) + this.h) % this.h;
      this.b[y * this.w + x] = C(c);
    }
    has(x, y) { return x >= 0 && y >= 0 && x < this.w && y < this.h && (this.b[y * this.w + x] >>> 24) > 0; }
    rect(x, y, w, h, c) {
      const v = C(c);
      const x0 = Math.max(0, Math.round(x)), y0 = Math.max(0, Math.round(y));
      const x1 = Math.min(this.w, Math.round(x + w)), y1 = Math.min(this.h, Math.round(y + h));
      for (let j = y0; j < y1; j++) this.b.fill(v, j * this.w + x0, j * this.w + Math.max(x0, x1));
    }
    box(x, y, w, h, fill, line = '#2A1A12') { this.rect(x, y, w, h, line); this.rect(x + 1, y + 1, w - 2, h - 2, fill); }
    hl(x0, x1, y, c) { if (x1 < x0) [x0, x1] = [x1, x0]; this.rect(x0, y, x1 - x0 + 1, 1, c); }
    line(x0, y0, x1, y1, c) {
      x0 = Math.round(x0); y0 = Math.round(y0); x1 = Math.round(x1); y1 = Math.round(y1);
      const dx = Math.abs(x1 - x0), sx = x0 < x1 ? 1 : -1, dy = -Math.abs(y1 - y0), sy = y0 < y1 ? 1 : -1;
      let err = dx + dy;
      for (;;) {
        this.p(x0, y0, c);
        if (x0 === x1 && y0 === y1) break;
        const e2 = 2 * err;
        if (e2 >= dy) { err += dy; x0 += sx; }
        if (e2 <= dx) { err += dx; y0 += sy; }
      }
    }
    ell(cx, cy, rx, ry, c, half = 0) { // half: 0 full, -1 top half, 1 bottom half
      const y0 = half === 1 ? 0 : -ry, y1 = half === -1 ? 0 : ry;
      for (let dy = y0; dy <= y1; dy++) {
        const t = dy / (ry + 0.5);
        const dx = Math.round(rx * Math.sqrt(Math.max(0, 1 - t * t)));
        this.hl(cx - dx, cx + dx, cy + dy, c);
      }
    }
    disc(cx, cy, r, c) { this.ell(cx, cy, r, r, c); }
    flush() { this.ctx.putImageData(this.im, 0, 0); return this.cv; }
  }

  /* ------------------------------------------------------------------
     pixel icons (string maps -> crisp inline SVG). index.html already carries
     them pre-rendered (no layout shift); this fills any that are still empty.
     ------------------------------------------------------------------ */
  const K = '#2A1A12';
  /* ICONS:BEGIN */
  const ICONS = {
    helmet: { p: { K, h: '#C9A46A', H: '#E9CC92', w: '#F6ECD6', d: '#A88350' }, m: [
      '....KKKKKK....',
      '..KKhhhhHhKK..',
      '.KhhhhhhhHhhK.',
      '.KhhhhhhhhHhK.',
      'KKwwwwwwwwwwKK',
      'KddhhhhhhhhddK',
      '.KKKKKKKKKKKK.'] },
    star: { p: { K, y: '#FFE27A', o: '#E0A030' }, m: [
      '...K...',
      '..KyK..',
      'KKKyKKK',
      'KyyyyoK',
      '.KyyoK.',
      '.KyKoK.',
      '.KK.KK.'] },
    down: { p: { K }, m: ['KKKKKKK', '.KKKKK.', '..KKK..', '...K...'] },
    up: { p: { K }, m: ['...K...', '..KKK..', '.KKKKK.', 'KKKKKKK'] },
    shovel: { p: { K, h: '#C98A55', m: '#D9DEE5', s: '#9AA3AE' }, m: [
      '..KKK..',
      '..KhK..',
      '..KhK..',
      '..KhK..',
      '.KKhKK.',
      'KmmmmsK',
      'KmmmmsK',
      'KmmmmsK',
      '.KmmsK.',
      '..KsK..',
      '...K...'] },
    brush: { p: { K, h: '#B06A3A', m: '#D9DEE5', b: '#F6ECD6', t: '#C9A46A' }, m: [
      '.........KK',
      '........KhK',
      '.......KhK.',
      '......KhK..',
      '.....KhK...',
      '...KKmK....',
      '..KbbmK....',
      '.KbbbK.....',
      'KbbbK......',
      'KttK.......',
      'KKK........'] },
    north: { p: { K, r: '#C4532E' }, m: ['..K..', '.KrK.', 'KrrrK', '..K..', '..K..'] },
    check: { p: { K: '#0B3B2A', m: '#22E3A0' }, m: [
      '.......KK',
      '......KmK',
      '.....KmmK',
      'KK..KmmK.',
      'KmKKmmK..',
      'KmmmmK...',
      '.KmmK....',
      '..KK.....'] },
    drop: { p: { K: '#0E2F35', b: '#3FB8C9', h: '#D8F6FA', d: '#2A8C9A' }, m: [
      '...KK...',
      '..KbbK..',
      '.KbbbbK.',
      'KbhbbbdK',
      'KbhbbbdK',
      'KbbbbddK',
      '.KbbddK.',
      '..KKKK..'] },
    temp: { p: { K: '#3A1410', W: '#F3EDE2', r: '#E0533F', h: '#FFD0C4' }, m: [
      '..KK..',
      '.KWWK.',
      '.KWWK.',
      '.KrWK.',
      '.KrWK.',
      '.KrWK.',
      'KrrrrK',
      'KrhrrK',
      'KrrrrK',
      '.KKKK.'] },
    air: { p: { K: '#101C2E', m: '#C7CCD4', M: '#7D8592', B: '#3C7DD8', b: '#2A5CA8', g: '#E7C259' }, m: [
      '...KKKKKK...',
      '..KmMmMmMK..',
      '.KmMmMmMmMK.',
      '.KMmMmMmMmK.',
      '.KmMmMmMmMK.',
      '..KMmMmMmK..',
      'KKKKKKKKKKKK',
      'KBgBBBBBBgBK',
      'KbbbbbbbbbbK',
      'KKKKKKKKKKKK'] },
    box: { p: { K, Y: '#F2C230', b: '#2C3E66', W: '#FBF7EE', g: '#D9D2C4', c: '#CDB28A', k: '#1F1F26', a: '#C66B3D', d: '#3A3A44', O: '#F07A3A' }, m: [
      '...KKKKKKKKKK...',
      '...KYYYYYYYYK...',
      '...KYbbbbbbYK...',
      '..KKKKKKKKKKKK..',
      '.KWWWWWWWWWWWWK.',
      '.KWKKKKKKKKKKgK.',
      '.KWKccckkcccKgK.',
      '.KWKcccKKcccKgK.',
      '.KWKccccccccKgK.',
      '.KWKcccaaaccKgK.',
      '.KWKccaaaaccKgK.',
      '.KWKcddddddcKgK.',
      '.KWKKKKKKKKKKgK.',
      '.KOOKggggggKOOK.',
      '.KOOKKKKKKKKOOK.',
      '.KKKK......KKKK.'] },
    camera: { p: { K, D: '#3A3A46', d: '#26262E', L: '#4E6E96', l: '#CFE2F7', r: '#FF5A4F', W: '#ECE7DD' }, m: [
      '................',
      '..KKKKKKKKKKKK..',
      '.KDDDDDDDDDDDDK.',
      '.KDDDKKKKKKDDDK.',
      '.KDDKLLLLLLKDDK.',
      '.KDDKLllLLLKDDK.',
      '.KDDKLlLLLLKDDK.',
      '.KDDKLLLLLLKDDK.',
      '.KDDDKKKKKKDDrK.',
      '.KdddddddddddDK.',
      '..KKKKKKKKKKKK..',
      '......KWWK......',
      '.....KWWWWK.....',
      '....KWWWWWWK....',
      '....KKKKKKKK....'] },
    turntable: { p: { K, A: '#C66B3D', a: '#8E4626', h: '#F0A06A', d: '#3C3C46', D: '#5A5A66', M: '#7D8592', m: '#5B626E' }, m: [
      '......KKKK......',
      '.....KAAAAK.....',
      '......KAaK......',
      '.....KAAAaK.....',
      '....KAhAAAaK....',
      '....KAhAAAaK....',
      '....KAhAAAaK....',
      '.....KAAAaK.....',
      '..KKKKKKKKKKKK..',
      '.KDDDDDDDDDDDDK.',
      '.KddddddddddddK.',
      '..KKKKKKKKKKKK..',
      '.....KMMmmK.....',
      '.....KMMmmK.....',
      '....KKKKKKKK....'] },
    solar: { p: { K, Y: '#F2C230', y: '#C99A1E', b: '#24345A', l: '#3E5487', s: '#9FB6E0' }, m: [
      'KKKKKKKKKKKKKKKK',
      'KYYYYYYYYYYYYYYK',
      'KYsbblbbblbbbbYK',
      'KYbsblbbblbbbbYK',
      'KYllllllllllllYK',
      'KYbbblbsblbbbbYK',
      'KYbbblbbslbbbbYK',
      'KYllllllllllllYK',
      'KYbbblbbblbsbbYK',
      'KYyyyyyyyyyyyyYK',
      'KKKKKKKKKKKKKKKK',
      '.....KKKKKK.....',
      '...KKyyyyyyKK...',
      '...KKKKKKKKKK...'] },
    pi: { p: { K, G: '#2F8A57', g: '#246D44', y: '#E7C259', s: '#C7CCD4', k: '#1F2328', r: '#D23A55' }, m: [
      '.KKKKKKKKKKKKKK.',
      '.KGyGyGyGyGyGGK.',
      '.KGGGGGGGGGGGGK.',
      'KKsssGGGGGGGGGK.',
      'KssssGGkkkkGGGK.',
      'KKsssGGkkkkGrGK.',
      '.KGGGGGkkkkrrrK.',
      'KKsssGGkkkkGrGK.',
      'KssssGGGGGGGGGK.',
      'KKsssGGgggGGGGK.',
      '.KGGGGGGGGGssKK.',
      '.KKKKKKKKKKKKK..'] },
    esp: { p: { K, b: '#111418', m: '#22E3A0', c: '#2E3440', s: '#AAB2BE', B: '#3C7DD8', g: '#9CC2F0', y: '#E7C259' }, m: [
      '.KKKKKKKKK......',
      '.KbbbbbbbK......',
      '.KbmmbmbbK.KKKK.',
      '.KbmbbmmbK.KBBK.',
      '.KbmmbmbbK.KgBK.',
      '.KbbbbbbbK.KBgK.',
      '.KKKKKKKKK.KgBK.',
      '..KyKyKyK..KKKK.',
      'KKKKKKKKKKKKKKKK',
      'KcccsssssscccccK',
      'KcccssssssccyycK',
      'KcccsssssscccccK',
      'KKKKKKKKKKKKKKKK'] },
    crack: { p: { K, A: '#D18A55', a: '#A8653A', r: '#E8433A' }, m: [
      '...KKKKKKK......',
      '..KAAAAAAAKK....',
      '.KAAAArAAAAAK...',
      '.KAAAAArAAAAAK..',
      'KAAAAAArrAAAAK..',
      'KAAAAAAArAAAAAK.',
      'KAAAAAArrAAAAaK.',
      '.KAAAAArAAAAaaK.',
      '.KAAAAAArAAaaK..',
      '..KAAAAArAaaK...',
      '...KKAAAaaaK....',
      '.....KKKKKK.....'] },
    cube: { p: { K, t: '#F3C97A', l: '#E07A3E', r: '#A8482A' }, m: [
      '.......KK.......',
      '.....KKttKK.....',
      '...KKttttttKK...',
      '.KKttttttttttKK.',
      '.KllKKttttKKrrK.',
      '.KllllKKKKrrrrK.',
      '.KllllllKrrrrrK.',
      '.KllllllKrrrrrK.',
      '.KllllllKrrrrrK.',
      '.KllllllKrrrrrK.',
      '..KKllllKrrrKK..',
      '....KKllKrKK....',
      '......KKKK......'] },
    passport: { p: { K, W: '#FBF4E4', k: '#8C7A64', s: '#C4532E' }, m: [
      '.KKKKKKKKKK...',
      '.KWWWWWWWWKK..',
      '.KWkkkkWWWWKK.',
      '.KWWWWWWWWWWK.',
      '.KWkkkkkkkWWK.',
      '.KWWWWWWWWWWK.',
      '.KWkkkkkWWWWK.',
      '.KWWWWWWWWWWK.',
      '.KWWWWWsssWWK.',
      '.KWWWWsWWWsWK.',
      '.KWWWWsWWWsWK.',
      '.KWWWWWsssWWK.',
      '.KKKKKKKKKKKK.'] },
    db: { p: { K, d: '#B9CDB4', m: '#5F7A5B', M: '#8FA58A', g: '#22E3A0' }, m: [
      '....KKKKKKKK....',
      '..KKddddddddKK..',
      '.KddddddddddddK.',
      '.KKddddddddddKK.',
      '.KMKKKKKKKKKKMK.',
      '.KMmmmmmmmmgmMK.',
      '.KKMmmmmmmmmMKK.',
      '.KMKKKKKKKKKKMK.',
      '.KMmmmmmmmmgmMK.',
      '.KKMmmmmmmmmMKK.',
      '.KMKKKKKKKKKKMK.',
      '.KMmmmmmmmmgmMK.',
      '..KKMmmmmmmMKK..',
      '....KKKKKKKK....'] },
    shard: { p: { K, o: '#D8814B', O: '#F3B07A', a: '#A85A30', d: '#6E3418' }, m: [
      '.....KKKKKK.....',
      '.....KOooaK.....',
      '......KoaK......',
      '....KKOoooKK....',
      '...KOOoooK......',
      '..KOOooooKK.....',
      '..KOoooodoK.....',
      '..KOooooodK.....',
      '..KOoooodK......',
      '...KOooodaKK....',
      '...KOoooooaaK...',
      '....KKoooaKK....',
      '......KKKK..KK..',
      '...........KOaK.',
      '..........KOaaK.',
      '...........KKK..'] },
    hourglass: { p: { K, w: '#8A5A35', W: '#C98A55', g: '#F6ECD6', s: '#F2C25A' }, m: [
      'KKKKKKKKKKKK',
      'KWWWWWWWWWWK',
      '.KwwwwwwwwK.',
      '.KggggggggK.',
      '.KgssssssgK.',
      '..KgssssgK..',
      '...KgssgK...',
      '....KssK....',
      '...KgssgK...',
      '..KggssggK..',
      '.KgggssgggK.',
      '.KggssssggK.',
      '.KgssssssgK.',
      '.KwwwwwwwwK.',
      'KWWWWWWWWWWK',
      'KKKKKKKKKKKK'] },
    oak: { p: { K, s: '#9AA3AE', d: '#4A515C', b: '#2E333B', L: '#0E1520', l: '#7FB3E6', c: '#22E3A0', m: '#C7CCD4' }, m: [
      '.KKKKKKKKKKKKKK.',
      'KssssssssssssssK',
      'KdLLddLLLLddLLdK',
      'KdLlddLlcLddLldK',
      'KdddddLLLLdddddK',
      'KbbbbbbbbbbbbbbK',
      '.KKKKKKKKKKKKKK.',
      '.......mm.......',
      '......m..m......',
      '.....m....m.....',
      '....m......m....'] },
    button: { p: { K, R: '#FF9C7E', r: '#E0533F', d: '#A8382A', g: '#5A5A66', k: '#3A3A46', y: '#F2C230', w: '#22E3A0', v: '#3C7DD8' }, m: [
      '.....KKKKKK.....',
      '...KKRRrrrrKK...',
      '..KRRrrrrrrrrK..',
      '..KRrrrrrrrrdK..',
      '..KdrrrrrrrddK..',
      '..KKddddddddKK..',
      '.KyKKKKKKKKKKyK.',
      'KggggggggggggggK',
      'KkkkkkkkkkkkkkkK',
      'KkkkkkkkkkkkkkkK',
      'KKKKKKKKKKKKKKKK',
      '.....w....v.....'] },
    storebox: { p: { K, L: '#C9DCC4', b: '#8FA58A', s: '#6F8A69', d: '#1F2328', B: '#C7CCD4', h: '#7D8592', w: '#F6ECD6', g: '#22E3A0' }, m: [
      '..KKKKKKKKKKKK..',
      '.KLLLLLLLLLLLLK.',
      'KKKKKKKKKKKKKKKK',
      'KbbbbbbbbbbbbbbK',
      'KbbKKKbbbbKKKbbK',
      'KbKdBdKbbKdBdKbK',
      'KbKBhBKbbKBhBKbK',
      'KbKdBdKbbKdBdKbK',
      'KbbKKKbbbbKKKbbK',
      'KbbbbbbbbbbbbbbK',
      'KbbbwwwwwwwwbgbK',
      'KssssssssssssssK',
      'KKKKKKKKKKKKKKKK',
      '.KK..........KK.'] },
    boxbig: { p: { K, L: '#E3EEDF', l: '#C9DCC4', k: '#4E6A4A', b: '#8FA58A', H: '#B5C9AF', s: '#6F8A69', d: '#14171B', w: '#F6ECD6', g: '#22E3A0', a: '#FFB547', f: '#5A5A66' }, m: [
      '...KKKKKKKKKKKKKKKKKKKKKKKK...',
      '..KLLLLLLLLKkkkkkkKLLLLLLLLK..',
      '.KllllllllllllllllllllllllllK.',
      'KKKKKKKKKKKKKKKKKKKKKKKKKKKKKK',
      'KHHHHHHHHHHHHHHHHHHHHHHHHHHHHK',
      'KbbbbbbbbbbbbbbbbbbbbbbbbbbssK',
      'KbbbbKKKKKKKbbbbbKKKKKKKbbbssK',
      'KbbbKdddddddKbbbKdddddddKbbssK',
      'KbbbKdddddddKbbbKdddddddKbbssK',
      'KbbbKdddddddKbbbKdddddddKbbssK',
      'KbbbKdddddddKbbbKdddddddKbbssK',
      'KbbbKdddddddKbbbKdddddddKbbssK',
      'KbbbKdddddddKbbbKdddddddKbbssK',
      'KbbbKdddddddKbbbKdddddddKbbssK',
      'KbbbbKKKKKKKbbbbbKKKKKKKbbbssK',
      'KbbbbbbbbbbbbbbbbbbbbbbbbbbssK',
      'KbbbKwwwwwwwKbbbbbggbaabbbbssK',
      'KbbbKKKKKKKKKbbbbbbbbbbbbbbssK',
      'KssssssssssssssssssssssssssssK',
      'KKKKKKKKKKKKKKKKKKKKKKKKKKKKKK',
      '.KffK....................KffK.',
      '.KKKK....................KKKK.',
      '..............................'] },
    fana: { p: { B: '#D9DEE5', b: '#9AA3AE', h: '#FFB547' }, m: [
      '...B...',
      '...B...',
      '...b...',
      'BBbhbBB',
      '...b...',
      '...B...',
      '...B...'] },
    fanb: { p: { B: '#D9DEE5', b: '#9AA3AE', h: '#FFB547' }, m: [
      'B.....B',
      '.B...B.',
      '..b.b..',
      '...h...',
      '..b.b..',
      '.B...B.',
      'B.....B'] },
    ext: { p: { K }, m: [
      '.KKKKK',
      '...KKK',
      '..KKKK',
      '.KKK.K',
      'KKK...',
      'KK....'] },
    watch: { p: { K, w: '#F6ECD6', r: '#E0533F' }, m: [
      '.....KKK.....',
      '......K......',
      '..........KK.',
      '....KKKKK....',
      '..KKwwKwwKK..',
      '.KKwwwKwwwKK.',
      '.KwwwwKwwwwK.',
      'KKwwwwKwwwwKK',
      'KwwwwwKwwwwwK',
      'KwwwwwKrwwwwK',
      'KKwwwwwwrwwKK',
      '.KwwwwwwwwwK.',
      '.KKwwwwwwwKK.',
      '..KKwwwwwKK..',
      '....KKKKK....'] },
    vessel: { p: { K, o: '#D8814B', O: '#F3B07A', a: '#A85A30', m: '#22E3A0' }, m: [
      '...KKKK....mmm',
      '...KoOK.....m.',
      '...KoOK.....m.',
      '..KooOaK....m.',
      '.KoOooaaK...m.',
      'KoOoooooaK..m.',
      'KoOoooooaK..m.',
      'KoOoooooaK..m.',
      'KoOoooooaK..m.',
      '.KoOoooaK...m.',
      '.KoOoooaK...m.',
      '..KoooaK....m.',
      '..KKKKKK....m.',
      '...........mmm'] },
    tests: { p: { K, g: '#9AA3AE', G: '#D9DEE5', w: '#FBF4E4', m: '#1FA66E', k: '#8C7A64' }, m: [
      '....KKKK...',
      '.KKKGggKKK.',
      'KwwKKKKKKwK',
      'KwwwwwwwwwK',
      'KwmwwkkkkwK',
      'KmwwwwwwwwK',
      'KwwwwwwwwwK',
      'KwmwwkkkkwK',
      'KmwwwwwwwwK',
      'KwwwwwwwwwK',
      'KwmwwkkkwwK',
      'KmwwwwwwwwK',
      'KwwwwwwwwwK',
      'KKKKKKKKKKK'] }
  };
  /* ICONS:END */
  function pixSVG(name, scale) {
    const ic = ICONS[name];
    if (!ic) return '';
    const rows = ic.m, h = rows.length, w = Math.max(...rows.map(r => r.length));
    const runs = {};                       // one path per colour, one "M x y h w v1 h-w z" per run
    rows.forEach((row, y) => {
      let x = 0;
      while (x < row.length) {
        const ch = row[x];
        if (ch === '.') { x++; continue; }
        let x2 = x;
        while (x2 < row.length && row[x2] === ch) x2++;
        runs[ch] = (runs[ch] || '') + `M${x} ${y}h${x2 - x}v1h-${x2 - x}z`;
        x = x2;
      }
    });
    const paths = Object.keys(runs).map(ch => `<path fill="${ic.p[ch] || '#f0f'}" d="${runs[ch]}"/>`).join('');
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}" width="${w * scale}" height="${h * scale}" shape-rendering="crispEdges" aria-hidden="true" focusable="false">${paths}</svg>`;
  }
  $$('.ico[data-ico]').forEach(el => { if (!el.firstElementChild) el.innerHTML = pixSVG(el.dataset.ico, +el.dataset.s || 2); });

  /* ------------------------------------------------------------------
     strata textures (seamless tiles, 4 css px per pixel)
     ------------------------------------------------------------------ */
  const root = document.documentElement.style;
  function tile(size, base, seed, fn) {
    const r = new Raster(size, size);
    r.rect(0, 0, size, size, base);
    fn(r, rng(seed), size);
    return r.flush().toDataURL();
  }
  function noise(r, rand, n, cols) { for (let i = 0; i < n; i++) r.pw(rand() * r.w, rand() * r.h, cols[(rand() * cols.length) | 0]); }
  function blob(r, cx, cy, rx, ry, c, wrap = true) {
    for (let dy = -ry; dy <= ry; dy++) {
      const t = dy / (ry + 0.5), dx = Math.round(rx * Math.sqrt(Math.max(0, 1 - t * t)));
      for (let x = cx - dx; x <= cx + dx; x++) wrap ? r.pw(x, cy + dy, c) : r.p(x, cy + dy, c);
    }
  }
  function pebble(r, rand, cx, cy, rx, ry, body, hi, lo) {
    blob(r, cx, cy, rx + 1, ry + 1, lo);
    blob(r, cx, cy, rx, ry, body);
    r.pw(cx - rx + 1, cy - ry + 1, hi); if (rx > 1) r.pw(cx - rx + 2, cy - ry + 1, hi);
  }
  function walk(r, rand, x, y, len, cols, dir = 1, wob = 0.55) {
    let ang = (Math.PI / 2) * dir + (rand() - 0.5) * 0.6;
    for (let i = 0; i < len; i++) {
      r.pw(x, y, cols[i < len * 0.2 ? 0 : (i > len * 0.8 && cols[2] ? 2 : 1)] || cols[0]);
      ang += (rand() - 0.5) * wob;
      x += Math.cos(ang); y += Math.sin(ang);
    }
  }
  const stamp = (r, x, y, rows, pal) => rows.forEach((row, j) => [...row].forEach((ch, k) => { if (ch !== '.') r.pw(x + k, y + j, pal[ch]); }));

  guard('textures', () => {
    const TEX = {
      topsoil: tile(96, '#3E2619', 101, (r, rand, s) => {
        noise(r, rand, s * s * 0.34, ['#4A2E1F', '#33200F', '#452A1B', '#2E1C10']);
        for (let i = 0; i < 9; i++) walk(r, rand, rand() * s, rand() * s, 14 + rand() * 26, ['#6B4A2E', '#5C3E26', '#7E5A3A'], rand() < 0.5 ? 1 : 0.3);
        for (let i = 0; i < 12; i++) pebble(r, rand, (rand() * s) | 0, (rand() * s) | 0, 1 + ((rand() * 2) | 0), 1, '#6A5444', '#94795F', '#25170E');
        noise(r, rand, s * s * 0.01, ['#A07C55', '#8C6A48']);
      }),
      sand: tile(96, '#E2CB98', 202, (r, rand, s) => {
        noise(r, rand, s * s * 0.26, ['#D5BC84', '#ECD9AD', '#DCC38E']);
        noise(r, rand, s * s * 0.05, ['#C9A86F', '#F6E7C6', '#BF9A60']);
        for (let i = 0; i < 6; i++) { const y = rand() * s, x = rand() * s, l = 10 + rand() * 18; for (let k = 0; k < l; k++) if ((k & 1) === 0) r.pw(x + k, y + k * 0.35, '#CDB079'); }
        for (let i = 0; i < 9; i++) pebble(r, rand, (rand() * s) | 0, (rand() * s) | 0, 1 + ((rand() * 2) | 0), 1, '#BFA27A', '#F2E4C4', '#9C7E52');
        for (let i = 0; i < 3; i++) stamp(r, (rand() * s) | 0, (rand() * s) | 0, ['..KK.', '.KwwK', 'KwwwK', '.KKK.'], { K: '#A88A5C', w: '#FAF3E2' });
      }),
      clay: tile(96, '#B4532F', 303, (r, rand, s) => {
        noise(r, rand, s * s * 0.3, ['#A5492A', '#C2613A', '#AC4E2C']);
        for (let i = 0; i < 10; i++) { const cx = (rand() * s) | 0, cy = (rand() * s) | 0, rx = 6 + ((rand() * 12) | 0); blob(r, cx, cy, rx, 0, rand() < 0.5 ? '#9A3F22' : '#CF7347'); }
        noise(r, rand, s * s * 0.012, ['#E6C7A2', '#F0D6B8']);
        for (let i = 0; i < 6; i++) pebble(r, rand, (rand() * s) | 0, (rand() * s) | 0, 1, 1, '#7E3A20', '#B06A48', '#5E2814');
        for (let i = 0; i < 2; i++) stamp(r, (rand() * s) | 0, (rand() * s) | 0, ['.KKKK..', 'KooooK.', 'KoOoooK', '.KooooK', '..KKKK.'], { K: '#5E2814', O: '#F3B07A', o: '#D8814B' }); // pottery shards
      }),
      peat: tile(96, '#322A1B', 707, (r, rand, s) => {
        noise(r, rand, s * s * 0.32, ['#3A3020', '#2A2316', '#362D1D', '#2C2417']);
        // compressed plant fibres: long, mostly level streaks
        for (let i = 0; i < 18; i++) walk(r, rand, rand() * s, rand() * s, 10 + rand() * 22, ['#4A3E26', '#57492D', '#655434'], rand() < 0.5 ? 0.06 : -0.06, 0.3);
        // bits of old wood
        for (let i = 0; i < 4; i++) {
          const x = (rand() * s) | 0, y = (rand() * s) | 0, l = 6 + ((rand() * 8) | 0);
          for (let k = 0; k < l; k++) { r.pw(x + k, y, '#5A3A22'); r.pw(x + k, y + 1, '#3E2616'); }
          r.pw(x, y, '#7A5232'); r.pw(x + 1, y, '#7A5232');
        }
        noise(r, rand, s * s * 0.006, ['#8A7A50', '#A08C5A']);   // seeds and rootlets
      }),
      lime: tile(96, '#CEC4AD', 404, (r, rand, s) => {
        noise(r, rand, s * s * 0.26, ['#C2B79E', '#DAD2BF', '#C8BEA5']);
        for (let b = 0; b < 4; b++) { const y0 = b * 24 + 6 + ((rand() * 6) | 0); for (let x = 0; x < s; x++) if (bayer(x, y0) < 0.7) r.pw(x, y0 + Math.round(Math.sin(x * 0.12 + b) * 1.2), '#B5A98F'); }
        for (let i = 0; i < 6; i++) walk(r, rand, rand() * s, rand() * s, 8 + rand() * 14, ['#9D927B', '#A79C84'], rand() < 0.5 ? 1 : 0.15, 0.9);
        for (let i = 0; i < 3; i++) stamp(r, (rand() * s) | 0, (rand() * s) | 0, ['.KKKK.', 'KaaaaK', 'KaKKaK', 'KaKaKK', 'KaaKa.', '.KKK..'], { K: '#8E8068', a: '#E2DACA' }); // ammonites
        noise(r, rand, s * s * 0.006, ['#F1ECE0']);
      }),
      fossil: tile(96, '#3B302B', 505, (r, rand, s) => {
        noise(r, rand, s * s * 0.3, ['#463A33', '#2F2622', '#40342E']);
        for (let i = 0; i < 7; i++) { // bone fragments
          const x = (rand() * s) | 0, y = (rand() * s) | 0, l = 5 + ((rand() * 7) | 0), up = rand() < 0.5;
          for (let k = 0; k < l; k++) { const yy = y + (up ? -Math.round(k * 0.4) : Math.round(k * 0.3)); r.pw(x + k, yy, '#D8CCB2'); r.pw(x + k, yy + 1, '#A89A80'); }
          r.pw(x - 1, y, '#D8CCB2'); r.pw(x - 1, y - 1, '#EFE6D2'); r.pw(x - 1, y + 1, '#A89A80');
        }
        for (let i = 0; i < 4; i++) stamp(r, (rand() * s) | 0, (rand() * s) | 0, ['.KKK.', 'KsKsK', 'KssKK', '.KKs.'], { K: '#6E6157', s: '#57493F' });
        noise(r, rand, s * s * 0.003, ['#E39B3A', '#F2B85A']);
      }),
      bedrock: tile(64, '#261D19', 606, (r, rand, s) => {
        noise(r, rand, s * s * 0.3, ['#2E241F', '#1F1714', '#2A201B']);
        for (let i = 0; i < 6; i++) pebble(r, rand, (rand() * s) | 0, (rand() * s) | 0, 2, 1, '#3A2E28', '#4E4038', '#140F0D');
      })
    };
    Object.entries(TEX).forEach(([k, v]) => root.setProperty('--tex-' + k, `url(${v})`));

    // grass roots hanging into the top of the topsoil
    (() => {
      const r = new Raster(128, 28), rand = rng(77);
      for (let i = 0; i < 26; i++) {
        let x = rand() * 128, y = 0;
        const len = 6 + rand() * 22, drift = (rand() - 0.5) * 0.7;
        for (let k = 0; k < len; k++) {
          const col = k > len - 3 ? '#B08A5E' : (k < 4 ? '#5E4A2A' : (rand() < 0.5 ? '#7A5236' : '#8C6542'));
          r.pw(x, y, col);
          if (k < 3 && rand() < 0.6) r.pw(x + 1, y, '#4E3C22');
          y += 1; x += drift + (rand() - 0.5) * 0.9;
        }
      }
      root.setProperty('--roots', `url(${r.flush().toDataURL()})`);
    })();

    // jagged contact edge per stratum (a mask drawn at final size: 4-px blocks)
    $$('.stratum').forEach((sec, i) => {
      if (sec.classList.contains('st-topsoil')) return;
      const cv = document.createElement('canvas'); cv.width = 384; cv.height = 24;
      const g = cv.getContext('2d'); g.fillStyle = '#000';
      const rand = rng(900 + i * 37);
      const n = 96; let h = 3; const hs = [];
      for (let x = 0; x < n; x++) { h += Math.round((rand() - 0.5) * 2.4); h = Math.max(1, Math.min(6, h)); hs.push(h); }
      for (let k = 0; k < 4; k++) hs[n - 1 - k] = Math.round(hs[n - 1 - k] + (hs[0] - hs[n - 1 - k]) * ((4 - k) / 5)); // seamless repeat
      hs.forEach((hh, x) => g.fillRect(x * 4, 24 - hh * 4, 4, hh * 4));
      sec.style.setProperty('--edge', `url(${cv.toDataURL()})`);
    });
  });

  /* ------------------------------------------------------------------
     HERO — golden-hour steppe, dig site, scanner (all drawn here)
     ------------------------------------------------------------------ */
  const hero = $('#top'), hcv = $('#heroCanvas'), hctx = hcv && hcv.getContext('2d');
  const mascots = $('#heroMascots'), statusEl = $('#scanStatus'), statusTxt = $('#scanText'), statusOk = $('#scanOk'), copyEl = $('.hero-copy');
  let S = null;

  const SKY = ['#4A2A40', '#66314A', '#8C3C4E', '#B44E45', '#D9683C', '#EF8A46', '#F7B766'];
  const SKY_W = [1.55, 1.3, 1.12, 1, 0.9, 0.8, 0.66];
  const PLAIN = ['#EDB377', '#D69A62', '#BF8655', '#A77649', '#957044', '#86663D', '#785B37', '#6C5233'];

  function drawBuilding(r, cx, by, s, c1, c2, rim) {
    const S_ = v => Math.max(1, Math.round(v * s));
    r.rect(cx - S_(17), by - S_(2), S_(34), S_(2) + 1, c1);                     // platform
    r.rect(cx - S_(14), by - S_(10), S_(28), S_(9), c1);                        // hall
    const dx = cx + S_(6), dy = by - S_(12);
    r.rect(dx - S_(7), dy, S_(14), S_(3), c1);                                  // drum
    r.ell(dx, dy, S_(7), S_(7), c1, -1);                                        // big dome
    r.rect(dx, dy - S_(7) - S_(3), 1, S_(3), c1);                               // finial
    for (let k = -2; k <= 2; k++) r.p(dx + k * S_(2), dy - Math.round(S_(7) * Math.sqrt(1 - Math.pow(k * S_(2) / (S_(7) + .5), 2))), rim);
    const sx = cx - S_(10), sy = by - S_(10);
    r.ell(sx, sy, S_(4), S_(4), c1, -1); r.rect(sx, sy - S_(4) - 2, 1, 2, c1);  // small dome
    const pL = cx - S_(7), pR = cx + S_(4), pT = by - S_(19);
    r.rect(pL, pT, pR - pL, by - pT, c1);                                        // portal
    r.rect(pL - 1, pT - S_(3), 2, by - pT + S_(3), c1);                          // towers
    r.rect(pR - 1, pT - S_(3), 2, by - pT + S_(3), c1);
    r.p(pL - 1, pT - S_(3) - 1, c1); r.p(pR, pT - S_(3) - 1, c1);
    const nL = pL + S_(3), nR = pR - S_(3), nT = pT + S_(5);
    r.rect(nL, nT, nR - nL, by - nT - S_(2), c2);                                // niche
    for (let i = 1; i <= S_(2); i++) r.hl(nL + i, nR - 1 - i, nT - i, c2);
    r.hl(pL - 1, pR, pT - S_(3) - 1, rim); r.hl(pL, pR - 1, pT, rim);
  }

  function makeCloud(w, h, seed, pal) {
    // a few distinct domes on a flat slab: reads as cumulus, not as a streak
    const rand = rng(seed), r = new Raster(w, h), base = h - 1;
    const n = 3 + (w > 70 ? 1 : 0) + (w > 105 ? 1 : 0);
    const slab = Math.max(2, Math.round(h * 0.28));
    r.rect(1, base - slab + 1, w - 2, slab, pal.body); r.rect(0, base - slab + 2, w, slab - 1, pal.body);
    for (let i = 0; i < n; i++) {
      const u = (i + 0.5) / n, env = Math.sin(Math.PI * (0.12 + 0.76 * u));
      const rad = Math.max(2, (h - 1) * env * (0.7 + rand() * 0.3));
      const cx = Math.round(u * (w - 1) + (rand() - 0.5) * (w / n) * 0.3);
      const rx = rad * (1.05 + rand() * 0.35);
      for (let dy = 0; dy <= rad; dy++) {
        const dx = Math.round(rx * Math.sqrt(Math.max(0, 1 - (dy / (rad + 0.35)) ** 2)));
        r.hl(Math.max(0, cx - dx), Math.min(w - 1, cx + dx), base - dy, pal.body);
      }
    }
    // sun below the horizon: glowing undersides and rims, cooler crowns
    for (let x = 0; x < w; x++) {
      let top = -1;
      for (let y = 0; y < h; y++) if (r.has(x, y)) { top = y; break; }
      if (top < 0) continue;
      const col = base - top;
      if (col >= 3) { r.p(x, top, pal.top); if (bayer(x, top + 1) < 0.35) r.p(x, top + 1, pal.top); }
      r.p(x, base, pal.rim);
      if (col >= 2) r.p(x, base - 1, bayer(x, 1) < 0.5 ? pal.rim : pal.lit);
      if (col >= 4) r.p(x, base - 2, pal.lit);
      if (col >= 6 && bayer(x, 3) < 0.4) r.p(x, base - 3, pal.lit);
    }
    for (let y = 0; y < base - 1; y++) {   // rim light on the right-hand flank of every dome
      for (let x = w - 1; x > 0; x--) if (r.has(x, y)) { if (!r.has(x + 1, y)) r.p(x, y, pal.lit); break; }
    }
    return r.flush();
  }

  const stampRows = (r, x, y, rows, pal) => rows.forEach((row, j) => [...row].forEach((ch, k) => { if (ch !== '.') r.p(x + k, y + j, pal[ch]); }));
  function drawScanner(r, x0, gy) {
    // wooden crate
    const cw = 52, ch = 9, cy = gy - ch;
    r.box(x0, cy, cw, ch, '#8F5D36');
    r.hl(x0 + 1, x0 + cw - 2, cy + 1, '#C98A55');
    r.hl(x0 + 1, x0 + cw - 2, cy + 4, '#5E3A20');
    r.hl(x0 + 1, x0 + cw - 2, cy + 5, '#A86E40');
    r.rect(x0 + 1, cy + 1, 3, ch - 2, '#74482A'); r.rect(x0 + cw - 4, cy + 1, 3, ch - 2, '#74482A');
    [[2, 2], [2, 6], [cw - 3, 2], [cw - 3, 6]].forEach(([a, b]) => r.p(x0 + a, cy + b, '#2A1A12'));
    // box body
    const bw = 42, bx = x0 + 5, by = cy;           // by: crate top
    const top = by - 42, bot = by - 3;
    r.box(bx, top, bw, bot - top + 1, '#F7F2E8');
    r.rect(bx + bw - 4, top + 1, 3, bot - top - 1, '#DCD5C8');
    r.hl(bx + 1, bx + bw - 2, bot - 1, '#DCD5C8');
    r.hl(bx + 1, bx + bw - 2, top + 1, '#FFFFFF');
    const oL = bx + 4, oR = bx + bw - 5, oT = top + 4, oB = bot - 4;
    r.rect(oL - 1, oT - 1, oR - oL + 2, oB - oT + 2, '#8E877B');
    r.rect(oL, oT, oR - oL, oB - oT, '#CDB28A');                // back wall (cardboard)
    r.rect(oL, oT, 2, oB - oT, '#B99C74');                      // side wall shade
    r.rect(oL, oB - 7, oR - oL, 7, '#B09170');                  // floor
    r.hl(oL, oR - 1, oB - 7, '#9C7E5E');
    // the two blue labels inside the case
    r.box(oL + 2, oT + 1, 8, 5, '#2F63B6', '#1C3F78');
    [[1, 1], [1, 2], [1, 3], [2, 1], [3, 2], [3, 3], [5, 1], [5, 2], [5, 3]].forEach(([a, b]) => r.p(oL + 2 + a, oT + 1 + b, '#FFFFFF'));
    r.box(oR - 16, oT + 1, 15, 5, '#2F63B6', '#1C3F78');
    for (let k = 0; k < 11; k++) if (k % 3 !== 2) r.p(oR - 14 + k, oT + 3, '#FFFFFF');
    r.p(oR - 14, oT + 2, '#FFFFFF'); r.p(oR - 6, oT + 2, '#FFFFFF');
    // the OAK-D Lite depth camera on a mount under the roof: a grey bar, two stereo lenses and the colour lens between them
    const camX = Math.round((oL + oR) / 2);
    r.rect(camX, oT, 1, 7, '#1F1F26');
    stampRows(r, camX - 7, oT + 7, ['.KKKKKKKKKKKKK.', 'KsssssssssssssK', 'KdLLddLLLddLLdK', 'KdLlddLwLddLldK', 'KbbbbbbbbbbbbbK', '.KKKKKKKKKKKKK.'],
      { K: '#2A1A12', s: '#9AA3AE', d: '#4A515C', L: '#0E1520', l: '#7FB3E6', w: '#CFE2F7', b: '#2E333B' });
    // turntable
    const tx = camX, ty = oB - 4;
    r.rect(tx - 4, ty + 1, 9, 3, '#3A3A42');
    r.ell(tx, ty, 11, 2, '#2C2C33');
    r.hl(tx - 9, tx + 9, ty - 2, '#4A4A55');
    // roof slab
    r.box(bx - 3, top - 4, bw + 6, 5, '#F7F2E8');
    r.hl(bx - 2, bx + bw + 1, top - 3, '#FFF1CF');
    r.hl(bx - 2, bx + bw + 1, top - 1, '#CFC7B9');
    // upper box
    r.box(bx + 6, top - 10, bw - 12, 7, '#F7F2E8');
    r.rect(bx + bw - 10, top - 9, 3, 5, '#DCD5C8');
    // solar panel (yellow frame)
    const sx = bx + 3, sw = bw - 6, sy = top - 16;
    r.box(sx, sy, sw, 6, '#F2C230');
    r.rect(sx + 2, sy + 1, sw - 4, 4, '#24345A');
    for (let k = sx + 5; k < sx + sw - 2; k += 4) r.rect(k, sy + 1, 1, 4, '#3E5487');
    r.hl(sx + 2, sx + sw - 3, sy + 3, '#3E5487');
    for (let k = 0; k < 4; k++) { r.p(sx + 12 + k, sy + 4 - k, '#E58A5E'); r.p(sx + 13 + k, sy + 4 - k, '#F6B26E'); }
    r.hl(sx + 1, sx + sw - 2, sy, '#FFE79A');
    r.rect(sx + 3, sy + 6, 2, 3, '#2A1A12'); r.rect(sx + sw - 5, sy + 6, 2, 3, '#2A1A12');
    // orange feet
    r.box(bx - 1, bot - 3, 8, 6, '#F07A3A'); r.rect(bx + 5, bot - 2, 1, 4, '#C4532E'); r.p(bx, bot - 2, '#FFAA6B');
    r.box(bx + bw - 7, bot - 3, 8, 6, '#F07A3A'); r.rect(bx + bw - 1, bot - 2, 1, 4, '#C4532E'); r.p(bx + bw - 6, bot - 2, '#FFAA6B');
    // power cable running off the crate
    r.line(bx - 2, by - 8, x0 - 2, gy - 3, '#1F1F26');
    return { oL, oR, oT, oB, camX, tx, ty, ledY: bot - 1, ledX: camX - 5, top: sy, left: x0, right: x0 + cw, gy };
  }

  // a clay jug on the turntable: 6 rotation frames
  const JUG = [[2, 5], [3, 4], [2, 5], [1, 6], [0, 7], [0, 7], [0, 7], [1, 6], [2, 5]];
  function drawJug(ctx, ax, ay, f, crackHot) {
    const px = (x, y, c) => { ctx.fillStyle = c; ctx.fillRect(ax + x, ay + y, 1, 1); };
    JUG.forEach(([a, b], y) => { for (let x = a; x <= b; x++) px(x, y, x >= b - 1 && y > 2 ? '#8E4626' : '#C0693A'); });
    const hc = [1, 2, 3, 4, 5, 2][f];
    for (let y = 3; y < 8; y++) if (hc >= JUG[y][0] && hc <= JUG[y][1] - 2) px(hc, y, '#F0A06A');
    px(2, 0, '#E59A62'); px(3, 0, '#E59A62');
    const cc = [5, 4, 3, 2, 1, 6][f];
    const crack = crackHot ? '#22E3A0' : '#5A2412';
    if (cc >= 1 && cc <= 6) { px(cc, 4, crack); px(cc + (cc < 6 ? 1 : -1), 5, crack); px(cc, 6, crack); }
    if (f === 0 || f === 1) { px(8, 3, '#A85530'); px(9, 4, '#A85530'); px(9, 5, '#A85530'); px(8, 6, '#A85530'); }
    if (f === 3 || f === 4) { px(-1, 3, '#A85530'); px(-2, 4, '#A85530'); px(-2, 5, '#A85530'); px(-1, 6, '#A85530'); }
    if (f === 5) { px(3, 3, '#7A3A1C'); px(4, 3, '#7A3A1C'); px(3, 5, '#7A3A1C'); px(4, 5, '#7A3A1C'); px(2, 4, '#7A3A1C'); px(5, 4, '#7A3A1C'); }
  }

  // the trench wall shows the very strata this page is made of
  const STRATA = [
    [0.07, '#A9B680', '#7C8C60'],   // turf
    [0.24, '#4A2E1F', '#3A2418'],   // topsoil
    [0.41, '#DEC48C', '#B99C66'],   // sand
    [0.57, '#C05C34', '#96452A'],   // clay
    [0.70, '#3E3422', '#2E2618'],   // peat
    [0.86, '#D6CDB6', '#ABA18A'],   // limestone
    [9, '#54453C', '#41352F']       // fossil layer
  ];
  function stratum(f, x, y, shade) {
    const j = (bayer(x, y) - 0.5) * 0.07 + Math.sin(x * 0.31 + f * 4) * 0.015;
    for (const s of STRATA) if (f + j < s[0]) return shade ? s[2] : s[1];
    return STRATA[STRATA.length - 1][shade ? 2 : 1];
  }

  function drawTrench(r, T) {
    const { xFL, xFR, yF, xNL, xNR, yN, dF, dN } = T;
    const lerp = (a, b, t) => a + (b - a) * t;
    const xl = y => lerp(xFL, xNL, (y - yF) / (yN - yF));
    const xr = y => lerp(xFR, xNR, (y - yF) / (yN - yF));
    // trampled earth around the cut
    for (let y = yF - 3; y <= yN + 2; y++) {
      const t = Math.max(0, Math.min(1, (y - yF) / (yN - yF)));
      const m = 3 + Math.round(t * 4);
      const L = Math.round(lerp(xFL, xNL, t)) - m, R = Math.round(lerp(xFR, xNR, t)) + m;
      for (let x = L; x <= R; x++) {
        const edge = y < yF - 1 || y > yN + 1 || x < L + 2 || x > R - 2;
        if (edge && bayer(x, y) > 0.5) continue;
        r.p(x, y, bayer(x * 3, y) < 0.2 ? '#B88152' : '#9C6A42');
      }
    }
    const yFw = yF + dF;                                   // foot of the far wall
    for (let y = yF; y <= yN; y++) {
      const L = Math.round(xl(y)), R = Math.round(xr(y));
      for (let x = L; x <= R; x++) {
        let col = null;
        const sL = (x - xFL) / (xNL - xFL);
        if (sL >= 0 && sL <= 1) {                            // left wall, in shade
          const top = lerp(yF, yN, sL), d = lerp(dF, dN, sL), f = (y - top) / d;
          if (f >= 0 && f < 1) col = stratum(f, x, y, true);
        }
        const sR = (x - xFR) / (xNR - xFR);
        if (!col && sR >= 0 && sR <= 1) {                    // right wall, lit
          const top = lerp(yF, yN, sR), d = lerp(dF, dN, sR), f = (y - top) / d;
          if (f >= 0 && f < 1) col = stratum(f, x, y, false);
        }
        if (!col && y < yFw) col = stratum((y - yF) / dF, x, y, false);   // far wall
        if (!col) {                                          // floor: excavation units
          const v = (y - yFw) / Math.max(1, yN - yFw);
          const fl = lerp(xFL, xNL, Math.min(1, (y - yF) / (yN - yF))) + lerp(dF, dN, v) * 0.32;
          const u = (x - fl) / Math.max(1, xr(y) - fl);
          const gu = u * 7, gv = v * 3;
          col = ((Math.floor(gu) + Math.floor(gv)) & 1) ? '#7C5B3D' : '#684A32';
          if (bayer(x * 2, y) < 0.1) col = '#8E6C4A';
          if (y - yFw < 2) col = (y - yFw === 0 || bayer(x, y) < 0.5) ? '#4A3020' : col;   // shadow under the far wall
        }
        r.p(x, y, col);
      }
    }
    // backlit far lip + dark side edge + near edge
    r.hl(xFL, xFR, yF - 1, '#FFD490');
    r.hl(xFL + 1, xFR, yF - 2, '#D7A86A');
    r.line(xFL, yF, xNL, yN, '#2E1C12');
    r.hl(Math.round(xNL), Math.round(xNR), yN + 1, '#C08A58');
    // measuring staff leaning on the far wall (red / white, like the ruler on the left)
    const mx = Math.round(lerp(xFL, xFR, 0.08)) + 4, mTop = yF - 6, mBot = yFw + 2;
    for (let y = mTop; y <= mBot; y++) {
      const red = (((y - mTop) >> 1) & 1) === 0;
      r.p(mx, y, red ? '#E0533F' : '#F6ECD6'); r.p(mx + 1, y, red ? '#A8382A' : '#CFC3A8');
    }
    r.p(mx, mTop - 1, '#2A1A12'); r.p(mx + 1, mTop - 1, '#2A1A12');
    // finds on the floor
    const at = (u, v) => { const y = Math.round(lerp(yFw + 2, yN - 1, v)); return [Math.round(lerp(xl(y) + 6, xr(y), u)), y]; };
    let [fx, fy] = at(0.22, 0.55);
    r.hl(fx, fx + 5, fy, '#EFE6D2'); r.hl(fx, fx + 5, fy + 1, '#B5A688');
    r.p(fx - 1, fy - 1, '#EFE6D2'); r.p(fx - 1, fy + 1, '#EFE6D2'); r.p(fx + 6, fy - 1, '#EFE6D2'); r.p(fx + 6, fy + 1, '#EFE6D2');
    [fx, fy] = at(0.5, 0.75);
    r.hl(fx, fx + 4, fy, '#D8814B'); r.hl(fx + 1, fx + 4, fy - 1, '#F3B07A'); r.hl(fx + 6, fx + 8, fy + 1, '#C26A3C'); r.p(fx + 7, fy, '#E8955E');
    [fx, fy] = at(0.36, 0.25);
    r.hl(fx, fx + 2, fy, '#D7DCE3'); r.p(fx + 1, fy - 1, '#D7DCE3'); r.hl(fx + 3, fx + 5, fy, '#8A5A35');   // trowel
    [fx, fy] = at(0.7, 0.4);
    r.rect(fx, fy - 6, 1, 6, '#6B4426'); r.rect(fx + 1, fy - 6, 2, 2, '#FF6A4A');                        // find flag
    // string grid laid out on the trench floor; survey pegs along both lips
    const STR = '#F6EBD2', PEG = '#5E3A22', TAPE = '#FF6A4A';
    const peg = (x, y, h) => { x = Math.round(x); y = Math.round(y); r.rect(x, y - h, 1, h + 1, PEG); r.p(x, y - h, TAPE); r.p(x + 1, y - h, TAPE); r.p(x + 1, y + 1, '#4A2E1A'); };
    const sF = (yN - yF - dF) / (yN - yF + dN - dF);                 // where the left wall meets the floor at the near edge
    const fNL = xFL + sF * (xNL - xFL);
    const nU = 5;
    for (let i = 1; i < nU; i++) {
      const u = i / nU, x0 = lerp(xFL, xFR, u), x1 = lerp(fNL, xNR, u);
      r.line(x0, yFw + 1, x1, yN, STR);
      peg(x0, yFw + 1, 2);
    }
    const yv = Math.round(lerp(yFw + 1, yN, 0.5)), xv = lerp(xFL, fNL, 0.5);
    r.line(xv, yv, xr(yv), yv, STR);
    peg(xv, yv, 3);
    for (let i = 0; i <= nU + 1; i++) { const u = i / (nU + 1); peg(lerp(xFL, xFR, u) + 2, yF - 1, 3); }
    for (let i = 0; i <= nU; i++) { const u = i / nU; peg(lerp(xNL, xNR, u), yN + 1, 5); }
    r.line(xNL, yN - 4, xNR, yN - 4, STR);
  }

  function drawHeap(r, H_) {
    const { x: hx, y: hy, w: hw, h: hh } = H_;
    const bumps = [[-0.48, 0.62], [-0.05, 1], [0.48, 0.72]];
    const tops = {};
    for (let x = hx - hw; x <= hx + hw; x++) {
      let top = 0;
      for (const [o, s] of bumps) { const dx = (x - (hx + o * hw)) / (hw * 0.6); top = Math.max(top, s * hh * Math.max(0, 1 - dx * dx)); }
      if (top < 0.5) continue;
      const yt = Math.round(hy - top); tops[x] = yt;
      for (let y = yt; y <= hy; y++) {
        let c = bayer(x, y) < 0.22 ? '#835234' : '#6A4128';
        if (y - yt < 2) c = '#9C6A42';
        if (y === yt) c = x < hx ? '#E3A468' : '#C98A55';
        if (y > hy - 2 && bayer(x, y) < 0.5) c = '#55331F';
        r.p(x, y, c);
      }
    }
    for (let i = 0; i < 9; i++) { const x = hx - hw + 4 + ((i * 37) % (hw * 2 - 8)), y = hy - 1 - ((i * 13) % Math.max(2, Math.round(hh * 0.5))); if (tops[x] !== undefined && y > tops[x] + 1) { r.p(x, y, '#B88A62'); r.p(x + 1, y, '#4E2E1C'); } }
    // shovel stuck in the top of the heap: on the middle bump, or further right if the handle
    // would poke out from behind the hero buttons (H_.avoid, in scene pixels); else it is left out
    const A = H_.avoid, clear = x => {
      const y = (tops[x] || hy - hh) + 1;
      return !A || x + 10 < A.l - 3 || x - 3 > A.r + 3 || y + 3 < A.t - 3 || y - 21 > A.b + 3;
    };
    const sx = [hx + 2, hx + Math.round(hw * 0.5), hx + Math.round(hw * 0.75)].find(clear);
    if (sx !== undefined) {
      const sy = (tops[sx] || hy - hh) + 1;
      r.line(sx - 1, sy - 1, sx + 6, sy - 18, '#2A1A12');
      r.line(sx, sy - 1, sx + 7, sy - 18, '#B07A48');
      r.p(sx + 1, sy - 4, '#E0A86A'); r.p(sx + 4, sy - 11, '#E0A86A');
      r.rect(sx + 4, sy - 21, 6, 3, '#2A1A12'); r.rect(sx + 5, sy - 20, 4, 1, '#D9A066');
      r.box(sx - 3, sy - 2, 7, 5, '#C7CDD5'); r.hl(sx - 2, sx + 2, sy - 1, '#EEF1F4'); r.p(sx + 2, sy + 1, '#8E96A2');
    }
    // sieve leaning against the heap
    const vx = hx - hw - 4, vy = hy;
    for (let k = 0; k < 9; k++) { const x0 = vx + Math.round(k * 0.35); r.p(x0, vy - k, '#2A1A12'); r.p(x0 + 11, vy - k, '#2A1A12'); for (let x = x0 + 1; x < x0 + 11; x++) r.p(x, vy - k, (k === 0 || k === 8) ? '#A86E40' : (((x + k) & 1) ? '#C9B79A' : '#5E4A3A')); }
    r.hl(vx + 3, vx + 14, vy - 9, '#2A1A12');
    // bucket
    const bx = hx + hw + 2, by = hy;
    r.box(bx, by - 7, 9, 8, '#E0533F'); r.rect(bx + 1, by - 6, 2, 6, '#FF8A6A'); r.hl(bx + 1, bx + 7, by - 6, '#FF9C7E');
    r.hl(bx - 1, bx + 9, by - 8, '#2A1A12');
    r.line(bx, by - 9, bx + 2, by - 12, '#2A1A12'); r.hl(bx + 3, bx + 5, by - 13, '#2A1A12'); r.line(bx + 6, by - 12, bx + 8, by - 9, '#2A1A12');
  }

  // the box around some elements, in scene pixels (relative to the hero)
  const sceneRect = (els, hb, PX) => {
    const bs = [...els].map(el => el.getBoundingClientRect()).filter(b => b.width && b.height);
    if (!bs.length) return null;
    return { l: (Math.min(...bs.map(b => b.left)) - hb.left) / PX, r: (Math.max(...bs.map(b => b.right)) - hb.left) / PX,
      t: (Math.min(...bs.map(b => b.top)) - hb.top) / PX, b: (Math.max(...bs.map(b => b.bottom)) - hb.top) / PX };
  };

  // the hero buttons' size depends on the pixel font; the scene keeps its shovel clear of them
  const ctaSig = () => [...copyEl.querySelectorAll('.hero-cta .btn')].map(b => b.offsetWidth + 'x' + b.offsetHeight).join();
  let laidCta = '';
  function layoutHero() {
    const cssW = hero.clientWidth, cssH = hero.clientHeight;
    if (!cssW || !cssH || !hctx) return;
    laidCta = ctaSig();
    // wide (>= 1024): copy on the left, the dig site on the right of the same first screen
    // tablet / phone: copy on top, the dig site in a band below it
    const wide = cssW >= 1024, phone = cssW < 641, tablet = !wide && !phone;
    const PX = cssW >= 1680 ? 5 : (cssW >= 1280 ? 4 : 3);
    const W = Math.ceil(cssW / PX), H = Math.ceil(cssH / PX);
    hcv.width = W; hcv.height = H;
    hcv.style.width = W * PX + 'px'; hcv.style.height = H * PX + 'px';

    const stageW = Math.min(cssW, 1880), stageL = Math.round((cssW - stageW) / 2);
    const groundCss = wide ? Math.round(cssH * 0.36) : (tablet ? 300 : 262);
    const ground = Math.round(groundCss / PX);
    const hY = H - ground;
    const cut = H - 5;
    const rand = rng(7);

    // ---- composition: the kit and the team stand on the far lip of the trench ----
    let C_;
    if (wide) {
      const mascW = Math.round(Math.max(200, Math.min(380, stageW * 0.2)));
      const mascLeftCss = stageL + stageW - (cssW >= 1280 ? 26 : 14) - mascW;
      const scanX = Math.round((mascLeftCss - 4) / PX) - 52;
      const hb = hero.getBoundingClientRect();
      const copyR = (copyEl.getBoundingClientRect().right - hb.left) / PX;
      const gapL = copyR + 3, gapR = scanX - 1, gap = gapR - gapL;
      const bs = Math.max(0.7, Math.min(1.6, gap / 40));      // the building grows to fill the middle
      const bldX = Math.round(gapL + Math.max(0, gap) / 2);
      const yF = hY + Math.round(ground * 0.3);
      C_ = { sunX: bldX + 2, sunR: Math.round(12 + 5 * bs), bldX, bs, scanX, gy: yF - 1, mascW, mascLeftCss,
        trench: { xFL: scanX - 14, xFR: W - 3, yF, xNL: scanX - 30, xNR: W + 12, yN: cut - 4, dF: 18, dN: 26 },
        heap: cssW >= 1280 ? { x: scanX - 60, y: cut - 2, w: 22, h: 15, avoid: sceneRect(copyEl.querySelectorAll('.hero-cta .btn'), hb, PX) } : null };
    } else if (tablet) {
      const mascW = Math.round(Math.min(260, cssW * 0.3));
      const mascLeftCss = cssW - Math.max(24, Math.round(cssW * 0.05)) - mascW;
      const scanX = Math.round(W * 0.12);
      const bldX = Math.round((scanX + 54 + mascLeftCss / PX) / 2);
      const yF = cut - 26;
      C_ = { sunX: bldX + 3, sunR: 14, bldX, bs: 0.8, scanX, gy: yF - 1, mascW, mascLeftCss,
        trench: { xFL: 6, xFR: W - 6, yF, xNL: -8, xNR: W + 8, yN: cut - 3, dF: 12, dN: 15 }, heap: null };
    } else {
      // phone: the scanner on the left, the team on the right (10 px clear of the crate, which ends at 162 px),
      // a few steps back from the trench lip, so their faces still show above a short phone's fold
      const mascW = Math.round(Math.min(200, cssW * 0.5, cssW - 178));
      const mascLeftCss = cssW - 6 - mascW;
      // the sunset and a small dome-and-portal fill the strip of open sky between the scanner's solar roof
      // (it ends 44 px right of the crate's left edge) and the first helmet, under the buttons
      const gapL = 2 + 44, gapR = Math.round((mascLeftCss + mascW * 0.12) / PX);
      const bldX = Math.round((gapL + gapR) / 2);
      const yF = cut - 22;
      C_ = { sunX: bldX + 2, sunR: 11, bldX, bs: 0.45, bby: hY - 1, scanX: 2, gy: yF - 1, mgy: yF - 14, mascW, mascLeftCss,
        trench: { xFL: 4, xFR: W - 4, yF, xNL: -8, xNR: W + 8, yN: cut - 2, dF: 10, dN: 13 }, heap: null };
    }

    // ---- sky: hard bands, dithered only on the seams ----
    const sky = new Raster(W, H);
    const tot = SKY_W.reduce((a, b) => a + b, 0);
    const bounds = []; let acc = 0;
    SKY_W.forEach(w => { acc += w; bounds.push(Math.round(hY * acc / tot)); });
    const L1 = SKY.map(c => mix(c, '#FFD98F', 0.3)), L2 = SKY.map(c => mix(c, '#FFE6A8', 0.55));
    const sun = { x: C_.sunX, y: hY - Math.round(C_.sunR * 0.45), r: C_.sunR };
    for (let y = 0; y < H; y++) {
      let bi = 0; while (bi < bounds.length - 1 && y >= bounds[bi]) bi++;
      for (let x = 0; x < W; x++) {
        let i = bi;
        const dist = bounds[bi] - y;
        if (bi < SKY.length - 1) {
          if (dist === 1 && ((x + y) & 1)) i = bi + 1;
          else if (dist === 2 && (x & 3) === ((y & 1) << 1)) i = bi + 1;
        }
        let col = SKY[i];
        const dx = x - sun.x, dy = (y - sun.y) * 1.1, d = Math.sqrt(dx * dx + dy * dy);
        const g2 = sun.r + 5, g1 = sun.r + 12;
        if (d < g2 || (d < g2 + 1 && ((x + y) & 1))) col = L2[i];
        else if (d < g1 || (d < g1 + 1.2 && ((x + y) & 1))) col = L1[i];
        sky.b[y * W + x] = C(col);
      }
    }
    sky.disc(sun.x, sun.y, sun.r, '#FFD27E');
    sky.disc(sun.x, sun.y, sun.r - 1, '#FFE9B3');
    sky.ell(sun.x - Math.round(sun.r * 0.3), sun.y - Math.round(sun.r * 0.35), Math.round(sun.r * 0.45), Math.round(sun.r * 0.3), '#FFF4D6');
    [0.35, 0.58, 0.8].forEach((k, j) => {
      const yy = sun.y + Math.round(sun.r * k);
      const half = Math.round(Math.sqrt(Math.max(0, sun.r * sun.r - (yy - sun.y) ** 2)));
      for (let x = sun.x - half; x <= sun.x + half; x++) sky.p(x, yy, j === 2 ? '#F3A458' : '#F9C27A');
    });

    // ---- land ----
    const land = new Raster(W, H);
    const ridge = x => hY - 1 - Math.max(0, Math.round(2.4 + 1.7 * Math.sin(x * 0.045 + 0.7) + 1.1 * Math.sin(x * 0.13 + 2.1) + 0.6 * Math.sin(x * 0.29 + 4)));
    for (let x = 0; x < W; x++) {
      const t = ridge(x);
      for (let y = t; y < hY; y++) land.p(x, y, y === t && Math.abs(x - sun.x) < sun.r * 2.4 ? '#E39A80' : (y === t ? '#C27C7E' : '#AE6A74'));
    }
    drawBuilding(land, C_.bldX, C_.bby || ridge(C_.bldX) + 2, C_.bs, '#86495F', '#A55F70', '#F2B08A');   // bby: on a phone it stands on the horizon, its towers clear of the buttons
    // plain (dithered depth bands)
    for (let y = hY; y < cut; y++) {
      const t = (y - hY) / (cut - hY);
      const f = Math.pow(t, 0.72) * (PLAIN.length - 1), i0 = Math.floor(f), fr = f - i0;
      for (let x = 0; x < W; x++) land.b[y * W + x] = C(PLAIN[Math.min(PLAIN.length - 1, i0 + (fr > bayer(x, y) ? 1 : 0))]);
    }
    land.hl(0, W, hY, '#F5C489');
    // sage patches + grass streaks
    for (let k = 0; k < (wide ? 9 : 5); k++) {
      const cy = hY + 3 + Math.round(rand() * (cut - hY - 8)), t = (cy - hY) / (cut - hY);
      const cx = Math.round(rand() * W), rx = Math.round(5 + rand() * 18 * (0.4 + t)), ry = Math.max(1, Math.round(rx * 0.16));
      for (let dy = -ry; dy <= ry; dy++) {
        const dx = Math.round(rx * Math.sqrt(Math.max(0, 1 - (dy / (ry + .5)) ** 2)));
        for (let x = cx - dx; x <= cx + dx; x++) if (bayer(x, cy + dy) < 0.62) land.p(x, cy + dy, t < 0.45 ? '#A9A577' : '#7F8B5E');
      }
    }
    const nStreak = Math.round(W * (cut - hY) * 0.045);
    for (let n = 0; n < nStreak; n++) {
      const y = hY + 2 + Math.floor(Math.pow(rand(), 0.7) * (cut - hY - 2)), x = Math.floor(rand() * W);
      const t = (y - hY) / (cut - hY), len = 1 + Math.floor(rand() * (1 + t * 4));
      const col = rand() < 0.55 ? (t < 0.4 ? '#F2C487' : '#C9A262') : (t < 0.4 ? '#B57A4E' : '#5E4A2C');
      land.hl(x, x + len - 1, y, col);
    }
    drawTrench(land, C_.trench);
    if (C_.heap) drawHeap(land, C_.heap);
    const SC = drawScanner(land, C_.scanX, C_.gy);
    // contact shadows
    const shadowEll = (cx, cy, rx, col) => { for (let dy = -1; dy <= 0; dy++) { const dx = Math.round(rx * Math.sqrt(1 - (dy / 1.5) ** 2)); for (let x = cx - dx; x <= cx + dx; x++) if (!(x >= SC.left && x < SC.right && cy + dy < C_.gy)) land.p(x, cy + dy, col); } };
    shadowEll(Math.round((SC.left + SC.right) / 2), C_.gy, 30, '#6A4A2E');
    const mascLeftL = Math.round(C_.mascLeftCss / PX), mascWL = Math.round(C_.mascW / PX), mgy = C_.mgy || C_.gy;   // where the team stands
    shadowEll(mascLeftL + Math.round(mascWL / 2), mgy, Math.round(mascWL * 0.42), '#6A4A2E');
    // the soil cut at the bottom (the first layer starts here)
    for (let y = cut; y < H; y++) for (let x = 0; x < W; x++) land.b[y * W + x] = C(bayer(x, y) < 0.08 ? '#4A2E1F' : '#3E2619');
    for (let x = 0; x < W; x++) {
      land.p(x, cut - 1, bayer(x, 0) < 0.5 ? '#5E4A2A' : '#6E5530');
      if (rand() < 0.35) land.p(x, cut, '#5E4A2A');
      if (rand() < 0.12) land.p(x, cut + 1, '#4E3C22');
    }

    // ---- animated bits ----
    const HI = { top: '#9A4A64', body: '#B8606E', lit: '#E58A6C', rim: '#FFBE86' };   // rosy, against the dusk
    const LO = { top: '#5A2C46', body: '#74364E', lit: '#A24A56', rim: '#FFD08A' };   // dark, against the glow
    const cloudDefs = wide
      ? [[84, 13, 0.24, HI, 0.72], [50, 9, 0.4, HI, 0.93], [112, 16, 0.52, LO, 0.62], [60, 10, 0.8, LO, 0.5]]
      : [[54, 11, 0.24, HI, 0.78], [76, 13, 0.56, LO, 0.28], [42, 9, 0.78, LO, 0.84]];
    // [width, height, y as a share of the sky, palette, x of the centre at load]
    const clouds = cloudDefs.map(([w, h, yy, pal, cx], k) => ({
      cv: makeCloud(w, h, 40 + k * 7, pal), x: Math.round(cx * W - w / 2), y: Math.round(hY * yy) - h, w, v: 0.05 + rand() * 0.06
    }));
    const birds = [{ x: W * 0.3, y: Math.round(hY * 0.3), v: 0.32, ph: 0 }, { x: W * 0.36, y: Math.round(hY * 0.27), v: 0.32, ph: 1 }, { x: W * 0.8, y: Math.round(hY * 0.42), v: 0.22, ph: 0 }];
    // feather grass only on open ground, never inside the trench
    const tufts = [];
    const spots = [];
    if (wide) {
      const xMax = C_.trench.xNL - 6;
      for (let k = 0; k < 9; k++) spots.push([Math.round(4 + (k + 0.2 + rand() * 0.6) / 9 * (xMax - 4)), cut - 1 - Math.round(rand() * 6)]);
      spots.push([W - 6, cut - 1], [W - 14, cut]);
    } else {
      spots.push([3, cut - 1], [9, cut], [W - 5, cut - 1], [W - 12, cut]);
      if (tablet) spots.push([Math.round(W * 0.45), cut], [Math.round(W * 0.62), cut - 1]);
    }
    for (const [x, y] of spots) {
      const stems = [];
      const n = 3 + ((rand() * 2) | 0);
      const L0 = (wide ? 13 : 9) + Math.round(rand() * (wide ? 6 : 4));
      for (let s = 0; s < n; s++) { const side = s - (n - 1) / 2; stems.push({ lean: side * 0.28 + (rand() - 0.5) * 0.08, L: L0 - Math.round(Math.abs(side) * 2) + Math.round(rand() * 2), c: 3 + rand() * 2.5 }); }
      tufts.push({ x, y, stems, ph: rand() * 6 });
    }
    const motes = [];
    for (let k = 0; k < (wide ? 14 : 7); k++) motes.push({ x: rand() * W, y: hY - 30 + rand() * (ground + 20), ph: rand() * 6, v: 0.03 + rand() * 0.05 });

    S = { W, H, PX, wide, hY, cut, sky: sky.flush(), land: land.flush(), clouds, birds, tufts, motes, SC, sun };

    // ---- DOM sprites aligned to the canvas ----
    mascots.style.width = C_.mascW + 'px';
    mascots.style.left = C_.mascLeftCss + 'px';
    mascots.style.bottom = ((H - mgy) * PX - Math.round(C_.mascW * 0.02)) + 'px';
    // the status chip sits on the scanner's roof; on a phone it hangs under the scanner instead,
    // in the trench, so the copy can end right above the scanner
    statusEl.classList.toggle('under', phone);
    statusEl.style.left = Math.max(8, (SC.left + 4) * PX) + 'px';
    statusEl.style.bottom = (phone ? (H - C_.gy) * PX - 12 - statusEl.offsetHeight : (H - SC.top) * PX + 20) + 'px';
    drawFrame(performance.now());
    hero.classList.add('laid');            // the status chip may show now: it sits on the scanner
  }

  // the scanner's cycle (shared by the hero, its status chip and the live camera window)
  const STEPS = [
    ...[0, 1, 2, 3, 4, 5].map(i => ({ t: `Photo ${i + 1}/6 · ${i * 60}°`, rot: true, photo: i })),
    { t: 'Cut-out + size: L × W × H', cut: true },
    { t: 'DeepCrack: cracks in % and mm', crack: true },
    { t: 'Tripo: 3D model, real size', cube: true },
    { t: 'Gemini: passport ready', pass: true },
    { t: 'Saved: Raspberry Pi + cloud', saved: true }   // + a pixel tick
  ];
  const STEP_MS = [1000, 1000, 1000, 1000, 1000, 1000, 1600, 1700, 1500, 1500, 1600];
  // amber measuring brackets (height on the right, width on top) around a box x0..x1, y0..y1
  function sizeMarks(ctx, x0, y0, x1, y1, gap) {
    ctx.fillStyle = '#FFB547';
    const vx = x1 + gap, hy = y0 - gap;
    ctx.fillRect(vx, y0, 1, y1 - y0 + 1); ctx.fillRect(vx - 1, y0, 3, 1); ctx.fillRect(vx - 1, y1, 3, 1);
    ctx.fillRect(x0, hy, x1 - x0 + 1, 1); ctx.fillRect(x0, hy - 1, 1, 3); ctx.fillRect(x1, hy - 1, 1, 3);
  }
  let stepIdx = 0, stepStart = 0, lastStatus = '';

  function drawFrame(now) {
    if (!S) return;
    const { W, H } = S;
    const ctx = hctx;
    ctx.imageSmoothingEnabled = false;
    const t = now / 1000;
    ctx.clearRect(0, 0, W, H);
    ctx.drawImage(S.sky, 0, 0);
    // clouds + birds behind the land
    for (const c of S.clouds) ctx.drawImage(c.cv, Math.round(c.x), c.y);
    ctx.fillStyle = '#3A1E2E';
    for (const b of S.birds) {
      const up = Math.floor(t * 4 + b.ph) % 2 === 0, bx = Math.round(b.x), by = b.y;
      if (up) { ctx.fillRect(bx, by, 1, 1); ctx.fillRect(bx + 4, by, 1, 1); ctx.fillRect(bx + 1, by + 1, 3, 1); }
      else { ctx.fillRect(bx + 1, by, 3, 1); ctx.fillRect(bx, by + 1, 1, 1); ctx.fillRect(bx + 4, by + 1, 1, 1); }
    }
    ctx.drawImage(S.land, 0, 0);

    // scanner animation
    const SC = S.SC;
    const st = STEPS[stepIdx];
    const el = now - stepStart;
    let f = 0;
    if (st.rot) f = el < 450 ? (st.photo + Math.floor(el / 150)) % 6 : st.photo % 6;   // turning into position first
    else if (!st.cut) f = Math.floor(t * 3) % 6;
    // cut-out + size: everything but the find goes dark, then the measuring brackets appear
    if (st.cut) { ctx.fillStyle = 'rgba(16,14,24,.6)'; ctx.fillRect(SC.oL, SC.oT, SC.oR - SC.oL, SC.oB - SC.oT); }
    drawJug(ctx, SC.tx - 4, SC.ty - 9, f, !!st.crack && Math.floor(t * 4) % 2 === 0);
    if (st.cut && el > 300) sizeMarks(ctx, SC.tx - 4, SC.ty - 9, SC.tx + 5, SC.ty - 1, 2);
    // glass glare
    ctx.fillStyle = 'rgba(255,248,232,.55)';
    for (let k = 0; k < 13; k++) { ctx.fillRect(SC.oL + 3 + k, SC.oB - 9 - k, 1, 1); ctx.fillRect(SC.oL + 7 + k, SC.oB - 9 - k, 2, 1); }
    // LEDs: photos taken so far
    const taken = st.rot ? st.photo + (el > 450 ? 1 : 0) : 6;
    for (let k = 0; k < 6; k++) { ctx.fillStyle = k < taken ? '#22E3A0' : '#B8B0A2'; ctx.fillRect(SC.ledX + k * 2, SC.ledY, 1, 1); }
    // flash
    if (st.rot && el > 450 && el < 560) {
      ctx.fillStyle = 'rgba(255,250,235,.62)';
      ctx.fillRect(SC.oL, SC.oT, SC.oR - SC.oL, SC.oB - SC.oT);
      ctx.fillStyle = '#FFFFFF'; ctx.fillRect(SC.camX - 1, SC.oT + 9, 3, 2);   // the colour lens fires
    }
    // 3D sparkle / saved tick above the box
    if (st.cube || st.pass || st.saved) {
      const sx = SC.camX + 14, sy = SC.top - 6, on = Math.floor(t * 5) % 2 === 0;
      ctx.fillStyle = st.saved ? '#22E3A0' : '#FFF3C4';
      if (on) { ctx.fillRect(sx, sy - 2, 1, 5); ctx.fillRect(sx - 2, sy, 5, 1); } else { ctx.fillRect(sx, sy - 1, 1, 3); ctx.fillRect(sx - 1, sy, 3, 1); }
    }
    // foreground feather grass: fountains of silky awns bending with the wind
    for (const tf of S.tufts) {
      const sway = Math.sin(t * 1.3 + tf.ph) * 1.2;
      for (const s of tf.stems) {
        let prev = null;
        for (let j = 0; j <= s.L; j++) {
          const q = j / s.L;
          const bend = (s.c + sway) * q * q;
          const x = Math.round(tf.x + s.lean * j + bend);
          const y = Math.round(tf.y - j + bend * 0.45 * q);
          ctx.fillStyle = q < 0.3 ? '#8A7444' : q < 0.55 ? '#BCA26C' : q > 0.88 ? '#FFF7E0' : '#EEDDB0';
          ctx.fillRect(x, y, 1, 1);
          if (prev && Math.abs(prev[1] - y) > 1) ctx.fillRect(x, y - 1, 1, 1);      // keep the stroke unbroken
          if (q > 0.55 && q < 0.9 && (j & 1)) { ctx.fillStyle = '#FFF3D4'; ctx.fillRect(x + 1, y, 1, 1); }
          prev = [x, y];
        }
      }
    }
    // golden motes
    for (const m of S.motes) {
      if (Math.sin(t * 2.2 + m.ph * 3) > -0.2) {
        ctx.fillStyle = Math.sin(t * 3 + m.ph) > 0.5 ? '#FFF3C4' : '#FFD98A';
        ctx.fillRect(Math.round(m.x + Math.sin(t * 0.7 + m.ph) * 2), Math.round(m.y), 1, 1);
      }
    }
    if (st.t !== lastStatus) { statusTxt.textContent = st.t; lastStatus = st.t; if (statusOk) statusOk.hidden = !st.saved; }
    statusEl.classList.toggle('flash', !!(st.rot && el > 450 && el < 560));
  }

  /* live camera window in the sand layer: the same scan cycle, seen through the camera */
  const cam = $('#camCanvas'), camCtx = cam && cam.getContext('2d'), camCount = $('#camCount');
  let CW = 72, CH = 40;
  const jugCv = document.createElement('canvas'); jugCv.width = 14; jugCv.height = 10;
  const jugCtx = jugCv.getContext('2d');
  function sizeCam() {
    if (!cam) return;
    const w = cam.parentElement.clientWidth, k = w >= 380 ? 5 : 4;
    CW = Math.floor(w / k); CH = Math.round(CW * (k === 4 ? 0.48 : 0.5));
    cam.width = CW; cam.height = CH;
    cam.style.width = CW * k + 'px'; cam.style.height = CH * k + 'px';
    drawCam(performance.now());
  }
  // the placement hints at the bottom of the real camera window (depth_scan.py guide(), camera_view.py), in a 5-px pixel font
  const GLYPH = {
    '0': ['111', '101', '101', '101', '111'], '2': ['111', '001', '111', '100', '111'], '3': ['111', '001', '111', '001', '111'],
    A: ['111', '101', '111', '101', '101'], C: ['111', '100', '100', '100', '111'], D: ['110', '101', '101', '101', '110'],
    E: ['111', '100', '111', '100', '111'], I: ['111', '010', '010', '010', '111'], K: ['101', '101', '110', '101', '101'],
    L: ['100', '100', '100', '100', '111'], M: ['10001', '11011', '10101', '10001', '10001'], N: ['1001', '1101', '1011', '1001', '1001'],
    O: ['111', '101', '101', '101', '111'], S: ['111', '100', '111', '001', '111'], T: ['111', '010', '010', '010', '010'],
    ':': ['0', '1', '0', '1', '0'], '·': ['0', '0', '1', '0', '0'], '°': ['111', '101', '111', '000', '000'],
    '✓': ['00001', '00010', '10100', '01000', '00000'], ' ': ['00', '00', '00', '00', '00']
  };
  const HINTS = [['✓ 30 CM: DISTANCE OK', '✓ DISTANCE OK'], ['✓ TILT 20°']];   // shown in turn, as wide as the window allows
  const textW = str => [...str].reduce((a, ch) => a + GLYPH[ch][0].length + 1, -1);
  function pixText(g, str, x, y) {
    for (const ch of str) {
      const gl = GLYPH[ch];
      gl.forEach((row, j) => { for (let k = 0; k < row.length; k++) if (row[k] === '1') g.fillRect(x + k, y + j, 1, 1); });
      x += gl[0].length + 1;
    }
  }
  const CAM_TXT = ['Cut-out · size', 'DeepCrack · cracks', 'Tripo · 3D model', 'Gemini · passport', 'Pi + cloud · saved'];
  function drawCam(now) {
    if (!camCtx) return;
    const g = camCtx, w = CW, h = CH, t = now / 1000;
    g.imageSmoothingEnabled = false;
    const st = STEPS[stepIdx], el = now - stepStart;
    // box interior: cardboard back wall, shaded side walls, floor
    g.fillStyle = '#CDB28A'; g.fillRect(0, 0, w, h);
    g.fillStyle = '#B99C74'; g.fillRect(0, 0, 4, h); g.fillRect(w - 4, 0, 4, h);
    g.fillStyle = '#A88B66'; g.fillRect(0, 0, 2, h); g.fillRect(w - 2, 0, 2, h);
    const fy = Math.round(h * 0.62);
    g.fillStyle = '#B09170'; g.fillRect(0, fy, w, h - fy);
    g.fillStyle = '#9C7E5E'; g.fillRect(0, fy, w, 1);
    g.fillStyle = 'rgba(60,40,20,.18)';
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) if ((x < 7 || x > w - 8 || y < 4) && bayer(x, y) < 0.3) g.fillRect(x, y, 1, 1);
    // turntable + jug, 2x (clear of the hint strip at the bottom)
    const cx = Math.round(w / 2), ty = Math.min(Math.round(h * 0.8), h - 11);
    g.fillStyle = '#2C2C33'; for (let dy = -3; dy <= 3; dy++) { const dx = Math.round(16 * Math.sqrt(1 - (dy / 3.5) ** 2)); g.fillRect(cx - dx, ty + dy, dx * 2 + 1, 1); }
    g.fillStyle = '#4A4A55'; g.fillRect(cx - 12, ty - 2, 25, 1);
    let f = 0;
    if (st.rot) f = el < 450 ? (st.photo + Math.floor(el / 150)) % 6 : st.photo % 6; else if (!st.cut) f = Math.floor(t * 3) % 6;
    // cut-out: the background drops away, only the find stays; then it is measured
    if (st.cut) { g.fillStyle = 'rgba(10,10,15,.66)'; g.fillRect(0, 0, w, h); }
    jugCtx.clearRect(0, 0, 14, 10);
    drawJug(jugCtx, 3, 0, f, !!st.crack && Math.floor(t * 4) % 2 === 0);
    g.drawImage(jugCv, cx - 14, ty - 21, 28, 20);
    if (st.cut && el > 300) sizeMarks(g, cx - 8, ty - 21, cx + 11, ty - 4, 3);
    // DeepCrack: a detection box, like the artifact card in the app
    if (st.crack || st.cube || st.pass || st.saved) {
      g.fillStyle = '#00F5A0';
      const bx = cx - 10, by = ty - 23, bw = 22, bh = 22;
      for (let k = 0; k < bw; k += 2) { g.fillRect(bx + k, by, 1, 1); g.fillRect(bx + k, by + bh, 1, 1); }
      for (let k = 0; k < bh; k += 2) { g.fillRect(bx, by + k, 1, 1); g.fillRect(bx + bw, by + k, 1, 1); }
    }
    // Tripo: a scan line sweeping over the find
    if (st.cube) { const sy = ty - 22 + Math.floor((el / 60) % 24); g.fillStyle = 'rgba(0,245,160,.55)'; g.fillRect(cx - 16, sy, 33, 1); }
    // Gemini: passport lines appear at the side
    if (st.pass || st.saved) {
      const px = w - 20, py = 6, n = st.saved ? 4 : Math.min(4, 1 + Math.floor(el / 300));
      g.fillStyle = 'rgba(20,20,31,.82)'; g.fillRect(px - 2, py - 2, 16, 13);
      for (let k = 0; k < n; k++) { g.fillStyle = k === 0 ? '#00F5A0' : '#E8E6F0'; g.fillRect(px, py + k * 3, k === 0 ? 7 : 12 - (k % 2) * 3, 1); }
    }
    if (st.saved) { g.fillStyle = '#00F5A0'; [[5, 8], [6, 9], [7, 10], [8, 9], [9, 8], [10, 7], [11, 6]].forEach(([x, y]) => g.fillRect(x, y, 1, 2)); }
    // viewfinder corners (mint, as in the app); no lines across the picture, as on the real camera window
    g.fillStyle = '#00F5A0';
    [[2, 2, 1, 1], [w - 3, 2, -1, 1], [2, h - 10, 1, -1], [w - 3, h - 10, -1, -1]].forEach(([x, y, sx, sy]) => { for (let k = 0; k < 5; k++) { g.fillRect(x + k * sx, y, 1, 1); g.fillRect(x, y + k * sy, 1, 1); } });
    // the placement hints, all green: the distance and the tilt are right and the find is centred
    g.fillStyle = 'rgba(10,10,15,.78)'; g.fillRect(0, h - 7, w, 7);
    const opts = HINTS[Math.floor(t / 2.4) % HINTS.length], hint = opts.find(x => textW(x) <= w - 6) || opts[opts.length - 1];
    g.fillStyle = '#8CFF8C'; pixText(g, hint, Math.round((w - textW(hint)) / 2), h - 6);
    // flash when a photo is taken
    if (st.rot && el > 450 && el < 560) {
      g.fillStyle = 'rgba(255,255,255,.3)'; g.fillRect(0, 0, w, h);
      g.fillStyle = '#FFFFFF'; g.fillRect(0, 0, w, 1); g.fillRect(0, h - 1, w, 1); g.fillRect(0, 0, 1, h); g.fillRect(w - 1, 0, 1, h);
    }
    if (camCount) {
      const txt = st.rot ? `${st.photo + 1}/6 · ${st.photo * 60}°` : CAM_TXT[stepIdx - 6];
      if (camCount.textContent !== txt) camCount.textContent = txt;
    }
  }

  // one animation loop, running only while the hero or the camera window is on screen and the tab is visible
  let heroVisible = true, camVisible = false, lastTick = 0, rafId = 0, still = false;
  const wantLoop = () => !RM && !still && !document.hidden && (heroVisible || camVisible);
  const setBob = () => mascots.classList.toggle('bob', !RM && !still && heroVisible);
  function tick(now) {
    rafId = 0;
    if (!wantLoop()) return;
    rafId = requestAnimationFrame(tick);
    if (now - lastTick < 110) return;
    const dt = Math.min(400, now - lastTick); lastTick = now;
    if (!stepStart) stepStart = now;
    if (now - stepStart > STEP_MS[stepIdx]) { stepIdx = (stepIdx + 1) % STEPS.length; stepStart = now; }
    const k = dt / 110;
    if (S && heroVisible) {
      for (const c of S.clouds) { c.x += c.v * k; if (c.x > S.W + 2) c.x = -c.w - 2; }
      for (const b of S.birds) { b.x -= b.v * k; if (b.x < -8) b.x = S.W + 6; }
      for (const m of S.motes) { m.y -= m.v * k; if (m.y < S.hY - 36) m.y = S.hY + (S.H - S.hY) * 0.8; }
      drawFrame(now);
    }
    if (camVisible) drawCam(now);
  }
  function ensureLoop() {
    if (!rafId && wantLoop()) { lastTick = performance.now() - 120; rafId = requestAnimationFrame(tick); }
  }
  document.addEventListener('visibilitychange', ensureLoop);

  guard('hero', () => {
    let rzT = 0, lastW = 0, lastH = 0;
    onResize(hero, () => {
      const w = hero.clientWidth, h = hero.clientHeight;
      if (w === lastW && Math.abs(h - lastH) < 2) return;
      lastW = w; lastH = h;
      clearTimeout(rzT); rzT = setTimeout(layoutHero, S ? 120 : 0);
    });
    layoutHero();
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => { if (ctaSig() !== laidCta) layoutHero(); });
    if ('IntersectionObserver' in window) new IntersectionObserver(es => { heroVisible = es[es.length - 1].isIntersecting; setBob(); ensureLoop(); }).observe(hero);
  });
  guard('camera window', () => {
    if (!cam) return;
    sizeCam();
    onResize(cam.parentElement, () => { const w = cam.parentElement.clientWidth; if (Math.abs(w - (cam._w || 0)) > 2) { cam._w = w; sizeCam(); } });
    if ('IntersectionObserver' in window) new IntersectionObserver(es => { camVisible = es[es.length - 1].isIntersecting; ensureLoop(); }).observe(cam);
  });
  const stillFrame = () => { const now = performance.now(); if (S) drawFrame(now); if (camCtx) drawCam(now); };
  const onRM = e => {
    RM = e.matches;
    setBob();
    if (RM) stillFrame();
    ensureLoop();
  };
  if (mqRM.addEventListener) mqRM.addEventListener('change', onRM); else if (mqRM.addListener) mqRM.addListener(onRM);

  // "Pause animations" (WCAG 2.2.2): the scene, the camera window and every CSS animation stand still; remembered on this device
  const stillBtn = $('#stillBtn');
  function setStill(on, save) {
    still = on;
    docEl.classList.toggle('still', on);
    if (stillBtn) stillBtn.setAttribute('aria-pressed', String(on));
    setBob();
    if (on) stillFrame();
    ensureLoop();
    if (save) try { localStorage.setItem('archoai-still', on ? '1' : '0'); } catch (_) { /* storage blocked: the choice lasts this visit */ }
  }
  let keepStill = false;
  try { keepStill = localStorage.getItem('archoai-still') === '1'; } catch (_) { /* storage blocked */ }
  if (keepStill) setStill(true);
  if (stillBtn) stillBtn.addEventListener('click', () => setStill(!still, true));
  setBob();
  ensureLoop();

  // CSS animations in layers far off screen are paused
  const strata = $$('.stratum');
  if ('IntersectionObserver' in window) {
    const sio = new IntersectionObserver(es => es.forEach(e => e.target.classList.toggle('on-screen', e.isIntersecting)), { rootMargin: '200px 0px' });
    strata.forEach(el => sio.observe(el));
  } else strata.forEach(el => el.classList.add('on-screen'));

  /* ------------------------------------------------------------------
     NAV (with the mobile menu) and the depth chip's jump list
     ------------------------------------------------------------------ */
  const topbar = $('#topbar'), burger = $('#burger'), menu = $('#menu');
  const chipWrap = $('#depthChip'), chipBtn = $('#chipBtn'), chipMenu = $('#chipMenu');
  const menuOpen = () => burger.getAttribute('aria-expanded') === 'true';
  function setMenu(open, focusBack) {
    burger.setAttribute('aria-expanded', String(open));
    menu.classList.toggle('open', open);
    topbar.classList.toggle('menu-open', open);
    if (open) setChip(false);
    if (!open && focusBack) burger.focus();
  }
  function setChip(open, focusBack) {
    chipBtn.setAttribute('aria-expanded', String(open));
    chipMenu.hidden = !open;
    if (open) setMenu(false);
    if (!open && focusBack) chipBtn.focus();
    if (!open) idleTuck();
  }
  burger.addEventListener('click', () => setMenu(!menuOpen()));
  menu.addEventListener('click', e => { if (e.target.closest('a')) setMenu(false); });
  chipBtn.addEventListener('click', () => setChip(chipMenu.hidden));
  chipMenu.addEventListener('click', e => { if (e.target.closest('a')) setChip(false); });
  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape') return;
    if (menuOpen()) setMenu(false, true);
    if (!chipMenu.hidden) setChip(false, true);
  });
  // a tap outside an open menu only closes it: the link or button under the finger is not followed
  const swallowClick = () => {
    const swallow = ev => { ev.preventDefault(); ev.stopPropagation(); };
    document.addEventListener('click', swallow, { capture: true, once: true });
    setTimeout(() => document.removeEventListener('click', swallow, true), 500);
  };
  document.addEventListener('pointerdown', e => {
    let closed = false;
    if (menuOpen() && !topbar.contains(e.target)) { setMenu(false); closed = true; }
    if (!chipMenu.hidden && !chipWrap.contains(e.target)) { setChip(false); closed = true; }
    if (closed && !topbar.contains(e.target) && !chipWrap.contains(e.target)) swallowClick();
  });
  // closing when focus moves on: tabbing out of an open menu shuts it
  topbar.addEventListener('focusout', e => { if (menuOpen() && e.relatedTarget && !topbar.contains(e.relatedTarget)) setMenu(false); });
  chipWrap.addEventListener('focusout', e => { if (!chipMenu.hidden && e.relatedTarget && !chipWrap.contains(e.relatedTarget)) setChip(false); });
  const mqWide = window.matchMedia('(min-width: 1024px)');
  const onWide = () => { if (mqWide.matches) { setMenu(false); setChip(false); } };
  if (mqWide.addEventListener) mqWide.addEventListener('change', onWide); else if (mqWide.addListener) mqWide.addListener(onWide);

  /* ------------------------------------------------------------------
     DEPTH RULER — scroll position -> metres below the surface
     ------------------------------------------------------------------ */
  const depthEl = $('#depth'), depthVal = $('#depthVal');
  const chipVal = $('#chipVal'), chipName = $('#chipName');
  const layers = $$('[data-d0]');
  const fmt = d => (d < 0.05 ? '0.0' : '−' + d.toFixed(1)) + ' m';
  // links that point at a section, so the current one can be marked (aria-current)
  const navLinks = $$('#menu a[href^="#"], .depth-col a, #chipMenu a');
  const sections = [...new Set(navLinks.map(a => a.getAttribute('href').slice(1)))].map(id => document.getElementById(id)).filter(Boolean)
    .sort((a, b) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1));   // page order: the deepest one passed wins
  let lastD = -1, lastName = '', lastCur = null;
  // the chip tucks away while you dig down and comes back when you scroll up (not during a jump, not while in use);
  // a moment after you stop, or after a jump lands, it tucks away again, so it never stays on top of the text you read
  let lastY = window.scrollY, tuckAcc = 0, jumpUntil = 0, idleT = 0;
  const canHover = window.matchMedia('(hover: hover)');
  const keyFocusIn = el => { try { return !!el.querySelector(':focus-visible'); } catch (_) { return el.contains(document.activeElement); } };
  const chipInUse = () => !chipMenu.hidden || keyFocusIn(chipWrap) || (canHover.matches && chipWrap.matches(':hover'));
  function idleTuck() {
    clearTimeout(idleT);
    idleT = setTimeout(() => {
      if (performance.now() < jumpUntil) idleTuck();
      else if (!chipInUse()) { tuckAcc = 0; chipWrap.classList.add('tucked'); }
    }, 1800);
  }
  function tuckChip(y) {
    const dy = y - lastY; lastY = y;
    idleTuck();
    if (chipInUse() || performance.now() < jumpUntil) { tuckAcc = 0; chipWrap.classList.remove('tucked'); return; }
    tuckAcc = (dy > 0) === (tuckAcc > 0) ? tuckAcc + dy : dy;
    if (tuckAcc > 24) chipWrap.classList.add('tucked');
    else if (tuckAcc < -24) chipWrap.classList.remove('tucked');
  }
  chipWrap.addEventListener('focusin', () => chipWrap.classList.remove('tucked'));
  chipWrap.addEventListener('focusout', idleTuck);
  chipWrap.addEventListener('mouseleave', idleTuck);
  function onScroll() {
    const y = window.scrollY, vh = window.innerHeight;
    topbar.classList.toggle('solid', y > 40);
    tuckChip(y);
    let d = 0, name = 'Surface';
    // reference line just under the nav: a layer reads its own depth (−2.2 m for the clay)
    // the moment its top reaches the spot where the ruler and the menu links scroll it to
    const ref = topbar.offsetHeight + 24;
    for (const el of layers) {
      const h = Math.max(1, el.offsetHeight);
      const prog = el === hero ? y / h : (y + ref - el.offsetTop) / h;   // the surface reads 0.0 until you dig
      if (prog >= 0) { d = +el.dataset.d0 + (+el.dataset.d1 - +el.dataset.d0) * Math.min(1, prog); name = el.dataset.name; }
    }
    if (vh + y >= document.documentElement.scrollHeight - 4) { d = 6; name = 'Bedrock'; }
    const atSurface = y < hero.offsetHeight * 0.55;
    chipWrap.classList.toggle('at-surface', atSurface);
    if (atSurface && !chipMenu.hidden) setChip(false);
    // current section for aria-current
    let cur = null;
    for (const s of sections) { const top = s.getBoundingClientRect().top; if (top - ref <= 1) cur = s; }
    if (cur !== lastCur) {
      lastCur = cur;
      navLinks.forEach(a => { if (cur && a.getAttribute('href') === '#' + cur.id) a.setAttribute('aria-current', 'location'); else a.removeAttribute('aria-current'); });
    }
    d = Math.round(d * 10) / 10;
    if (d === lastD && name === lastName) return;   // −2.2 m is both the sand's floor and the clay's top: the name must still change
    lastD = d; lastName = name;
    depthEl.style.setProperty('--depth', d);
    depthVal.textContent = chipVal.textContent = fmt(d);
    chipName.textContent = name;
  }
  let scrollQueued = false;
  window.addEventListener('scroll', () => { if (!scrollQueued) { scrollQueued = true; requestAnimationFrame(() => { scrollQueued = false; onScroll(); }); } }, { passive: true });
  window.addEventListener('resize', onScroll);
  onScroll();

  // in-page links: smooth in JS (not CSS) so programmatic scrolling stays instant
  const jumpTop = (id, target) => id === 'top' ? 0 : Math.max(0, target.getBoundingClientRect().top + window.scrollY - topbar.offsetHeight - 14);
  window.addEventListener('popstate', e => {
    const y = e.state && typeof e.state.y === 'number' ? e.state.y : null;
    requestAnimationFrame(() => {                     // after the browser's own attempt, which can land on the wrong spot
      if (y !== null) { window.scrollTo(0, y); return; }
      const id = decodeURIComponent(location.hash.slice(1)), target = id && document.getElementById(id);
      window.scrollTo(0, target ? jumpTop(id, target) : 0);
    });
  });
  document.addEventListener('click', e => {
    const a = e.target.closest && e.target.closest('a[href^="#"]');
    if (!a || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const id = decodeURIComponent(a.getAttribute('href').slice(1));
    const target = id && document.getElementById(id);
    if (!target) return;
    e.preventDefault();
    // a new history entry that remembers where you were, so Back returns there
    try { if (location.hash !== '#' + id) { history.replaceState({ y: window.scrollY }, ''); history.pushState({ y: null }, '', '#' + id); } } catch (_) { /* file:// in some browsers */ }
    jumpUntil = performance.now() + 1600;
    window.scrollTo({ top: jumpTop(id, target), behavior: RM ? 'auto' : 'smooth' });
    if (!target.matches('a, button, input, textarea, select, [tabindex]')) target.setAttribute('tabindex', '-1');
    target.focus({ preventScroll: true });
    if (target.classList.contains('find')) { target.classList.add('hot'); setTimeout(() => target.classList.remove('hot'), 1800); }
  });

  /* ------------------------------------------------------------------
     photo pins <-> finds
     ------------------------------------------------------------------ */
  $$('.pin').forEach(pin => {
    const find = $(pin.getAttribute('href'));
    if (!find) return;
    const on = () => { pin.classList.add('hot'); find.classList.add('hot'); };
    const off = () => { pin.classList.remove('hot'); find.classList.remove('hot'); };
    pin.addEventListener('mouseenter', on); pin.addEventListener('mouseleave', off);
    pin.addEventListener('focus', on); pin.addEventListener('blur', off);
    find.addEventListener('mouseenter', on); find.addEventListener('mouseleave', off);
  });

  /* ------------------------------------------------------------------
     APP SCREENS — each phone links to its full-size screen; with JS it opens in a viewer
     ------------------------------------------------------------------ */
  guard('screen viewer', () => {
    const row = $('.imprints'), viewer = $('#viewer'), viewerPhone = $('#viewerPhone'), viewerTitle = $('#viewerTitle'), viewerClose = $('#viewerClose');
    if (!row) return;
    // Tab onto a screen the sideways row (below 1024 px) shows only in part: bring the whole screen into view
    row.addEventListener('focusin', e => {
      const li = e.target.closest('.imprint');
      if (!li || row.scrollWidth <= row.clientWidth + 1) return;
      try { if (!e.target.matches(':focus-visible')) return; } catch (_) { /* no :focus-visible: scroll it anyway */ }
      li.scrollIntoView({ inline: 'start', block: 'nearest', behavior: RM ? 'auto' : 'smooth' });
    });
    // the four screens load before the row is reached, so a swipe never shows an empty phone
    if ('IntersectionObserver' in window) {
      const lio = new IntersectionObserver(es => {
        if (!es.some(e => e.isIntersecting)) return;
        $$('img', row).forEach(img => { img.loading = 'eager'; });
        lio.disconnect();
      }, { rootMargin: '1200px 0px' });
      lio.observe(row);
    }
    if (!viewer || typeof viewer.showModal !== 'function') return;     // no <dialog>: the link opens the image itself
    let opener = null;
    // a screen taller than the window scrolls inside the dialog; the solid title bar casts a shadow while it does
    const markScrolled = () => viewer.classList.toggle('scrolled', viewer.scrollTop > 0);
    viewer.addEventListener('scroll', markScrolled, { passive: true });
    $$('a.phone', row).forEach(a => a.addEventListener('click', e => {
      if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      e.preventDefault();
      const thumb = $('img', a), tag = $('h3', a.closest('.imprint'));
      const img = new Image(720, 1600);
      img.decoding = 'async'; img.alt = thumb ? thumb.alt : ''; img.src = a.getAttribute('href');
      viewerPhone.textContent = ''; viewerPhone.appendChild(img);
      viewerTitle.textContent = tag ? tag.textContent : 'App screen';
      opener = a;
      // a classic scrollbar (Windows, Linux) keeps its room while the page is locked, so nothing behind the backdrop slides sideways
      docEl.classList.toggle('gutter', window.innerWidth - docEl.clientWidth > 1);
      docEl.classList.add('viewing');                // the page behind stays put (a wheel over the backdrop moved it)
      viewer.showModal();
      viewer.scrollTop = 0; markScrolled();
      viewerClose.focus({ preventScroll: true });
    }));
    viewerClose.addEventListener('click', () => viewer.close());
    viewer.addEventListener('click', e => {        // a click on the dark backdrop, but not on the dialog's own scrollbar
      if (e.target !== viewer) return;
      const r = viewer.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
      if (x >= 0 && y >= 0 && x < r.width && y < r.height && (x >= viewer.clientLeft + viewer.clientWidth || y >= viewer.clientTop + viewer.clientHeight)) return;
      viewer.close();
    });
    viewer.addEventListener('close', () => {
      docEl.classList.remove('viewing');
      if (!opener) return;
      opener.focus({ preventScroll: true });
      const r = opener.getBoundingClientRect();
      if (r.bottom <= 0 || r.top >= window.innerHeight) opener.scrollIntoView({ block: 'nearest' });   // a page that moved anyway (no scroll lock)
      opener = null;
    });
  });

  /* ------------------------------------------------------------------
     THE TEST PIT — brush the soil off a buried T. rex skull.
     Brushing happens only while the mouse button or the finger is down;
     a finger brushes side to side (an up/down swipe scrolls the page: touch-action pan-y).
     ------------------------------------------------------------------ */
  guard('test pit', () => {
    const pit = $('#pit'), dirt = $('#pitDirt'), fx = $('#pitFx'), skull = $('.pit-skull');
    const done = $('#pitDone'), pctEl = $('#pitPct'), meter = $('#pitMeter'), meterBar = meter.parentElement;
    const allBtn = $('#pitAll'), resetBtn = $('#pitReset'), pitStatus = $('#pitStatus');
    const DPX = 4;                 // one dirt pixel = 4 css px
    let BR = 5;                    // brush radius in dirt pixels (4 on the small phone pit)
    const NEED = 0.7;              // share of the core to brush before the rest falls away
    const DIRT = ['#4A2F20', '#553726', '#3D261A', '#5E3E2A', '#47301F'];
    let dw = 0, dh = 0, dctx = null, mask = null, total = 1, cleared = 0, revealed = false, strokes = 0;
    let last = null, parts = [], fxRaf = 0, pressing = false, fingerAt = null;   // fingerAt: a finger that has not moved sideways yet
    const fctx = fx.getContext('2d');
    let core = { x0: 0, x1: 0, y0: 0, y1: 0 };   // the middle of the pit, where the skull lies: only this counts on the meter
    let skW = 280;                                 // the skull's width when the soil was last painted
    const inCore = (x, y) => x > core.x0 && x < core.x1 && y > core.y0 && y < core.y1;

    function paintDirt() {
      const w = pit.clientWidth, h = pit.clientHeight;
      if (w < 16 || h < 16) return;                    // not laid out (hidden, printing): keep the soil as it is
      dw = Math.ceil(w / DPX); dh = Math.ceil(h / DPX);
      core = { x0: dw * 0.22, x1: dw * 0.78, y0: dh * 0.12, y1: dh * 0.9 };
      dirt.width = dw; dirt.height = dh;
      dirt.style.width = dw * DPX + 'px'; dirt.style.height = dh * DPX + 'px';
      const r = new Raster(dw, dh), rand = rng(31);
      for (let y = 0; y < dh; y++) for (let x = 0; x < dw; x++) r.b[y * dw + x] = C(DIRT[(rand() * DIRT.length) | 0]);
      for (let i = 0; i < 14; i++) { const cx = (rand() * dw) | 0, cy = (rand() * dh) | 0, rx = 4 + ((rand() * 8) | 0), ry = 2 + ((rand() * 3) | 0), col = rand() < 0.5 ? '#3A2418' : '#62432E'; for (let dy = -ry; dy <= ry; dy++) for (let dx = -rx; dx <= rx; dx++) if ((dx * dx) / (rx * rx) + (dy * dy) / (ry * ry) <= 1 && bayer(cx + dx, cy + dy) < 0.5) r.p(cx + dx, cy + dy, col); }
      const PEB = [['#7A6250', '#A08670', '#2A1A10'], ['#8C6A48', '#B48C64', '#2E1C10'], ['#6E5E54', '#98887C', '#241610']];
      for (let i = 0; i < dw * dh * 0.0045; i++) { const pc = PEB[(rand() * PEB.length) | 0]; pebble(r, rand, (rand() * dw) | 0, (rand() * dh) | 0, 1 + ((rand() * 2) | 0), 1, pc[0], pc[1], pc[2]); }
      for (let i = 0; i < 10; i++) walk(r, rand, rand() * dw, rand() * dh, 10 + rand() * 30, ['#6B4A2E', '#7E5A3A'], rand() < 0.5 ? 1 : 0.2);
      for (let y = 0; y < dh; y++) for (let x = 0; x < dw; x++) if (x < 2 || y < 2) r.b[y * dw + x] = C('#2E1C12');   // darker rim: the pit reads deep
      dctx = dirt.getContext('2d');
      dctx.putImageData(r.im, 0, 0);
      mask = new Uint8Array(dw * dh).fill(1);
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      fx.width = Math.round(w * dpr); fx.height = Math.round(h * dpr);
      fctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      dirt.style.visibility = 'visible';
      BR = Math.min(dw, dh) >= 96 ? 5 : 4;
      // somebody has already started here: a ragged window brushed over the upper jaw and its teeth,
      // so the pit reads as "a skull lies under this" before anyone touches it
      const sw = skull.offsetWidth || 280, sh = skull.offsetHeight || 354;
      skW = sw;
      const A = -14 * Math.PI / 180, ca = Math.cos(A), sa = Math.sin(A);   // = .pit-skull's rotate(-14deg)
      const U = 0.70, V = 0.30;                                            // window centre on the sprite: the tooth row
      const cxD = (w / 2 + (U - 0.5) * sw * ca - (V - 0.5) * sh * sa) / DPX;
      const cyD = (h / 2 - 0.02 * sh + (U - 0.5) * sw * sa + (V - 0.5) * sh * ca) / DPX;
      const rx = 0.31 * sw / DPX, ry = 0.15 * sh / DPX, wob = rng(5), Rb = Math.ceil(rx) + 2;
      for (let y = Math.floor(cyD - Rb); y <= cyD + Rb; y++) for (let x = Math.floor(cxD - Rb); x <= cxD + Rb; x++) {
        if (x < 2 || y < 2 || x >= dw || y >= dh) continue;
        const px = x + 0.5 - cxD, py = y + 0.5 - cyD;
        const d = Math.hypot((px * ca + py * sa) / rx, (-px * sa + py * ca) / ry);
        if (d < 0.84 + 0.16 * wob() || (d < 1.1 && wob() < 0.14)) { mask[y * dw + x] = 0; dctx.clearRect(x, y, 1, 1); }
      }
      // progress counts only what is still buried in the middle of the pit (where the skull lies)
      total = 0; cleared = 0;
      for (let y = 0; y < dh; y++) for (let x = 0; x < dw; x++) if (inCore(x, y) && mask[y * dw + x]) total++;
      total = Math.max(1, total);
    }

    function brushAt(cx, cy, R = BR) {
      for (let dy = -R; dy <= R; dy++) {
        const dx = Math.round(Math.sqrt(R * R - dy * dy));
        const y = cy + dy;
        if (y < 0 || y >= dh) continue;
        for (let x = cx - dx; x <= cx + dx; x++) {
          if (x < 0 || x >= dw) continue;
          const i = y * dw + x;
          if (!mask[i]) continue;
          const rim = Math.abs(dx) - Math.abs(x - cx) < 1 || Math.abs(dy) === R;
          if (rim && ((x * 7 + y * 13 + strokes) % 3 === 0)) continue;   // gritty edge
          mask[i] = 0;
          if (inCore(x, y)) cleared++;
          dctx.clearRect(x, y, 1, 1);
        }
      }
    }
    function spawn(x, y, vx, vy) {
      if (RM || parts.length > 180) return;
      for (let k = 0; k < 3; k++) {
        parts.push({
          x: x + (Math.random() - 0.5) * 16, y: y + (Math.random() - 0.5) * 16,
          vx: vx * 0.25 + (Math.random() - 0.5) * 5, vy: -1.5 - Math.random() * 3 + vy * 0.1,
          life: 18 + Math.random() * 22, c: DIRT[(Math.random() * DIRT.length) | 0], s: Math.random() < 0.7 ? 8 : 4
        });
      }
      if (!fxRaf) fxRaf = requestAnimationFrame(stepFx);
    }
    function stepFx() {
      fctx.clearRect(0, 0, fx.width, fx.height);
      parts = parts.filter(p => (p.life -= 1) > 0);
      for (const p of parts) {
        p.vy += 0.35; p.x += p.vx; p.y += p.vy; p.vx *= 0.97;
        fctx.fillStyle = p.c;
        fctx.fillRect(Math.round(p.x / 4) * 4, Math.round(p.y / 4) * 4, p.life < 8 ? 4 : p.s, p.life < 8 ? 4 : p.s);
      }
      fxRaf = parts.length ? requestAnimationFrame(stepFx) : 0;
    }
    function progress() {
      const pc = revealed ? 100 : Math.min(100, Math.round(cleared / total * 100 / NEED));
      pctEl.textContent = pc + '%';
      meter.style.width = pc + '%';
      meterBar.setAttribute('aria-valuenow', String(pc));
      if (!revealed && cleared / total > NEED) finish();
    }
    function finish() {
      if (revealed || !mask) return;
      revealed = true; pressing = false; last = null;
      pit.classList.add('brushing', 'revealed');
      allBtn.setAttribute('aria-disabled', 'true');
      const rest = [];
      for (let i = 0; i < mask.length; i++) if (mask[i]) rest.push(i);
      for (let i = rest.length - 1; i > 0; i--) { const j = (Math.random() * (i + 1)) | 0; [rest[i], rest[j]] = [rest[j], rest[i]]; }
      const end = () => {
        if (!revealed) return;            // reset while the last soil was still falling
        dirt.style.visibility = 'hidden'; done.hidden = false; progress();
        pitStatus.textContent = 'Uncovered: a T. rex skull, find No. 000.';
        done.scrollIntoView({ block: 'nearest', behavior: RM ? 'auto' : 'smooth' });   // the whole card and its button on screen
      };
      if (RM) { mask.fill(0); end(); return; }
      let k = 0;
      const chunk = Math.ceil(rest.length / 14);
      const step = () => {
        if (!revealed) return;
        for (let n = 0; n < chunk && k < rest.length; n++, k++) { mask[rest[k]] = 0; dctx.clearRect(rest[k] % dw, (rest[k] / dw) | 0, 1, 1); }
        if (k < rest.length) setTimeout(step, 40); else end();
      };
      step();
    }
    function reset() {
      revealed = false; pressing = false; last = null; strokes = 0;
      done.hidden = true; pit.classList.remove('brushing', 'revealed');
      allBtn.removeAttribute('aria-disabled');
      parts = []; fctx.clearRect(0, 0, fx.width, fx.height);
      paintDirt(); progress();
      pitStatus.textContent = 'The pit is covered with soil again.';
    }
    function pos(e) {
      const b = pit.getBoundingClientRect();
      return { x: e.clientX - b.left, y: e.clientY - b.top };
    }
    function stroke(e) {
      if (revealed || !mask) return;
      const p = pos(e);
      pit.classList.add('brushing');
      const gx = Math.floor(p.x / DPX), gy = Math.floor(p.y / DPX);
      if (last) {
        const steps = Math.max(1, Math.ceil(Math.hypot(gx - last.gx, gy - last.gy) / 2));
        for (let s = 1; s <= steps; s++) brushAt(Math.round(last.gx + (gx - last.gx) * s / steps), Math.round(last.gy + (gy - last.gy) * s / steps));
        spawn(p.x, p.y, p.x - last.x, p.y - last.y);
      } else brushAt(gx, gy);
      last = { gx, gy, x: p.x, y: p.y };
      strokes++;
      if (strokes % 4 === 0) progress();
    }
    pit.addEventListener('pointerdown', e => {
      if (revealed || e.button !== 0) return;           // primary button, a finger or a pen
      pressing = true; last = null;
      try { pit.setPointerCapture(e.pointerId); } catch (_) { /* pointer already gone */ }
      e.preventDefault();                               // no text selection or image drag while brushing
      if (e.pointerType === 'touch') { fingerAt = pos(e); return; }   // a finger brushes once it moves sideways: an up/down swipe scrolls and never digs
      stroke(e);
    });
    pit.addEventListener('pointermove', e => {
      if (!pressing) return;                            // plain hovering never brushes
      if (fingerAt) {
        const p = pos(e), dx = Math.abs(p.x - fingerAt.x), dy = Math.abs(p.y - fingerAt.y);
        if (dx < 8 || dx < dy) return;                  // not a sideways stroke (yet)
        last = { gx: Math.floor(fingerAt.x / DPX), gy: Math.floor(fingerAt.y / DPX), x: fingerAt.x, y: fingerAt.y };
        fingerAt = null;
      }
      const list = e.getCoalescedEvents ? e.getCoalescedEvents() : [];
      if (list.length > 1) list.forEach(stroke); else stroke(e);
    });
    const up = () => { fingerAt = null; if (!pressing) return; pressing = false; last = null; progress(); };
    pit.addEventListener('pointerup', up);
    pit.addEventListener('pointercancel', up);
    pit.addEventListener('lostpointercapture', up);
    pit.addEventListener('dragstart', e => e.preventDefault());
    allBtn.addEventListener('click', () => { if (!revealed) finish(); });
    resetBtn.addEventListener('click', reset);
    paintDirt();
    // a resize or a turned phone keeps what has been brushed: the old mask is laid over the new grid, centred on the skull
    function repaintKeep() {
      const old = mask, ow = dw, oh = dh, oc = core, oldSw = skW;   // read before painting: the skull has already changed size
      paintDirt();
      if (!old || !strokes || !mask) return;
      const k = skW / oldSw;
      // the counted middle moves and scales with the skull too, so the meter keeps its value
      core = { x0: Math.max(0, dw / 2 + (oc.x0 - ow / 2) * k), x1: Math.min(dw, dw / 2 + (oc.x1 - ow / 2) * k),
               y0: Math.max(0, dh / 2 + (oc.y0 - oh / 2) * k), y1: Math.min(dh, dh / 2 + (oc.y1 - oh / 2) * k) };
      total = 0;
      for (let y = 0; y < dh; y++) for (let x = 0; x < dw; x++) if (inCore(x, y) && mask[y * dw + x]) total++;
      total = Math.max(1, total);
      cleared = 0;
      for (let y = 0; y < dh; y++) {
        const oy = Math.round(oh / 2 + (y + 0.5 - dh / 2) / k - 0.5);
        for (let x = 0; x < dw; x++) {
          const i = y * dw + x;
          if (!mask[i]) continue;
          const ox = Math.round(ow / 2 + (x + 0.5 - dw / 2) / k - 0.5);
          if (ox < 0 || oy < 0 || ox >= ow || oy >= oh || old[oy * ow + ox]) continue;
          mask[i] = 0; dctx.clearRect(x, y, 1, 1);
          if (inCore(x, y)) cleared++;
        }
      }
    }
    let pitW = pit.clientWidth, pitH = pit.clientHeight;
    onResize(pit, () => {
      if (pit.clientWidth < 16 || pit.clientHeight < 16) return;
      if ((Math.abs(pit.clientWidth - pitW) > 2 || Math.abs(pit.clientHeight - pitH) > 2) && !revealed) {
        pitW = pit.clientWidth; pitH = pit.clientHeight; repaintKeep(); progress();
      }
    });
  });
})();
