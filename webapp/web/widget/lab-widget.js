// 연구실 오늘 — iPhone/Mac home-screen widget for the Scriptable app (small, medium and large).
// The web app's 내 정보 → 홈 화면 위젯 copies this script with the values below filled in.
// What it shows, in this order: 주문 요청 · 업무 요청 · 오늘 일정 · 장비 예약 · 새 공지. Clock-in is one
// small value next to the date. Widget parameter "주문" (long-press → Edit Widget → Parameter) shows the
// order widget instead: 진행 중 · 내 요청 · 들어온 요청 with their counts and first items.
// Text rules (design system "Widget"): every line is one line (lineLimit 1) and ends with … when it does
// not fit, each row has a fixed height (counts 16, items 22, section heads 20), the count, kind/time and
// meta columns have fixed widths, the date never shrinks (the clock-in value does), overflow → "외 N건".

const CONFIG = {
  api: '',      // the web app's server address (/exec)
  app: '',      // the web app address (opened when the widget is tapped)
  member: '',   // your name
  device: '',   // this phone's device ID in the web app
  key: ''       // the lab entry key (the same one the web app keeps)
};

const C = {
  bg: Color.dynamic(new Color('#ffffff'), new Color('#1c1c1e')),
  label: Color.dynamic(new Color('#1d1d1f'), new Color('#f5f5f7')),
  second: Color.dynamic(new Color('#6e6e73'), new Color('#a1a1a6')),
  third: Color.dynamic(new Color('#3a3a3c'), new Color('#c7c7cc')),
  sep: Color.dynamic(new Color('#d1d1d6'), new Color('#3a3a3c')),
  ok: Color.dynamic(new Color('#1f8a3a'), new Color('#30d158')),
  warn: Color.dynamic(new Color('#c25e00'), new Color('#ff9f0a')),
  info: Color.dynamic(new Color('#0066cc'), new Color('#64d2ff')),
  idle: Color.dynamic(new Color('#6e6e73'), new Color('#a1a1a6')),
  late: new Color('#ff3b30')
};

const fm = FileManager.local();
const SAVE = fm.joinPath(fm.documentsDirectory(), 'lab-widget-last.json');

async function fetchData() {
  const req = new Request(CONFIG.api);
  req.method = 'POST';
  req.headers = { 'Content-Type': 'text/plain;charset=utf-8' };
  req.body = JSON.stringify({ action: 'widget', member: CONFIG.member, device: CONFIG.device, key: CONFIG.key });
  req.timeoutInterval = 20;
  const r = await req.loadJSON();
  if (!r || !r.ok) throw new Error((r && r.error) || '불러오지 못했어요');
  r.got = Date.now();
  try { fm.writeString(SAVE, JSON.stringify(r)); } catch (e) { /* no space: fine */ }
  return r;
}

function lastSaved() {
  try { return fm.fileExists(SAVE) ? JSON.parse(fm.readString(SAVE)) : null; } catch (e) { return null; }
}

// ---- pieces: every text is one line inside a stack of fixed height ----
const KINDS = [
  { key: 'orders', count: 'orders', label: '주문 요청', color: '#ff9500' },
  { key: 'requests', count: 'asks', label: '업무 요청', color: '#0a84ff' },
  { key: 'events', count: 'events', label: '오늘 일정', color: '#5856d6' },
  { key: 'reservations', count: 'reservations', label: '장비 예약', color: '#34aadc' },
  { key: 'notices', count: 'notices', label: '새 공지', color: '#ff375f' }
];

// order groups (design system "LaneBoard"); dots use the state colours of the app (요청 blue, 주문함 orange)
const LANES = [
  { key: 'doing', label: '진행 중', kind: '진행' },
  { key: 'mine', label: '내 요청', kind: '내 요청' },
  { key: 'incoming', label: '들어온 요청', kind: '들어옴' }
];
const STATE_HEX = { '요청': '#0a84ff', '주문함': '#ff9500', '입고됨': '#34c759' };
const ORDER_PARAM = /^(주문|orders?)$/i;

function text(stack, value, font, color, opts) {
  opts = opts || {};
  const t = stack.addText(String(value == null ? '' : value));
  t.font = font;
  t.textColor = color;
  t.lineLimit = 1;
  if (opts.scale) t.minimumScaleFactor = opts.scale;
  if (opts.opacity != null) t.textOpacity = opts.opacity;
  if (opts.right) t.rightAlignText();
  return t;
}

function line(stack, value, size, color, opts) {
  opts = opts || {};
  const row = stack.addStack();
  row.size = new Size(opts.width || 0, opts.height || Math.round(size * 1.3));
  row.centerAlignContent();
  text(row, value, opts.bold ? Font.semiboldSystemFont(size) : Font.systemFont(size), color);
  row.addSpacer();
  return row;
}

/** A stack of fixed width holding one line of text (time/kind/meta/count columns). */
function cell(row, value, width, height, font, color, opts) {
  const c = row.addStack();
  c.size = new Size(width, height);
  c.centerAlignContent();
  if (opts && opts.right) c.addSpacer();
  text(c, value, font, color, opts);
  if (!(opts && opts.right)) c.addSpacer();
  return c;
}

function dot(stack, hex, alpha) {
  const d = stack.addStack();
  d.size = new Size(6, 6);
  d.cornerRadius = 3;
  d.backgroundColor = new Color(hex, alpha == null ? 1 : alpha);
}

function md(d) { return (+d.date.slice(5, 7)) + '/' + (+d.date.slice(8, 10)) + ' (' + d.dow + ')'; }

/** The small clock-in value: "✓ 08:57", "✓ 10:47 지각", "출근 전", "쉬는 날" … */
function clockText(d) {
  if (d.mine) return '✓ ' + d.mine + (d.late === 'late' ? ' 지각' : '');
  if (!d.work) return d.reason || '쉬는 날';
  return d.word || '출근 전';
}

/** Top row: the date keeps its width, the clock-in value takes what is left and ends with …. */
function top(stack, d, cap) {
  const row = stack.addStack();
  row.size = new Size(0, 18);
  row.centerAlignContent();
  text(row, cap, Font.semiboldSystemFont(12), C.second);
  row.addSpacer(6);
  const right = row.addStack();
  right.centerAlignContent();
  right.addSpacer();
  text(right, clockText(d), Font.systemFont(11), d.late === 'late' ? C.warn : C.second);
  return row;
}

function countRows(stack, d) {
  KINDS.forEach(k => {
    const n = (d.counts && d.counts[k.count]) || 0;
    const row = stack.addStack();
    row.size = new Size(0, 16);
    row.centerAlignContent();
    dot(row, k.color, n ? 1 : 0.45);
    row.addSpacer(5);
    text(row, k.label, Font.systemFont(12), C.label, { opacity: n ? 1 : 0.45 });
    row.addSpacer();
    cell(row, n > 99 ? '99+' : n, 24, 16, Font.boldMonospacedSystemFont(12), C.label, { right: true, opacity: n ? 1 : 0.45 });
  });
}

/** The concrete rows: the first of each kind, then the rest in the same order. */
function pickItems(d, room) {
  const pools = KINDS.map(k => (d[k.key] || []).map(x => toItem(k, x)));
  const out = [];
  for (let round = 0; out.length < room; round++) {
    let added = false;
    pools.forEach(p => { if (out.length < room && p[round]) { out.push(p[round]); added = true; } });
    if (!added) break;
  }
  const total = KINDS.reduce((s, k) => s + ((d.counts && d.counts[k.count]) || 0), 0);
  return { list: out, more: Math.max(0, total - out.length) };
}

function toItem(k, x) {
  switch (k.key) {
    case 'orders': return { color: k.color, kind: x.state === '주문함' ? '주문함' : '주문', text: x.item, meta: x.who };
    case 'requests': return { color: k.color, kind: '업무', text: x.memo, meta: x.from };
    case 'notices': return { color: k.color, kind: '공지', text: x.title, meta: x.author };
    default: return { color: k.color, kind: x.time, text: x.title, meta: x.now ? '진행 중' : (x.end ? '~' + x.end : ''), time: true };
  }
}

function itemRow(stack, it, kindWidth, withMeta) {
  const row = stack.addStack();
  row.size = new Size(0, 22);
  row.centerAlignContent();
  dot(row, it.color);
  row.addSpacer(5);
  cell(row, it.kind, kindWidth, 22, it.time ? Font.semiboldMonospacedSystemFont(12) : Font.semiboldSystemFont(12), C.third, { scale: 0.8 });
  row.addSpacer(4);
  text(row, it.text, Font.systemFont(12), C.label);
  row.addSpacer();
  if (withMeta && it.meta) {
    row.addSpacer(4);
    cell(row, it.meta, 52, 22, Font.systemFont(11), it.late ? C.late : C.second, { right: true });
  }
}

function daysSince(ymd) {
  if (!ymd) return 0;
  const p = String(ymd).slice(0, 10).split('-').map(Number), t = new Date();
  return Math.round((new Date(t.getFullYear(), t.getMonth(), t.getDate()) - new Date(p[0], p[1] - 1, p[2])) / 864e5);
}
/** "6일째" for a request waiting (red after 3 days), "주문함" / "4일째" for one ordered. */
function laneMeta(lane, o) {
  if (lane === 'incoming') { const n = daysSince(o.date); return { t: n ? n + '일째' : '오늘', late: n > 3 }; }
  if (o.state === '주문함' && o.ordered) { const n = daysSince(o.ordered); return { t: n ? n + '일째' : '오늘 주문' }; }
  return { t: o.state || '' };
}
function laneItems(d) {
  const l = d.orders3 || {};
  const out = [];
  [['incoming', 2], ['mine', 1], ['doing', 1]].forEach(([k, n]) => (l[k] || []).slice(0, n).forEach(o => out.push({ lane: k, o })));
  return out;
}

/** Order widget, small: three count rows, then the longest-waiting request in one line. */
function orderSmall(w, d) {
  const c = (d.orders3 && d.orders3.counts) || {};
  top(w, d, '주문 · ' + (+d.date.slice(5, 7)) + '/' + (+d.date.slice(8, 10)));
  w.addSpacer(4);
  LANES.forEach(l => {
    const n = c[l.key] || 0;
    const row = w.addStack();
    row.size = new Size(0, 22);
    row.centerAlignContent();
    text(row, l.label, Font.systemFont(13), C.label, { opacity: n ? 1 : 0.45 });
    row.addSpacer();
    cell(row, n > 99 ? '99+' : n, 30, 22, Font.boldMonospacedSystemFont(17), C.label, { right: true, opacity: n ? 1 : 0.45 });
  });
  w.addSpacer(4);
  const old = ((d.orders3 && d.orders3.incoming) || []).slice().sort((a, b) => String(a.date).localeCompare(String(b.date)))[0];
  if (old) {
    const m = laneMeta('incoming', old);
    const row = w.addStack();
    row.size = new Size(0, 16);
    row.centerAlignContent();
    dot(row, STATE_HEX[old.state] || STATE_HEX['요청']);
    row.addSpacer(5);
    text(row, old.item, Font.systemFont(11), C.label);
    row.addSpacer(4);
    text(row, m.t, Font.semiboldSystemFont(11), m.late ? C.late : C.second);
  }
  w.addSpacer();
}

/** Order widget, medium: three fixed columns (label · big count · two items). */
function orderMedium(w, d) {
  const l = d.orders3 || {}, c = l.counts || {};
  top(w, d, '주문 · ' + md(d));
  w.addSpacer(6);
  const body = w.addStack();
  body.layoutHorizontally();
  LANES.forEach((ln, i) => {
    if (i) { body.addSpacer(8); const sep = body.addStack(); sep.size = new Size(0.5, 112); sep.backgroundColor = C.sep; body.addSpacer(8); }
    const col = body.addStack();
    col.layoutVertically();
    col.size = new Size(92, 112);
    const n = c[ln.key] || 0;
    line(col, ln.label, 11, C.second, { height: 14, width: 92 });
    const big = col.addStack();
    big.size = new Size(92, 32);
    big.centerAlignContent();
    text(big, n > 99 ? '99+' : n, Font.boldMonospacedSystemFont(26), C.label, { opacity: n ? 1 : 0.45 });
    big.addSpacer();
    (l[ln.key] || []).slice(0, 2).forEach(o => {
      const m = laneMeta(ln.key, o);
      line(col, o.item, 11, m.late ? C.late : C.label, { height: 16, width: 92 });
    });
    if (n > 2) line(col, '외 ' + (n - 2) + '건', 10, C.second, { height: 14, width: 92 });
    col.addSpacer();
  });
  w.addSpacer();
}

/** Order widget, large: each group with its head and up to three rows. */
function orderLarge(w, d) {
  const l = d.orders3 || {}, c = l.counts || {};
  top(w, d, '주문 · ' + (+d.date.slice(5, 7)) + '월 ' + (+d.date.slice(8, 10)) + '일 (' + d.dow + ')');
  ['incoming', 'doing', 'mine'].forEach(k => {
    const ln = LANES.filter(x => x.key === k)[0];
    const head = w.addStack();
    head.size = new Size(0, 22);
    head.bottomAlignContent();
    text(head, ln.label, Font.semiboldSystemFont(11), C.second);
    head.addSpacer();
    text(head, c[k] || 0, Font.semiboldMonospacedSystemFont(11), C.second);
    const rows = (l[k] || []).slice(0, 3);
    if (!rows.length) line(w, '없어요', 12, C.second, { height: 22 });
    rows.forEach(o => {
      const m = laneMeta(k, o);
      const row = w.addStack();
      row.size = new Size(0, 22);
      row.centerAlignContent();
      dot(row, STATE_HEX[o.state] || STATE_HEX['요청']);
      row.addSpacer(5);
      text(row, o.item, Font.systemFont(12), C.label);
      row.addSpacer();
      cell(row, k === 'incoming' ? o.who : (o.owner || o.who || ''), 52, 22, Font.systemFont(11), C.second, { right: true });
      cell(row, m.t, 44, 22, Font.systemFont(11), m.late ? C.late : C.second, { right: true });
    });
  });
  w.addSpacer();
}

function small(w, d) {
  top(w, d, (+d.date.slice(8, 10)) + '일 ' + d.dow);
  w.addSpacer(2);
  countRows(w, d);
  w.addSpacer();
}

function medium(w, d) {
  const body = w.addStack();
  body.layoutHorizontally();
  const left = body.addStack();
  left.layoutVertically();
  left.size = new Size(100, 0);
  top(left, d, md(d));
  left.addSpacer(2);
  countRows(left, d);
  left.addSpacer();
  body.addSpacer(10);
  const sep = body.addStack();
  sep.size = new Size(0.5, 0);
  sep.backgroundColor = C.sep;
  body.addSpacer(10);
  const right = body.addStack();
  right.layoutVertically();
  const p = pickItems(d, 4);
  p.list.forEach(it => itemRow(right, it, 38, false));
  if (!p.list.length) line(right, '오늘 할 일이 없어요', 12, C.second, { height: 22 });
  if (p.more > 0) line(right, '외 ' + p.more + '건', 10, C.second, { height: 12 });
  right.addSpacer();
}

function large(w, d) {
  const total = KINDS.reduce((s, k) => s + ((d.counts && d.counts[k.count]) || 0), 0);
  top(w, d, (+d.date.slice(5, 7)) + '월 ' + (+d.date.slice(8, 10)) + '일 (' + d.dow + ') · 할 일 ' + total);
  const sections = [
    { title: '주문 요청', kinds: [KINDS[0]], max: 2 },
    { title: '업무 요청', kinds: [KINDS[1]], max: 2 },
    { title: '오늘 일정 · 장비 예약', kinds: [KINDS[2], KINDS[3]], max: 3 },
    { title: '안 읽은 공지', kinds: [KINDS[4]], max: 2 }
  ];
  let any = false;
  if (d.orders3) {   // 주문 묶음 = 세 갈래: head shows the three counts, rows say which group
    const c = d.orders3.counts || {};
    sections[0] = { title: '주문 · 들어옴 ' + (c.incoming || 0) + ' · 내 요청 ' + (c.mine || 0) + ' · 진행 ' + (c.doing || 0),
                    n: (c.incoming || 0) + (c.mine || 0) + (c.doing || 0), max: 4,
                    rows: laneItems(d).map(x => { const m = laneMeta(x.lane, x.o); return { color: STATE_HEX[x.o.state] || STATE_HEX['요청'], kind: LANES.filter(l => l.key === x.lane)[0].kind, text: x.o.item, meta: m.t, late: m.late }; }) };
  }
  sections.forEach(sec => {
    const n = sec.n != null ? sec.n : sec.kinds.reduce((s, k) => s + ((d.counts && d.counts[k.count]) || 0), 0);
    if (!n) return;
    any = true;
    const head = w.addStack();
    head.size = new Size(0, 20);
    head.bottomAlignContent();
    text(head, sec.title, Font.semiboldSystemFont(11), C.second);
    head.addSpacer();
    text(head, n, Font.semiboldMonospacedSystemFont(11), C.second);
    let rows = sec.rows ? sec.rows.slice() : [];
    if (!sec.rows) sec.kinds.forEach(k => (d[k.key] || []).forEach(x => rows.push(toItem(k, x))));
    if (sec.kinds && sec.kinds.length > 1) rows.sort((a, b) => String(a.kind).localeCompare(String(b.kind)));
    rows.slice(0, sec.max).forEach(it => itemRow(w, it, 44, true));
  });
  if (!any) { w.addSpacer(8); line(w, '오늘 할 일이 없어요', 13, C.second, { height: 22 }); }
  w.addSpacer();
}

function stamp(w, d, offline) {
  if (!offline) return;
  const t = new Date(d.got || Date.now());
  w.addSpacer(2);
  line(w, '연결 안 됨 · ' + t.getHours() + ':' + String(t.getMinutes()).padStart(2, '0') + ' 내용', 9, C.second, { height: 11 });
}

async function main() {
  const w = new ListWidget();
  w.backgroundColor = C.bg;
  w.setPadding(12, 14, 12, 14);
  if (CONFIG.app) w.url = CONFIG.app + '#/home';
  w.refreshAfterDate = new Date(Date.now() + 15 * 60 * 1000);
  let d = null, offline = false;
  if (!CONFIG.api || !CONFIG.key) {
    line(w, '설정이 필요해요', 13, C.label, { bold: true });
    line(w, '웹앱 내 정보 → 홈 화면 위젯', 11, C.second);
  } else {
    try { d = await fetchData(); } catch (e) { d = lastSaved(); offline = true; if (!d) { line(w, '불러오지 못했어요', 13, C.label, { bold: true }); line(w, String(e.message || e), 11, C.second); } }
  }
  if (d) {
    const fam = config.widgetFamily || 'medium';
    if (!d.counts) { line(w, '서버를 새로 붙여 넣어 주세요', 13, C.label, { bold: true }); line(w, '웹앱 Code.gs 새 버전이 필요해요', 11, C.second); }
    else if (ORDER_PARAM.test(String(args.widgetParameter || '').trim())) {
      if (!d.orders3) { line(w, '서버를 새로 붙여 넣어 주세요', 13, C.label, { bold: true }); line(w, '주문 위젯은 Code.gs 새 버전이 필요해요', 11, C.second); }
      else if (fam === 'small') orderSmall(w, d);
      else if (fam === 'large' || fam === 'extraLarge') orderLarge(w, d);
      else orderMedium(w, d);
      if (CONFIG.app) w.url = CONFIG.app + '#/orders/lanes';
    }
    else if (fam === 'small') small(w, d);
    else if (fam === 'large' || fam === 'extraLarge') large(w, d);
    else medium(w, d);
    stamp(w, d, offline);
  }
  if (config.runsInWidget) Script.setWidget(w);
  else if (args.widgetParameter === 'large') await w.presentLarge();
  else await w.presentMedium();
  Script.complete();
}

await main();
