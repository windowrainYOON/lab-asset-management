/* Lab web app (served by the lab server, a Cloudflare Worker). Talks only to its /api.
 * All data on screen is set with textContent (never parsed as HTML). */
(function () {
  'use strict';

  var API = (window.LAB_CONFIG || {}).apiUrl || '';
  var DAYS = ['일', '월', '화', '수', '목', '금', '토'];
  var KEEP = 400 * 24 * 3600; // cookie life (seconds), refreshed on every visit

  // ---------- icons (static markup only) ----------
  var I = {
    clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    cal: '<rect x="4" y="5.5" width="16" height="14.5" rx="2.5"/><path d="M4 10h16M8.5 3.5v4M15.5 3.5v4"/>',
    scope: '<path d="M9 4h4l1 6h-6z"/><path d="M11 10v4M7 20h10M9 20c0-3 1-5 3-6M14 14a4 4 0 0 1 3 4"/>',
    check: '<rect x="4.5" y="4.5" width="15" height="15" rx="3"/><path d="m8.5 12 2.5 2.5 4.5-5"/>',
    flask: '<path d="M9.5 3.5h5M10 3.5v6L5 18.5a1.5 1.5 0 0 0 1.3 2h11.4a1.5 1.5 0 0 0 1.3-2L14 9.5v-6"/><path d="M7.5 15h9"/>',
    mega: '<path d="M4 10v4h3l7 4V6l-7 4z"/><path d="M17.5 9.5a3.5 3.5 0 0 1 0 5"/>',
    cart: '<path d="M3.5 5h2l2 10h10l2-7H7"/><circle cx="9" cy="19" r="1.3"/><circle cx="16.5" cy="19" r="1.3"/>',
    won: '<rect x="3.5" y="6" width="17" height="12" rx="2.5"/><circle cx="12" cy="12" r="2.5"/><path d="M6.5 9v6M17.5 9v6"/>',
    nfc: '<path d="M7 8a6 6 0 0 1 0 8M10 6a9 9 0 0 1 0 12M13 4a12 12 0 0 1 0 16"/>',
    person: '<circle cx="12" cy="8.5" r="3.5"/><path d="M5 20a7 7 0 0 1 14 0"/>',
    refresh: '<path d="M19 12a7 7 0 1 1-2.1-5"/><path d="M19 4.5v4h-4"/>',
    lock: '<rect x="5.5" y="10.5" width="13" height="9.5" rx="2"/><path d="M8.5 10.5V8a3.5 3.5 0 0 1 7 0v2.5"/>',
    back: '<path d="M15 5l-7 7 7 7"/>',
    bigcheck: '<circle cx="12" cy="12" r="10"/><path d="m7.5 12.3 3 3 6-6.3"/>',
    bigwarn: '<circle cx="12" cy="12" r="10"/><path d="M12 7v6M12 16.5v.5"/>',
    bigmoon: '<circle cx="12" cy="12" r="10"/><path d="M14.5 7.2a5.2 5.2 0 1 0 2.3 7.6 4.3 4.3 0 0 1-2.3-7.6z"/>',
    chevr: '<path d="m9 5 7 7-7 7"/>',
    chevl: '<path d="m15 5-7 7 7 7"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    trash: '<path d="M4 7h16M9.5 7V5a1 1 0 0 1 1-1h3a1 1 0 0 1 1 1v2M6 7l.8 12a1.6 1.6 0 0 0 1.6 1.5h7.2a1.6 1.6 0 0 0 1.6-1.5L18 7"/><path d="M10 11v6M14 11v6"/>',
    tick: '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
    grid: '<rect x="4" y="4" width="7" height="7" rx="2"/><rect x="13" y="4" width="7" height="7" rx="2"/><rect x="4" y="13" width="7" height="7" rx="2"/><rect x="13" y="13" width="7" height="7" rx="2"/>',
    send: '<path d="M12 19V6M6.5 11.5 12 6l5.5 5.5"/>',
    search: '<circle cx="11" cy="11" r="6.5"/><path d="m20 20-4.4-4.4"/>',
    box: '<path d="M4 7.5 12 4l8 3.5v9L12 20l-8-3.5z"/><path d="M4 7.5 12 11l8-3.5M12 11v9"/>',
    plane: '<path d="M4 12 20 4l-5 16-3-6.5z"/><path d="m12 13.5 3.5-4"/>',
    tray: '<path d="M4 13.5h4l1.5 2.5h5l1.5-2.5h4"/><path d="M4 13.5 6.5 6h11l2.5 7.5V19H4z"/><path d="M12 4.5v6M9.5 8.5 12 11l2.5-2.5"/>'
  };
  function icon(name, cls) {
    var s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    s.setAttribute('class', cls || 'hig-icon');
    s.setAttribute('viewBox', '0 0 24 24');
    s.setAttribute('aria-hidden', 'true');
    s.innerHTML = I[name];
    return s;
  }
  function chevron() {
    var s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    s.setAttribute('class', 'hig-list__chevron');
    s.setAttribute('viewBox', '0 0 8 14');
    s.setAttribute('aria-hidden', 'true');
    s.innerHTML = '<path d="M1 1l6 6-6 6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>';
    return s;
  }

  // ---------- DOM helper: el('div.a.b', {attr}, children...) ----------
  function el(spec, attrs) {
    var parts = spec.split('.');
    var node = document.createElement(parts[0] || 'div');
    if (parts.length > 1) node.className = parts.slice(1).join(' ');
    var kids = [].slice.call(arguments, 2);
    if (attrs && (typeof attrs !== 'object' || attrs.nodeType || Array.isArray(attrs))) { kids.unshift(attrs); attrs = null; }
    for (var k in attrs || {}) {
      var v = attrs[k];
      if (v === null || v === undefined || v === false) continue;
      if (k.slice(0, 2) === 'on') node.addEventListener(k.slice(2), v);
      else if (k === 'style') node.setAttribute('style', v);
      else if (k === 'value') node.value = v;
      else if (k === 'checked') node.checked = !!v;
      else node.setAttribute(k, v === true ? '' : v);
    }
    (function add(list) {
      list.forEach(function (c) {
        if (c === null || c === undefined || c === false) return;
        if (Array.isArray(c)) add(c);
        else node.appendChild(c.nodeType ? c : document.createTextNode(String(c)));
      });
    })(kids);
    return node;
  }

  // ---------- storage: cookie + localStorage, never expires while used ----------
  function cookieGet(k) {
    var m = document.cookie.match(new RegExp('(?:^|; )' + k + '=([^;]*)'));
    return m ? decodeURIComponent(m[1]) : '';
  }
  function store(k, v) {
    if (v === undefined) {
      var c = cookieGet(k), l = '';
      try { l = localStorage.getItem(k) || ''; } catch (e) { /* private mode */ }
      return c || l;
    }
    var secure = location.protocol === 'https:' ? '; Secure' : '';
    if (v === null) {
      document.cookie = k + '=; Max-Age=0; Path=/; SameSite=Lax' + secure;
      try { localStorage.removeItem(k); } catch (e) { /* ignore */ }
      return '';
    }
    document.cookie = k + '=' + encodeURIComponent(v) + '; Max-Age=' + KEEP + '; Path=/; SameSite=Lax' + secure;
    try { localStorage.setItem(k, v); } catch (e) { /* ignore */ }
    return v;
  }
  function deviceId() {
    var d = store('lab_device');
    if (!/^[A-Za-z0-9_-]{8,64}$/.test(d)) {
      var b = new Uint8Array(12);
      crypto.getRandomValues(b);
      d = 'd' + Array.prototype.map.call(b, function (x) { return ('0' + x.toString(16)).slice(-2); }).join('');
    }
    return store('lab_device', d);
  }
  function refreshStore() {
    ['lab_device', 'lab_key', 'lab_member'].forEach(function (k) { var v = store(k); if (v) store(k, v); });
  }

  // ---------- server ----------
  function api(action, data) {
    var body = Object.assign({ action: action, device: deviceId(), key: store('lab_key'), member: store('lab_member') }, data || {});
    if (!API) return Promise.reject(new Error('서버 주소가 아직 없어요 (config.js).'));
    return fetch(API, { method: 'POST', body: JSON.stringify(body), headers: { 'Content-Type': 'text/plain;charset=utf-8' } })
      .then(function (r) { return r.json(); }, function () { throw new Error('인터넷 연결을 확인해 주세요.'); })
      .then(function (res) {
        if (res.ok) { afterWrite(action); return res; }
        if (res.code === 'need_pin') { store('lab_key', null); boot(); }
        else if (res.code === 'need_member') { store('lab_member', null); boot(); }
        var e = new Error(res.error || '문제가 생겼어요.');
        e.code = res.code; e.owner = res.owner;
        throw e;
      });
  }
  /** Writes that may touch someone else's item: ask once, then send again with confirm. */
  function write(action, data, verb) {
    return api(action, data).catch(function (e) {
      if (e.code !== 'confirm') throw e;
      return ask(e.owner + '님의 항목이에요', '그래도 ' + (verb || '바꿀') + '까요? 누가 바꿨는지 기록에 남아요.', verb === '취소할' || verb === '지울' ? '확인' : '바꾸기', verb === '취소할' || verb === '지울')
        .then(function (yes) {
          if (!yes) { var x = new Error(''); x.code = 'cancelled'; throw x; }
          return api(action, Object.assign({ confirm: true }, data));
        });
    });
  }

  // ---------- saved data: read once, show at once, refresh on pull / after 5 min / after my edits ----------
  var CACHE_KEY = 'lab_cache_v1';
  var STALE_MS = 5 * 60 * 1000;
  var READS = ['home', 'attendance.month', 'schedule.range', 'equipment.list', 'reservation.list', 'work.board',
               'request.list', 'notice.list', 'notice.get', 'order.list', 'budget.lab', 'budget.mine', 'work.guide', 'stock.search', 'leave.list'];
  // a write → the saved answers it can change (dropped, so the screen asks the server again)
  var TOUCHES = { reservation: ['reservation.', 'home', 'schedule.'], notice: ['notice.', 'home'], order: ['order.', 'home'],
                  tap: ['home', 'attendance.'], request: ['request.', 'home'], work: ['work.', 'home', 'request.'],
                  leave: ['home', 'schedule.', 'attendance.'], link: ['home'] };
  var saved = readSaved();
  var tracking = null;   // keys a screen's fetcher asked for
  var bypass = false;    // true while a refresh is fetching (skip the saved answers)
  function readSaved() {
    try {
      var c = JSON.parse(localStorage.getItem(CACHE_KEY) || 'null');
      if (c && c.member === store('lab_member') && c.items) return c.items;
    } catch (e) { /* private mode or broken: start empty */ }
    return {};
  }
  var saveTimer = null;
  function writeSaved() {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(function () {
      try { localStorage.setItem(CACHE_KEY, JSON.stringify({ member: store('lab_member'), items: saved })); } catch (e) { /* full: memory only */ }
    }, 300);
  }
  function ckey(action, data) { return action + ' ' + JSON.stringify(data || {}); }
  function putSaved(k, data) { saved[k] = { t: Date.now(), d: data }; writeSaved(); }
  function dropSaved(prefixes) {
    Object.keys(saved).forEach(function (k) { if (!prefixes || prefixes.some(function (p) { return k.indexOf(p) === 0; })) delete saved[k]; });
    writeSaved();
  }
  function afterWrite(action) {
    if (READS.indexOf(action) >= 0 || action === 'members' || action === 'batch' || action === 'enter') return;
    if (action === 'pick' || action === 'cache.clear') return dropSaved(null);
    var t = TOUCHES[action.split('.')[0]];
    if (t) dropSaved(t);
  }
  /** A read through the saved answers. Same answer as api() but instant when it was read before. */
  function cached(action, data, extra) {
    var k = ckey(action, data);
    if (tracking) tracking.push(k);
    var hit = saved[k];
    if (hit && !bypass) return Promise.resolve(hit.d);
    return api(action, extra ? Object.assign({}, data || {}, extra) : data).then(function (r) {
      var before = saved[k];
      putSaved(k, r);
      if (action === 'notice.get' && !(before && before.d.notice && before.d.notice.readers.indexOf(store('lab_member')) >= 0)) markNoticeRead(data.id);
      return r;
    });
  }
  /** Opening a notice marks it read on the server: mirror that in the saved lists instead of asking again. */
  function markNoticeRead(id) {
    Object.keys(saved).forEach(function (k) {
      var d = saved[k].d;
      if (k.indexOf('notice.list') === 0) (d.notices || []).forEach(function (n) { if (n.id === id) n.read = true; });
      if (k.indexOf('home') === 0 && d.notices) {
        var was = (d.notices.latest || []).concat([]).filter(function (n) { return n.id === id && !n.read; }).length;
        (d.notices.latest || []).forEach(function (n) { if (n.id === id) n.read = true; });
        if (was && d.notices.unread) d.notices.unread--;
      }
    });
    writeSaved();
  }
  function oldest(keys) {
    var t = Infinity;
    keys.forEach(function (k) { if (saved[k] && saved[k].t < t) t = saved[k].t; });
    return t === Infinity ? Date.now() : t;
  }
  function fetchedText(t) {
    var d = new Date(t), now = new Date();
    var h = d.getHours(), when = (h < 12 ? '오전 ' : '오후 ') + ((h + 11) % 12 + 1) + ':' + pad(d.getMinutes());
    var day = ymdOf(d) === ymdOf(now) ? '' : ymdOf(d) === addDays(ymdOf(now), -1) ? '어제 ' : (d.getMonth() + 1) + '월 ' + d.getDate() + '일 ';
    return day + when + '에 받음';
  }
  /** What the app reads when it opens. home (the first screen) comes first; the rest follow in one call.
   * Keys match the screens' own reads, so a tab opened later shows at once. */
  function openingCalls() {
    var t = todayYmd(), mon = addDays(t, -((dateOf(t).getDay() + 6) % 7));
    return [['home'], ['schedule.range', { from: mon, to: addDays(mon, 6) }],
      ['reservation.list', { from: t, to: t }], ['reservation.list', { from: t, to: addDays(t, 30) }], ['work.board'],
      ['request.list'], ['notice.list'], ['order.list'], ['budget.lab', { limit: 8 }]];
  }
  function readAll(calls) {
    calls = calls || openingCalls();
    return api('batch', { calls: calls.map(function (c) { return { action: c[0], data: c[1] || {} }; }) }).then(function (r) {
      r.results.forEach(function (x, i) { if (x && x.ok) putSaved(ckey(calls[i][0], calls[i][1]), x); });
    }, function (e) {
      if (e.code !== 'bad_request') throw e;
      // a server that has no batch yet: the same reads one by one, side by side
      return Promise.all(calls.map(function (c) {
        return api(c[0], c[1]).then(function (x) { putSaved(ckey(c[0], c[1]), x); }, function () {});
      }));
    });
  }

  // ---------- dates ----------
  function pad(n) { return ('0' + n).slice(-2); }
  function ymdOf(d) { return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()); }
  function todayYmd() { return ymdOf(new Date()); }
  /** 'YYYY-MM-DD…' → Date. A missing or broken value (older server code, a blank cell) falls back to today
   * so one bad field never takes a whole screen down. */
  function dateOf(ymd) {
    var p = /^(\d{4})-(\d{1,2})-(\d{1,2})/.exec(String(ymd || ''));
    if (!p) { var t = new Date(); return new Date(t.getFullYear(), t.getMonth(), t.getDate()); }
    return new Date(+p[1], +p[2] - 1, +p[3]);
  }
  function addDays(ymd, n) { var d = dateOf(ymd); d.setDate(d.getDate() + n); return ymdOf(d); }
  function dow(ymd) { return DAYS[dateOf(ymd).getDay()]; }
  function longDay(ymd) { var d = dateOf(ymd); return (d.getMonth() + 1) + '월 ' + d.getDate() + '일 ' + DAYS[d.getDay()] + '요일'; }
  function shortDay(ymd) { var d = dateOf(ymd); return (d.getMonth() + 1) + '월 ' + d.getDate() + '일 (' + DAYS[d.getDay()] + ')'; }
  function nowStamp() { var d = new Date(); return ymdOf(d) + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes()); }
  function hm(stamp) { return String(stamp || '').slice(11, 16); }
  function won(n) { return n === null || n === undefined || isNaN(n) ? '' : Number(n).toLocaleString('ko-KR') + '원'; }

  // ---------- pieces ----------
  var app = document.getElementById('app');
  var state = { route: '', refresh: null, busy: false };

  function status(kind, text, plain) {
    return el('span.hig-status.hig-status--' + kind + (plain ? '.hig-status--plain' : ''), el('span.hig-status__dot'), text);
  }
  function sectionHeader(text, trail) { return el('div.hig-section-header.sh', text, trail ? el('span', trail) : null); }
  function footnote(text) { return el('div.hig-section-footer.foot', text); }
  function iconButton(name, label, onclick) {
    return el('button.hig-button.hig-button--icon.hig-button--plain', { 'aria-label': label, onclick: onclick }, icon(name));
  }
  function textButton(text, onclick, strong) {
    return el('button.hig-button.hig-button--plain.txtbtn', { onclick: onclick, style: strong ? 'font-weight:600' : null }, text);
  }
  function navbar(title, lead, trail) {
    return el('nav.hig-navbar.hig-glass.topbar', el('div.hig-navbar__leading', lead), el('div.hig-navbar__title', title),
      el('div.hig-navbar__trailing', trail));
  }
  function backButton(to) { return iconButton('back', '뒤로', function () { go(to); }); }
  function row(o) {
    var kids = [];
    if (o.icon) kids.push(el('span.tile', { style: 'background:' + (o.color || 'var(--accent)') }, icon(o.icon)));
    if (o.lead) kids.push(o.lead);
    kids.push(el('span.hig-list__text', el('span.hig-list__title' + (o.accent ? '.acc' : '') + (o.danger ? '.danger' : ''), o.title),
      o.sub ? el('span.hig-list__subtitle' + (o.wrap ? '.wrap-sub' : ''), o.sub) : null));
    if (o.detail !== undefined && o.detail !== '') kids.push(o.detail && o.detail.nodeType ? o.detail : el('span.hig-list__detail.num', o.detail));
    if (o.trail) kids.push(o.trail);
    if (o.onclick) kids.push(chevron());
    return el('li.hig-list__row', { 'data-interactive': o.onclick ? true : null, onclick: o.onclick,
      style: o.sub && o.rich !== false ? 'min-height:var(--hig-row-rich)' : null }, kids);
  }
  function list(rows) { return el('ul.hig-list.m', rows); }

  // ---------- new components (draft): UnitDots · StageTrack · Ring · LaneTiles ----------
  var ORDER_STATE_CLS = { '요청': 'info', '주문함': 'warning', '입고됨': 'success' };
  var ORDER_STEP = { '요청': 1, '주문함': 2, '입고됨': 3 };
  /** One dot per thing, oldest first. items: [{state, fresh, faded, empty}] */
  function unitDots(items, label, big) {
    return el('span.hig-units' + (big ? '.hig-units--lg' : ''), { role: 'img', 'aria-label': label || items.length + '개' }, items.map(function (u) {
      return el('i.hig-units__dot' + (u.empty ? '.is-empty' : '.is-' + (ORDER_STATE_CLS[u.state] || u.state || 'success')) + (u.fresh ? '.is-new' : '') + (u.faded ? '.is-faded' : ''));
    }));
  }
  /** 요청 → 주문함 → 입고: three dots, filled up to the current step in that state's colour. */
  function stageTrack(state) {
    var n = ORDER_STEP[state] || 0;
    return el('span.hig-stage.hig-stage--' + (ORDER_STATE_CLS[state] || 'neutral'), { role: 'img', 'aria-label': state + ' 단계' },
      [1, 2, 3].map(function (i) { return [i > 1 ? el('b' + (i <= n ? '.on' : '')) : null, el('i' + (i <= n ? '.on' : ''))]; }));
  }
  /** A small capacity ring (SwiftUI Gauge .accessoryCircularCapacity): value of max, text in the middle. */
  function ring(value, max, text, warn) {
    var r = 22.5, c = 2 * Math.PI * r, p = max ? Math.min(1, value / max) : 0;
    var s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    s.setAttribute('viewBox', '0 0 52 52'); s.setAttribute('aria-hidden', 'true');
    s.innerHTML = '<circle cx="26" cy="26" r="' + r + '" class="hig-ring__track"/><circle cx="26" cy="26" r="' + r + '" class="hig-ring__fill" stroke-dasharray="' + (c * p).toFixed(1) + ' ' + c.toFixed(1) + '"/>';
    return el('span.hig-ring' + (warn ? '.is-warning' : ''), { role: 'img', 'aria-label': value + '/' + max }, s, el('span.hig-ring__value', text == null ? String(value) : text));
  }
  var LANES = [
    { key: 'doing', icon: 'box', short: '진행 중', name: '내가 주문 진행 중', empty: '입고를 기다리는 주문이 없어요.' },
    { key: 'mine', icon: 'plane', short: '내 요청', name: '내가 주문 요청함', empty: '아직 안 끝난 내 요청이 없어요.' },
    { key: 'incoming', icon: 'tray', short: '들어온 요청', name: '나에게 들어온 요청', empty: '나에게 들어온 주문 요청이 없어요.' }];
  function daysSince(ymd) { return ymd ? Math.round((dateOf(todayYmd()) - dateOf(ymd)) / 864e5) : 0; }
  /** Three number tiles that pick one group; the dots under each number are its orders (faded = arrived lately). */
  function laneTiles(groups, sel, onpick) {
    return el('div.hig-trio.hig-trio--tabs', { role: 'tablist' }, LANES.map(function (l) {
      var g = groups[l.key] || { open: [], arrived: 0 };
      var dots = [];
      for (var i = 0; i < g.arrived; i++) dots.push({ state: '입고됨', faded: true });
      g.open.slice().reverse().forEach(function (o) { dots.push({ state: o.state, fresh: l.key === 'incoming' && daysSince(o.date) <= 1 }); });
      return el('button.hig-trio__tile', { type: 'button', role: 'tab', 'aria-selected': l.key === sel ? 'true' : 'false', onclick: function () { onpick(l.key === sel ? '' : l.key); } },
        el('span.hig-trio__label', icon(l.icon, 'hig-icon hig-icon--small'), l.short),
        el('span.hig-trio__count' + (g.open.length ? '' : '.is-zero'), String(g.open.length)),
        unitDots(dots, l.name + ' ' + g.open.length + '건' + (g.arrived ? ', 최근 입고 ' + g.arrived + '건' : '')));
    }));
  }
  /** One order in a group: who/when for that group, and the steps it has gone through. */
  function laneRow(o, lane) {
    var me = store('lab_member');
    var sub, age = '', late = false;
    if (lane === 'incoming') { sub = o.requester + ' · ' + whenText(o.date); age = daysSince(o.date); late = age > 3; age = age ? age + '일째' : '오늘'; }
    else if (lane === 'doing') { sub = (samePerson(o.requester, me) ? '내가 직접 주문' : o.requester + ' 요청') + ' · ' + (o.ordered ? shortDay(o.ordered).replace(/ \(.\)$/, '') + ' 주문' : '주문서 대기'); age = o.ordered ? (daysSince(o.ordered) ? daysSince(o.ordered) + '일째' : '오늘') : ''; }
    else { sub = '담당 ' + (o.owner || '주문 담당') + ' · ' + (o.state === '주문함' ? (o.ordered ? shortDay(o.ordered).replace(/ \(.\)$/, '') + ' 주문함' : '주문함') : whenText(o.date) + ' 요청'); age = o.state === '요청' ? '' : (o.ordered && daysSince(o.ordered) ? daysSince(o.ordered) + '일째' : ''); }
    return row({ lead: el('span.lane-dot.is-' + (ORDER_STATE_CLS[o.state] || 'neutral')), title: o.item, sub: sub,
      trail: el('span.lane-end' + (late ? '.is-late' : ''), stageTrack(o.state), age ? el('span', age) : null),
      onclick: function () { go('order/' + o.id); } });
  }
  function samePerson(a, b) { a = String(a || '').trim().toLowerCase(); b = String(b || '').trim().toLowerCase(); return !!a && a === b; }
  /** {doing:{open,arrived}, …} from a full order list (each order carries .lane from the server). */
  function lanesFromOrders(orders) {
    var g = { doing: { open: [], arrived: 0 }, mine: { open: [], arrived: 0 }, incoming: { open: [], arrived: 0 } };
    (orders || []).forEach(function (o) { if (!o.lane || !g[o.lane]) return; if (o.state === '입고됨') g[o.lane].arrived++; else g[o.lane].open.push(o); });
    return g;
  }
  function lanesFromBrief(b) {
    var g = {};
    LANES.forEach(function (l) { g[l.key] = { open: Array.isArray(b[l.key]) ? b[l.key] : [], arrived: (b.arrived || {})[l.key] || 0 }; });
    return g;
  }
  function firstLane(g) { return g.incoming.open.length ? 'incoming' : g.doing.open.length ? 'doing' : g.mine.open.length ? 'mine' : 'incoming'; }
  function chips(options, value, onpick) {
    return el('div.hig-filterbar', options.map(function (o) {
      return el('button.hig-chip.hig-chip--choice', { 'aria-pressed': o[0] === value ? 'true' : 'false', onclick: function () { onpick(o[0]); } }, o[1]);
    }));
  }
  /** wrap.mark(value, busy) moves the selection without a redraw; busy dims the control while a save runs. */
  function segmented(options, value, onpick) {
    var items = options.map(function (o) {
      return el('button.hig-segmented__item', { type: 'button', role: 'radio', 'aria-checked': o[0] === value ? 'true' : 'false', onclick: function () { onpick(o[0]); } }, o[1]);
    });
    var group = el('div.hig-segmented.hig-segmented--full', { role: 'radiogroup' }, items);
    var wrap = el('div.seg-wrap', group);
    wrap.mark = function (v, busy) {
      items.forEach(function (b, i) { b.setAttribute('aria-checked', options[i][0] === v ? 'true' : 'false'); });
      group.classList.toggle('is-busy', !!busy);
      group.setAttribute('aria-busy', busy ? 'true' : 'false');
    };
    return wrap;
  }
  function formRow(label, control, hint) {
    return el('div.hig-form-row', el('label.hig-form-row__label', label), el('div.hig-form-row__control', control),
      hint ? el('div.hig-form-row__hint', hint) : null);
  }
  function select(options, value) {
    var s = el('select.hig-select__native', options.map(function (o) {
      return el('option', { value: o[0], selected: String(o[0]) === String(value) ? true : null }, o[1]);
    }));
    var wrap = el('div.hig-select', s);
    var chev = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    chev.setAttribute('class', 'hig-select__chev'); chev.setAttribute('viewBox', '0 0 24 24');
    chev.innerHTML = '<path d="m7.5 9.5 4.5-4.5 4.5 4.5M7.5 14.5l4.5 4.5 4.5-4.5"/>';
    wrap.appendChild(chev);
    wrap.input = s;
    return wrap;
  }
  function spinner() { return el('div.loading', el('div.hig-spinner')); }
  function toast(text) {
    var t = el('div.toast', { role: 'status' }, text);
    document.body.appendChild(t);
    setTimeout(function () { t.remove(); }, 2600);
  }
  function ask(title, message, okText, destructive) {
    return new Promise(function (resolve) {
      var scrim = el('div.hig-scrim');
      function done(v) { scrim.remove(); box.remove(); resolve(v); }
      var box = el('div.hig-alert', { role: 'alertdialog' },
        el('div.hig-alert__main', el('div.hig-alert__body', el('div.hig-alert__title', title), message ? el('div.hig-alert__message', message) : null)),
        el('div.hig-alert__actions',
          el('button.hig-alert__action', { onclick: function () { done(false); } }, '취소'),
          el('button.hig-alert__action' + (destructive ? '.hig-alert__action--destructive' : '.hig-alert__action--default'), { onclick: function () { done(true); } }, okText || '확인')));
      document.body.appendChild(scrim);
      document.body.appendChild(box);
    });
  }
  function tell(title, message) {
    return new Promise(function (resolve) {
      var scrim = el('div.hig-scrim');
      var box = el('div.hig-alert', { role: 'alertdialog' },
        el('div.hig-alert__main', el('div.hig-alert__body', el('div.hig-alert__title', title), message ? el('div.hig-alert__message', message) : null)),
        el('div.hig-alert__actions', el('button.hig-alert__action.hig-alert__action--default', { onclick: function () { scrim.remove(); box.remove(); resolve(); } }, '확인')));
      document.body.appendChild(scrim);
      document.body.appendChild(box);
    });
  }
  function failed(e) { if (e && e.code !== 'cancelled' && e.message) tell('저장하지 못했어요', e.message); }

  /** A bottom sheet with 취소 / title / 저장. save() returns a promise; resolve closes. */
  function sheet(title, body, save, saveText) {
    var scrim = el('div.hig-scrim', { onclick: close });
    var err = el('p.err');
    var saveBtn = textButton(saveText || '저장', function () {
      err.textContent = '';
      saveBtn.disabled = true;
      Promise.resolve().then(save).then(function (ok) { if (ok !== false) close(); })
        .catch(function (e) { if (e && e.code !== 'cancelled') err.textContent = e.message; })
        .then(function () { saveBtn.disabled = false; });
    }, true);
    var box = el('div.hig-sheet.app-sheet', { role: 'dialog', 'aria-label': title }, el('div.hig-sheet__grabber'),
      el('div.sheet-bar', textButton('취소', close), el('span.sheet-t', title), saveBtn), body, err);
    function close() { scrim.remove(); box.remove(); }
    document.body.appendChild(scrim);
    document.body.appendChild(box);
    return { close: close, error: err };
  }

  // 2026-12-18: 재고 찾기 has its own tab; 업무 lives in 연구실
  var TABS = [['home', 'grid', '요약'], ['schedule', 'cal', '일정'], ['res', 'scope', '예약'], ['stock', 'search', '재고 찾기'], ['lab', 'flask', '연구실']];
  var TAB_OF = { home: 'home', me: 'home', schedule: 'schedule', res: 'res', eq: 'res', work: 'lab', guides: 'lab',
                 lab: 'lab', stock: 'stock', today: 'lab', notices: 'lab', notice: 'lab', orders: 'lab', order: 'lab', budget: 'lab', ledger: 'lab' };
  function tabbar(sel) {
    return el('div.hig-tabbar.hig-glass.tabbar', { role: 'tablist' }, TABS.map(function (t) {
      return el('a.hig-tab', { role: 'tab', href: '#/' + t[0], 'aria-selected': t[0] === sel ? 'true' : 'false' }, icon(t[1], 'hig-icon hig-icon--large'), t[2]);
    }));
  }

  /** Render a screen: parts = [top..., content...]. */
  function screen(parts, opts) {
    opts = opts || {};
    app.textContent = '';
    var view = el('main.view' + (opts.tab === false ? '.notab' : ''), parts);
    app.appendChild(view);
    if (opts.tab !== false) app.appendChild(tabbar(TAB_OF[state.route.split('/')[0]] || 'home'));
    if (!opts.keepScroll) window.scrollTo(0, 0);
    return view;
  }
  /** Load data then render. Saved answers show at once; otherwise a spinner first, an error with retry on failure.
   * state.refresh = 'pull' | 'quiet': ask the server again for this screen's reads only and redraw in place
   * (nothing changes on screen until the new answer is in, and nothing is redrawn when it is the same). */
  function load(top, fetcher, render, opts) {
    opts = opts || {};
    var route = state.route;
    var mode = state.refresh;
    state.refresh = null;
    var keys = [];
    tracking = keys; bypass = !!mode;
    var before = null;
    var p;
    try { p = fetcher(); } finally { tracking = null; bypass = false; }
    if (mode) before = JSON.stringify(keys.map(function (k) { return saved[k] && saved[k].d; }));
    var holder = null;
    if (!mode) {
      holder = el('div', spinner());
      screen([top, holder], opts);
    }
    var done = p.then(function (data) {
      if (state.route !== route) return;
      var cap = keys.length && top ? el('div.fetched', fetchedText(oldest(keys))) : null;
      if (mode) {
        var cur = document.querySelector('main.view .fetched');
        if (cur && cap) cur.textContent = cap.textContent;
        var same = JSON.stringify(keys.map(function (k) { return saved[k] && saved[k].d; })) === before;
        if (same || uiBusy()) return;
        holder = el('div');
        screen([top, holder], Object.assign({}, opts, { keepScroll: true }));
      } else holder.textContent = '';
      holder.appendChild(el('div', cap, render(data)));
      if (!mode && keys.length && Date.now() - oldest(keys) > STALE_MS) setTimeout(function () { refresh('quiet'); }, 0);
    }).catch(function (e) {
      if (state.route !== route || e.code === 'need_pin' || e.code === 'need_member') return;
      if (mode) { if (mode === 'pull') toast(e.message || '새로 받지 못했어요'); return; }
      holder.textContent = '';
      holder.appendChild(el('div', el('p.empty-note', e.message),
        el('div.bottom-act', el('button.hig-button.hig-button--full', { onclick: function () { route_(); } }, '다시 시도'))));
    });
    state.loading = done;
    return done;
  }
  function largeTitle(text, trail) { return el('div.lt-row', el('h1.hig-large-title', text), trail || null); }

  // ---------- first visit: Google account → lab password → member ----------
  // The password and member steps come only for a Google account the server has not linked yet. The login
  // account may differ from the member's mail address (mail still goes to the address in the members list).
  var GOOGLE_ID = (window.LAB_CONFIG || {}).googleClientId || '';
  function steps(n) {
    var d = el('div.steps', { role: 'img', 'aria-label': '3단계 중 ' + n + '단계' });
    for (var i = 1; i <= 3; i++) d.appendChild(el(i <= n ? 'i.on' : 'i'));
    return d;
  }
  function signedIn(r) {
    store('lab_key', r.key);
    store('lab_member', r.member);
    toast(r.member + '님, 반가워요');
    boot();
  }
  function withGsi(ok, fail) {
    if (window.google && google.accounts && google.accounts.id) return ok();
    var s = document.createElement('script');
    s.src = 'https://accounts.google.com/gsi/client';
    s.async = true;
    s.onload = ok;
    s.onerror = fail;
    document.head.appendChild(s);
  }
  function googleScreen() {
    var spot = el('div.gsi');
    var err = el('p.err');
    screen([steps(1), el('div.reg', el('span.reg-ic', icon('person')), el('h2.nt', { style: 'text-align:center' }, '연구실 웹앱'),
      el('p.reg-p', '먼저 Google 계정으로 로그인해요. 어떤 Google 계정이든 괜찮아요.')), el('div.bottom-act', spot, err)], { tab: false });
    withGsi(function () {
      google.accounts.id.initialize({ client_id: GOOGLE_ID, callback: function (resp) {
        err.textContent = '';
        var restart = restartLink;
        restartLink = false;
        api('google', { credential: resp.credential, restart: restart }).then(function (r) {
          if (r.key) { store('lab_wait', null); signedIn(r); }
          else if (r.step === 'wait') linkWaitScreen(r);
          else if (store('lab_wait')) linkRejectedScreen(r.ticket, r.email);   // was waiting, now back at the password: rejected
          else googlePinScreen(r.ticket, r.email);
        }).catch(function (e) { err.textContent = e.message; });
      } });
      google.accounts.id.renderButton(spot, { theme: 'outline', size: 'large', text: 'continue_with', shape: 'rectangular',
        width: Math.min(400, spot.clientWidth || 320), locale: 'ko' });
    }, function () { err.textContent = 'Google 로그인을 불러오지 못했어요. 인터넷 연결을 확인해 주세요.'; });
  }
  function googlePinScreen(ticket, email) {
    var input = el('input.hig-input', { type: 'password', autocomplete: 'current-password', inputmode: 'text', 'aria-label': '비밀번호' });
    var err = el('p.err');
    var btn = el('button.hig-button.hig-button--prominent.hig-button--full.big', { type: 'submit' }, '다음');
    var form = el('form.hig-form.regf', { onsubmit: function (ev) {
      ev.preventDefault();
      err.textContent = '';
      btn.disabled = true;
      api('google.pin', { ticket: ticket, pin: input.value }).then(googleMemberScreen)
        .catch(function (e) { err.textContent = e.message; input.select(); })
        .then(function () { btn.disabled = false; });
    } }, formRow('비밀번호', input, '연구실 공지나 담당자에게 물어보세요'), err, el('div.bottom-act', btn));
    screen([steps(2), el('div.reg', el('span.reg-ic', icon('lock')), el('h2.nt', { style: 'text-align:center' }, '연구실 비밀번호'),
      el('p.reg-p', '연구실 사람인지 확인해요.'), el('span.who', email)), form], { tab: false });
    setTimeout(function () { input.focus(); }, 50);
  }
  function googleMemberScreen(r) {
    var chosen = r.suggest || '';
    var label = function () { return chosen ? chosen + '(으)로 시작' : '이름을 골라 주세요'; };
    var btn = el('button.hig-button.hig-button--prominent.hig-button--full.big', { disabled: !chosen, onclick: function () {
      btn.disabled = true;
      api('google.link', { ticket: r.ticket, member: chosen }).then(function (x) { if (x.key) signedIn(x); else linkWaitScreen(x); })
        .catch(function (e) { tell('연결하지 못했어요', e.message); btn.disabled = false; });
    } }, label());
    var ul = el('ul.hig-list.m.pick');
    r.members.forEach(function (m) {
      var li = el('li.hig-list__row', { 'data-interactive': true, onclick: function () {
        chosen = m.name;
        [].forEach.call(ul.children, function (x) { var c = x.querySelector('.chk'); if (c) c.remove(); });
        li.appendChild(icon('tick', 'hig-icon chk'));
        btn.disabled = false;
        btn.textContent = label();
      } }, el('span.hig-list__title', m.name));
      if (m.linked) li.appendChild(el('span.hig-list__detail', '다른 계정 연결됨'));
      if (m.name === chosen) li.appendChild(icon('tick', 'hig-icon chk'));
      ul.appendChild(li);
    });
    screen([steps(3), el('div.reg', { style: 'padding-top:20px' }, el('h2.nt', { style: 'text-align:center' }, '누구신가요?'),
      el('p.reg-p', '이 Google 계정을 고른 이름에 연결해요. 메일은 구성원 목록의 주소로 가요.')),
      ul, el('div.bottom-act', btn)], { tab: false });
  }

  // A Google account that is not the member's own address waits for a manager (2026-12-21).
  var restartLink = false;   // 처음부터 다시: the next Google sign-in asks for the password and name again
  function linkWaitScreen(r) {
    store('lab_wait', r.email || '1');
    screen([steps(3), el('div.reg', el('span.reg-ic', icon('clock')), el('h2.nt', { style: 'text-align:center' }, '매니저 승인을 기다려요'),
      el('p.reg-p', r.member + '(으)로 연결해 달라고 매니저에게 알렸어요. 승인되면 바로 들어갈 수 있어요.'), r.email ? el('span.who', r.email) : null),
      el('div.bottom-act',
        el('button.hig-button.hig-button--prominent.hig-button--full.big', { type: 'button', onclick: function () { googleScreen(); } }, '승인됐는지 확인'),
        el('p.reg-p', { style: 'margin-top:14px' }, '버튼을 누르면 Google 로그인을 한 번 더 해요. 다른 이름을 골랐다면 처음부터 다시 하세요.'),
        el('button.hig-button.hig-button--full', { type: 'button', style: 'margin-top:12px', onclick: function () {
          restartLink = true; store('lab_wait', null); googleScreen();
        } }, '처음부터 다시'))], { tab: false });
  }
  function linkRejectedScreen(ticket, email) {
    store('lab_wait', null);
    screen([steps(2), el('div.reg', el('span.reg-ic', { style: 'background:var(--label-secondary)' }, icon('lock')),
      el('h2.nt', { style: 'text-align:center' }, '연결이 승인되지 않았어요'),
      el('p.reg-p', '매니저가 이 요청을 거절했어요. 연구실 사람이 맞다면 매니저에게 직접 물어본 뒤 다시 해 주세요.'), el('span.who', email)),
      el('div.bottom-act', el('button.hig-button.hig-button--prominent.hig-button--full.big', { type: 'button',
        onclick: function () { googlePinScreen(ticket, email); } }, '비밀번호부터 다시'))], { tab: false });
  }
  /** A manager's 요약, on top while there are any: new Google accounts asking to be linked. */
  function linkRequests(links) {
    var rows = [];
    links.forEach(function (x) {
      rows.push(row({ icon: 'person', color: 'var(--orange)', title: x.name + '(으)로 연결 요청', wrap: true,
        sub: [x.email + ' · ' + String(x.at || '').slice(5, 16), el('br'), x.note] }));
      var busy = function (b) { [].forEach.call(b.parentNode.querySelectorAll('button'), function (y) { y.disabled = true; }); };
      var decide = function (action, done) {
        return function (e) {
          busy(e.currentTarget);
          api(action, { email: x.email }).then(function () { toast(done); refresh('quiet'); },
            function (er) { tell('처리하지 못했어요', er.message); refresh('quiet'); });
        };
      };
      rows.push(el('li.hig-list__row', { style: 'justify-content:flex-end' },
        el('button.hig-button.hig-button--sm.duty-btn.gray', { type: 'button', onclick: decide('link.reject', '거절했어요') }, '거절'),
        el('button.hig-button.hig-button--sm.hig-button--prominent.duty-btn', { type: 'button', onclick: decide('link.approve', x.name + '(으)로 연결했어요') }, '승인')));
    });
    return [sectionHeader('새 계정 연결', el('span.hig-badge', String(links.length))), list(rows),
      footnote('비밀번호를 맞힌 Google 계정이에요. 모르는 계정이면 거절하세요. 승인하면 그 사람으로 웹앱과 데스크톱 앱을 모두 쓸 수 있어요.')];
  }

  // ---------- a tag tap ----------
  // kind: in (오늘 출근) · out (오늘 퇴근) · out_y (어제 퇴근) · already · text. choices: kinds the person can switch to.
  var KIND_LABEL = { 'in': '출근', out: '퇴근', out_y: '어제 퇴근' };
  function tapScreen(tag) {
    load(null, function () { return api('tap', tag); }, function (r) {
      if (r.briefing) putSaved(ckey('home'), Object.assign({ ok: true }, r.briefing));
      return tapResult(r);
    }, { tab: false }).then(null, null);
  }
  function tapResult(r) {
    var holder = el('div');
    function draw(r) {
      var out = r.kind === 'out' || r.kind === 'out_y';
      var warn = r.kind === 'text' || r.late === 'late';
      var title = { 'in': '출근 기록됨', out: '퇴근 기록됨', out_y: '어제 퇴근 기록됨', already: '이미 출근했어요', text: '그대로 뒀어요' }[r.kind] || '';
      var who = store('lab_member') + ' · ' + shortDay(r.day) + (out && r.inTime ? ' ' + r.inTime + ' 출근' : '');
      var badge = null;
      if (r.kind === 'out_y' && r.lateLeave) badge = status('info', '늦은 퇴근 · 오늘 지각 감안');
      else if (r.kind === 'in' || r.kind === 'already') {
        badge = r.late === 'late' ? status('warning', '지각') : r.late === 'excused' ? status('info', '감안 · 전날 늦은 퇴근') : status('success', '정시 출근');
      }
      var seg = null;
      if (r.choices && r.choices.length) {
        var shown = r.kind === 'already' ? 'in' : r.kind;
        seg = el('div.m.pick-kind', el('div.lbl', '이 태그를'),
          el('div.hig-segmented.hig-segmented--full', { role: 'radiogroup', 'aria-label': '출근 또는 퇴근' }, r.choices.map(function (k) {
            var label = k === 'in' && r.choices.indexOf('out_y') >= 0 ? '오늘 출근' : KIND_LABEL[k];
            return el('button.hig-segmented__item', { role: 'radio', 'aria-checked': String(k === shown), onclick: function (e) {
              if (k === shown) return;
              var bar = e.currentTarget.parentNode;
              [].forEach.call(bar.children, function (b) { b.disabled = true; });
              api('tap.switch', { kind: k }).then(function (n) { draw(n); toast(KIND_LABEL[k] + '으로 바꿨어요'); },
                function (err) { [].forEach.call(bar.children, function (b) { b.disabled = false; }); failed(err); });
            } }, label);
          })));
      }
      var note;
      if (r.kind === 'out_y') note = '08:30 전에 찍으면 어제 퇴근으로 잡아요.' + (r.lateLeave ? ' 오늘 출근은 늦어도 지각으로 세지 않아요.' : '');
      else if (r.kind === 'out') note = '나중에 다시 찍으면 더 늦은 시각으로 바뀌어요.';
      else if (r.kind === 'in' && r.late === 'excused') note = '전날 늦게 퇴근해서 지각으로 세지 않아요.';
      else if (r.kind === 'in' || r.kind === 'already') note = '새벽 늦게 퇴근하는 날엔 나갈 때 한 번 더 찍어 주세요. 다음날 지각을 감안해 드려요.';
      else note = r.message;
      if (seg) note += ' 잘못 잡혔으면 위에서 바꿔 주세요.';
      holder.textContent = '';
      var b = r.briefing;
      if (!b) {   // a server without the 데일리 브리핑 yet: the big result as before
        holder.appendChild(el('div',
          el('div.tap', icon(out ? 'bigmoon' : warn ? 'bigwarn' : 'bigcheck', 'bigok' + (out ? ' night' : warn ? ' warn' : '')),
            el('div.tap-t', title),
            r.time ? el('div.tap-time', r.time) : el('div.tap-time', { style: 'font-size:34px;line-height:44px' }, r.text || ''),
            el('div.tap-who', who), badge),
          seg, footnote(note),
          el('div.bottom-act', el('button.hig-button.hig-button--prominent.hig-button--full.big', { onclick: function () { go('home'); } }, '홈으로'))));
        return;
      }
      holder.appendChild(el('div',
        el('div.bf-head', icon(out ? 'bigmoon' : warn ? 'bigwarn' : 'bigcheck', 'bigok' + (out ? ' night' : warn ? ' warn' : '')),
          el('div.bf-tx', el('div.bf-t', title),
            r.time ? el('div.bf-time', r.time) : el('div.bf-time.word', r.text || ''),
            el('div.bf-who', who), badge ? el('div.bf-badge', badge) : null)),
        seg, footnote(note),
        briefingView(b, r.kind),
        el('div.bottom-act', el('button.hig-button.hig-button--prominent.hig-button--full.big', { onclick: function () {
          go('home');
          setTimeout(function () { refresh('quiet'); }, 50);
        } }, '요약 전체 보기'))));
    }
    draw(r);
    return [holder];
  }


  // ---------- 데일리 브리핑: the tap answer carries my 요약, shown under the result ----------
  function sourceText(src) {
    if (!src) return '';
    return src.kind === 'brief' ? hm(src.made) + '에 만든 요약 + 방금 찍은 기록' : '방금 계산한 요약';
  }
  function arr(v) { return Array.isArray(v) ? v : []; }
  function errNote(v) { return v && v.error ? el('p.empty-note.sm', v.error) : null; }
  function scheduleRow(i) {
    var day = String(i.start).slice(0, 10);
    var time = i.allDay ? '종일' : hm(i.start) + '–' + hm(i.end);
    var extra = i.kind === 'reservation' ? i.purpose : i.calendar;
    return row({ icon: i.kind === 'reservation' ? 'scope' : 'cal', color: i.kind === 'reservation' ? '#0a84ff' : '#5856d6', title: i.title,
      sub: time + (extra ? ' · ' + extra : ''), trail: i.live ? el('span.pill.green', '진행 중') : null,
      onclick: function () { go(i.kind === 'reservation' ? 'res/' + day : 'schedule'); } });
  }
  function onDay(items, day) {
    return items.filter(function (i) { var s = String(i.start).slice(0, 10), e = String(i.end || i.start).slice(0, 10); return s <= day && e >= day; });
  }
  function briefingView(b, kind) {
    var out = [el('div.bf-src', icon('clock', 'hig-icon hig-icon--small'), sourceText(b.source))];
    var a = b.attendance || {};
    var today = a.today || todayYmd();   // the server's day (same as the 요약)
    if (kind === 'out') {   // leaving: tomorrow first
      var tm = b.tomorrow || addDays(today, 1);
      out.push(sectionHeader('내일 미리보기', shortDay(tm)));
      var ts = onDay(arr(b.schedule), tm);
      out.push(subHead('내일 내 일정', ts.length));
      out.push(errNote(b.schedule) || (ts.length ? list(ts.map(scheduleRow)) : el('p.empty-note.sm', '내일 일정이 없어요.')));
      var td = arr(b.duties).filter(function (t) { return t.date === tm; });
      if (td.length) {
        out.push(subHead('내일 당번', td.length));
        out.push(list(td.map(function (t) { return row({ icon: 'check', color: '#34c759', title: t.project || t.title, sub: '내일 내 차례', onclick: function () { go('work'); } }); })));
      }
      var left = arr(b.asks).filter(function (x) { return x.toMe && !x.acked; });
      if (left.length || arr(b.requests).length) {
        out.push(subHead('남은 요청', left.length + arr(b.requests).length));
        if (left.length) out.push(el('ul.rq-list', left.map(askRow)));
        if (arr(b.requests).length) out.push(list(arr(b.requests).map(orderAskRow)));
      }
      return el('div', out);
    }
    // 2026-12-10: the tap shows only my own things, for managers too (연구실 오늘 is on the 연구실 tab)
    if (!a.error) out.push(el('div.stats',
      el('div.stat', el('span.stat-n', String((a.stats || {}).present || 0), el('small', '일')), el('span.stat-l', '이번 달 출근')),
      el('div.stat', el('span.stat-n', String((a.stats || {}).late || 0), el('small', '회')), el('span.stat-l', '지각')),
      el('div.stat', el('span.stat-n', String(myLeftToday(b)), el('small', '개')), el('span.stat-l', '오늘 내 일'))));
    out.push(sectionHeader('오늘 브리핑'));
    var sch = upcoming(onDay(arr(b.schedule), today));
    out.push(subHead('오늘 내 일정', sch.length));
    out.push(errNote(b.schedule) || (sch.length ? list(sch.map(scheduleRow)) : el('p.empty-note.sm', '오늘 남은 내 일정이 없어요.')));
    var duty = arr(b.duties).filter(function (t) { return t.date === today || t.overdue; });
    if (duty.length) {
      out.push(subHead('오늘 당번', duty.length));
      out.push(list(duty.map(function (t) {
        return row({ icon: 'check', color: t.overdue ? '#ff3b30' : '#34c759', title: t.project || t.title, danger: t.overdue,
          sub: t.overdue ? shortDay(t.date) + ' · 끝나지 않음' : '오늘 내 차례' + (t.title && t.title !== t.project ? ' · ' + t.title : ''),
          onclick: function () { go('work'); } });
      })));
    }
    var asks = arr(b.asks), orders = arr(b.requests);
    if (asks.length || orders.length) {
      out.push(subHead('나에게 온 요청', asks.length + orders.length));
      if (asks.length) out.push(el('ul.rq-list', asks.map(askRow)));
      if (orders.length) out.push(list(orders.map(orderAskRow)));
    }
    var n = b.notices || {};
    var unread = (n.latest || []).filter(function (x) { return !x.read; });
    if (unread.length) {
      out.push(subHead('공지', '안 읽음 ' + n.unread + '건'));
      out.push(list(unread.map(function (x) {
        return row({ icon: 'mega', color: '#ff375f', title: x.title, sub: x.author + ' · ' + whenText(x.date),
          trail: el('span.udot.in'), onclick: function () { go('notice/' + x.id); } });
      })));
    }
    return el('div', out);
  }
  function orderAskRow(o) {
    // state colours as everywhere else: 요청 blue · 주문함 orange · 입고 green
    return row({ icon: 'cart', color: '#ff9500', title: o.item, sub: '주문 요청 · ' + o.requester + ' · ' + whenText(o.date),
      trail: status(STATE_KIND[o.state] || 'neutral', o.state, true), onclick: function () { go('order/' + o.id); } });
  }
  /** 오늘 내 일 (stat): what is left for me today — my 당번 turn going on now, 업무 요청 and order requests
   * to me. Notices are not counted. */
  function myLeftToday(b) {
    var t = (b.attendance || {}).today || todayYmd();
    var duty = arr(b.duties).filter(function (d) {
      if (d.done || d.overdue) return false;
      if (d.unit === 'asneeded') return d.state === 'mine';
      var from = d.from || d.date, to = d.to || from;
      return from <= t && t <= to;
    }).length;
    var asks = arr(b.asks).filter(function (x) { return x.toMe !== false && !x.acked; }).length;
    var o3 = b.orders3 && !b.orders3.error ? arr(b.orders3.incoming).length : arr(b.requests).length;
    return duty + asks + o3;
  }
  /** A manager's first block: the lab today. */
  function labView(lab) {
    var out = [sectionHeader('연구실 오늘', '매니저')];
    var at = lab.attendance || {};
    if (at.error) out.push(el('p.empty-note.sm', at.error));
    else {
      out.push(el('div.stats',
        el('div.stat', el('span.stat-n', String(at.present || 0), el('small', '/' + (at.total || 0))), el('span.stat-l', '출근')),
        el('div.stat', el('span.stat-n', String(arr(at.late).length), el('small', '명')), el('span.stat-l', '지각')),
        el('div.stat', el('span.stat-n', String(arr(at.leave).length), el('small', '명')), el('span.stat-l', '휴가 등'))));
      var rows = [];
      if (arr(at.none).length) rows.push(row({ icon: 'person', color: '#8e8e93', title: '아직 기록 없음', sub: at.none.join(' · '), wrap: true }));
      if (arr(at.late).length) rows.push(row({ icon: 'clock', color: '#ff9500', title: '지각', sub: at.late.join(' · ') }));
      if (arr(at.leave).length) rows.push(row({ icon: 'cal', color: '#5856d6', title: '휴가 등', sub: at.leave.map(function (x) { return x.name + ' · ' + x.text; }).join(', ') }));
      if (rows.length) out.push(list(rows));
    }
    var sc = lab.schedule || {};
    if (sc.error) out.push(el('p.empty-note.sm', sc.error));
    else {
      var ev = arr(sc.events), rs = sc.reservations || {};
      out.push(subHead('연구실 오늘 일정', ev.length + (rs.count ? 1 : 0)));
      var srows = ev.map(function (i) {
        return row({ icon: 'cal', color: '#5856d6', title: i.title, sub: (i.allDay ? '종일' : hm(i.start) + '–' + hm(i.end)) + (i.calendar ? ' · ' + i.calendar : ''),
          onclick: function () { go('schedule'); } });
      });
      if (rs.count) srows.push(row({ icon: 'scope', color: '#0a84ff', title: arr(rs.equipment).map(function (e) { return e.name + ' ' + e.count; }).join(' · '),
        sub: '장비 예약 ' + rs.count + '건' + (rs.from ? ' · ' + rs.from + '–' + rs.to : ''), onclick: function () { go('res'); } }));
      out.push(srows.length ? list(srows) : el('p.empty-note.sm', '오늘 연구실 일정이 없어요.'));
    }
    var bu = lab.budget || {};
    if (!bu.error) {
      out.push(subHead('예산', bu.round ? bu.round.label + ' 랩비 회차' : null));
      var brows = [row({ icon: 'won', color: '#34c759', title: '잔액', sub: bu.asOf ? shortDay(bu.asOf) + ' 장부 기준' : null, detail: won(bu.balance), onclick: function () { go('budget'); } })];
      if (bu.round) brows.push(row({ icon: 'won', color: '#34c759', title: '랩비 낸 사람 ' + bu.round.paid + '/' + bu.round.total,
        sub: bu.round.unpaid.length ? '안 낸 사람 · ' + bu.round.unpaid.join(' · ') : '모두 냈어요', onclick: function () { go('budget'); } }));
      if (bu.spent) brows.push(row({ icon: 'won', color: '#34c759', title: '최근 지출', sub: (bu.spent.day ? shortDay(bu.spent.day) + ' · ' : '') + bu.spent.desc,
        detail: '−' + won(bu.spent.amount), onclick: function () { go('ledger'); } }));
      out.push(list(brows));
    }
    var od = lab.orders || {};
    if (!od.error && od.count) {
      out.push(subHead('처리할 주문 요청', od.count));
      out.push(list(arr(od.latest).map(orderAskRow).concat([row({ title: '주문 요청 모두 보기', accent: true, onclick: function () { go('orders'); } })])));
    }
    var ov = arr(lab.overdue);
    if (ov.length) {
      out.push(subHead('끝나지 않은 당번', ov.length));
      out.push(list(ov.map(function (t) {
        return row({ icon: 'check', color: '#ff3b30', title: t.project || t.title, danger: true, sub: shortDay(t.date) + ' · ' + arr(t.people).join(', '),
          onclick: function () { go('work'); } });
      })));
    }
    return out;
  }

  // ---------- 요약 ----------
  function subHead(text, n) { return el('div.sub-h', text, n ? el('small', typeof n === 'number' ? n + '건' : n) : null); }
  function rangeText(from, to) {
    var a = dateOf(from), b = dateOf(to);
    return (a.getMonth() + 1) + '월 ' + a.getDate() + '일–' + (a.getMonth() === b.getMonth() ? '' : (b.getMonth() + 1) + '월 ') + b.getDate() + '일';
  }
  function whenText(stamp) {
    var d = String(stamp || '').slice(0, 10), t = hm(stamp);
    if (d === todayYmd()) return t || '오늘';
    if (d === addDays(todayYmd(), -1)) return '어제';
    return d ? shortDay(d) : '';
  }
  /** One 업무 요청: who · 업무 · when, with 확인 for a receiver. */
  function askRow(x) {
    var who = x.fromMe && !x.toMe ? '→' : (x.from || '?').charAt(0);
    var meta = x.fromMe && !x.toMe ? x.to.join(', ') + '에게 · ' + x.work + ' · ' + whenText(x.date) : x.from + ' · ' + x.work + ' · ' + whenText(x.date);
    var trail;
    if (x.toMe && !x.acked) {
      trail = el('button.rq-ok', { onclick: function (e) {
        e.stopPropagation();
        var btn = e.currentTarget;
        btn.disabled = true;
        write('request.ack', { id: x.id }).then(function () {
          btn.replaceWith(el('span.rq-st.done', '확인함'));
          toast('확인했어요');
          refresh('quiet');
        }, function (err) { btn.disabled = false; failed(err); });
      } }, '확인');
    } else trail = el('span.rq-st' + (x.acked ? '.done' : ''), x.acked ? '확인함' : '확인 전');
    return el('li.rq-row', x.toMe && !x.acked ? el('span.udot') : null, el('span.rq-av', who),
      el('div.rq-tx', el('div.rq-memo', x.memo), el('div.rq-meta', meta)), trail);
  }
  // Keep only items that have not ended yet (now = local time); ongoing first, then by start.
  function upcoming(items, now) {
    now = now || nowStamp();
    var today = now.slice(0, 10);
    function st(v) { return String(v || '').replace('T', ' ').slice(0, 16); }
    return items.map(function (i) {
      var s = st(i.start), e = st(i.end), keep, live;
      if (i.allDay) {
        var last = (e || s).slice(0, 10);
        keep = last >= today; live = keep && s.slice(0, 10) <= today;
      } else if (e) {
        keep = e > now; live = keep && s <= now;
      } else {
        keep = s > now; live = false;
      }
      return keep ? Object.assign({}, i, { live: live }) : null;
    }).filter(Boolean).sort(function (a, b) {
      return (b.live - a.live) || (st(a.start) < st(b.start) ? -1 : st(a.start) > st(b.start) ? 1 : 0);
    });
  }
  function homeScreen() {
    load(largeTitle('요약', iconButton('person', '내 정보', function () { go('me'); })), function () {
      // pull to refresh: work it out from the data files now, not from the 07:00 요약
      var x = pullLive ? { live: true } : null;
      pullLive = false;
      return cached('home', undefined, x);
    }, function (r) {
      var a = r.attendance || {};
      var out = [];
      if (Array.isArray(r.links) && r.links.length) out = out.concat(linkRequests(r.links));
      if (r.source && r.source.kind === 'brief') out.push(el('div.bf-src.home', icon('clock', 'hig-icon hig-icon--small'), hm(r.source.made) + ' 요약 · 출근은 실시간 · 당기면 새로 계산'));
      if (a.error) out.push(el('p.empty-note', a.error));
      else {
        var badge = a.mine ? (/^\d\d:\d\d$/.test(a.mine) ? (a.mineLate ? status('warning', '지각') : a.mineExcused ? status('info', '감안') : status('success', '정시 출근')) : status('neutral', a.mine))
          : (a.work ? status('info', '출근 전') : status('neutral', a.reason || '쉬는 날'));
        out.push(el('div.hig-card.today',
          el('div.today-top', el('span.hig-card__eyebrow', longDay(a.today)), badge),
          a.mine ? el('div.big-time' + (/^\d\d:\d\d$/.test(a.mine) ? '' : '.word'), a.mine) : el('div.big-time.word', a.work ? '아직 기록 없음' : (a.reason || '쉬는 날')),
          el('div.today-sub', (a.mineOut ? '퇴근 ' + a.mineOut + ' · ' : '') + (a.mineExcused ? '전날 늦은 퇴근이라 지각 아님' : '지각 기준 ' + a.deadline + ' 이후')),
          el('div.hint', icon('nfc', 'hig-icon hig-icon--small'), el('span.hint-t', a.mine ? '새벽 늦게 퇴근할 때 다시 찍으면 퇴근으로 남아요.' : '출입문 태그를 휴대폰 윗부분에 대면 기록돼요.'),
            smallButton('휴가·출장 넣기', 'gray', function () { leaveSheet(); }))));
        var st = a.stats || {};
        out.push(el('div.stats',
          el('div.stat', el('span.stat-n', String(st.present || 0), el('small', '일')), el('span.stat-l', '이번 달 출근')),
          el('div.stat', el('span.stat-n', String(st.late || 0), el('small', '회')), el('span.stat-l', '지각')),
          el('div.stat', el('span.stat-n', String(myLeftToday(r)), el('small', '개')), el('span.stat-l', '오늘 내 일'))));
      }
      function arr(v) { return Array.isArray(v) ? v : []; }
      function err(v) { return v && v.error ? el('p.empty-note', v.error) : null; }
      /** One 요약 section; if it throws, only that section shows a note and the rest still render. */
      function part(fn) {
        try { return fn(); } catch (e) {
          if (window.console) console.error(e);
          return el('p.empty-note.sm', '이 부분을 표시하지 못했어요. 당겨서 새로 고쳐 보세요.');
        }
      }

      // today's schedule (mine): what has not ended yet today
      var sch = upcoming(arr(r.schedule)).filter(function (i) { return i.start.slice(0, 10) <= todayYmd(); });
      out.push(sectionHeader('오늘 일정', sch.length ? sch.length + '건' : null));
      out.push(err(r.schedule) || part(function () { return sch.length ? list(sch.map(function (i) {
        var day = i.start.slice(0, 10);
        var time = i.allDay ? (i.end && i.end.slice(0, 10) !== day ? '~' + shortDay(i.end).replace(/ \(.\)$/, '') : '종일') : hm(i.start) + '–' + hm(i.end);
        var extra = i.kind === 'reservation' ? i.purpose : i.calendar;
        return row({ icon: i.kind === 'reservation' ? 'scope' : 'cal', color: i.kind === 'reservation' ? '#0a84ff' : '#5856d6', title: i.title,
          sub: time + (extra ? ' · ' + extra : ''), trail: i.live ? el('span.pill.green', '진행 중') : null,
          onclick: function () { go(i.kind === 'reservation' ? 'res/' + todayYmd() : 'schedule'); } });
      })) : el('p.empty-note.sm', '오늘 남은 내 일정이 없어요.'); }));

      // 내 일: 당번 turns + 업무 요청 to me (+ order requests I handle, when the server has no 세 갈래 yet), one list (2026-12-08)
      var o3 = r.orders3 && !r.orders3.error ? r.orders3 : null;
      out.push(err(r.duties) || err(r.asks) || (o3 ? null : err(r.requests)) || part(function () {
        var mine = myWorkList(arr(r.duties), arr(r.asks), o3 ? [] : arr(r.requests), 'home');
        return [sectionHeader('내 일', mine.left ? mine.left + '개 남음' : null), mine.node];
      }));

      // orders in three groups: 진행 중 · 내 요청 · 들어온 요청 (tiles pick one, its list below)
      if (o3) out.push(part(function () {
        var g = lanesFromBrief(o3);
        if (!homeLane.pick) homeLane.pick = firstLane(g);
        var box = el('div');
        function draw() {
          var l = LANES.filter(function (x) { return x.key === homeLane.pick; })[0];
          var rows = l ? g[l.key].open : [];
          box.replaceChildren(laneTiles(g, homeLane.pick, function (k) { homeLane.pick = k || homeLane.pick; draw(); }),
            !l ? null : rows.length ? list(rows.slice(0, 3).map(function (o) { return laneRow(o, l.key); })
              .concat(rows.length > 3 ? [row({ title: l.short + ' ' + (rows.length - 3) + '건 더 보기', accent: true, onclick: function () { go('orders/' + l.key); } })] : [])) : el('p.empty-note.sm', l.empty));
        }
        draw();
        return el('div', sectionHeader('주문', el('span.sh-acts', textButton('＋ 요청하기', function () { newOrder(); }, true),
          textButton('모두 보기', function () { go('orders/lanes'); }))), box);
      }));

      // all notices
      var n = r.notices || {};
      out.push(sectionHeader('공지사항', n.unread ? '안 읽음 ' + n.unread : null));
      out.push(n.error ? el('p.empty-note', n.error) : part(function () { return list((n.latest || []).map(function (x) {
        return row({ icon: 'mega', color: '#ff375f', title: x.title, sub: x.author + ' · ' + whenText(x.date),
          trail: x.read ? null : el('span.udot.in'), onclick: function () { go('notice/' + x.id); } });
      }).concat([row({ title: '공지 모두 보기', accent: true, onclick: function () { go('notices'); } })])); }));
      out.push(el('div', { style: 'height:12px' }));
      return out;
    });
  }

  function meScreen() {
    var me = store('lab_member');
    screen([navbar('내 정보', backButton('home')),
      el('div.me-head', el('span.avatar', me.slice(-2, -1) || me.charAt(0)), el('div', el('div.me-n', me), el('div.me-r', '이 휴대폰에 저장된 이름'))),
      list([row({ title: '기기 ID', detail: deviceId().slice(0, 9) + '…' }),
            row({ title: '로그인', detail: '계속 유지 (로그아웃 없음)' })]),
      footnote('이 휴대폰은 Google 계정으로 이 이름에 연결돼 있어요. 잘못 연결됐으면 매니저에게 연결을 끊어 달라고 한 뒤 다시 로그인하세요.'),
      sectionHeader('홈 화면 위젯'),
      widgetSetup(me),
      footnote('Scriptable 앱(무료)에서 + 로 새 스크립트를 만들고 붙여 넣은 뒤, 홈 화면을 길게 눌러 Scriptable 위젯(작게·중간)을 추가하고 위젯을 길게 눌러 스크립트를 고르면 돼요. 주문만 보는 위젯은 위젯 편집의 Parameter에 ‘주문’이라고 적어요. 이 코드에는 연구실 입장 열쇠가 들어 있으니 다른 사람에게 보내지 마세요.'),
      sectionHeader('문제가 있을 때'),
      list([row({ title: '최신 내용 다시 받기', onclick: function () { api('cache.clear').then(function () { dropSaved(null); return readAll(); }).then(function () { toast('새로 받았어요'); }, failed); } })]),
      footnote('아이폰 Safari는 이 사이트를 7일 넘게 열지 않으면 저장된 이름을 지울 수 있어요. 그러면 이름을 다시 한 번 고르면 돼요.')]);
  }


  /** 내 정보 → 홈 화면 위젯: the Scriptable script with this phone's values filled in, ready to copy. */
  function widgetSetup(me) {
    var code = null;
    var btn = row({ title: '위젯 스크립트 불러오는 중…', accent: true });
    var holder = el('div', list([btn]));
    function fill(text) {
      var app = location.origin + location.pathname;
      var conf = 'const CONFIG = ' + JSON.stringify({ api: new URL(API, location.href).href, app: app, member: me, device: deviceId(), key: store('lab_key') }, null, 2) + ';';
      return text.replace(/const CONFIG = \{[\s\S]*?\n\};/, conf);
    }
    fetch('widget/lab-widget.js', { cache: 'no-cache' }).then(function (r) { if (!r.ok) throw new Error(); return r.text(); }).then(function (t) {
      code = fill(t);
      holder.textContent = '';
      holder.appendChild(list([row({ title: '위젯 스크립트 복사', accent: true, onclick: function () {
        var done = function () { toast('복사했어요. Scriptable에 붙여 넣어 주세요'); };
        if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(code).then(done, function () { selectCode(); });
        else selectCode();
      } })]));
      var box = el('pre.wg-code', { tabindex: '0', hidden: true });
      function selectCode() {
        box.textContent = code;
        box.hidden = false;
        var r = document.createRange(); r.selectNodeContents(box);
        var sel = window.getSelection(); sel.removeAllRanges(); sel.addRange(r);
        toast('자동 복사가 안 돼요. 선택된 내용을 복사해 주세요');
      }
      holder.appendChild(box);
    }, function () {
      holder.textContent = '';
      holder.appendChild(el('p.empty-note.sm', '위젯 스크립트를 불러오지 못했어요. 인터넷 연결을 확인해 주세요.'));
    });
    return holder;
  }

  // ---------- 일정 ----------
  var schedView = { mine: true, day: '' };
  function scheduleScreen() {
    var day = schedView.day || todayYmd();
    var start = addDays(day, -((dateOf(day).getDay() + 6) % 7)); // Monday
    function chooseDay(d) { schedView.day = d; scheduleScreen(); }
    var top = [largeTitle('일정'),
      chips([['all', '전체'], ['mine', '내 일정만']], schedView.mine ? 'mine' : 'all', function (v) { schedView.mine = v === 'mine'; scheduleScreen(); }),
      el('div.month-row', iconButton('chevl', '지난주', function () { chooseDay(addDays(day, -7)); }),
        el('span.month', (dateOf(start).getMonth() + 1) + '월 ' + dateOf(start).getDate() + '일 주'),
        iconButton('chevr', '다음 주', function () { chooseDay(addDays(day, 7)); }))];
    load(top, function () { return cached('schedule.range', { from: start, to: addDays(start, 6) }); }, function (r) {
      var items = r.items.filter(function (i) { return !schedView.mine || i.mine; });
      var byDay = {};
      items.forEach(function (i) {
        var s = i.start.slice(0, 10), e = (i.end || i.start).slice(0, 10);
        for (var d = s; d <= e && d <= r.to; d = addDays(d, 1)) if (d >= r.from) (byDay[d] = byDay[d] || []).push(i);
      });
      var strip = el('div.week');
      for (var k = 0; k < 7; k++) (function (d) {
        var n = (byDay[d] || []).length;
        strip.appendChild(el('button.day' + (d === day ? '.sel' : '') + (d === todayYmd() ? '.now' : ''), { onclick: function () { chooseDay(d); } },
          el('span', dow(d)), el('b', String(dateOf(d).getDate())), el('i.dots', n ? '•••'.slice(0, Math.min(n, 3)) : '')));
      })(addDays(start, k));
      var out = [strip];
      var any = false;
      for (var j = 0; j < 7; j++) {
        var d = addDays(start, j);
        if (d < day || !byDay[d]) continue;
        any = true;
        out.push(sectionHeader(longDay(d)));
        out.push(list(byDay[d].map(function (i) { return eventRow(i, d); })));
      }
      if (!any) out.push(el('p.empty-note', schedView.mine ? '이번 주 남은 내 일정이 없어요.' : '이번 주 남은 일정이 없어요.'));
      (r.errors || []).forEach(function (e) { out.push(footnote(e)); });
      return out;
    });
  }
  function eventRow(i, day) {
    var time = i.allDay ? '하루 종일' : (i.start.slice(0, 10) < day ? '계속' : hm(i.start));
    var kind = { event: '일정', reservation: '예약', work: '업무' }[i.kind];
    var sub = i.kind === 'reservation' ? hm(i.start) + '–' + hm(i.end) + (i.purpose ? ' · ' + i.purpose : '')
      : i.kind === 'work' ? (i.people || []).join(', ') + ' · ' + i.project + (i.done ? ' · 완료' : '')
      : [i.allDay ? '' : hm(i.start) + '–' + hm(i.end), i.location, i.calendar].filter(Boolean).join(' · ');
    return el('li.hig-list__row.ev', { 'data-interactive': true, style: 'min-height:var(--hig-row-rich)', onclick: function () {
      if (i.kind === 'reservation') go('res/' + i.start.slice(0, 10));
      else if (i.kind === 'work') go('work');
      else tell(i.title, [sub, i.description].filter(Boolean).join('\n\n'));
    } }, el('span.evbar', { style: 'background:' + safeColor(i.color) }), el('span.evtime', time),
      el('span.hig-list__text', el('span.hig-list__title', i.title), el('span.hig-list__subtitle', sub)), el('span.kind', kind));
  }
  function safeColor(c) { return /^#[0-9a-fA-F]{3,8}$/.test(c || '') ? c : '#8e8e93'; }

  // ---------- 장비 예약: a timetable like the desktop app (hours down, one machine, day or week) ----------
  var resView = { mine: false, eq: '', mode: lsGet('lab_res_mode') === 'day' ? 'day' : 'week', scroll: null };   // 주 first (2026-12-18)
  var RG_H = 52, RG_LEFT = 44;
  function lsGet(k) { try { return localStorage.getItem(k) || ''; } catch (e) { return ''; } }
  function lsSet(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* private mode */ } }
  function weekStartOf(ymd) { var d = dateOf(ymd); return addDays(ymd, -((d.getDay() + 6) % 7)); }
  function resScreen(day) {
    day = /^\d{4}-\d{2}-\d{2}$/.test(day || '') ? day : todayYmd();
    var week = resView.mode === 'week' && !resView.mine;
    var from = week ? weekStartOf(day) : day, to = week ? addDays(from, 6) : day;
    var step = week ? 7 : 1;
    var DAYS1 = ['일', '월', '화', '수', '목', '금', '토'];
    function dateLabel() {
      if (!week) return [shortDay(day), day === todayYmd() ? el('b.rg-today-t', '오늘') : null];
      var a = dateOf(from), b = dateOf(to);
      return (a.getMonth() + 1) + '월 ' + a.getDate() + '일 – ' + (a.getMonth() === b.getMonth() ? '' : (b.getMonth() + 1) + '월 ') + b.getDate() + '일';
    }
    var top = [navbar('장비 예약', iconButton('refresh', '새로 고침', function () { refresh('pull'); }),
      iconButton('plus', '새 예약', function () { resSheet(null, day < todayYmd() ? todayYmd() : day, { eq: resView.eq }, state.res); }))];
    load(top, function () {
      return cached('reservation.list', resView.mine ? { from: todayYmd(), to: addDays(todayYmd(), 30) } : { from: from, to: to });
    }, function (r) {
      state.res = r;
      var eqs = r.equipment || [];
      if (!eqs.some(function (e) { return e.id === resView.eq; })) resView.eq = (eqs.filter(function (e) { return e.state !== '점검 중'; })[0] || eqs[0] || {}).id || '';
      var eq = eqs.filter(function (e) { return e.id === resView.eq; })[0];
      var chipsRow = el('div.rg-eqs', eqs.map(function (e) {
        var off = e.state === '점검 중';
        return el('button.rg-eq' + (off ? '.off' : ''), { type: 'button', 'aria-pressed': !resView.mine && e.id === resView.eq ? 'true' : 'false',
          onclick: function () { resView.eq = e.id; resView.mine = false; resView.scroll = null; resScreen(day); } },
          el('i', { style: 'background:' + safeColor(e.color) }), e.name + (off ? ' · 점검 중' : ''));
      }).concat([el('button.rg-eq.rg-mine', { type: 'button', 'aria-pressed': resView.mine ? 'true' : 'false',
        onclick: function () { resView.mine = !resView.mine; resScreen(day); } }, '내 예약')]));
      if (resView.mine) {
        var mine = r.reservations.filter(function (x) { return x.mine && x.end > r.now; });
        return [chipsRow, mine.length ? list(mine.map(function (x) {
          var e = eqs.filter(function (q) { return q.id === x.equipmentId; })[0];
          return row({ title: x.equipment, sub: shortDay(x.start.slice(0, 10)) + ' ' + spanText(x.start, x.end) + (x.purpose ? ' · ' + x.purpose : ''),
            lead: el('span.sw', { style: 'background:' + safeColor(e && e.color) }),
            onclick: function () { resSheet(x, x.start.slice(0, 10), null, r); } });
        })) : el('p.empty-note', '앞으로 30일 동안 내 예약이 없어요.'), footnote('예약을 누르면 수정하거나 취소할 수 있어요.')];
      }
      if (!eq) return [chipsRow, el('p.empty-note', '등록된 장비가 없어요. 데스크톱 앱에서 장비를 추가해요.')];
      var bar = el('div.rg-bar',
        el('div.rg-date', iconButton('chevl', week ? '지난주' : '전날', function () { go('res/' + addDays(day, -step)); }),
          el('span.rg-dt', dateLabel()), iconButton('chevr', week ? '다음 주' : '다음날', function () { go('res/' + addDays(day, step)); })),
        el('div.rg-seg', { role: 'radiogroup' }, [['day', '일'], ['week', '주']].map(function (o) {
          return el('button', { type: 'button', role: 'radio', 'aria-checked': resView.mode === o[0] ? 'true' : 'false', onclick: function () {
            resView.mode = o[0]; lsSet('lab_res_mode', o[0]); resView.scroll = null; resScreen(day);
          } }, o[1]);
        })));
      var meta = el('div.rg-meta', [eq.location, eq.step + '분 단위', eq.maxHours ? '최대 ' + eq.maxHours + '시간' : '', eq.owner ? '담당 ' + eq.owner : '',
        eq.state === '점검 중' ? '점검 중이라 새 예약을 받지 않아요' : ''].filter(Boolean).join(' · '));
      var days = [];
      for (var i = 0; i < (week ? 7 : 1); i++) days.push(addDays(from, i));
      var res = r.reservations.filter(function (x) { return x.equipmentId === eq.id; });
      return [chipsRow, bar, meta, resGrid(eq, days, res, r, week),
        footnote(eq.state === '점검 중' ? (eq.note || '') : '빈 시간을 꾹 누른 채 끌면 새 예약, 예약을 누르면 수정·취소예요.' + (eq.note ? ' · ' + eq.note : ''))];
    });
  }
  function resGrid(eq, days, res, data, week) {
    var today = todayYmd(), now = new Date(), nowMin = now.getHours() * 60 + now.getMinutes();
    var color = safeColor(eq.color), stepMin = Math.max(5, eq.step || 30), cols = days.length;
    var card = el('div.rg-card' + (week ? '.wk' : ''));
    if (week) card.appendChild(el('div.rg-head', days.map(function (d) {
      var dt = dateOf(d);
      return el('span' + (d === today ? '.rg-today' : ''), dt.getDate() + ' ' + '일월화수목금토'[dt.getDay()]);
    })));
    var body = el('div.rg-body');
    var inner = el('div.rg-in', { style: 'height:' + (24 * RG_H + 12) + 'px' });
    body.appendChild(inner);
    card.appendChild(body);
    function colW() { return (inner.clientWidth - RG_LEFT) / cols; }
    function pct(i) { return 'calc(' + RG_LEFT + 'px + (100% - ' + RG_LEFT + 'px) * ' + (i / cols) + ')'; }
    var wpct = 'calc((100% - ' + RG_LEFT + 'px) / ' + cols + ')';
    function y(m) { return 6 + m / 60 * RG_H; }
    for (var h = 0; h <= 24; h++) {
      inner.appendChild(el('div.rg-h', { style: 'top:' + y(h * 60) + 'px' }));
      if (h < 24) inner.appendChild(el('div.rg-hl', { style: 'top:' + y(h * 60) + 'px' }, h + ':00'));
      if (!week && h < 24) inner.appendChild(el('div.rg-h.half', { style: 'top:' + y(h * 60 + 30) + 'px' }));
    }
    days.forEach(function (d, i) {
      inner.appendChild(el('div.rg-col' + (d === today ? '.rg-today' : ''), { style: 'left:' + pct(i) + ';width:' + wpct }));
      if (d < today) inner.appendChild(el('div.rg-past', { style: 'left:' + pct(i) + ';width:' + wpct + ';height:' + y(24 * 60) + 'px' }));
      if (d === today) {
        inner.appendChild(el('div.rg-past', { style: 'left:' + pct(i) + ';width:' + wpct + ';height:' + y(nowMin) + 'px' }));
        inner.appendChild(el('div.rg-now', { style: 'left:' + pct(i) + ';width:' + wpct + ';top:' + y(nowMin) + 'px' }));
      }
    });
    function segs(s, e) {   // one piece per day column a time range touches
      var out = [];
      days.forEach(function (d, i) {
        var ds = d + ' 00:00', de = addDays(d, 1) + ' 00:00';
        if (s < de && ds < e) out.push({ i: i, a: s > ds ? toMin(s) : 0, b: e < de ? toMin(e) : 24 * 60 });
      });
      return out;
    }
    res.forEach(function (x) {
      segs(x.start, x.end).forEach(function (g) {
        var a = x.mine ? 32 : 18;
        var b = el('div.rg-b' + (week ? '.wk' : ''), { style: '--c:' + color + ';left:calc(' + pct(g.i) + ' + 2px);width:calc(' + wpct + ' - 5px);top:' + (y(g.a) + 1) +
          'px;height:' + Math.max(16, y(g.b) - y(g.a) - 2) + 'px;background:color-mix(in srgb,' + color + ' ' + a + '%,transparent)',
          onclick: function (ev) { ev.stopPropagation(); resSheet(x, x.start.slice(0, 10), null, data); } },
          x.person + (x.mine && !week ? ' (나)' : ''),
          el('small', week ? (x.start.slice(0, 10) === days[g.i] ? hm(x.start) : '이어서')
            : spanText(x.start, x.end) + (x.purpose ? ' · ' + x.purpose : '')));
        inner.appendChild(b);
      });
    });

    // ---- touch: a tap books that slot; press 0.3 s then drag to book a range (a plain swipe scrolls) ----
    var off = eq.state === '점검 중';
    var drag = null, timer = null, startPt = null, bub = null;
    function at(cx, cy) {
      var rc = inner.getBoundingClientRect();
      var i = Math.max(0, Math.min(cols - 1, Math.floor((cx - rc.left - RG_LEFT) / colW())));
      var m = Math.floor(((cy - rc.top - 6) / RG_H * 60) / stepMin) * stepMin;
      return { i: i, m: Math.max(0, Math.min(24 * 60 - stepMin, m)), inGrid: cx - rc.left >= RG_LEFT };
    }
    // times are minutes from the first shown day's 00:00, so a 주 drag can run over several days (2026-12-18)
    function range() {
      var A = drag.a.i * 1440 + drag.a.m, B = drag.b.i * 1440 + drag.b.m;
      var s = Math.min(A, B), e = Math.max(A, B) + stepMin;
      if (e - s < stepMin * 2 && !drag.moved) e = Math.min((Math.floor(s / 1440) + 1) * 1440, s + Math.max(stepMin, 60));
      return { s: s, e: e };
    }
    function stamp(abs) { return addDays(days[0], Math.floor(abs / 1440)) + ' ' + minText(abs % 1440); }
    function clash(t) {
      var s = stamp(t.s), e = stamp(t.e);
      return res.some(function (x) { return s < x.end && x.start < e; });
    }
    function lenText(len) {
      var d = Math.floor(len / 1440), h = Math.floor(len % 1440 / 60), m = len % 60;
      return [d ? d + '일' : '', h ? h + '시간' : '', m ? m + '분' : ''].filter(Boolean).join(' ');
    }
    function paint() {
      var t = range(), bad = clash(t);
      drafts.forEach(function (x) { x.remove(); });
      drafts = segs(stamp(t.s), stamp(t.e)).map(function (g, k) {
        var d = el('div.rg-draft' + (bad ? '.bad' : ''), { style: '--c:' + color + ';left:calc(' + pct(g.i) + ' + 2px);width:calc(' + wpct + ' - 5px);top:' +
          (y(g.a) + 1) + 'px;height:' + Math.max(16, y(g.b) - y(g.a) - 2) + 'px' }, k ? '' : (bad ? '겹쳐요' : '새 예약'));
        inner.appendChild(d);
        return d;
      });
      if (!bub) { bub = el('div.rg-bub'); inner.appendChild(bub); }
      var ei = Math.min(cols - 1, Math.floor((t.e - 1) / 1440)), em = t.e - ei * 1440, si = Math.floor(t.s / 1440);
      bub.textContent = '';
      bub.appendChild(document.createTextNode(ei > si ? md(days[si]) + ' ' + minText(t.s % 1440) + ' – ' + md(days[ei]) + ' ' + minText(em)
        : minText(t.s % 1440) + '–' + minText(em)));
      bub.appendChild(el('span', lenText(t.e - t.s)));
      var leftPx = RG_LEFT + (ei + 1) * colW() > inner.clientWidth - 150 ? Math.max(4, RG_LEFT + ei * colW() - 150) : RG_LEFT + (ei + (week ? 1 : 0.35)) * colW();
      bub.style.left = Math.max(0, Math.min(inner.clientWidth - 150, leftPx)) + 'px';
      bub.style.top = Math.min(y(24 * 60) - 30, y(em) - 16) + 'px';
    }
    var drafts = [];
    function clear() {
      clearTimeout(timer); timer = null;
      drafts.forEach(function (x) { x.remove(); });
      drafts = [];
      if (bub) { bub.remove(); bub = null; }
      card.classList.remove('dragging');
      drag = null;
    }
    function begin(p) {
      if (off) { toast('점검 중이라 예약할 수 없어요'); return; }
      drag = { a: p, b: p, moved: false };
      card.classList.add('dragging');
      if (navigator.vibrate) try { navigator.vibrate(8); } catch (e) { /* ignore */ }
      paint();
    }
    function finish() {
      var t = range();
      var bad = clash(t);
      clear();
      if (bad) { toast('다른 예약과 겹쳐요'); return; }
      var sd = stamp(t.s).slice(0, 10), ed = stamp(t.e - 1).slice(0, 10), ee = t.e % 1440 ? minText(t.e % 1440) : '24:00';
      var keep = body.scrollTop;   // the grid stays where it was while the sheet opens
      requestAnimationFrame(function () { body.scrollTop = keep; });
      resSheet(null, sd, { eq: eq.id, start: minText(t.s % 1440), end: ee, endDay: ed }, data);
    }
    inner.addEventListener('pointerdown', function (ev) {
      if (ev.target.closest('.rg-b') || (ev.pointerType === 'mouse' && ev.button !== 0)) return;
      var p = at(ev.clientX, ev.clientY);
      if (!p.inGrid) return;
      startPt = { x: ev.clientX, y: ev.clientY, p: p, t: Date.now(), touch: ev.pointerType !== 'mouse' };
      if (startPt.touch) timer = setTimeout(function () { timer = null; begin(p); }, 300);
      else { begin(p); try { inner.setPointerCapture(ev.pointerId); } catch (e) { /* ignore */ } }
    });
    inner.addEventListener('pointermove', function (ev) {
      if (!startPt) return;
      if (timer && Math.abs(ev.clientY - startPt.y) + Math.abs(ev.clientX - startPt.x) > 8) { clearTimeout(timer); timer = null; startPt = null; return; }
      if (!drag) return;
      var p = at(ev.clientX, ev.clientY);
      if (!week) p.i = drag.a.i;   // 일: one day; 주: a drag may run over several days
      if (p.m !== drag.b.m || p.i !== drag.b.i) { drag.b = p; drag.moved = true; paint(); }
    });
    function up() {
      if (!startPt) return;
      var sp = startPt; startPt = null;
      if (timer) {   // a short tap on an empty slot: book from there
        clearTimeout(timer); timer = null;
        if (off) { toast('점검 중이라 예약할 수 없어요'); return; }
        drag = { a: sp.p, b: sp.p, moved: false };
        return finish();
      }
      if (drag) finish();
    }
    inner.addEventListener('pointerup', up);
    inner.addEventListener('pointercancel', function () { if (!drag) { clearTimeout(timer); timer = null; startPt = null; } });
    // while a drag is on, the finger moves the booking, not the page
    inner.addEventListener('touchmove', function (ev) { if (drag) ev.preventDefault(); }, { passive: false });
    inner.addEventListener('touchend', function () { if (drag) up(); });
    inner.addEventListener('contextmenu', function (ev) { ev.preventDefault(); });

    body.addEventListener('scroll', function () { resView.scroll = body.scrollTop; }, { passive: true });
    setTimeout(function () {
      var first = days.indexOf(today) >= 0 ? Math.max(0, nowMin - 120) : 8 * 60;
      body.scrollTop = resView.scroll != null ? resView.scroll : y(first) - 4;
    }, 0);
    return card;
  }
  function toMin(stamp) { return +stamp.slice(11, 13) * 60 + +stamp.slice(14, 16); }
  function minText(m) { return pad(Math.floor(m / 60)) + ':' + pad(m % 60); }
  /** "09:00–18:00", or with the end's date when it ends on a later day: "09:00 – 12월 6일 (토) 18:00" (00:00 = 24:00 of the day before). */
  function spanText(start, end) {
    var ed = String(end).slice(0, 10), eh = hm(end);
    if (eh === '00:00') { ed = addDays(ed, -1); eh = '24:00'; }
    return ed === String(start).slice(0, 10) ? hm(start) + '–' + eh : hm(start) + ' – ' + shortDay(ed) + ' ' + eh;
  }
  /** 90 → "1시간 30분", 50 → "2일 2시간" */
  function lengthText(hours) {
    var m = Math.round(hours * 60), d = Math.floor(m / 1440), h = Math.floor(m % 1440 / 60), mm = m % 60;
    return [d ? d + '일' : '', h ? h + '시간' : '', mm ? mm + '분' : ''].filter(Boolean).join(' ') || '0분';
  }

  /** A small centered "…중" box while a save and the refresh after it run. */
  function busyHud(text) {
    var dim = el('div.hud-dim');
    var t = el('div.hud-t', text), sub = el('small', '');
    var box = el('div.hud', { role: 'status', 'aria-live': 'polite' }, el('div.hud-sp'), t, sub);
    document.body.appendChild(dim); document.body.appendChild(box);
    return {
      sub: function (s) { sub.textContent = s; },
      done: function () { dim.remove(); box.remove(); }
    };
  }
  /** Save → refresh what the screen shows → close the HUD. A failure leaves the sheet open with its error. */
  function savingWith(text, doneText, work, sh) {
    var hud = busyHud(text);
    return work().then(function () {
      hud.sub('최신 예약을 다시 받는 중');
      if (sh) sh.close();
      route_();
      return Promise.resolve(state.loading).catch(function () { /* the screen shows its own error */ });
    }).then(function () { hud.done(); toast(doneText); }, function (e) { hud.done(); throw e; });
  }

  /** New or edit booking sheet. data = the loaded reservation.list answer (equipment + that day's bookings). */
  function resSheet(res, day, preset, data) {
    var equipment = (data && data.equipment) || [];
    if (!equipment.length) { cached('equipment.list').then(function (r) { resSheet(res, day, preset, { equipment: r.equipment, reservations: [] }); }, failed); return; }
    preset = preset || {};
    var eqSel = select(equipment.filter(function (e) { return res || e.state !== '점검 중'; }).map(function (e) { return [e.id, e.name]; }), res ? res.equipmentId : preset.eq || '');
    var date = el('input.hig-input', { type: 'date', value: res ? res.start.slice(0, 10) : day });
    var endDate = el('input.hig-input', { type: 'date', value: res ? endDay(res.end) : preset && preset.endDay || day });
    var startSel = select([], ''), endSel = select([], '');
    var purpose = el('input.hig-input', { value: res ? res.purpose : '', maxlength: 300, placeholder: '예: 세포 이미징' });
    var notify = select([[0, '없음'], [10, '10분 전'], [30, '30분 전'], [60, '1시간 전']], res ? res.notify : 30);
    var check = el('div.okline');
    var dayRes = (data && data.reservations) || [];
    var loaded = { from: day, to: day };   // the days dayRes covers
    var started = res && res.start <= nowStamp();
    function eqNow() { return equipment.filter(function (e) { return e.id === eqSel.input.value; })[0] || equipment[0]; }
    function fill(sel, from, to, step, value) {
      sel.input.textContent = '';
      for (var t = from; t <= to; t += step) sel.input.appendChild(el('option', { value: minText(t), selected: minText(t) === value ? true : null }, minText(t)));
    }
    /** The end's date as shown: a booking that ends at 00:00 ends on the day before at 24:00. */
    function endDay(stamp) { return hm(stamp) === '00:00' ? addDays(stamp.slice(0, 10), -1) : stamp.slice(0, 10); }
    function endHm(stamp) { return hm(stamp) === '00:00' ? '24:00' : hm(stamp); }
    function times() {
      var eq = eqNow(), step = eq ? eq.step : 30;
      var s0 = res ? hm(res.start) : preset.start || '';
      if (!s0 && date.value === todayYmd()) {
        var n = new Date(), m = Math.ceil((n.getHours() * 60 + n.getMinutes()) / step) * step;
        if (m < 24 * 60) s0 = minText(m);
      }
      if (!res && !startSel.input.value && eq) {   // a new booking: start at the first free time
        var m0 = toMin('0000-00-00 ' + (s0 || '09:00'));
        var busy = function (m) {
          var st = date.value + ' ' + minText(m);
          return dayRes.some(function (x) { return x.equipmentId === eq.id && x.start <= st && st < x.end; });
        };
        while (m0 < 22 * 60 && busy(m0)) m0 += step;
        s0 = minText(m0);
      }
      var keepS = startSel.input.value || s0, keepE = endSel.input.value || (res ? endHm(res.end) : preset.end || '');
      fill(startSel, 0, 24 * 60 - step, step, keepS || '09:00');
      if (!startSel.input.value) startSel.input.selectedIndex = Math.floor(9 * 60 / step);
      var s = toMin('0000-00-00 ' + startSel.input.value);
      if (endDate.value < date.value) endDate.value = date.value;
      var sameDay = endDate.value === date.value;
      // the same day: after the start, up to 24:00 · a later day: the whole day from 00:00
      if (sameDay && (!keepE || keepE !== '24:00' && toMin('0000-00-00 ' + keepE) <= s)) keepE = minText(Math.min(s + step * Math.max(1, Math.round(60 / step)), 24 * 60));
      if (!sameDay && keepE === '24:00') keepE = '00:00';
      if (sameDay) fill(endSel, s + step, 24 * 60, step, keepE);
      else fill(endSel, 0, 24 * 60 - step, step, keepE || startSel.input.value);
      validate();
    }
    function stamps() {
      var s = date.value + ' ' + startSel.input.value;
      var e = endSel.input.value === '24:00' ? addDays(endDate.value, 1) + ' 00:00' : endDate.value + ' ' + endSel.input.value;
      return { s: s, e: e };
    }
    function validate() {
      var eq = eqNow(), t = stamps(), s = t.s, e = t.e;
      var hours = (toMinFull(e) - toMinFull(s)) / 60;
      var problem = '';
      if (eq && eq.state === '점검 중' && !res) problem = '점검 중인 장비예요';
      else if (e <= s) problem = '끝이 시작보다 늦어야 해요';
      else if (eq && eq.maxHours && hours > eq.maxHours) problem = '한 번에 ' + eq.maxHours + '시간까지예요';
      else if (!res && s < nowStamp()) problem = '지난 시각이에요';
      else {
        var clash = dayRes.filter(function (x) { return x.equipmentId === (eq && eq.id) && (!res || x.id !== res.id) && s < x.end && x.start < e; })[0];
        if (clash) problem = clash.person + '님 예약(' + spanText(clash.start, clash.end) + ')과 겹쳐요';
      }
      check.textContent = '';
      check.appendChild(problem ? status('error', problem, true)
        : status('success', '비어 있어요 · ' + lengthText(hours) + (eq ? ' · ' + eq.step + '분 단위' + (eq.maxHours ? ' · 최대 ' + eq.maxHours + '시간' : '') : ''), true));
      return t;
    }
    function toMinFull(stamp) { return dateOf(stamp.slice(0, 10)).getTime() / 60000 + toMin(stamp); }
    /** Bookings on every day the form covers (asked again when the dates leave what is loaded). */
    function reload() {
      var from = date.value, to = endDate.value < from ? from : endDate.value;
      if (data && from >= loaded.from && to <= loaded.to) { validate(); return; }
      api('reservation.list', { from: from, to: to }).then(function (r) { dayRes = r.reservations; loaded = { from: from, to: to }; validate(); },
        function () { dayRes = []; validate(); });
    }
    eqSel.input.addEventListener('change', times);
    startSel.input.addEventListener('change', function () { if (endDate.value === date.value) endSel.input.value = ''; times(); });
    endSel.input.addEventListener('change', validate);
    var lastDate = date.value;
    date.addEventListener('change', function () {   // moving the start moves the end by the same days
      if (date.value && lastDate && endDate.value) endDate.value = addDays(endDate.value, Math.round((dateOf(date.value) - dateOf(lastDate)) / 864e5));
      lastDate = date.value;
      times(); reload();
    });
    endDate.addEventListener('change', function () { times(); reload(); });
    if (started) { eqSel.input.disabled = true; date.disabled = true; startSel.input.disabled = true; }
    var body = el('form.hig-form.regf', { onsubmit: function (ev) { ev.preventDefault(); } },
      formRow('장비', eqSel),
      el('div.dt', formRow('시작', date), formRow('', startSel)),
      el('div.dt', formRow('끝', endDate), formRow('', endSel)), check,
      formRow('용도', purpose), formRow('알림', notify),
      res && !res.mine ? footnote(res.person + '님의 예약이에요. 바꾸면 기록에 남아요.') : footnote('예약자는 내 이름으로 들어가요. 저장할 때 서버가 겹침·단위·최대 시간을 다시 확인해요.' + (started ? ' 이미 시작한 예약은 끝 시각만 바꿀 수 있어요.' : '')),
      res ? el('div.cancel-row', el('button.hig-delete.hig-delete--label', { type: 'button', onclick: function () {
        ask('예약을 취소할까요?', res.equipment + ' ' + shortDay(res.start.slice(0, 10)) + ' ' + spanText(res.start, res.end), '예약 취소', true).then(function (yes) {
          if (!yes) return;
          savingWith('취소하는 중…', '예약을 취소했어요', function () { return write('reservation.cancel', { id: res.id }, '취소할'); }, sh).catch(failed);
        });
      } }, icon('trash'), '예약 취소…')) : null);
    var sh = sheet(res ? '예약 수정' : '새 예약', body, function () {
      var t = validate();
      var payload = { equipmentId: eqSel.input.value, start: t.s, end: t.e, purpose: purpose.value, notify: +notify.input.value };
      if (res) payload.id = res.id;
      return savingWith(res ? '바꾸는 중…' : '예약 추가 중…', res ? '예약을 고쳤어요' : '예약했어요 · ' + spanText(t.s, t.e),
        function () { return write(res ? 'reservation.update' : 'reservation.create', payload, '바꿀'); }, sh);
    });
    times();
    if (endDate.value !== date.value) reload();
  }

  // ---------- 업무 ----------
  state.reqDraft = { workId: '', memo: '' };
  /** 받침 → 이/가, 과/와 (names are Korean; anything else gets the 받침-less form) */
  function josa(word, withB, withoutB) {
    var c = String(word || '').charCodeAt(String(word || '').length - 1);
    return word + (c >= 0xac00 && c <= 0xd7a3 && (c - 0xac00) % 28 ? withB : withoutB);
  }
  function md(d) { var x = dateOf(d); return (x.getMonth() + 1) + '/' + x.getDate() + ' (' + dow(d) + ')'; }
  function dutyRange(from, to) {
    var a = dateOf(from), b = dateOf(to || from);
    return (a.getMonth() + 1) + '/' + a.getDate() + '–' + (a.getMonth() === b.getMonth() ? '' : (b.getMonth() + 1) + '/') + b.getDate();
  }
  function smallButton(text, kind, onclick) {
    return el('button.hig-button.hig-button--sm.duty-btn.' + kind, { type: 'button', onclick: function (e) { e.stopPropagation(); onclick(e.currentTarget); } }, text);
  }
  /** 내 일 (WeekDuty): everything handed to me in one list — 당번 turns, 업무 요청 to me, and (요약 only)
   * order requests I handle. One row = date tile (언제) · title / 언제까지 · 누구랑 · check (했는지).
   * Not done first (지금 → by date), done at the bottom. where = 'home' (요약: rows open 업무/주문) or 'work'. */
  function wdTile(ymd, word, now) {
    if (word) return el('span.wd-tile.word' + (now ? '.now' : ''), { 'aria-hidden': 'true' }, el('b', word));
    var d = dateOf(ymd);
    return el('span.wd-tile' + (now ? '.now' : ''), { 'aria-hidden': 'true' }, el('i', DAYS[d.getDay()]), el('b', String(d.getDate())));
  }
  function wdRow(o, where) {
    var home = where === 'home';
    var li = el('li.hig-list__row.duty.wd-row' + (o.done ? '.done' : ''), {
        'data-interactive': home || o.open ? true : null,
        onclick: home ? function () { (o.open || function () { go('work'); })(); } : (o.open || null) },
      o.tile,
      el('span.hig-list__text', el('span.hig-list__title', o.title),
        o.lines.filter(Boolean).map(function (x) { return el('span.hig-list__subtitle', x); })),
      home ? chevron() : (o.trail || null));
    return li;
  }
  function withWhom(people) {
    var me = store('lab_member');
    var mates = (people || []).filter(function (n) { return n !== me; });
    return mates.length ? josa(mates.join(', '), '과', '와') : '혼자';
  }
  function dutyItem(t, where) {
    // older server code sent only date (no from/to/since): fill them in instead of failing
    t = Object.assign({}, t);
    t.from = t.from || t.date || todayYmd();
    t.to = t.to || t.from;
    t.since = t.since || t.from;
    t.project = t.project || t.title || '당번';
    var today = todayYmd();
    if (t.unit === 'asneeded') {
      var holder = (t.holder || []).join(', ');
      var trail = null;
      if (t.state === 'mine') trail = smallButton('완료', 'tint', function (btn) {
        if (needsGuide(t)) return;
        ask(t.project + ' 완료할까요?', '다음 사람에게 차례가 넘어가요.', '완료').then(function (yes) {
          if (!yes) return;
          btn.disabled = true;
          write('work.check', { id: t.id, on: true }).then(function () { toast('완료했어요. 다음 사람 차례예요'); refresh('quiet'); },
            function (e) { btn.disabled = false; failed(e); });
        });
      });
      if (t.canTakeOver) trail = smallButton('이어받기', 'gray', function (btn) {
        ask(t.project + ' 이어받을까요?', holder + ' 차례를 끝내고 지금부터 내가 맡아요.', '이어받기').then(function (yes) {
          if (!yes) return;
          btn.disabled = true;
          write('work.takeover', { projectId: t.projectId }).then(function () { toast('이어받았어요'); refresh('quiet'); },
            function (e) { btn.disabled = false; failed(e); });
        });
      });
      var mineNow = t.state === 'mine';
      trail = withGuide(t, where, trail);
      return { key: mineNow ? '0' : '2' + t.since, done: false, node: wdRow({
        tile: wdTile(null, mineNow ? '지금' : '다음', mineNow), title: t.project,
        lines: mineNow ? [md(t.since) + '부터 맡음', withWhom(t.holder)] : [josa(holder, '이', '가') + ' 하고 있어요', '내가 다음'],
        trail: trail }, where) };
    }
    var box = el('input.hig-check', { type: 'checkbox', checked: t.done ? true : null, 'aria-label': t.project + ' 했어요' });
    var gd = where === 'work' && t.onboarding ? guideOf(t.projectId) : null;
    var lines = [t.done ? md(t.doneDay || today) + '에 했어요' : md(t.to) + '까지', withWhom(t.people)];
    if (gd && gd.filled && !t.done) lines.push('온보딩 함께 ' + gd.filled + '/' + gd.total);
    var node = wdRow({ tile: wdTile(t.from, null, t.from <= today && today <= t.to && !t.done), title: t.project,
      lines: lines,
      trail: el('label.duty-hit', box), done: t.done }, where);
    box.addEventListener('change', function () {
      var on = box.checked;
      if (on && needsGuide(t)) { box.checked = false; return; }
      box.disabled = true;
      node.classList.toggle('done', on);
      write('work.check', { id: t.id, on: on }).then(function () {
        box.disabled = false;
        toast(on ? '했어요로 표시했어요' : '표시를 취소했어요');
        refresh('quiet');
      }, function (e) { box.disabled = false; box.checked = !on; node.classList.toggle('done', !on); failed(e); });
    });
    return { key: '1' + t.from, done: !!t.done, node: node };
  }
  /** 업무 탭 only: a gray '안내' capsule before the row's own control when the lab head wrote an onboarding. */
  function withGuide(t, where, trail) {
    var g = where === 'work' && t.onboarding ? guideOf(t.projectId) : null;
    if (!g) return trail;
    return [smallButton('안내', 'gray', function () { guideSheet(g, t); }), trail];
  }
  function guideOf(id) { return (state.guides || []).filter(function (g) { return g.id === id; })[0] || null; }
  function guideCount(g) { return g.steps.reduce(function (n, s) { return n + Math.max(1, s.checks.length); }, 0); }
  /** A 업무 with onboarding is done only after every box was checked (by anyone) since this turn began.
   * If not yet: open the onboarding instead and say so. → true when the duty must wait. */
  function needsGuide(t) {
    var g = t.onboarding ? guideOf(t.projectId) : null;
    if (!g || !g.steps.length || g.total === undefined) return false;
    var since = t.unit === 'asneeded' ? (t.since || t.from) : t.from;
    if (g.last && String(g.last.at).slice(0, 10) >= (since || todayYmd())) return false;
    toast('온보딩을 다 체크하면 완료돼요');
    guideSheet(g, t);
    return true;
  }
  /** 업무 온보딩 (2026-12-10): one step per screen in a 92% sheet; the checks are shared on the server.
   * Anyone checks any box in any order; a box shows who checked it; only that person can uncheck it.
   * The last box (by anyone) ends the round: my open 당번 of this 업무 is then marked done. */
  function guideSheet(g, duty) {
    if (!g.steps.length) return;
    var me = store('lab_member');
    var st = { round: g.round || 1, checks: arr(g.checks), total: g.total || guideCount(g), filled: g.filled || 0 };
    var step = 0;
    for (var k = 0; k < g.steps.length; k++) { if (!stepFull(k)) { step = k; break; } }
    var busy = false;
    function boxes(i) { return g.steps[i].checks.length ? g.steps[i].checks : ['읽었어요']; }
    function hit(i, j) { return st.checks.filter(function (c) { return c.step === i + 1 && c.box === j + 1; })[0] || null; }
    function stepFull(i) { return boxes(i).every(function (c, j) { return !!hit(i, j); }); }
    var bars = g.steps.map(function () { return el('i'); });
    var body = el('div.gd-body');
    var foot = el('div.gd-foot');
    var count = el('span.gd-n');
    var scrim = el('div.hig-scrim', { onclick: close });
    var box = el('div.hig-sheet.app-sheet.compose.gd-sheet', { role: 'dialog', 'aria-label': g.name + ' 온보딩' }, el('div.hig-sheet__grabber'),
      el('div.sheet-bar', textButton('닫기', close), el('span.sheet-t', g.name), count),
      el('div.gd-bars', { 'aria-hidden': 'true' }, bars), body, foot);
    function close() { scrim.remove(); box.remove(); if (state.route === 'work' || state.route === 'guides') refresh('quiet'); }
    function take(r) { st = { round: r.round, checks: arr(r.checks), total: r.total, filled: r.filled }; g.round = r.round; g.checks = st.checks; g.filled = r.filled; g.total = r.total; if (r.last) g.last = r.last; }
    function draw() {
      body.textContent = ''; foot.textContent = ''; foot.classList.remove('col');
      count.textContent = '함께 ' + st.filled + '/' + st.total;
      bars.forEach(function (b, i) { b.className = stepFull(i) ? 'on' : i === step ? 'cur' : ''; });
      var s0 = g.steps[step];
      var rows = boxes(step).map(function (c, j) {
        var h = hit(step, j), mine = h && samePerson(h.who, me);
        var cb = el('input.hig-check', { type: 'checkbox', checked: h ? true : null, disabled: h && !mine ? true : null });
        cb.addEventListener('change', function () {
          if (busy) { cb.checked = !cb.checked; return; }
          busy = true; cb.disabled = true;
          api('work.guideCheck', { projectId: g.id, step: step + 1, box: j + 1, on: cb.checked }).then(function (r) {
            busy = false;
            if (r.already) toast(r.already + '님이 먼저 체크했어요');
            take(r);
            if (r.complete) return finished(r);
            draw();
          }, function (e) { busy = false; failed(e); draw(); });
        });
        return el('li.hig-list__row.gd-row', el('label.gd-ck', cb, el('span.hig-list__text', el('span.hig-list__title', c),
          h ? el('span.hig-list__subtitle', (mine ? '나' : h.who) + ' · ' + whenText(h.at)) : null)));
      });
      body.appendChild(el('div', el('div.gd-k', (step + 1) + ' / ' + g.steps.length), el('h2.gd-h', s0.title),
        s0.body ? el('p.gd-d', s0.body) : null, el('ul.hig-list.m.gd-list', rows),
        el('p.gd-note', '누가 체크했는지 모두에게 보여요. 내가 누른 칸만 풀 수 있어요.')));
      foot.appendChild(el('button.hig-button.gd-btn.gray', { type: 'button', disabled: step ? null : true,
        onclick: function () { step--; draw(); } }, '이전'));
      foot.appendChild(step < g.steps.length - 1
        ? el('button.hig-button.hig-button--prominent.gd-btn', { type: 'button', onclick: function () { step++; draw(); } }, '다음')
        : el('button.hig-button.hig-button--prominent.gd-btn', { type: 'button', onclick: close }, '닫기'));
      body.scrollTop = 0;
    }
    function finished(r) {
      body.textContent = ''; foot.textContent = '';
      bars.forEach(function (b) { b.className = 'on'; });
      count.textContent = '';
      var canMark = duty && !duty.done && (duty.unit !== 'asneeded' || duty.state === 'mine');
      var note = el('p.gd-d', g.steps.length + '단계 · 체크 ' + r.done.total + '개를 다 채웠어요. 다음 차례에는 처음부터 다시 체크해요.');
      body.appendChild(el('div.gd-done', el('span.gd-ok', icon('bigcheck', 'hig-icon')), el('h2.gd-h', '다 했어요'), note));
      foot.classList.add('col');
      foot.appendChild(el('button.hig-button.hig-button--prominent.gd-btn', { type: 'button', onclick: close }, '닫기'));
      if (canMark) write('work.check', { id: duty.id, on: true }).then(function () {
        duty.done = true;
        note.textContent += duty.unit === 'asneeded' ? ' 당번도 완료했어요. 다음 사람 차례예요.' : ' 내 당번도 했어요로 표시했어요.';
      }, failed);
    }
    document.body.appendChild(scrim);
    document.body.appendChild(box);
    draw();
    // others may have checked since the list was read: take the server's state now
    api('work.guide', { projectId: g.id }).then(function (r) { if (!busy && document.body.contains(box)) { take(r); draw(); } }, function () {});
  }
  /** 업무 온보딩 list: every 업무 the lab head wrote one for, mine first. */
  function guidesScreen() {
    load(navbar('업무 온보딩', backButton('work')), function () { return cached('work.board'); }, function (w) {
      var gs = state.guides = w.onboardings || [];
      var duties = Array.isArray(w.duties) ? w.duties : [];
      function rowOf(g) {
        var turn = duties.filter(function (t) { return t.projectId === g.id && !t.overdue; })[0] || null;
        var kind = g.kind === 'owner' ? '담당 ' + (g.people.join(', ') || '없음') : g.kind === 'milestone' ? '마일스톤' : '당번';
        return row({ title: g.name, sub: kind + ' · ' + g.steps.length + '단계' + (g.filled ? ' · 함께 ' + g.filled + '/' + g.total : ''), onclick: function () { guideSheet(g, turn); } });
      }
      var mine = gs.filter(function (g) { return g.mine; }), rest = gs.filter(function (g) { return !g.mine; });
      if (!gs.length) return [el('p.empty-note', '아직 온보딩이 없어요.'), footnote('온보딩은 랩장이 데스크톱 앱 업무 탭에서 만들어요.')];
      return [mine.length ? sectionHeader('내 업무') : null, mine.length ? list(mine.map(rowOf)) : null,
        rest.length ? sectionHeader(mine.length ? '다른 업무' : '업무') : null, rest.length ? list(rest.map(rowOf)) : null,
        footnote('온보딩은 랩장이 데스크톱 앱 업무 탭에서 만들어요. 체크는 모두에게 같이 보이고, 칸을 다 채우면 다음 차례를 위해 비워져요.')];
    });
  }
  function askItem(x, where) {
    var day = String(x.date || '').slice(0, 10);
    var box = el('input.hig-check', { type: 'checkbox', checked: x.acked ? true : null, disabled: x.acked ? true : null, 'aria-label': '요청 확인' });
    var node = wdRow({ tile: wdTile(null, '요청'), title: x.memo || x.work || '업무 요청',
      lines: [(x.from || '?') + ' 요청' + (x.work ? ' · ' + x.work : ''), (day ? md(day) : '') + (x.acked ? ' · 확인함' : '')],
      trail: el('label.duty-hit', box), done: x.acked }, where);
    box.addEventListener('change', function () {
      box.disabled = true;
      node.classList.add('done');
      write('request.ack', { id: x.id }).then(function () { toast('확인했어요'); refresh('quiet'); },
        function (e) { box.disabled = false; box.checked = false; node.classList.remove('done'); failed(e); });
    });
    return { key: '1' + day, done: !!x.acked, node: node };
  }
  function orderItem(o) {
    var day = String(o.date || '').slice(0, 10);
    return { key: '1' + day, done: false, node: wdRow({ tile: wdTile(null, '주문'), title: o.item,
      lines: [(o.requester || '?') + ' 요청', o.state + (day ? ' · ' + md(day) : '')],
      open: function () { go('order/' + o.id); } }, 'home') };
  }
  /** The 내 일 list. Past 당번 turns never show (old servers still send them as overdue). */
  function myWorkList(duties, asks, orders, where) {
    var items = duties.filter(function (t) { return !t.overdue; }).map(function (t) { return dutyItem(t, where); })
      .concat(asks.map(function (x) { return askItem(x, where); }))
      .concat((orders || []).map(orderItem));
    items.sort(function (a, b) { return (a.done - b.done) || (a.key < b.key ? -1 : a.key > b.key ? 1 : 0); });
    return { left: items.filter(function (i) { return !i.done; }).length,
      node: items.length ? el('ul.hig-list.m.wd', items.map(function (i) { return i.node; })) : el('p.empty-note.sm', '나한테 온 일이 없어요.') };
  }
  /** 요청하기: a 92% compose sheet — 취소 · 업무 요청 · 보내기; 업무 dropdown, receivers follow the 업무. */
  function requestSheet(works) {
    var d = state.reqDraft;
    var pick = select([['', '고르기']].concat(works.map(function (w) { return [w.id, w.name]; })), d.workId);
    pick.classList.add('rq-pick');
    var toText = el('span.rq-to-t');
    var ta = el('textarea.hig-input.cb', { placeholder: '무엇을 부탁할까요?', maxlength: 2000, 'aria-label': '요청 내용' });
    ta.value = d.memo || '';
    var err = el('p.err');
    var sendBtn = textButton('보내기', send, true);
    function work() { return works.filter(function (x) { return x.id === pick.input.value; })[0] || null; }
    function sync() {
      var w = work();
      d.workId = pick.input.value;
      toText.textContent = w ? (w.people.join(', ') || '담당자 없음') : '업무를 고르면 정해져요';
      toText.classList.toggle('ph', !w);
      sendBtn.disabled = !(w && w.people.length && ta.value.trim());
    }
    pick.input.addEventListener('change', sync);
    ta.addEventListener('input', function () { d.memo = ta.value; sync(); });
    var scrim = el('div.hig-scrim', { onclick: close });
    var box = el('div.hig-sheet.app-sheet.compose.rq-sheet', { role: 'dialog', 'aria-label': '업무 요청' }, el('div.hig-sheet__grabber'),
      el('div.sheet-bar', textButton('취소', close), el('span.sheet-t', '업무 요청'), sendBtn),
      el('div.dgroup', el('div.drow', el('span.dk', '업무'), pick), el('div.drow', el('span.dk', '받는 사람'), toText)),
      el('div.dnote', works.length ? '받는 사람은 고른 업무의 담당자예요.' : '업무가 없어요. 데스크톱 앱에서 업무를 만들어 주세요.'),
      el('div.cbox.rq-body', ta), el('div.dnote', '보내면 메일도 같이 가요.'), err);
    function close() { scrim.remove(); box.remove(); }
    function send() {
      var w = work();
      if (!w || !ta.value.trim()) return;
      err.textContent = '';
      sendBtn.disabled = true;
      write('request.create', { workId: w.id, memo: ta.value.trim() }).then(function (r) {
        state.reqDraft = { workId: '', memo: '' };
        close();
        toast(r.to.join(', ') + '님에게 보냈어요');
        refresh('quiet');
      }, function (e) { sync(); if (e && e.code !== 'cancelled') err.textContent = e.message; });
    }
    sync();
    document.body.appendChild(scrim);
    document.body.appendChild(box);
    setTimeout(function () { (d.workId ? ta : pick.input).focus(); }, 50);
  }
  /** 'D-13' · '마감 1일 지남' · '오늘 마감' for a sprint header. */
  function sprintDue(sp) {
    if (sp.daysLeft === null || sp.daysLeft === undefined) return null;
    if (sp.daysLeft < 0) return '마감 ' + (-sp.daysLeft) + '일 지남';
    return sp.daysLeft === 0 ? '오늘 마감' : 'D-' + sp.daysLeft;
  }
  /** One sprint: progress over all its goals, then my goals with a check (tap again to undo). */
  function sprintGroup(sp) {
    var done = sp.done, total = sp.total;
    var bar = el('i', { style: 'width:' + (total ? Math.round(done * 100 / total) : 0) + '%' });
    var pct = el('b');
    var nums = el('span');
    function paint() {
      var p = total ? Math.round(done * 100 / total) : 0;
      bar.style.width = p + '%';
      pct.textContent = p + '%';
      nums.textContent = ' 완료 · 열림 ' + (total - done) + ' · ' + (sp.name || '') + (sp.due ? ' · ' + md(sp.due) + ' 마감' : '');
    }
    paint();
    var head = el('li.hig-list__row.sprint-head', el('span.hig-list__text',
      el('span.sprint-bar', bar), el('span.hig-list__subtitle', pct, nums)));
    var rows = sp.goals.map(function (g) {
      var box = el('input.hig-check', { type: 'checkbox', checked: g.done ? true : null, 'aria-label': g.title + ' 완료' });
      var li = el('li.hig-list__row.duty' + (g.done ? '.done' : ''), el('label.duty-hit', box),
        el('span.hig-list__text', el('span.hig-list__title', g.title)));
      box.addEventListener('change', function () {
        var on = box.checked;
        box.disabled = true;
        li.classList.toggle('done', on);
        done += on ? 1 : -1; paint();
        write('work.goal', { id: g.id, on: on }).then(function () {
          box.disabled = false;
          toast(on ? '목표를 완료했어요' : '완료를 취소했어요');
          refresh('quiet');
        }, function (e) {
          box.disabled = false; box.checked = !on; li.classList.toggle('done', !on); done += on ? -1 : 1; paint(); failed(e);
        });
      });
      return li;
    });
    return list([head].concat(rows));
  }
  function workScreen() {
    var works = [];
    var reqBtn = el('button.hig-button.hig-button--prominent.hig-button--sm.rq-open', { type: 'button', onclick: function () { requestSheet(works); } }, '요청하기');
    load(navbar('업무', backButton('lab'), reqBtn), function () { return Promise.all([cached('work.board'), cached('request.list')]); }, function (res) {
      var w = res[0], q = res[1];
      works = q.works || [];
      var duties = Array.isArray(w.duties) ? w.duties : [];
      state.guides = w.onboardings || [];
      var toMe = (q.toMe || []).filter(function (x) { return !x.acked; }).concat((q.toMe || []).filter(function (x) { return x.acked; }).slice(0, 5));
      var fromMe = (q.fromMe || []).slice(0, 5);
      var mine = myWorkList(duties, toMe, [], 'work');
      var out = [];
      // 처음이라면 / 이어 하기: my 업무 with onboarding, one tap away at the top
      var myGuides = state.guides.filter(function (g) {
        if (!g.steps.length) return false;
        if (g.filled > 0) return g.mine || duties.some(function (t) { return t.projectId === g.id; });
        var open = duties.some(function (t) { return t.projectId === g.id && !t.done && !t.overdue && (t.unit !== 'asneeded' || t.state === 'mine'); });
        return open || (g.kind === 'owner' && g.mine && !g.last);
      });
      if (myGuides.length) out.push(el('div.gd-top', list(myGuides.map(function (g) {
        var turn = duties.filter(function (t) { return t.projectId === g.id && !t.overdue; })[0] || null;
        var going = g.filled > 0;
        return row({ icon: 'check', color: going ? '#ff9500' : '#5856d6', title: (going ? '이어 하기 · ' : '처음이라면 · ') + g.name,
          sub: going ? '함께 ' + g.filled + '/' + g.total + ' 체크했어요' : '온보딩 ' + g.steps.length + '단계부터 보고 시작해요',
          onclick: function () { guideSheet(g, turn); } });
      }))));
      out.push(sectionHeader('내 일', mine.left ? mine.left + '개 남음' : null), mine.node);
      arr(w.sprints).forEach(function (sp) {
        out.push(sectionHeader('스프린트 · ' + (sp.project ? sp.project + ' ' : '') + sp.no, sprintDue(sp)));
        out.push(sprintGroup(sp));
      });
      out.push(sectionHeader('내가 보낸 요청'));
      out.push(fromMe.length ? el('ul.rq-list', fromMe.map(askRow)) : el('p.empty-note.sm', '보낸 요청이 없어요.'));
      if (state.guides.length) out.push(el('div.gd-entry', list([row({ title: '업무 온보딩', detail: state.guides.length + '개', onclick: function () { go('guides'); } })])));
      out.push(footnote('당번 순서와 주기, 차례 바꾸기, 스프린트와 목표는 데스크톱 앱 업무 탭에서 바꿔요.'));
      return out;
    });
  }

  // ---------- 연구실 ----------
  function labScreen() {
    load(largeTitle('연구실'), function () { return cached('home'); }, function (r) {
      var n = r.notices || {}, o = r.orders || {};
      // 2026-12-10: 연구실 오늘 left the tap result; managers find it here, one row on top
      var top = [];
      if (r.manager && r.lab) {
        var at = r.lab.attendance || {}, od = r.lab.orders || {};
        top.push(list([row({ icon: 'grid', color: '#636366', title: '연구실 오늘',
          sub: [at.error ? '' : '출근 ' + (at.present || 0) + '/' + (at.total || 0), arr(at.late).length ? '지각 ' + at.late.length : '',
            od.count ? '주문 요청 ' + od.count : '', arr(r.lab.overdue).length ? '안 끝난 당번 ' + r.lab.overdue.length : ''].filter(Boolean).join(' · '),
          trail: el('span.pill.blue', '매니저'), onclick: function () { go('today'); } })]));
      }
      return top.concat([list([
        row({ icon: 'check', color: '#5856d6', title: '업무', sub: '내 당번 · 업무 요청 · 스프린트', onclick: function () { go('work'); } }),
        row({ icon: 'mega', color: '#ff375f', title: '공지사항', trail: n.unread ? el('span.hig-badge', String(n.unread)) : null, onclick: function () { go('notices'); } }),
        r.orders3 && !r.orders3.error
          ? row({ icon: 'cart', color: '#ff9500', title: '주문 요청', onclick: function () { go('orders/lanes'); },
              sub: ['incoming', 'doing', 'mine'].map(function (k) { return { incoming: '들어온 요청 ', doing: '진행 중 ', mine: '내 요청 ' }[k] + (r.orders3[k] || []).length; }).join(' · ') })
          : row({ icon: 'cart', color: '#ff9500', title: '주문 요청', detail: o.handle ? '처리할 것 ' + o.handle : (o.mine ? '내 요청 ' + o.mine : ''), onclick: function () { go('orders'); } }),
        row({ icon: 'won', color: '#34c759', title: '예산', onclick: function () { go('budget'); } })]),
        sectionHeader('최근 공지'),
        (n.latest || []).length ? list(n.latest.map(noticeRow)) : el('p.empty-note', '공지가 없어요.')]);
    });
  }
  function noticeRow(x) {
    var v = '';
    if (x.vote) v = x.vote.result ? (x.vote.anonymous ? '무기명 결과: ' : '결과: ') + x.vote.result + ' · '
      : x.vote.waiting ? '투표 전 · ' : x.vote.closed ? '투표 마감 · ' : '투표 · ';
    return row({ title: x.title, sub: v + x.author + ' · ' + x.date.slice(0, 10) + (x.preview ? ' · ' + x.preview : ''),
      lead: x.pinned ? status('warning', '중요', true) : null, trail: x.read ? null : el('span.hig-badge', '새'), onclick: function () { go('notice/' + x.id); } });
  }
  function noticesScreen() {
    load(navbar('공지사항', backButton('lab'), iconButton('plus', '새 공지', function () { noticeSheet(null, state.noticePeople); })), function () { return cached('notice.list'); }, function (r) {
      state.noticePeople = r.people || [];
      return r.notices.length ? list(r.notices.map(noticeRow)) : el('p.empty-note', '공지가 없어요. + 로 첫 공지를 써 보세요.');
    });
  }
  function noticeScreen(id) {
    var top = navbar('공지', backButton('notices'));
    load(top, function () { return cached('notice.get', { id: id }); }, function (r) {
      var n = r.notice;
      state.noticePeople = r.people || state.noticePeople || [];
      top.querySelector('.hig-navbar__trailing').appendChild(textButton('수정', function () { noticeSheet(n, state.noticePeople); }));
      return [el('div.notice', n.pinned ? status('warning', '중요') : null, el('h2.nt', n.title), el('div.nm', n.author + ' · ' + n.date), el('p.nbody', n.body)),
        n.poll ? el('div.poll', n.poll.closed ? pollResult(n) : pollSection(n)) : null,
        sectionHeader('열람 ' + n.readers.length + '/' + r.members.length),
        el('div.rds', r.members.map(function (m) { return el('span.rd' + (n.readers.indexOf(m) >= 0 ? '' : '.no'), m); })),
        footnote('공지를 열면 내 이름이 "열람" 칸에 더해져요. 누구나 고칠 수 있고, 누가 고쳤는지 기록에 남아요.'),
        el('div.cancel-row', el('button.hig-delete.hig-delete--label', { onclick: function () {
          ask('공지를 지울까요?', n.title, '지우기', true).then(function (yes) {
            if (yes) write('notice.delete', { id: n.id }, '지울').then(function () { toast('공지를 지웠어요'); go('notices'); }, failed);
          });
        } }, icon('trash'), '공지 지우기…'))];
    });
  }
  /** The poll under a notice: one row per choice (tap = vote / take back, until 마감), counts, names if 공개. */
  function pollSection(n) {
    var p = n.poll;
    var top = Math.max.apply(null, p.options.map(function (o) { return o.count; }).concat([1]));
    var mine = [];
    p.options.forEach(function (o, i) { if (o.mine) mine.push(i); });
    var busy = false;
    function pick(i) {
      if (p.closed || busy) return;
      busy = true;
      var next = mine.indexOf(i) >= 0 ? mine.filter(function (c) { return c !== i; }) : (p.multi ? mine.concat([i]) : [i]);
      write('notice.vote', { id: n.id, choices: next }, '바꿀').then(function () {
        toast(next.length ? (mine.length ? '바꿨어요' : '투표했어요') : '투표를 취소했어요');
        route_();
      }, function (e) { busy = false; failed(e); });
    }
    var bits = [p.anonymous ? '무기명' : '공개', p.multi ? '여러 개' : '하나만'];
    if (p.deadline) bits.push('마감 ' + p.deadline.slice(5).replace('-', '/'));
    var rows = p.options.map(function (o, i) {
      var box = el('input.' + (p.multi ? 'hig-check' : 'hig-radio'), { type: p.multi ? 'checkbox' : 'radio', tabindex: -1, 'aria-hidden': 'true',
        checked: o.mine });
      return el('li.hig-list__row.vrow', { 'data-interactive': true, role: p.multi ? 'checkbox' : 'radio',
        'aria-checked': String(o.mine), tabindex: 0,
        onclick: function () { pick(i); }, onkeydown: function (e) { if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); pick(i); } } },
        box,
        el('span.hig-list__text', el('span.hig-list__title', o.text, p.anonymous && o.mine ? el('span.vmine', ' 내 선택') : null),
          el('span.vbar', el('i', { style: 'width:' + Math.round(100 * o.count / top) + '%' })),
          o.names.length ? el('span.hig-list__subtitle.wrap-sub', o.names.join(', ')) : null),
        el('span.hig-list__detail.num', String(o.count)));
    });
    var foot = p.voted + '/' + p.total + '명 참여 · 마감 전까지 다시 눌러 바꾸거나 취소할 수 있어요.';
    if (p.notYet.length) foot += ' 아직: ' + p.notYet.join(', ');
    return [sectionHeader('투표 · ' + bits.join(' · ')), el('ul.hig-list.m.vote' + (p.anonymous ? '.anon' : ''), rows), footnote(foot)];
  }
  /** After 마감: ‘투표 결과’ — most votes first, the top one(s) bold with ‘가장 많음’, votes · share of voters. */
  function pollResult(n) {
    var p = n.poll;
    var voters = p.voted;
    var counts = p.options.map(function (o) { return o.count; });
    var top = Math.max.apply(null, counts.concat([0]));
    var order = p.options.map(function (o, i) { return i; }).sort(function (a, b) { return counts[b] - counts[a] || a - b; });
    var rows = order.map(function (i) {
      var o = p.options[i], win = top > 0 && o.count === top;
      var pct = voters ? Math.round(100 * o.count / voters) : 0;
      return el('li.hig-list__row.vrow' + (win ? '.win' : ''),
        el('span.hig-list__text', el('span.hig-list__title', o.text, win ? el('span.vwin', '가장 많음') : null),
          el('span.vbar', el('i', { style: 'width:' + (top ? Math.round(100 * o.count / top) : 0) + '%' })),
          o.names.length ? el('span.hig-list__subtitle.wrap-sub', o.names.join(', ')) : null),
        el('span.hig-list__detail.num', o.count + ' · ' + pct + '%'));
    });
    var foot = p.total + '명 중 ' + voters + '명 참여';
    if (p.notYet.length) foot += ' · 안 한 사람: ' + p.notYet.join(', ');
    if (!voters) foot += ' · 아무도 투표하지 않았어요.';
    else if (p.multi) foot += ' · 여러 개 고르기라 비율 합이 100%를 넘을 수 있어요.';
    return [sectionHeader('투표 결과 · 마감됨 ' + p.deadline.slice(5).replace('-', '/')),
      el('ul.hig-list.m.vote.result' + (p.anonymous ? '.anon' : ''), rows), footnote(foot)];
  }

  /** 투표 붙이기 as a disclosure box: header (checkbox + chevron); checked → it opens downward:
   * level 1 rows = 방식 · 고르기 · 마감, level 2 = a box inside the box with the choices. */
  function pollBox(old) {
    var locked = !!(old && old.hasBallots);
    var on = el('input.hig-check', { type: 'checkbox', id: 'poll-on', checked: !!old, disabled: locked ? true : null });
    var chev = el('span.dchev', old ? '⌃' : '⌄');
    var rowsBox = el('div.vopts');
    function optionRow(text, fixed) {
      var input = el('input.hig-input.vopt', { value: text || '', maxlength: 100, placeholder: '선택지', readonly: fixed ? true : null });
      var r = el('div.voptrow', fixed ? null : el('button.vminus', { type: 'button', 'aria-label': '선택지 지우기', onclick: function () { r.remove(); } }, '−'), input);
      r.input = input;
      return r;
    }
    (old ? old.options.map(function (o) { return o.text; }) : ['', '']).forEach(function (t) { rowsBox.appendChild(optionRow(t, locked)); });
    var add = el('button.vadd', { type: 'button', onclick: function () {
      var r = optionRow('', false);
      rowsBox.appendChild(r);
      r.input.focus();
    } }, '＋ 선택지 추가');
    var mode = old && old.anonymous ? 'anon' : 'public', multi = old && old.multi ? 'multi' : 'one';
    function seg(options, value, set) {
      var wrap = el('div.hig-segmented.vseg', { role: 'radiogroup' });
      options.forEach(function (o) {
        wrap.appendChild(el('button.hig-segmented__item', { type: 'button', role: 'radio', 'aria-checked': String(o[0] === value), disabled: locked ? true : null,
          onclick: function () {
            set(o[0]);
            [].forEach.call(wrap.children, function (b, k) { b.setAttribute('aria-checked', String(options[k][0] === o[0])); });
          } }, o[1]));
      });
      return wrap;
    }
    var deadline = el('input.hig-input.vdl', { type: 'datetime-local', value: old && old.deadline ? old.deadline.replace(' ', 'T') : '' });
    var body = el('div.dbody', { hidden: old ? null : true },
      el('div.drow', el('span.dk', '방식'), seg([['public', '공개'], ['anon', '무기명']], mode, function (v) { mode = v; })),
      el('div.drow', el('span.dk', '고르기'), seg([['one', '하나만'], ['multi', '여러 개']], multi, function (v) { multi = v; })),
      el('div.drow', el('span.dk', '마감'), deadline),
      el('div.dinner', el('div.dsub', '선택지'), rowsBox, add),
      el('div.dnote', locked ? '이미 투표한 사람이 있어서 방식과 기존 선택지는 바꿀 수 없어요. 새 선택지와 마감만 바꿀 수 있어요.'
        : '공개는 고른 사람 이름이, 무기명은 표 수만 보여요. 마감을 비워 두면 마감 없음.'));
    function sync() { body.hidden = !on.checked; chev.textContent = on.checked ? '⌃' : '⌄'; }
    on.addEventListener('change', sync);
    var head = el('label.dhead', { for: 'poll-on' }, on, el('span.dtitle', '투표 붙이기'), chev);
    var node = el('div.disc', head, body);
    node.value = function () {
      if (!on.checked) return null;
      var options = [].map.call(rowsBox.querySelectorAll('.vopt'), function (i) { return i.value.trim(); }).filter(String);
      return { options: options, anonymous: mode === 'anon', multi: multi === 'multi', deadline: deadline.value.replace('T', ' ') };
    };
    return node;
  }

  /** 메일 받는 사람: a chip per member (accent = gets it); no address = dimmed; 모두 선택 · 모두 해제. */
  function recipientChips(people, chosen) {
    var count = el('span.dtitle');
    var wrap = el('div.mchips');
    var chips = people.map(function (p) {
      var c = el('button.hig-chip.mchip', { type: 'button', 'aria-pressed': String(p.mail && chosen.indexOf(p.name) >= 0),
        disabled: p.mail ? null : true, title: p.mail ? null : '메일 주소가 없어요',
        onclick: function () { c.setAttribute('aria-pressed', String(c.getAttribute('aria-pressed') !== 'true')); upd(); } }, p.name);
      c.who = p.name;
      wrap.appendChild(c);
      return c;
    });
    function all(onoff) { chips.forEach(function (c) { if (!c.disabled) c.setAttribute('aria-pressed', String(onoff)); }); upd(); }
    function upd() { count.textContent = '받는 사람 ' + node.value().length + '명'; }
    var node = el('div', el('div.drow', count, el('span.mall', el('button.vadd', { type: 'button', onclick: function () { all(true); } }, '모두 선택'),
      el('span.dot', '·'), el('button.vadd', { type: 'button', onclick: function () { all(false); } }, '모두 해제'))), wrap);
    node.value = function () { return chips.filter(function (c) { return c.getAttribute('aria-pressed') === 'true'; }).map(function (c) { return c.who; }); };
    upd();
    return node;
  }

  /** 새 공지 / 수정: the writing sheet holds only the title and the body (the body fills the
   * screen and scrolls inside). ‘게시 설정’ opens a half-height sheet over it with everything
   * else and the 게시 button at its foot; it closes with 닫기, a drag down or a tap outside. */
  function noticeSheet(n, people) {
    people = people || [];
    var title = el('input.hig-input.ct', { value: n ? n.title : '', maxlength: 200, placeholder: '제목' });
    var body = el('textarea.hig-input.cb', { maxlength: 20000, placeholder: '내용' });
    body.value = n ? n.body : '';
    var scrim = el('div.hig-scrim', { onclick: closeAll });
    var err = el('p.err');
    var box = el('div.hig-sheet.app-sheet.compose', { role: 'dialog', 'aria-label': n ? '공지 수정' : '새 공지' }, el('div.hig-sheet__grabber'),
      el('div.sheet-bar', textButton('취소', closeAll), el('span.sheet-t', n ? '공지 수정' : '새 공지'), textButton('게시 설정', openSettings, true)),
      el('div.cbox', title, body), err);
    function closeAll() { settings.close(); scrim.remove(); box.remove(); }
    document.body.appendChild(scrim);
    document.body.appendChild(box);
    setTimeout(function () { title.focus(); }, 50);

    // the settings sheet (built once, so what was picked stays when it is closed and opened again)
    var later = !!(n && n.publishAt);
    var pin = el('input.hig-switch', { type: 'checkbox', 'aria-label': '중요', checked: n && n.pinned });
    var when = el('input.hig-input.vdl', { type: 'datetime-local', value: n && n.publishAt ? n.publishAt.replace(' ', 'T') : '' });
    var whenRow = el('div.drow', { hidden: later ? null : true }, el('span.dk', '올라가는 시각'), when);
    var whenSeg = el('div.hig-segmented.hig-segmented--full', { role: 'radiogroup' }, [['now', '지금'], ['later', '예약']].map(function (o) {
      return el('button.hig-segmented__item', { type: 'button', role: 'radio', 'aria-checked': String((o[0] === 'later') === later),
        onclick: function () {
          later = o[0] === 'later';
          [].forEach.call(whenSeg.children, function (b, k) { b.setAttribute('aria-checked', String((k === 1) === later)); });
          whenRow.hidden = !later;
          if (later && !when.value) {
            var d = new Date(Date.now() + 86400000);
            d.setHours(9, 0, 0, 0);
            when.value = d.getFullYear() + '-' + ('0' + (d.getMonth() + 1)).slice(-2) + '-' + ('0' + d.getDate()).slice(-2) + 'T09:00';
          }
          go_.textContent = n ? '저장' : later ? '예약 게시' : '게시';
        } }, o[1]);
    }));
    var mailed = !!(n && n.mailed);
    var mailOn = el('input.hig-switch', { type: 'checkbox', 'aria-label': '메일로도 보내기', checked: !!(n && n.mailTo && n.mailTo.length), disabled: mailed ? true : null });
    var who = recipientChips(people, (n && n.mailTo) || []);
    var mailBody = el('div', { hidden: mailOn.checked ? null : true }, who);
    mailOn.addEventListener('change', function () { mailBody.hidden = !mailOn.checked; });
    var poll = pollBox(n && n.poll);
    var serr = el('p.err');
    var go_ = el('button.hig-button.hig-button--prominent.gobtn', { type: 'button', onclick: post }, n ? '저장' : later ? '예약 게시' : '게시');
    var sscrim = el('div.hig-scrim.light', { onclick: function () { settings.close(); } });
    var grab = el('div.hig-sheet__grabber');
    var sheet2 = el('div.hig-sheet.app-sheet.half', { role: 'dialog', 'aria-label': '게시 설정' }, grab,
      el('div.sheet-bar', el('span'), el('span.sheet-t', '게시 설정'), textButton('닫기', function () { settings.close(); })),
      el('div.half-body',
        el('div.dgroup', el('div.drow', el('span.dtitle', '중요 (맨 위에 고정)'), pin)),
        n ? null : el('div.dlabel', '게시'), n ? null : el('div.dgroup', whenSeg, whenRow),
        el('div.dlabel', '메일'), el('div.dgroup', el('div.drow', el('span.dtitle', '메일로도 보내기'), mailOn), mailBody),
        mailed ? footnote('메일은 ' + n.mailed + '에 이미 보냈어요.') : footnote('메일은 공지가 올라가는 시각에 함께 나가요.'),
        el('div.dlabel', '투표'), poll),
      el('div.half-foot', serr, go_));
    var settings = {
      open: false,
      show: function () {
        if (this.open) return;
        this.open = true;
        sheet2.classList.remove('full');
        document.body.appendChild(sscrim);
        document.body.appendChild(sheet2);
      },
      close: function () { if (!this.open) return; this.open = false; sscrim.remove(); sheet2.remove(); }
    };
    // drag the grabber / bar: down closes, up opens it to full height
    (function () {
      var y0 = null;
      function start(e) {
        if (e.target.closest && e.target.closest('button')) return;
        y0 = (e.touches ? e.touches[0] : e).clientY;
        document.addEventListener(e.touches ? 'touchend' : 'mouseup', end, { once: true });
      }
      function end(e) {
        if (y0 === null) return;
        var dy = (e.changedTouches ? e.changedTouches[0] : e).clientY - y0;
        y0 = null;
        if (dy > 60) { if (sheet2.classList.contains('full')) sheet2.classList.remove('full'); else settings.close(); }
        else if (dy < -40) sheet2.classList.add('full');
      }
      [grab, sheet2.querySelector('.sheet-bar')].forEach(function (h) {
        h.addEventListener('touchstart', start, { passive: true });
        h.addEventListener('mousedown', start);
      });
    })();
    function openSettings() {
      err.textContent = '';
      if (!title.value.trim()) { err.textContent = '제목을 넣어 주세요.'; title.focus(); return; }
      settings.show();
    }
    function post() {
      serr.textContent = '';
      var data = { title: title.value, body: body.value, pinned: pin.checked, poll: poll.value(),
                   publishAt: later ? when.value.replace('T', ' ') : '' };
      if (!mailed) { data.mailOn = mailOn.checked; data.mailTo = mailOn.checked ? who.value() : []; }
      if (n) data.id = n.id;
      go_.disabled = true;
      write(n ? 'notice.update' : 'notice.create', data).then(function (r) {
        closeAll();
        toast(n ? '고쳤어요' : later ? '예약했어요' : '게시했어요');
        if (n || later) { if (later) go('notices'); else route_(); } else go('notice/' + r.id);
      }, function (e) { if (e && e.code !== 'cancelled') serr.textContent = e.message; }).then(function () { go_.disabled = false; });
    }
  }

  // ---------- 재고 찾기 (2026-12-10; edits 2026-12-17): everyone's items, from the copy of the Dropbox files ----------
  var stockView = { q: '' };
  function stockScreen() {
    var input = el('input.hig-input.stock-q', { type: 'search', placeholder: '품목, Cat#, 위치로 찾기', value: stockView.q, 'aria-label': '재고 찾기', enterkeyhint: 'search' });
    var holder = el('div');
    var timer = null, seq = 0;
    function run() {
      var q = input.value.trim(), my = ++seq;
      stockView.q = q;
      holder.replaceChildren(spinner());
      api('stock.search', { q: q }).then(function (r) {
        if (my !== seq) return;
        holder.replaceChildren.apply(holder, stockResult(r, q, run));
      }, function (e) { if (my === seq) holder.replaceChildren(el('p.empty-note', e.message)); });
    }
    input.addEventListener('input', function () { clearTimeout(timer); timer = setTimeout(run, 350); });
    screen([largeTitle('재고 찾기'), el('div.m.stock-bar', input), holder]);
    run();
  }
  /** '3분 전' from an ISO time. */
  function ago(iso) {
    var min = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
    if (!(min >= 0)) return '';
    return min < 1 ? '방금' : min < 60 ? min + '분 전' : min < 1440 ? Math.round(min / 60) + '시간 전' : Math.round(min / 1440) + '일 전';
  }
  function stockResult(r, q, again) {
    if (!r.ready) return [el('p.empty-note', '아직 재고 목록이 없어요.'), footnote('데스크톱 앱이 Dropbox의 재고 파일을 읽으면 목록이 생겨요. 랩 Mac에서 앱을 한 번 열어 주세요.')];
    var out = [list([row({ icon: 'refresh', color: 'var(--green)', title: r.synced ? 'Dropbox 반영 ' + ago(r.synced) : 'Dropbox 반영 전',
      detail: r.waiting ? '대기 ' + r.waiting + '건' : '' })]),
      sectionHeader(q ? '찾은 품목' : '부족하거나 떨어진 것', r.total ? r.total + '개' : null)];
    if (!r.items.length) out.push(el('p.empty-note.sm', q ? '‘' + q + '’에 맞는 품목이 없어요.' : '부족한 품목이 없어요.'));
    else out.push(list(r.items.map(function (x) {
      var qty = x.edit && x.edit.state === 'conflict' ? status('warning', '충돌', true)
        : x.out ? status('error', '떨어짐', true) : x.low ? status('warning', '부족 · ' + x.qty + (x.unit || ''), true)
        : el('span.hig-list__detail.num', (x.qty || '–') + (x.unit || ''));
      return row({ title: x.name, sub: [x.scope === 'personal' ? (x.mine ? '내 개인' : '개인 · ' + x.owner) : '공용', x.file, x.location, x.cat].filter(Boolean).join(' · '),
        detail: qty, trail: x.edit && x.edit.state === 'wait' ? status('info', '대기', true) : null, onclick: function () { stockSheet(x, again); } });
    })));
    out.push(footnote('수량과 ‘다 씀’은 여기서 바꿀 수 있어요. 데스크톱 앱이 켜져 있으면 2분 안에 Dropbox 파일에도 들어가요. 대기 = 아직 Dropbox에 안 들어간 수정 · 충돌 = 같은 칸을 Excel에서도 바꿈'));
    return out;
  }
  function stockSheet(x, again) {
    var e = x.edit;
    var conflict = e && e.state === 'conflict';
    var start = Number(x.qty);
    var n = isFinite(start) && x.qty !== '' ? start : null;
    var num = el('span.num', { style: 'min-width:3ch;text-align:center' });
    var minus = el('button.hig-stepper__btn', { type: 'button', 'aria-label': '하나 빼기', onclick: function () { if (n > 0) { n--; show(); } } }, '−');
    var plus = el('button.hig-stepper__btn', { type: 'button', 'aria-label': '하나 더하기', onclick: function () { n++; show(); } }, '+');
    var outSw = el('input.hig-switch', { type: 'checkbox', 'aria-label': '다 씀', checked: !!x.out, onchange: function () { if (outSw.checked) { n = n === null ? null : 0; } show(); } });
    function show() {
      num.textContent = n === null ? (x.qty || '–') : n + (x.unit || '');
      minus.disabled = plus.disabled = conflict || n === null || outSw.checked;
      outSw.disabled = conflict || !x.ref;
    }
    show();
    var parts = [];
    if (conflict) {
      var pick = 'dropbox';
      var opts = [['dropbox', 'Excel 값 · ' + (e.cur || '(빈칸)'), 'Dropbox'], ['mine', (e.who === store('lab_member') ? '내 수정 · ' : e.who + '의 수정 · ') + e.value, '웹앱 · ' + e.at]];
      var radios = opts.map(function (o) {
        var rb = el('input', { type: 'radio', name: 'stockpick', value: o[0], checked: o[0] === pick ? true : null, disabled: e.canPick ? null : true,
          onchange: function () { pick = o[0]; } });
        return el('label.drow', rb, el('span.hig-list__text', el('span.hig-list__title', o[1]), el('span.hig-list__subtitle', o[2])));
      });
      parts.push(sectionHeader('같은 칸을 Excel에서도 바꿨어요'), el('div.m', el('div.dgroup', radios)),
        e.canPick ? el('div.m', el('button.hig-button.hig-button--prominent.hig-button--full', { type: 'button', onclick: function () {
          api('stock.resolve', { id: e.id, pick: pick }).then(function () { toast(pick === 'mine' ? '내 수정을 다시 넣어요' : 'Excel 값을 남겨요'); sh.close(); again(); }, failed);
        } }, '이 값으로'))
        : footnote('수정한 사람이나 매니저가 고를 거예요. 그 전까지는 Excel 값이 보여요.'));
    }
    parts.push(list([row({ title: '구분', detail: x.scope === 'personal' ? (x.mine ? '내 개인 품목' : '개인 · ' + x.owner) : '공용' }),
      row({ title: '파일', detail: x.file || '–' }), row({ title: '위치', detail: x.location || '–' }),
      row({ title: '수량', trail: el('span', { style: 'display:flex;align-items:center;gap:10px;margin-left:auto' }, num, el('span.hig-stepper', minus, plus)) }),
      row({ title: '다 씀', trail: el('span', { style: 'margin-left:auto' }, outSw) }),
      x.maker || x.cat ? row({ title: '제조사 · Cat#', detail: [x.maker, x.cat].filter(Boolean).join(' · ') }) : null]),
      footnote(x.ref ? '저장하면 서버에 바로 들어가고, Dropbox 파일에는 다음 동기화 때 들어가요. 다른 사람의 개인 품목도 고칠 수 있어요.'
        : '이 품목은 아직 여기서 고칠 수 없어요. 데스크톱 앱에서 고쳐 주세요.'),
      el('div.m', el('button.hig-button.hig-button--tinted.hig-button--full', { type: 'button', onclick: function () {
        sh.close();
        newOrder({ item: x.name, company: x.maker, catalog: x.cat, category: x.scope === 'common' ? x.file : '' });
      } }, '주문 요청하기')));
    var sh = sheet(x.name, el('div', parts), function () {
      var changed = outSw.checked !== !!x.out || (n !== null && n !== start);
      if (!changed || conflict) return true;
      return api('stock.set', outSw.checked ? { ref: x.ref, out: true } : { ref: x.ref, qty: n }).then(function (r) {
        toast(x.name + ' · ' + r.value + ' 저장했어요');
        again();
      });
    }, '저장');
  }
  // ---------- 휴가 넣기: written in my cell of the 출퇴근 기록 sheet (2026-12-16), the same as the desktop app ----------
  function leaveSheet() {
    var t = todayYmd();
    var kind = 'full';
    var from = el('input.hig-input', { type: 'date', value: t, min: addDays(t, -7) });
    var to = el('input.hig-input', { type: 'date', value: t, min: addDays(t, -7) });
    var toRow = formRow('끝나는 날', to);
    var seg = segmented([['full', '연차'], ['am', '오전 반차'], ['pm', '오후 반차'], ['trip', '출장']], kind, function (k) {
      kind = k; seg.mark(k); toRow.style.display = k === 'full' || k === 'trip' ? '' : 'none';
    });
    from.addEventListener('change', function () { if (to.value < from.value) to.value = from.value; });
    var mineBox = el('div', spinner());
    var form = el('form.hig-form.regf', { onsubmit: function (ev) { ev.preventDefault(); } },
      el('div.m', seg), formRow('시작하는 날', from), toRow, sectionHeader('다가오는 내 휴가'), mineBox,
      footnote('출퇴근 기록의 내 칸에 들어가요. 연차·출장은 근무일에만, 그날 출근 기록은 그대로 두고 오후 반차는 퇴근을 12:00으로 써요.'));
    function put(force) {
      var body = { from: from.value, to: kind === 'full' || kind === 'trip' ? to.value : from.value, kind: kind, force: force };
      return write('leave.create', body).then(function (r) {
        if (r.clash) {   // 당번 겹침 (2026-12-18): a warning only; 그래도 넣기 writes it
          var what = r.clash.map(function (c) { return (c.unit === 'week' ? dutyRange(c.date, addDays(c.date, 6)) : md(c.date)) + ' ' + c.duty; }).join(', ');
          return ask('당번이 겹쳐요', what + ' · 바꿀 사람을 찾아 데스크톱 앱의 당번 바꾸기에서 바꿔 주세요.', '그래도 넣기')
            .then(function (yes) { return yes ? put(true) : null; });
        }
        toast(r.title + ' · ' + (r.from === r.to ? md(r.from) : dutyRange(r.from, r.to)) + ' 넣었어요');
        dropSaved(['home', 'attendance.']);
        refresh('quiet');
      });
    }
    var sh = sheet('휴가·출장 넣기', form, function () { return put(false); }, '넣기');
    api('leave.list').then(function (r) {
      mineBox.replaceChildren(r.leaves.length ? list(r.leaves.map(function (l) {
        return row({ title: l.title, sub: l.from === l.to ? shortDay(l.from) : rangeText(l.from, l.to), rich: false,
          trail: smallButton('지우기', 'gray', function (btn) {
            ask(l.title + ' 지울까요?', (l.from === l.to ? shortDay(l.from) : rangeText(l.from, l.to)) + ' · 출퇴근 기록에서 빠져요. 출근 기록은 남아요.', '지우기', true).then(function (yes) {
              if (!yes) return;
              btn.disabled = true;
              write('leave.cancel', { id: l.id }).then(function () { toast('지웠어요'); sh.close(); dropSaved(['home', 'attendance.']); refresh('quiet'); },
                function (e) { btn.disabled = false; failed(e); });
            });
          }) });
      })) : el('p.empty-note.sm', '다가오는 내 휴가가 없어요.'));
    }, function (e) { mineBox.replaceChildren(el('p.empty-note.sm', e.message)); });
  }

  var orderView = { filter: '' };
  var homeLane = { pick: '' };
  var STATE_KIND = { '요청': 'info', '주문함': 'warning', '입고됨': 'success', '취소': 'neutral' };
  function ordersScreen(filter) {
    if (filter) orderView.filter = filter;
    if (filter === 'lanes') orderView.filter = '';
    var top = [navbar('주문 요청', backButton('lab'), iconButton('plus', '새 주문 요청', function () { orderSheet(null, state.orderMeta); }))];
    load(top, function () { return cached('order.list'); }, function (r) {
      state.orderMeta = r;
      var out = [];
      var hasLanes = r.orders.some(function (o) { return o.lane !== undefined; });
      if (hasLanes) {
        // my three groups first: tap a tile for only that group (again = all three); 'all' = the whole lab list
        var g = lanesFromOrders(r.orders);
        out.push(el('div.trio-wrap', laneTiles(g, orderView.filter, function (k) { orderView.filter = k; ordersScreen(); })));
        if (orderView.filter !== 'all') {
          var shown = LANES.filter(function (x) { return !orderView.filter || x.key === orderView.filter; });
          shown.sort(function (a, b) { return ['incoming', 'doing', 'mine'].indexOf(a.key) - ['incoming', 'doing', 'mine'].indexOf(b.key); });
          shown.forEach(function (l) {
            var rows = g[l.key].open;
            out.push(sectionHeader(l.name, rows.length + '건' + (g[l.key].arrived ? ' · 입고 ' + g[l.key].arrived : '')));
            out.push(rows.length ? list(rows.map(function (o) { return laneRow(o, l.key); })) : el('p.empty-note.sm', l.empty));
          });
          out.push(list([row({ title: '연구실 전체 주문 요청', accent: true, onclick: function () { orderView.filter = 'all'; ordersScreen(); } })]));
          out.push(footnote('최근 7일 안에 입고된 주문은 위 숫자 아래 점 막대에 흐린 점으로만 남아요.'));
          return out;
        }
      }
      var list0 = r.orders;
      var wait = list0.filter(function (o) { return o.state === '요청'; }), doing = list0.filter(function (o) { return o.state === '주문함'; }),
        done = list0.filter(function (o) { return o.state === '입고됨' || o.state === '취소'; }).slice(0, 30);
      function orow(o) {
        return row({ title: o.item, sub: [o.company, o.catalog, o.qty ? o.qty + '개' : '', '요청 ' + o.requester, o.date.slice(5, 10).replace('-', '/')].filter(Boolean).join(' · '),
          trail: status(STATE_KIND[o.state], o.state), onclick: function () { go('order/' + o.id); } });
      }
      if (wait.length) out.push(sectionHeader('처리 대기 ' + wait.length), list(wait.map(orow)));
      if (doing.length) out.push(sectionHeader('주문함 ' + doing.length), list(doing.map(orow)));
      if (done.length) out.push(sectionHeader('끝남 (최근)'), list(done.map(orow)));
      if (!out.length) out.push(el('p.empty-note', '주문 요청이 없어요. + 로 새 요청을 만들어요.'));
      out.push(footnote('요청을 누르면 상세가 열리고, 거기서 주문함·입고됨으로 바꿔요. 담당자 없는 카테고리는 ' + (r.contact || '주문 담당자') + '님에게 가요.'));
      return out;
    });
  }
  function orderScreen(id) {
    var top = navbar('주문 요청', backButton('orders'));
    load(top, function () { return cached('order.list'); }, function (r) {
      state.orderMeta = r;
      var o = r.orders.filter(function (x) { return x.id === id; })[0];
      if (!o) return el('p.empty-note', '지워진 요청이에요.');
      top.querySelector('.hig-navbar__trailing').appendChild(textButton('수정', function () { orderSheet(o, r); }));
      var seg = null, busy = false;
      /** The tapped state shows at once (the server takes a few seconds); on failure it goes back. */
      function setState(s) {
        if (busy) return;
        busy = true;
        var was = o.state;
        if (seg) seg.mark(s, true);
        write('order.status', { id: o.id, state: s }).then(function (x) {
          // keep the answer in the saved list, so the screen redraws at once without asking the server again
          var k = ckey('order.list'), d = saved[k] ? saved[k].d : r;
          if (d && d.orders) d.orders.forEach(function (y) { if (y.id === o.id) Object.assign(y, x.order || { state: s }); });
          if (d) putSaved(k, d);
          toast(s + (x.mailed ? ' · 요청자에게 메일 보냄' : '')); route_();
        }, function (e) { busy = false; if (seg) seg.mark(was, false); failed(e); });
      }
      return [el('div.notice', status(STATE_KIND[o.state], o.state), el('h2.nt', o.item), el('div.nm', '요청 ' + o.requester + ' · ' + o.date + (o.owner ? ' · 담당 ' + o.owner : ''))),
        list([row({ title: '제조사 · Cat#', detail: [o.company, o.catalog].filter(Boolean).join(' · ') || '–' }),
          row({ title: '수량 · 단가', detail: [o.qty, o.price].filter(Boolean).join(' · ') || '–' }),
          row({ title: '카테고리', detail: o.category || '선택 안 함' }),
          o.link ? el('li.hig-list__row', el('span.hig-list__title', '링크'), /^https?:\/\//i.test(o.link) ? el('a.hig-list__detail.linkish', { href: o.link, target: '_blank', rel: 'noopener noreferrer' }, '열기') : el('span.hig-list__detail', o.link)) : null,
          o.note ? row({ title: '용도·메모', sub: o.note, wrap: true, rich: false }) : null,
          row({ title: '담당자 메일', detail: o.mailed || '안 보냄' }),
          o.ordered ? row({ title: '주문일', detail: o.ordered }) : null,
          o.received ? row({ title: '입고일', detail: o.received }) : null,
          row({ title: '상태 알림', detail: o.notify ? '켬' : '끔' })]),
        sectionHeader('상태'),
        seg = segmented([['요청', '요청'], ['주문함', '주문함'], ['입고됨', '입고됨']], o.state, function (s) { if (s !== o.state) setState(s); }),
        footnote('주문함을 고르면 주문일, 입고됨을 고르면 입고일이 오늘로 채워지고, 알림이 켜져 있으면 요청자에게 메일이 가요.'),
        o.state !== '취소' ? el('div.cancel-row', el('button.hig-delete.hig-delete--label', { onclick: function () {
          ask('요청을 취소할까요?', o.item + ' · 행은 남고 상태만 취소로 바뀌어요.', '요청 취소', true).then(function (yes) { if (yes) setState('취소'); });
        } }, icon('trash'), '요청 취소…')) : null];
    });
  }
  /** ＋ 요청하기 from anywhere (요약 주문, 재고 찾기): the categories come from the order list. */
  function newOrder(prefill) {
    var go1 = function (meta) { orderSheet(null, meta, prefill); };
    if (state.orderMeta) return go1(state.orderMeta);
    cached('order.list').then(function (r) { state.orderMeta = r; go1(r); }, function () { go1(null); });
  }
  function orderSheet(o, meta, prefill) {
    meta = meta || { categories: [] };
    var pf = prefill || {};
    function field(v, opts) { return el('input.hig-input', Object.assign({ value: v || '' }, opts || {})); }
    var item = field(o ? o.item : pf.item, { maxlength: 300, placeholder: '필수' }), company = field(o ? o.company : pf.company), catalog = field(o ? o.catalog : pf.catalog);
    var qty = field(o ? o.qty : '1', { inputmode: 'numeric' }), price = field(o && o.price, { inputmode: 'numeric', placeholder: '예: 32000' });
    var link = field(o && o.link, { type: 'url', placeholder: 'https://' });
    var cat = select([['', '선택 안 함']].concat(meta.categories.map(function (c) { return [c.name, c.name + (c.owner ? ' · ' + c.owner : '')]; })), o ? o.category : (pf.category || ''));
    var note = el('textarea.hig-input.ta', { style: 'min-height:90px' }); note.value = o ? o.note : '';
    var notify = el('input.hig-switch', { type: 'checkbox', 'aria-label': '상태 알림', checked: o ? o.notify : true });
    var form = el('form.hig-form.regf', { onsubmit: function (ev) { ev.preventDefault(); } },
      formRow('품목', item), el('div.two', formRow('제조사', company), formRow('Cat#', catalog)), el('div.two', formRow('수량', qty), formRow('단가', price)),
      formRow('링크', link), formRow('카테고리', cat, '고른 카테고리의 담당자에게 요청 메일이 가요'), formRow('용도·메모', note),
      el('ul.hig-list', el('li.hig-list__row', el('span.hig-list__title', '상태가 바뀌면 나에게 메일'), notify)));
    sheet(o ? '요청 수정' : '새 주문 요청', form, function () {
      var data = { item: item.value, company: company.value, catalog: catalog.value, qty: qty.value, price: price.value, link: link.value,
                   category: cat.input.value, note: note.value, notify: notify.checked };
      if (o) data.id = o.id;
      return write(o ? 'order.update' : 'order.create', data).then(function (r) {
        toast(o ? '고쳤어요' : (r.mailed ? '요청했어요 · 담당자에게 메일 보냄' : '요청했어요'));
        if (o) route_(); else go('order/' + r.id);
      });
    }, o ? '저장' : '요청');
  }

  function budgetScreen(all) {
    load(navbar(all ? '장부' : '예산', backButton(all ? 'budget' : 'lab')), function () { return cached('budget.lab', { limit: all ? 2000 : 8 }); }, function (b) {
      var out = [];
      var me = b.mine;
      function entry(e) {
        return row({ title: e.desc || '–', sub: e.date,
          detail: el('span.hig-list__detail.num', { style: e.income ? 'color:var(--green)' : null }, e.income ? '+' + won(e.income) : '−' + won(e.expense || 0)) });
      }
      if (all) return [list([row({ title: '현재 잔액', detail: won(b.balance) })]), sectionHeader('전체 ' + b.entries + '건 (최근부터)'), list(b.ledger.map(entry))];
      if (b.round) {
        out.push(el('div.hig-card.fee',
          el('div.today-top', el('span.hig-card__eyebrow', '내 랩비 · ' + b.round.label + ' 회차'),
            me ? status(me.state === '납부 완료' ? 'success' : me.state === '일부 납부' ? 'warning' : me.state === '없음' ? 'neutral' : 'error', me.state === '납부 완료' ? '납부 확인' : me.state) : null),
          me ? el('div.big-time', won(me.total).replace('원', ''), el('small', '원')) : el('div.big-time.word', '명단에 없어요'),
          el('div.today-sub', me ? (me.state === '납부 완료' ? (me.paidOn ? me.paidOn + ' 장부에 "' + me.name + ' 랩비" 입금이 있어요' : '입금 확인') : me.paid ? won(me.paid) + ' 입금 · 남은 ' + won(me.left) : '장부에 "' + me.name + ' 랩비" 입금이 아직 없어요')
            : '랩비 탭에 내 이름이 없어요.'),
          me ? el('ul.hig-list.kv', row({ title: '지난 회차 미납', detail: won(me.carryover) }), row({ title: '이번 랩비', detail: won(me.fee) }),
            row({ title: '합계', detail: el('span.hig-list__detail.num', el('b', won(me.total))) })) : null));
      }
      out.push(sectionHeader('연구실 전체'), list([row({ title: '현재 잔액', detail: won(b.balance) })]));
      out.push(sectionHeader('최근 내역', textButton('전체 보기', function () { go('ledger'); })), list(b.ledger.map(entry)));
      if (b.round) {
        var paid = b.round.lines.filter(function (l) { return l.state === '납부 완료' || l.state === '없음'; }).length;
        var unpaid = b.round.lines.filter(function (l) { return !(l.state === '납부 완료' || l.state === '없음'); });
        out.push(sectionHeader('이번 회차 납부 ' + paid + '/' + b.round.lines.length),
          el('div.hig-card.pay-sum', ring(paid, b.round.lines.length, paid + '/' + b.round.lines.length),
            el('div.pay-sum__text', el('b', unpaid.length ? '안 낸 사람 ' + unpaid.length + '명' : '모두 냈어요'),
              unitDots(b.round.lines.map(function (l) { return l.state === '납부 완료' || l.state === '없음' ? { state: 'success' } : l.state === '일부 납부' ? { state: 'warning' } : { empty: true }; }), '낸 사람 ' + paid + '명, 안 낸 사람 ' + unpaid.length + '명', true),
              unpaid.length ? el('span', unpaid.map(function (l) { return l.name; }).join(' · ')) : null)),
          list(b.round.lines.map(function (l) {
            return row({ title: l.name, sub: l.carryover ? '미납 이월 ' + won(l.carryover) : '', rich: false,
              detail: el('span.hig-list__detail', status(l.state === '납부 완료' ? 'success' : l.state === '일부 납부' ? 'warning' : l.state === '없음' ? 'neutral' : 'error', l.state + (l.left && l.state !== '미납' ? ' · 남은 ' + won(l.left) : ''), true)) });
          })));
      }
      out.push(footnote('연구실 안에서만 쓰는 앱이라 모두가 잔액·장부·납부 현황까지 볼 수 있어요. 예산 고치기는 데스크톱 앱에서 해요.'));
      return out;
    });
  }

  // ---------- routing ----------
  function go(path) { if (location.hash === '#/' + path) route_(); else location.hash = '#/' + path; }
  function closeOverlays() {
    [].forEach.call(document.querySelectorAll('body > .hig-sheet, body > .hig-scrim, body > .hig-alert'), function (n) { n.remove(); });
  }
  function route_() {
    closeOverlays();
    state.refresh = null;
    show();
    window.scrollTo(0, 0);
  }
  /** Ask the server again for what the current screen shows. mode 'pull' (user pulled) or 'quiet' (5-minute refresh). */
  var pullLive = false;
  function refresh(mode) {
    if (state.busy || !store('lab_key') || !store('lab_member') || state.route === 'tap' || state.route === 'me') return Promise.resolve();
    pullLive = mode === 'pull' && state.route === 'home';
    state.busy = true;
    if (mode === 'quiet') banner(true);
    state.loading = null;
    state.refresh = mode;
    show();
    state.refresh = null;
    return Promise.resolve(state.loading).then(function () {
      state.busy = false; banner(false);
      if (mode === 'pull') toast('새로 받았어요');
    }, function () { state.busy = false; banner(false); });
  }
  function show() {
    var path = (location.hash || '#/home').replace(/^#\/?/, '') || 'home';
    state.route = path;
    var p = path.split('/');
    switch (p[0]) {
      case 'me': return meScreen();
      case 'schedule': return scheduleScreen();
      case 'res': return resScreen(p[1]);
      case 'eq': resView.eq = p[1] || resView.eq; resView.mine = false; return resScreen(p[2]);
      case 'work': return workScreen();
      case 'guides': return guidesScreen();
      case 'lab': return labScreen();
      case 'stock': return stockScreen();
      case 'today': return load(navbar('연구실 오늘', backButton('lab')), function () { return cached('home'); }, function (r) {
        return r.manager && r.lab ? labView(r.lab).slice(1) : [el('p.empty-note', '매니저만 보는 화면이에요.')];
      });
      case 'notices': return noticesScreen();
      case 'notice': return noticeScreen(p[1]);
      case 'orders': return ordersScreen(p[1]);
      case 'order': return orderScreen(p[1]);
      case 'budget': return budgetScreen(false);
      case 'ledger': return budgetScreen(true);
      default: state.route = 'home'; return homeScreen();
    }
  }

  function theme() {
    var dark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
    document.documentElement.setAttribute('data-theme', dark ? 'dark' : 'light');
    var meta = document.querySelector('meta[name=theme-color]');
    if (meta) meta.setAttribute('content', dark ? '#000000' : '#f5f5f7');
  }

  function boot() {
    if (!store('lab_key') || !store('lab_member')) return googleScreen();
    if (savedFor !== store('lab_member')) { saved = readSaved(); savedFor = store('lab_member'); }
    var tag = sessionStorage.getItem('pending_tap');
    if (tag) {
      sessionStorage.removeItem('pending_tap');
      state.route = 'tap';
      return tapScreen(JSON.parse(tag));
    }
    opening();
  }
  var savedFor = store('lab_member');
  /** A sheet or alert is open, or the person is typing: a background refresh must not redraw now. */
  function uiBusy() {
    var a = document.activeElement;
    return !!(document.querySelector('body > .hig-sheet, body > .hig-alert') || (a && /^(TEXTAREA|INPUT|SELECT)$/.test(a.tagName)));
  }
  /** App opened. First time: the loading screen while 요약 (home) is read, then 요약 shows and the other
   * screens' data follows in the background (a tab opened before that asks for its own data at once).
   * Later: the saved screens at once, and everything read again in the background. */
  function opening() {
    if (!Object.keys(saved).length) {
      var calls = openingCalls();
      var ld = loadingScreen();
      return cached('home').then(function () {
        ld.finish(route_);
        state.busy = true;
        readAll(calls.slice(1)).then(function () { state.busy = false; }, function () { state.busy = false; });
      }, function (e) {
        ld.close();
        if (e.code !== 'need_pin' && e.code !== 'need_member') route_();
      });
    }
    // Opened again (home-screen app): always ask again. What was seen last stays dimmed until 요약 is in,
    // then the other screens' data follows in the background.
    route_();
    state.busy = true;
    banner(true);
    document.body.classList.add('stale');
    function redraw() { state.refresh = 'quiet'; if (!uiBusy()) show(); state.refresh = null; }
    function undim() { document.body.classList.remove('stale'); }
    var calls = openingCalls();
    readAll(calls.slice(0, 1)).then(function () {
      undim(); redraw();
      return readAll(calls.slice(1));
    }).then(function () {
      state.busy = false; redraw(); banner(false);
    }, function () { state.busy = false; undim(); banner(false); });
  }
  // a different line each time the loading screen shows (never the same one twice in a row)
  var QUOTES = ['오늘 실험은 한 번에 될 거예요. 아마도요.', '실패한 실험도 데이터예요. 그렇다고 믿어요.',
    '피펫 팁은 넉넉하게, 마음은 여유롭게', '오늘의 n수가 내일의 figure가 됩니다', '논문은 언젠가 나와요. 진짜로요.',
    '커피 한 잔 하고 시작해도 괜찮아요', '대조군도 소중한 하루 보내세요', '오늘도 p < 0.05 같은 하루 되세요',
    '라벨은 꼼꼼히, 기억은 믿지 말기', '장비도 쉬어야 해요. 당신도요.', '세포는 기다려 주지 않지만 점심은 챙기세요',
    '재현되는 하루가 되길 바라요'];
  function pickQuote() {
    var last = -1;
    try { last = +(localStorage.getItem('lab_quote') || -1); } catch (e) { /* private mode */ }
    var i = Math.floor(Math.random() * (QUOTES.length - 1));
    if (i >= last && last >= 0) i++;
    try { localStorage.setItem('lab_quote', String(i)); } catch (e) { /* private mode */ }
    return QUOTES[i];
  }
  var LOADING_MIN_MS = 1800;   // the intro (blue wash, mark, line) plays at least this long
  /** The first-open loading screen: blue wash, the mark drawn in lines, a witty line typed out, ripples while waiting. */
  function loadingScreen() {
    app.textContent = '';
    var still = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    var svg = '<svg viewBox="0 0 96 96" aria-hidden="true"><circle class="ld-pulse" cx="48" cy="48" r="30"/><circle class="ld-pulse p2" cx="48" cy="48" r="30"/>' +
      '<circle class="ld-ring r2" cx="48" cy="48" r="44"/><circle class="ld-ring r1" cx="48" cy="48" r="30"/><path class="ld-chk" d="M35 49 l9 9 l18 -19"/></svg>';
    var mark = el('div.ld-mark');
    mark.innerHTML = svg;
    var line = el('div.ld-s', { 'aria-live': 'polite' });
    var stt = el('span', '요약 받는 중');
    var box = el('div.ld' + (still ? '.still' : ''), { role: 'status', 'aria-label': '처음 화면을 준비하고 있어요' },
      el('div.ld-wash'), mark, line, el('div.ld-st', stt, el('small', '처음 한 번만 잠깐 걸려요')), el('div.ld-bar', el('i')));
    document.body.appendChild(box);
    var t0 = Date.now(), text = pickQuote(), timer = null;
    function typeLine() {
      if (still) { line.textContent = text; box.classList.add('loop'); return; }
      var i = 0;
      timer = setInterval(function () {
        line.textContent = text.slice(0, ++i);
        if (i >= text.length) { clearInterval(timer); box.classList.add('loop'); }
      }, 38);
    }
    var start = setTimeout(typeLine, still ? 0 : 1250);
    function close() { clearTimeout(start); clearInterval(timer); box.remove(); }
    return {
      close: close,
      /** Data is in: let the intro finish, draw the screen behind, then fade the loading screen out. */
      finish: function (draw) {
        setTimeout(function () {
          clearInterval(timer); line.textContent = text; box.classList.add('loop');
          stt.textContent = '준비됐어요';
          draw();
          setTimeout(function () {
            box.classList.add('out');
            setTimeout(close, 600);
          }, 250);
        }, Math.max(0, LOADING_MIN_MS - (Date.now() - t0)));
      }
    };
  }
  var bannerEl = null;
  function banner(on) {
    if (on && !bannerEl) { bannerEl = el('div.fresh-pill', { role: 'status' }, el('span.mini-spin'), '최신 내용 받는 중'); document.body.appendChild(bannerEl); }
    if (!on && bannerEl) { bannerEl.remove(); bannerEl = null; }
  }
  // pull down at the top of a screen → refresh that screen's data
  (function () {
    var y0 = null, dy = 0, pill = null, LIMIT = 70;
    function setPill(text, spin) {
      if (!pill) { pill = el('div.pull-pill'); document.body.appendChild(pill); }
      pill.textContent = '';
      pill.appendChild(spin ? el('span.mini-spin') : el('span.pull-arrow', '↓'));
      pill.appendChild(document.createTextNode(text));
      pill.style.transform = 'translate(-50%, ' + Math.min(dy * 0.5, LIMIT) + 'px)';
    }
    function clear() { if (pill) { pill.remove(); pill = null; } y0 = null; dy = 0; }
    window.addEventListener('touchstart', function (e) {
      y0 = (window.scrollY <= 0 && !state.busy && e.touches.length === 1 && !document.querySelector('body > .hig-sheet, body > .hig-alert')
        && store('lab_key') && store('lab_member') && state.route !== 'tap') ? e.touches[0].clientY : null;
      dy = 0;
    }, { passive: true });
    window.addEventListener('touchmove', function (e) {
      if (y0 === null) return;
      dy = e.touches[0].clientY - y0;
      if (dy <= 8 || window.scrollY > 0) { if (pill) { pill.remove(); pill = null; } return; }
      setPill(dy * 0.5 >= LIMIT ? '놓으면 새로고침' : '당겨서 새로고침', false);
    }, { passive: true });
    window.addEventListener('touchend', function () {
      if (y0 === null) return;
      if (dy * 0.5 >= LIMIT) {
        dy = LIMIT * 2; setPill('새로 받는 중', true);
        refresh('pull').then(clear, clear);
      } else clear();
    }, { passive: true });
  })();
  // back to the app after a while → refresh what is on screen if it is older than 5 minutes
  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState !== 'visible' || !store('lab_key') || !store('lab_member')) return;
    var keys = Object.keys(saved);
    if (keys.length && Date.now() - oldest(keys) > STALE_MS) refresh('quiet');
  });
  if ('scrollRestoration' in history) history.scrollRestoration = 'manual';

  // tag URL: ?picc=…&cmac=… → remember for this tab, clean the address bar
  (function () {
    var q = new URLSearchParams(location.search);
    if (q.get('picc') || q.get('cmac') || q.has('tap')) {
      sessionStorage.setItem('pending_tap', JSON.stringify({ picc: q.get('picc') || '', cmac: q.get('cmac') || '' }));
      history.replaceState(null, '', location.pathname + '#/home');
    }
  })();
  theme();
  if (window.matchMedia) window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', theme);
  refreshStore();
  window.addEventListener('hashchange', function () { if (store('lab_key') && store('lab_member')) route_(); });
  boot();
})();
