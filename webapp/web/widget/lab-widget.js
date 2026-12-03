// 연구실 오늘 — iPhone/Mac home-screen widget for the Scriptable app (small and medium).
// The web app's 내 정보 → 홈 화면 위젯 copies this script with the four values below filled in.
// Text rules (design system "Widget"): every line is one line (lineLimit 1) and ends with … when it
// does not fit, each line has a fixed height, the big time shrinks to 80% at most, the left column and
// the time column have fixed widths, at most 4 rows on the right (then "외 N건").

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
  event: new Color('#5856d6'), res: new Color('#0a84ff'), duty: new Color('#34c759'),
  late: new Color('#ff3b30'), ask: new Color('#ff9500')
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

// ---- pieces: every text is one line with a fixed height ----
function line(stack, text, size, color, opts) {
  opts = opts || {};
  const row = stack.addStack();
  row.size = new Size(opts.width || 0, opts.height || Math.round(size * 1.3));
  row.centerAlignContent();
  const t = row.addText(text);
  t.font = opts.font || (opts.bold ? Font.semiboldSystemFont(size) : Font.systemFont(size));
  t.textColor = color;
  t.lineLimit = 1;
  t.minimumScaleFactor = opts.scale || 1;
  if (!opts.width) row.addSpacer();
  return row;
}

function symbol(stack, name, size, color) {
  const s = SFSymbol.named(name);
  if (!s) return;
  s.applyFont(Font.semiboldSystemFont(size));
  const img = stack.addImage(s.image);
  img.imageSize = new Size(size, size);
  img.tintColor = color;
}

function dot(stack, color) {
  const d = stack.addStack();
  d.size = new Size(7, 7);
  d.cornerRadius = 3.5;
  d.backgroundColor = color;
}

function state(d) {
  if (d.mine) {
    const late = d.late === 'late';
    return { icon: 'checkmark.circle', color: late ? C.warn : C.ok, cap: late ? '출근 · 지각' : '출근',
             big: d.mine, word: false, sub: (late ? '지각' : d.late === 'excused' ? '감안' : '정시') };
  }
  if (!d.work) return { icon: 'moon', color: C.idle, cap: d.reason || '쉬는 날', big: '쉬는 날', word: true, sub: '' };
  if (d.word) return { icon: 'calendar', color: C.info, cap: d.word, big: d.word, word: true, sub: '' };
  return { icon: 'clock', color: C.idle, cap: '출근 전', big: '기록 없음', word: true, sub: d.deadline ? '지각 기준 ' + d.deadline : '' };
}

/** Right-side rows: today's items (with time), my duty, then requests · notices. */
function rows(d) {
  const out = [];
  (d.items || []).forEach(i => out.push({ color: i.kind === 'reservation' ? C.res : C.event, time: i.time, text: i.title }));
  (d.duties || []).forEach(t => out.push({ color: t.overdue ? C.late : C.duty, time: '', text: '당번 · ' + t.title }));
  const tail = [];
  if (d.asks) tail.push('요청 ' + d.asks);
  if (d.unread) tail.push('공지 ' + d.unread);
  return { list: out, tail: tail.join(' · ') };
}

function header(stack, s, text) {
  const top = stack.addStack();
  top.size = new Size(0, 18);
  top.centerAlignContent();
  symbol(top, s.icon, 15, s.color);
  top.addSpacer(5);
  const t = top.addText(text);
  t.font = Font.semiboldSystemFont(12);
  t.textColor = C.second;
  t.lineLimit = 1;
  top.addSpacer();
}

function bigTime(stack, s, width) {
  stack.addSpacer(4);
  if (s.word) line(stack, s.big, 20, C.label, { height: 36, width, font: Font.boldSystemFont(20), scale: 0.8 });
  else line(stack, s.big, 30, C.label, { height: 36, width, font: Font.boldMonospacedSystemFont(30), scale: 0.8 });
}

function small(w, d) {
  const s = state(d);
  header(w, s, s.cap);
  bigTime(w, s);
  line(w, s.word ? s.sub : [s.sub, '이번 달 ' + d.month + '일'].filter(Boolean).join(' · '), 11, C.second, { height: 14 });
  w.addSpacer();
  const r = rows(d);
  const first = r.list[0];
  const bottom = w.addStack();
  bottom.size = new Size(0, 16);
  bottom.centerAlignContent();
  symbol(bottom, 'calendar', 11, C.third);
  bottom.addSpacer(4);
  const text = first ? [first.time, first.text].filter(Boolean).join(' ') : (r.tail || '오늘 남은 일정 없음');
  const t = bottom.addText(text);
  t.font = Font.systemFont(11);
  t.textColor = C.third;
  t.lineLimit = 1;
  bottom.addSpacer();
}

function medium(w, d) {
  const s = state(d);
  const body = w.addStack();
  body.layoutHorizontally();
  const left = body.addStack();
  left.layoutVertically();
  left.size = new Size(96, 0);
  header(left, s, (+d.date.slice(5, 7)) + '월 ' + (+d.date.slice(8, 10)) + '일 (' + d.dow + ')');
  bigTime(left, s, 96);
  const sub = s.word ? [s.sub || s.cap, d.present + '/' + d.total].join(' · ') : s.sub + ' · 연구실 ' + d.present + '/' + d.total;
  line(left, sub, 11, C.second, { height: 14, width: 96 });
  left.addSpacer();
  body.addSpacer(12);
  const sep = body.addStack();
  sep.size = new Size(0.5, 0);
  sep.backgroundColor = C.sep;
  body.addSpacer(12);
  const right = body.addStack();
  right.layoutVertically();
  const r = rows(d);
  const room = r.tail ? 3 : 4;
  const shown = r.list.slice(0, room);
  shown.forEach(x => {
    const row = right.addStack();
    row.size = new Size(0, 22);
    row.centerAlignContent();
    dot(row, x.color);
    row.addSpacer(5);
    if (x.time) {
      const tt = row.addStack();
      tt.size = new Size(34, 22);
      tt.centerAlignContent();
      const ttt = tt.addText(x.time);
      ttt.font = Font.semiboldMonospacedSystemFont(12);
      ttt.textColor = C.label;
      ttt.lineLimit = 1;
      ttt.minimumScaleFactor = 0.8;
      tt.addSpacer();
      row.addSpacer(5);
    }
    const tx = row.addText(x.text);
    tx.font = Font.systemFont(12);
    tx.textColor = C.label;
    tx.lineLimit = 1;
    row.addSpacer();
  });
  if (!shown.length) line(right, '오늘 남은 일정이 없어요', 12, C.second, { height: 22 });
  if (r.tail) {
    const row = right.addStack();
    row.size = new Size(0, 22);
    row.centerAlignContent();
    dot(row, C.ask);
    row.addSpacer(5);
    const tx = row.addText(r.tail);
    tx.font = Font.systemFont(12);
    tx.textColor = C.label;
    tx.lineLimit = 1;
    row.addSpacer();
  }
  const more = r.list.length - shown.length;
  if (more > 0) line(right, '외 ' + more + '건', 10, C.second, { height: 12 });
  right.addSpacer();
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
    if (fam === 'small') small(w, d); else medium(w, d);
    stamp(w, d, offline);
  }
  if (config.runsInWidget) Script.setWidget(w);
  else await w.presentMedium();
  Script.complete();
}

await main();
