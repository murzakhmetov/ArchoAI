/* ArchoAI dashboard window: shows what the mobile app shows. Plain JS, no build step, no internet.
   Data comes from /api/state (polled), photos and models from /media/... on the same server. */
(function () {
  'use strict';

  // ---------- texts (EN / RU: the wording of archoai_app/lib/config/localization.dart where the app has it) ----------
  const TEXT = {
    en: {
      server_online: 'Server online', server_offline: 'Server offline',
      latest_scan: 'LATEST SCAN', artifacts: 'ARTIFACTS', air: 'AIR', soil: 'SOIL',
      air_temperature: 'Air Temperature', air_humidity: 'Air Humidity', air_quality: 'Air Quality',
      soil_temperature: 'Soil Temperature', soil_moisture: 'Soil Moisture',
      type: 'Type', material: 'Material', era: 'Era', condition: 'Condition', purpose: 'Purpose',
      size: 'Size (L × W × H)', mm: 'mm', location: 'Location', not_set: 'not set', angles: 'Angles',
      model_made: '3D model is being made...', model_unavailable: '3D model unavailable',
      chip_model: '3D MODEL', chip_making: '3D IN PROGRESS', chip_none: 'NO 3D', new: 'NEW', no_photo: 'No photo',
      just_now: 'Just now', updated_min: (n) => 'Updated ' + n + ' min ago', updated_at: (t) => 'Updated at ' + t,
      updated_on: (d, t) => 'Updated ' + d + ' at ' + t, no_fresh: 'No fresh data',
      no_sensor: 'No sensor data', connect: 'Connect an ArchoAI device',
      load_failed: 'Could not load the data', retry: 'Retry',
      artifacts_failed: 'Could not load the artifacts',
      artifacts_empty: 'There are no artifacts on this server yet.\nScan a find with the scanner or tap the camera button to add the first one.',
      no_key: 'The secret key is missing: run the dashboard as the user that set up the server (it reads supabase/.env, ARCHOAI_SECRET_KEY).',
      box_empty: 'No data from the ESP32 (Box)', box_writes: 'The ESP32 writes its readings to the box_data table',
      box_lives: 'Box data is stored on the server the box is connected to',
      box_no_link: (e) => 'No connection to the data server: ' + e,
      unit_min: 'MIN', unit_max: 'MAX', close: 'Close', model_view: '3D MODEL', photos: 'Photos',
      dash_of: (i, n) => i + ' / ' + n,
    },
    ru: {
      server_online: 'Сервер на связи', server_offline: 'Нет связи с сервером',
      latest_scan: 'ПОСЛЕДНИЙ СКАН', artifacts: 'АРТЕФАКТЫ', air: 'ВОЗДУХ', soil: 'ПОЧВА',
      air_temperature: 'Температура воздуха', air_humidity: 'Влажность воздуха', air_quality: 'Качество воздуха',
      soil_temperature: 'Температура почвы', soil_moisture: 'Влажность почвы',
      type: 'Тип', material: 'Материал', era: 'Эпоха', condition: 'Состояние', purpose: 'Назначение',
      size: 'Размеры (Д × Ш × В)', mm: 'мм', location: 'Местоположение', not_set: 'не указано', angles: 'Ракурсы',
      model_made: '3D модель создаётся...', model_unavailable: '3D модель недоступна',
      chip_model: '3D МОДЕЛЬ', chip_making: '3D СОЗДАЁТСЯ', chip_none: 'НЕТ 3D', new: 'НОВЫЙ', no_photo: 'Нет фото',
      just_now: 'Только что', updated_min: (n) => 'Обновлено ' + n + ' мин назад', updated_at: (t) => 'Обновлено в ' + t,
      updated_on: (d, t) => 'Обновлено ' + d + ' в ' + t, no_fresh: 'Нет свежих данных',
      no_sensor: 'Нет данных с датчиков', connect: 'Подключите устройство ArchoAI',
      load_failed: 'Ошибка загрузки данных', retry: 'Повторить',
      artifacts_failed: 'Не удалось загрузить артефакты',
      artifacts_empty: 'На этом сервере пока нет артефактов.\nОтсканируйте находку сканером или нажмите кнопку с камерой, чтобы добавить первую.',
      no_key: 'Нет секретного ключа: запустите дашборд от пользователя, который настраивал сервер (он читает supabase/.env, ARCHOAI_SECRET_KEY).',
      box_empty: 'Нет данных с ESP32 (Box)', box_writes: 'ESP32 пишет показания в таблицу box_data',
      box_lives: 'Данные Box хранятся на сервере, к которому подключена коробка',
      box_no_link: (e) => 'Нет связи с сервером данных: ' + e,
      unit_min: 'МИН', unit_max: 'МАКС', close: 'Закрыть', model_view: '3D МОДЕЛЬ', photos: 'Фото',
      dash_of: (i, n) => i + ' / ' + n,
    },
  };
  // The app's dictionary for field values (RuStrings.translate); other values are shown as they are.
  const VALUES_RU = {
    Ceramics: 'Керамика', Clay: 'Глина', Glass: 'Стекло', Metal: 'Металл', Gold: 'Золото', Stone: 'Камень',
    Unknown: 'Неизвестно', Good: 'Хорошее', Fair: 'Удовлетворительное', Poor: 'Плохое', Stable: 'Стабильное',
    Broken: 'Повреждено', Critical: 'Критическое', 'Not analyzed': 'Не проанализировано', Storage: 'Хранилище',
    Exhibition: 'Выставка', Restoration: 'Реставрация', Camera: 'Камера', Gallery: 'Галерея',
  };

  // Metric table of the app (sensor_metric.dart): the column, unit, decimals, accent and icon of each card.
  const SPIKE_METRICS = [
    { id: 'air_temperature', column: 'temperature', unit: '°C', decimals: 1, accent: '#00E5FF', icon: 'thermo', group: 'air' },
    { id: 'air_humidity', column: 'humidity', unit: '%', decimals: 1, accent: '#00F5A0', icon: 'drop', group: 'air' },
    { id: 'air_quality', column: 'air_ppm', unit: 'PPM', decimals: 0, accent: '#FFB547', icon: 'air', group: 'air' },
    { id: 'soil_temperature', column: 'soil_temperature', unit: '°C', decimals: 1, accent: '#FF8A5B', icon: 'soilthermo', group: 'soil' },
    { id: 'soil_moisture', column: 'soil_moisture', unit: '%', decimals: 1, accent: '#B4F05A', icon: 'grass', group: 'soil' },
  ];
  const BOX_METRICS = [
    { id: 'air_temperature', column: 'temperature', unit: '°C', decimals: 1, accent: '#00E5FF', icon: 'thermo' },
    { id: 'air_humidity', column: 'humidity', unit: '%', decimals: 1, accent: '#00F5A0', icon: 'drop' },
  ];
  const SPIKE_FRESH_MS = 120000, SPIKE_FUTURE_MS = 300000, BOX_FRESH_MS = 60000;
  const POLL_MS = 3000;

  const ICONS = {
    thermo: 'M14 14.8V5a2 2 0 1 0-4 0v9.8a4 4 0 1 0 4 0z',
    soilthermo: 'M14 14.8V5a2 2 0 1 0-4 0v9.8a4 4 0 1 0 4 0zM18 20h3M18 17h3',
    drop: 'M12 3s6 6.2 6 10.5A6 6 0 0 1 6 13.5C6 9.2 12 3 12 3z',
    air: 'M3 9h10a3 3 0 1 0-3-3M3 15h14a3 3 0 1 1-3 3M3 12h7',
    grass: 'M12 21v-9M12 12c0-4 2-6 6-6 0 4-2 6-6 6zM12 15c0-3-2-5-6-5 0 3 2 5 6 5z',
    cloudoff: 'M3 3l18 18M7 7.5A5 5 0 0 0 7 17h10M10 5.2A5 5 0 0 1 17 8a4 4 0 0 1 3.4 5.8',
    sensoroff: 'M3 3l18 18M8.5 8.5a5 5 0 0 0 0 7M5.6 5.6a9 9 0 0 0 0 12.8M15.5 8.5a5 5 0 0 1 1.5 3.5M18.4 5.6A9 9 0 0 1 21 12',
    camoff: 'M3 3l18 18M9 5h6l1.5 2H20a1 1 0 0 1 1 1v9M3 8v10a1 1 0 0 0 1 1h13M12 9a3.5 3.5 0 0 1 3.5 3.5',
  };

  // ---------- small helpers ----------
  const $ = (sel) => document.querySelector(sel);

  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === false || v == null) continue;
      if (k === 'class') el.className = v;
      else if (k === 'text') el.textContent = v;
      else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? '' : v);
    }
    for (const kid of kids) if (kid != null) el.append(kid);
    return el;
  }

  function svg(tag, attrs, ...kids) {
    const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v);
    for (const kid of kids) el.append(kid);
    return el;
  }

  function icon(name, size) {
    return svg('svg', { viewBox: '0 0 24 24', width: size || 18, height: size || 18, fill: 'none', stroke: 'currentColor',
      'stroke-width': 1.8, 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true', class: 'ico' },
      svg('path', { d: ICONS[name] }));
  }

  function setText(el, value) { if (el.textContent !== value) el.textContent = value; }
  function setAttr(el, name, value) {
    if (value == null || value === '') { if (el.hasAttribute(name)) el.removeAttribute(name); }
    else if (el.getAttribute(name) !== String(value)) el.setAttribute(name, value);
  }
  function setHidden(el, hidden) { if (el.hidden !== hidden) el.hidden = hidden; }
  const pad = (n) => String(n).padStart(2, '0');
  const hhmm = (d) => pad(d.getHours()) + ':' + pad(d.getMinutes());

  // ---------- state ----------
  const app = {
    lang: 'ru', data: null, etag: null, skew: 0, serverOk: false, polling: false, modal: null,
  };

  function loadLang() {
    let saved = null;
    try { saved = localStorage.getItem('archoai_dashboard_lang'); } catch (e) { /* storage may be blocked */ }
    return saved === 'ru' || saved === 'en' ? saved : null;
  }
  function tr(key, ...args) {
    const value = TEXT[app.lang][key];
    return typeof value === 'function' ? value(...args) : value;
  }
  function trValue(value) { return app.lang === 'ru' ? (VALUES_RU[value] || value) : value; }
  const nowMs = () => Date.now() + app.skew;

  // ---------- formatting ----------
  function fmt(value, decimals) {
    return typeof value === 'number' && isFinite(value) ? value.toFixed(decimals) : '--';
  }

  // condition colours as in app_colors.dart conditionColor
  function conditionColor(text) {
    const c = String(text || '').toLowerCase();
    if (c.includes('critical')) return '#FF4757';
    if (c.includes('poor') || c.includes('broken')) return '#FFB547';
    if (c.includes('not analyzed')) return '#6B7280';
    return '#00F5A0';
  }

  function sizeText(a) {
    const sizes = [a.length_mm, a.width_mm, a.height_mm];
    if (!sizes.every((v) => typeof v === 'number' && v > 0)) return null;
    return sizes.map((v) => Math.round(v)).join(' × ') + ' ' + tr('mm');
  }

  function locationText(loc) {
    if (!loc) return null;
    const acc = typeof loc.accuracy === 'number' ? ' (±' + Math.round(loc.accuracy) + ' ' + (app.lang === 'ru' ? 'м' : 'm') + ')' : '';
    return loc.lat.toFixed(5) + ', ' + loc.lon.toFixed(5) + acc;
  }

  function agoText(createdMs, online) {
    const age = Math.max(0, (nowMs() - createdMs) / 1000);
    const mins = Math.max(1, Math.floor(age / 60));
    if (online) return age < 60 ? tr('just_now') : tr('updated_min', mins);
    const d = new Date(createdMs), today = new Date(nowMs());
    let base;
    if (age < 3600) base = tr('updated_min', mins);
    else if (d.toDateString() === today.toDateString()) base = tr('updated_at', hhmm(d));
    else base = tr('updated_on', pad(d.getDate()) + '.' + pad(d.getMonth() + 1), hhmm(d));
    return tr('no_fresh') + '. ' + base;
  }

  // ---------- artifact media (one 3D viewer at a time) ----------
  function disposeViewer(root) {
    for (const v of root.querySelectorAll('model-viewer')) {
      v.removeAttribute('src');
      v.remove();
    }
  }

  function makePhoto(src, cls, lazy) {
    const wrap = h('div', { class: 'photo ' + (cls || '') });
    const placeholder = h('div', { class: 'photo-empty' }, icon('camoff', 28), h('span', { text: tr('no_photo') }));
    wrap.append(placeholder);
    if (src) {
      const img = h('img', { alt: '', decoding: 'async', draggable: 'false' });
      // visibility, not hidden: a lazy image inside display:none would never start loading
      img.addEventListener('load', () => { placeholder.hidden = true; img.style.visibility = ''; });
      img.addEventListener('error', () => { img.style.visibility = 'hidden'; placeholder.hidden = false; });
      img.style.visibility = 'hidden';
      if (lazy) img.loading = 'lazy';
      img.src = src;
      wrap.append(img);
    }
    return wrap;
  }

  function makeViewer(a) {
    const v = document.createElement('model-viewer');
    v.setAttribute('src', a.model_url);
    if (a.image_path) v.setAttribute('poster', a.image_path);
    for (const name of ['auto-rotate', 'camera-controls', 'autoplay']) v.setAttribute(name, '');
    v.setAttribute('shadow-intensity', '0.5');
    v.setAttribute('interaction-prompt', 'none');
    v.setAttribute('alt', a.name || '3D');
    v.style.backgroundColor = '#14141F';
    v.addEventListener('error', () => {
      const wrap = v.parentElement;
      if (wrap && !wrap.querySelector('.mv-error')) wrap.append(h('div', { class: 'mv-error', text: tr('model_unavailable') }));
    });
    return v;
  }

  // The media area of a hero or modal: the 3D viewer when the model is ready (and allowed), else the photo with
  // a "being made" badge. It only rebuilds when what it shows changes.
  function syncMedia(box, a, opts) {
    const wantViewer = a.model_state === 'ready' && opts.viewer !== false;
    const photo = opts.photo != null ? opts.photo : a.image_path;
    const key = a.id + '|' + (wantViewer ? 'v:' + a.model_url : 'p:' + photo) + '|' + (opts.cls || '');
    if (box.dataset.key !== key) {
      disposeViewer(box);
      box.replaceChildren();
      box.dataset.key = key;
      if (wantViewer) box.append(makeViewer(a));
      else box.append(makePhoto(photo, 'photo-big'));
      box.append(h('div', { class: 'making', hidden: true }, h('i', { class: 'spin' }), h('span')));
    }
    const badge = box.querySelector('.making');
    const making = a.model_state === 'making' && !wantViewer;
    setHidden(badge, !making);
    if (making) setText(badge.querySelector('span'), tr('model_made'));
    const err = box.querySelector('.mv-error');
    if (err) setText(err, tr('model_unavailable'));
  }

  // ---------- info fields (hero, modal) ----------
  function infoCell(label, value, color, wide) {
    const v = h('div', { class: 'info-v', text: value });
    if (color) v.style.color = color;
    return h('div', { class: wide ? 'info-c info-wide' : 'info-c' }, h('div', { class: 'info-l', text: label }), v);
  }

  function infoGrid(a) {
    const grid = h('div', { class: 'info' },
      infoCell(tr('type'), trValue(a.type || 'Unknown')),
      infoCell(tr('material'), trValue(a.material || 'Unknown')),
      infoCell(tr('era'), trValue(a.era || 'Unknown')),
      infoCell(tr('condition'), trValue(a.condition || 'Stable'), conditionColor(a.condition || 'Stable')));
    const size = sizeText(a);
    if (size) grid.append(infoCell(tr('size'), size));
    return grid;
  }

  function crackBadge(a) {
    const v = typeof a.crack_percentage === 'number' ? a.crack_percentage : 0;
    return h('span', { class: 'crack', text: v.toFixed(1) + '%' });
  }

  function angleStrip(a, onPick) {
    const photos = a.photo_urls || [];
    if (!photos.length) return null;
    const row = h('div', { class: 'angles-row' });
    photos.forEach((src, i) => {
      const deg = Math.round(i * 360 / photos.length) + '°';
      const btn = h('button', { type: 'button', class: 'angle', 'aria-label': deg }, h('img', { src, alt: '', loading: 'lazy', decoding: 'async', draggable: 'false' }), h('span', { text: deg }));
      btn.addEventListener('click', () => onPick(i));
      row.append(btn);
    });
    return h('div', { class: 'angles' }, h('div', { class: 'angles-t', text: tr('angles') + ': ' + photos.length }), row);
  }

  function detailBlock(a, onPick) {
    const parts = [infoGrid(a)];
    parts.push(h('div', { class: 'line' }, h('b', { text: tr('purpose') + ': ' }), h('span', { text: trValue(a.purpose || 'Unknown') })));
    const loc = locationText(a.location);
    parts.push(h('div', { class: 'line' }, h('b', { text: tr('location') + ': ' }), h('span', { class: loc ? 'mint' : '', text: loc || tr('not_set') })));
    const strip = angleStrip(a, onPick);
    if (strip) parts.push(strip);
    return parts;
  }

  // ---------- hero ----------
  const hero = { root: null, card: null, msg: null, mediaBox: null, sig: null, title: null, crack: null, ribbon: null };

  function buildHero() {
    hero.msg = h('div', { class: 'msg', hidden: true });
    hero.mediaBox = h('div', { class: 'media' });
    hero.ribbon = h('span', { class: 'ribbon', hidden: true });
    hero.title = h('h3', { class: 'name' });
    hero.crackHost = h('span');
    hero.detail = h('div', { class: 'detail' });
    hero.card = h('article', { class: 'glass hero-card', hidden: true },
      h('div', { class: 'media-wrap' }, hero.mediaBox, hero.ribbon),
      h('div', { class: 'body' }, h('div', { class: 'name-row' }, hero.title, hero.crackHost), hero.detail));
    hero.root = $('#hero');
    hero.root.append(hero.msg, hero.card);
    hero.mediaBox.addEventListener('click', (e) => { if (!e.target.closest('model-viewer')) openModal(hero.id); });
  }

  function showMessage(el, iconName, title, text, retry) {
    el.replaceChildren(icon(iconName, 36), h('div', { class: 'msg-t', text: title }), text ? h('div', { class: 'msg-s', text }) : null,
      retry ? h('button', { type: 'button', class: 'btn', text: tr('retry'), onclick: () => poll(true) }) : null);
  }

  function renderHero() {
    const d = app.data, art = d && d.artifacts;
    if (!art || !art.ok || !art.items.length) {
      hero.id = null;
      setHidden(hero.card, true);
      setHidden(hero.msg, false);
      disposeViewer(hero.root);
      hero.mediaBox.dataset.key = '';
      const sig = JSON.stringify([app.lang, art && art.ok, art && art.code, art && art.error, !!d]);
      if (hero.msgSig !== sig) {
        hero.msgSig = sig;
        artifactsMessage(hero.msg);
      }
      return;
    }
    const a = art.items[0];
    hero.id = a.id;
    hero.msgSig = null;
    setHidden(hero.msg, true);
    setHidden(hero.card, false);
    syncMedia(hero.mediaBox, a, { viewer: !app.modal });
    setHidden(hero.ribbon, !a.is_new);
    setText(hero.ribbon, tr('new'));
    setText(hero.title, a.name || '');
    const sig = JSON.stringify([app.lang, a.name, a.type, a.material, a.era, a.condition, a.purpose, a.crack_percentage,
      a.length_mm, a.width_mm, a.height_mm, a.location, a.photo_urls]);
    if (hero.sig !== sig) {
      hero.sig = sig;
      hero.crackHost.replaceChildren(crackBadge(a));
      hero.detail.replaceChildren(...detailBlock(a, () => openModal(a.id)));
    }
  }

  function artifactsMessage(el) {
    const art = app.data && app.data.artifacts;
    if (!app.data) return showMessage(el, 'cloudoff', tr('load_failed'), '', true);
    if (art && !art.ok) {
      const text = art.code === 'no_key' ? tr('no_key') : art.error;
      return showMessage(el, 'cloudoff', art.code === 'no_key' ? tr('artifacts_failed') : tr('artifacts_failed'), text, art.code !== 'no_key');
    }
    showMessage(el, 'sensoroff', '', tr('artifacts_empty'), false);
  }

  // ---------- artifact grid ----------
  const grid = { cards: new Map(), msgSig: null };

  function makeCard(a) {
    const c = { id: a.id, sig: null };
    c.mediaHost = h('div', { class: 'card-media' });
    c.ribbon = h('span', { class: 'ribbon small', hidden: true });
    c.chip = h('span', { class: 'chip3d' }, h('i', { class: 'spin' }), h('span'));
    c.name = h('div', { class: 'card-name' });
    c.crackHost = h('span');
    c.info = h('div', { class: 'info small' });
    c.el = h('article', { class: 'glass card', tabindex: '0', role: 'button' },
      c.mediaHost, c.ribbon, c.chip,
      h('div', { class: 'card-body' }, h('div', { class: 'name-row' }, c.name, c.crackHost), c.info));
    c.el.addEventListener('click', () => openModal(a.id));
    c.el.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openModal(a.id); }
    });
    return c;
  }

  function updateCard(c, a) {
    const media = a.image_path || '';
    if (c.mediaHost.dataset.src !== media) {
      c.mediaHost.dataset.src = media;
      c.mediaHost.replaceChildren(makePhoto(media, '', true));
    }
    setHidden(c.ribbon, !a.is_new);
    setText(c.ribbon, tr('new'));
    const state = a.model_state;
    c.chip.className = 'chip3d ' + (state === 'ready' ? 's-ready' : state === 'making' ? 's-making' : 's-none');
    setText(c.chip.lastChild, state === 'ready' ? tr('chip_model') : state === 'making' ? tr('chip_making') : tr('chip_none'));
    setText(c.name, a.name || '');
    const sig = JSON.stringify([app.lang, a.type, a.material, a.era, a.condition, a.crack_percentage, a.length_mm, a.width_mm, a.height_mm]);
    if (c.sig !== sig) {
      c.sig = sig;
      c.crackHost.replaceChildren(crackBadge(a));
      c.info.replaceChildren(
        infoCell(tr('type'), trValue(a.type || 'Unknown')),
        infoCell(tr('material'), trValue(a.material || 'Unknown')),
        infoCell(tr('era'), trValue(a.era || 'Unknown')),
        infoCell(tr('condition'), trValue(a.condition || 'Stable'), conditionColor(a.condition || 'Stable'), true));
    }
  }

  function renderGrid() {
    const host = $('#grid'), msg = $('#grid-msg');
    const art = app.data && app.data.artifacts;
    const items = art && art.ok ? art.items : [];
    if (!items.length) {
      for (const c of grid.cards.values()) c.el.remove();
      grid.cards.clear();
      setHidden(msg, false);
      const sig = JSON.stringify([app.lang, !!app.data, art && art.ok, art && art.code, art && art.error]);
      if (grid.msgSig !== sig) { grid.msgSig = sig; artifactsMessage(msg); }
      return;
    }
    grid.msgSig = null;
    setHidden(msg, true);
    const seen = new Set();
    items.forEach((a, i) => {
      seen.add(a.id);
      let c = grid.cards.get(a.id);
      if (!c) { c = makeCard(a); grid.cards.set(a.id, c); }
      updateCard(c, a);
      if (host.children[i] !== c.el) host.insertBefore(c.el, host.children[i] || null);
    });
    for (const [id, c] of grid.cards) if (!seen.has(id)) { c.el.remove(); grid.cards.delete(id); }
  }

  // ---------- modal ----------
  const modal = { box: null, media: null, ribbon: null, sig: null, mode: 'model' };

  function openModal(id) {
    if (!id) return;
    app.modal = { id, photo: null };
    modal.sig = null;
    const el = $('#modal');
    el.hidden = false;
    document.body.classList.add('modal-open');
    renderHero();      // frees the hero's viewer: only one exists at a time
    renderModal();
    $('#modal-close').focus();
  }

  function closeModal() {
    if (!app.modal) return;
    app.modal = null;
    disposeViewer($('#modal'));
    $('#modal-body').replaceChildren();
    modal.media = null;
    $('#modal').hidden = true;
    document.body.classList.remove('modal-open');
    renderHero();
  }

  function renderModal() {
    if (!app.modal) return;
    const art = app.data && app.data.artifacts;
    const a = art && art.ok ? art.items.find((x) => x.id === app.modal.id) : null;
    if (!a) { closeModal(); return; }
    const body = $('#modal-body');
    const photos = a.photo_urls || [];
    const picked = app.modal.photo;
    const sig = JSON.stringify([app.lang, a.name, a.type, a.material, a.era, a.condition, a.purpose, a.crack_percentage,
      a.length_mm, a.width_mm, a.height_mm, a.location, photos, picked]);
    if (modal.sig !== sig || !modal.media) {
      modal.sig = sig;
      disposeViewer(body);
      modal.media = h('div', { class: 'media modal-media' });
      modal.ribbon = h('span', { class: 'ribbon', hidden: true });
      const back = picked != null && a.model_state === 'ready'
        ? h('button', { type: 'button', class: 'btn small', text: tr('model_view'), onclick: () => { app.modal.photo = null; renderModal(); } })
        : null;
      const title = h('h3', { class: 'name', id: 'modal-name', text: a.name || '' });
      const side = h('div', { class: 'modal-side' },
        h('div', { class: 'name-row' }, title, crackBadge(a)),
        ...detailBlock(a, (i) => { app.modal.photo = i; renderModal(); }),
        back);
      body.replaceChildren(h('div', { class: 'modal-grid' }, h('div', { class: 'media-wrap' }, modal.media, modal.ribbon), side));
    }
    setHidden(modal.ribbon, !a.is_new);
    setText(modal.ribbon, tr('new'));
    const showPhoto = picked != null && photos[picked] ? photos[picked] : null;
    syncMedia(modal.media, a, { viewer: showPhoto == null, photo: showPhoto || a.image_path, cls: String(picked) });
  }

  // ---------- metrics ----------
  function smoothPath(points, w, h2) {
    if (points.length < 2) return '';
    const xs = points.map((_, i) => i / (points.length - 1) * w);
    const min = Math.min(...points), max = Math.max(...points), span = max - min || 1;
    const ys = points.map((v) => max === min ? h2 / 2 : h2 - 3 - (v - min) / span * (h2 - 6));
    let d = 'M' + xs[0].toFixed(2) + ',' + ys[0].toFixed(2);
    for (let i = 0; i < points.length - 1; i++) {
      const p0 = i ? i - 1 : i, p3 = i + 2 < points.length ? i + 2 : i + 1, k = 0.35 / 3 * 1.0;
      const c1x = xs[i] + (xs[i + 1] - xs[p0]) * k, c1y = ys[i] + (ys[i + 1] - ys[p0]) * k;
      const c2x = xs[i + 1] - (xs[p3] - xs[i]) * k, c2y = ys[i + 1] - (ys[p3] - ys[i]) * k;
      const clamp = (y) => Math.min(h2, Math.max(0, y));
      d += ' C' + c1x.toFixed(2) + ',' + clamp(c1y).toFixed(2) + ' ' + c2x.toFixed(2) + ',' + clamp(c2y).toFixed(2) + ' ' +
        xs[i + 1].toFixed(2) + ',' + ys[i + 1].toFixed(2);
    }
    return d;
  }

  let gradientCount = 0;
  function makeMetricCard(m, titleKey) {
    const gid = 'g' + (++gradientCount);
    const c = { m };
    c.value = h('span', { class: 'mv' });
    c.unit = h('span', { class: 'mu', text: m.unit });
    c.unit.style.color = m.accent;
    c.title = h('span', { class: 'mt' });
    c.line = svg('path', { fill: 'none', stroke: m.accent, 'stroke-width': 2, 'vector-effect': 'non-scaling-stroke', 'stroke-linecap': 'round' });
    c.area = svg('path', { fill: 'url(#' + gid + ')', stroke: 'none' });
    c.dot = h('i', { class: 'spark-dot' });
    c.dot.style.background = m.accent;
    c.spark = svg('svg', { viewBox: '0 0 200 44', preserveAspectRatio: 'none', class: 'spark', 'aria-hidden': 'true' },
      svg('defs', {}, (() => {
        const g = svg('linearGradient', { id: gid, x1: 0, y1: 0, x2: 0, y2: 1 });
        g.append(svg('stop', { offset: '0', 'stop-color': m.accent, 'stop-opacity': '0.2' }), svg('stop', { offset: '1', 'stop-color': m.accent, 'stop-opacity': '0' }));
        return g;
      })()), c.area, c.line);
    c.min = h('span'); c.max = h('span');
    c.sparkWrap = h('div', { class: 'spark-wrap', hidden: true }, c.spark, c.dot, h('div', { class: 'minmax' }, c.min, c.max));
    const tile = h('span', { class: 'tile' }, icon(m.icon, 16));
    tile.style.color = m.accent;
    tile.style.background = m.accent + '1A';
    c.body = h('div', { class: 'mbody' }, h('div', { class: 'mhead' }, tile, c.title),
      h('div', { class: 'mvalue' }, c.value, c.unit), c.sparkWrap);
    c.el = h('div', { class: 'glass metric' }, c.body);
    c.titleKey = titleKey;
    return c;
  }

  function updateMetric(c, rows, stale) {
    const m = c.m;
    const last = rows.length ? rows[rows.length - 1] : null;
    setText(c.title, tr(c.titleKey));
    setText(c.value, last ? fmt(last[m.column], m.decimals) : '--');
    c.body.classList.toggle('stale', !!stale);
    const points = rows.map((r) => r[m.column]).filter((v) => typeof v === 'number' && isFinite(v)).slice(-20);
    const sig = points.join(',');
    if (c.sig !== sig) {
      c.sig = sig;
      const show = points.length >= 2;
      setHidden(c.sparkWrap, !show);
      if (show) {
        const d = smoothPath(points, 200, 44);
        c.line.setAttribute('d', d);
        c.area.setAttribute('d', d + ' L200,44 L0,44 Z');
        const min = Math.min(...points), max = Math.max(...points), span = max - min || 1;
        const y = max === min ? 22 : 44 - 3 - (points[points.length - 1] - min) / span * 38;
        // The chart is 44 px tall (style.css .spark) at the top of the wrapper; a percentage would count
        // the min/max row below it too and put a low last point on those labels.
        c.dot.style.top = y + 'px';
        setText(c.min, tr('unit_min') + ': ' + min.toFixed(1));
        setText(c.max, tr('unit_max') + ': ' + max.toFixed(1));
      }
    }
  }

  const spike = { built: false, sig: null, cards: [] };
  const box = { built: false, sig: null, cards: [] };

  function sectionTitle(iconName, key, id) {
    return h('div', { class: 'sec' }, icon(iconName, 14), h('span', { 'data-key': key, id, text: tr(key) }));
  }

  function sensorState(part, freshMs, futureMs) {
    const rows = part && part.ok ? part.rows : [];
    const last = rows.length ? rows[rows.length - 1] : null;
    const created = last ? Date.parse(last.created_at) : NaN;
    const age = nowMs() - created;
    const online = !!last && age >= -futureMs && age < freshMs;
    return { rows, last, created, online };
  }

  function renderSpike() {
    const root = $('#spike');
    const part = app.data && app.data.spike;
    const st = sensorState(part, SPIKE_FRESH_MS, SPIKE_FUTURE_MS);
    let kind = 'data';
    if (!app.data || !part.ok) kind = 'error';
    else if (!st.rows.length) kind = 'empty';
    const sig = kind + '|' + app.lang + '|' + (kind === 'error' ? (part && part.error) : '');
    if (spike.sig !== sig) {
      spike.sig = sig;
      spike.cards = [];
      if (kind === 'error') {
        const m = h('div', { class: 'msg' });
        showMessage(m, 'cloudoff', tr('load_failed'), part ? part.error : '', true);
        root.replaceChildren(m);
      } else if (kind === 'empty') {
        const m = h('div', { class: 'msg' });
        showMessage(m, 'sensoroff', tr('no_sensor'), tr('connect'), false);
        root.replaceChildren(m);
      } else {
        spike.ago = h('div', { class: 'ago' });
        const air = h('div', { class: 'mgrid' });
        const soil = h('div', { class: 'mgrid' });
        for (const m of SPIKE_METRICS) {
          const c = makeMetricCard(m, m.id);
          spike.cards.push(c);
          (m.group === 'air' ? air : soil).append(c.el);
        }
        root.replaceChildren(spike.ago, sectionTitle('air', 'air'), air, sectionTitle('grass', 'soil'), soil);
      }
    }
    if (kind !== 'data') return;
    setText(spike.ago, agoText(st.created, st.online));
    spike.ago.classList.toggle('stale-t', !st.online);
    for (const el of root.querySelectorAll('.sec span')) setText(el, tr(el.dataset.key));
    for (const c of spike.cards) updateMetric(c, st.rows, !st.online);
  }

  function renderBox() {
    const root = $('#box');
    const part = app.data && app.data.box;
    const st = sensorState(part, BOX_FRESH_MS, SPIKE_FUTURE_MS);
    let kind = 'data';
    if (!app.data || !part.ok) kind = 'error';
    else if (!st.rows.length) kind = 'empty';
    const sig = kind + '|' + app.lang + '|' + (kind === 'error' ? (part && part.error) : '');
    if (box.sig !== sig) {
      box.sig = sig;
      box.cards = [];
      if (kind === 'error') {
        const m = h('div', { class: 'msg' });
        showMessage(m, 'cloudoff', tr('box_no_link', part ? part.error : ''), '', false);
        root.replaceChildren(m);
      } else if (kind === 'empty') {
        const m = h('div', { class: 'msg' });
        showMessage(m, 'sensoroff', tr('box_empty'), tr('box_writes') + '. ' + tr('box_lives'), false);
        root.replaceChildren(m);
      } else {
        box.banner = h('div', { class: 'banner', hidden: true }, icon('cloudoff', 16), h('span'));
        const wrap = h('div', { class: 'mgrid' });
        for (const m of BOX_METRICS) {
          const c = makeMetricCard(m, m.id);
          box.cards.push(c);
          wrap.append(c.el);
        }
        root.replaceChildren(box.banner, wrap);
      }
    }
    if (kind !== 'data') return;
    setHidden(box.banner, st.online);
    if (!st.online) setText(box.banner.lastChild, agoText(st.created, false));
    for (const c of box.cards) updateMetric(c, st.rows, !st.online);
  }

  // ---------- header, language, clock ----------
  function renderChrome() {
    document.documentElement.lang = app.lang;
    setText($('#hero-title'), tr('latest_scan'));
    setText($('#grid-title'), tr('artifacts'));
    const chip = $('#server-chip');
    chip.classList.toggle('chip-off', !app.serverOk);
    chip.classList.toggle('chip-on', app.serverOk);
    setText($('#server-text'), app.serverOk ? tr('server_online') : tr('server_offline'));
    for (const b of document.querySelectorAll('.lang button')) b.classList.toggle('on', b.dataset.lang === app.lang);
    setAttr($('#modal-close'), 'aria-label', tr('close'));
  }

  function tickClock() {
    const d = new Date();
    setText($('#clock-time'), hhmm(d) + ':' + pad(d.getSeconds()));
    setText($('#clock-date'), pad(d.getDate()) + '.' + pad(d.getMonth() + 1) + '.' + d.getFullYear());
  }

  function renderAll() {
    renderChrome();
    renderHero();
    renderGrid();
    renderSpike();
    renderBox();
    renderModal();
  }

  // ---------- polling ----------
  async function poll(now) {
    if (app.polling) return;
    app.polling = true;
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), 8000);
    try {
      const headers = app.etag ? { 'If-None-Match': app.etag } : {};
      const res = await fetch('/api/state', { headers, cache: 'no-store', signal: ctl.signal });
      if (res.status === 200) {
        const data = await res.json();
        app.etag = res.headers.get('ETag');
        app.skew = Date.parse(data.now) - Date.now();
        if (!app.lang_saved && !app.langSet) { app.lang = data.lang_default === 'en' ? 'en' : 'ru'; app.langSet = true; }
        app.data = data;
        app.serverOk = true;
      } else if (res.status === 304) {
        app.serverOk = true;
      } else {
        throw new Error('HTTP ' + res.status);
      }
    } catch (e) {
      app.serverOk = false;   // keep the last data on screen
    } finally {
      clearTimeout(timer);
      app.polling = false;
    }
    renderAll();
    if (!now) schedule();
  }

  let pollTimer = null;
  function schedule() { clearTimeout(pollTimer); pollTimer = setTimeout(() => poll(false), POLL_MS); }

  // ---------- start ----------
  function setLang(lang) {
    app.lang = lang;
    app.lang_saved = true;
    try { localStorage.setItem('archoai_dashboard_lang', lang); } catch (e) { /* storage may be blocked */ }
    hero.sig = null; modal.sig = null;
    for (const c of grid.cards.values()) c.sig = null;
    spike.sig = null; box.sig = null;
    renderAll();
  }

  function start() {
    const saved = loadLang();
    if (saved) { app.lang = saved; app.lang_saved = true; }
    buildHero();
    for (const b of document.querySelectorAll('.lang button')) b.addEventListener('click', () => setLang(b.dataset.lang));
    $('#modal-close').addEventListener('click', closeModal);
    $('#modal').addEventListener('click', (e) => { if (e.target.id === 'modal') closeModal(); });
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeModal(); });
    tickClock();
    setInterval(tickClock, 1000);
    setInterval(() => { if (app.data) { renderSpike(); renderBox(); } }, 10000);
    renderAll();
    poll(false);
  }

  start();
})();
