/**
 * 데일리 브리핑: each person's 요약 made ahead of time, so the first screen after a tag tap and the
 * 요약 tab read one row instead of opening every data file.
 *
 * - 07:00 every day: buildBriefings() writes one row per member to the 웹앱 DB tab "데일리 브리핑"
 *   (overwritten each time, no history).
 * - Every 2 hours after that (until 22:00): checkBriefings() looks at the data files' modified times and
 *   the lab calendars; only when something changed it builds again.
 * - home_ reads the row and adds today's attendance live (that sheet is always read fresh).
 *   {live:true} (pull to refresh) skips the row and works everything out from the data files.
 * Run installBriefing() once in the script editor.
 */

var BRIEF_TAB_ = '데일리 브리핑';
var BRIEF_HEAD_ = ['이름', '역할', '만든 시각', '오늘 일정', '당번', '받은 요청', '안 읽은 공지', '앱용 데이터'];
var BRIEF_HOURS_ = { first: 7, last: 22 };   // checks run 07:00–22:00 only

// ---- what one person's 요약 holds (also the live path) ----------------------------------

/** Everything 요약 shows except today's attendance. member: {name, email, manager}. */
function personalBrief_(member) {
  var today = today_(), from = weekStart_(today), to = addDays_(from, 6), tomorrow = addDays_(today, 1);
  var out = { week: { from: from, to: to }, tomorrow: tomorrow };
  var parts = {
    // my duties this week, plus older ones that are still not done (first)
    duties: function () { return myDuties_(member, today); },
    // 업무 요청 to me that I have not checked yet
    asks: function () { return requestsToMe_(member); },
    // order requests where I am the person in charge, still open
    requests: function () {
      return orderList_({}, member).orders.filter(function (o) {
        return o.mineHandle && (o.state === '요청' || o.state === '주문함');
      }).map(function (o) {
        return { id: o.id, item: o.item, requester: o.requester, date: o.date, category: o.category, state: o.state };
      });
    },
    // calendar events about me + my equipment bookings, this week (and tomorrow when that is next week)
    schedule: function () {
      var r = scheduleRange_({ from: from, to: to > tomorrow ? to : tomorrow }, member);
      return r.items.filter(function (i) { return i.mine && i.kind !== 'work'; }).map(function (i) {
        return { kind: i.kind, id: i.id, title: i.kind === 'reservation' ? i.title.split(' · ')[0] : i.title,
                 start: i.start, end: i.end, allDay: i.allDay, calendar: i.calendar || '', purpose: i.purpose || '' };
      });
    },
    notices: function () {
      var n = noticeList_({}, member).notices;
      var unread = n.filter(function (x) { return !x.read; });
      return { unread: unread.length, latest: n.slice(0, 3),
               toVote: n.filter(function (x) { return x.vote && x.vote.waiting; }).length,
               unreadList: unread.slice(0, 5).map(function (x) { return { id: x.id, title: x.title, author: x.author, date: x.date }; }) };
    },
    // my three order groups: 내가 주문 진행 중 · 내가 주문 요청함 · 나에게 들어온 요청
    orders3: function () { return orderLanes_(member); },
    orders: function () {
      var o = orderList_({}, member).orders;
      return {
        handle: o.filter(function (x) { return x.mineHandle && (x.state === '요청' || x.state === '주문함'); }).length,
        mine: o.filter(function (x) { return x.mineRequest && (x.state === '요청' || x.state === '주문함'); }).length
      };
    }
  };
  if (member.manager) parts.lab = function () { return labBrief_(member); };
  Object.keys(parts).forEach(function (k) {
    try { out[k] = parts[k](); } catch (e) { out[k] = { error: e.userFacing ? e.message : '불러오지 못함' }; }
  });
  return out;
}

/** The lab part a manager sees first: today's lab schedule, budget, open orders, unfinished duties. */
function labBrief_(member) {
  var today = today_();
  var lab = {};
  var parts = {
    schedule: function () {
      var r = scheduleRange_({ from: today, to: today }, member);
      var res = r.items.filter(function (i) { return i.kind === 'reservation'; });
      var byEq = {};
      res.forEach(function (i) { var n = i.title.split(' · ')[0]; byEq[n] = (byEq[n] || 0) + 1; });
      var first = '', last = '';
      res.forEach(function (i) {
        if (!first || i.start < first) first = i.start;
        if (!last || i.end > last) last = i.end;
      });
      return {
        events: r.items.filter(function (i) { return i.kind === 'event'; }).map(function (i) {
          return { id: i.id, title: i.title, start: i.start, end: i.end, allDay: i.allDay, calendar: i.calendar || '' };
        }),
        reservations: { count: res.length, equipment: Object.keys(byEq).map(function (k) { return { name: k, count: byEq[k] }; }),
                        from: first.slice(11, 16), to: last.slice(11, 16) }
      };
    },
    budget: function () {
      var data = budgetData_();
      var lastEntry = data.ledger.length ? data.ledger[data.ledger.length - 1] : null;
      var spent = null;
      for (var i = data.ledger.length - 1; i >= 0; i--) if (data.ledger[i].expense) { spent = data.ledger[i]; break; }
      var rnd = data.rounds[data.rounds.length - 1];
      var round = null;
      if (rnd) {
        var lines = rnd.lines.map(function (l) { return lineStatus_(l, data, rnd); }).filter(function (l) { return l.state !== '없음'; });
        round = { label: rnd.label, total: lines.length,
                  paid: lines.filter(function (l) { return l.state === '납부 완료'; }).length,
                  unpaid: lines.filter(function (l) { return l.state !== '납부 완료'; }).map(function (l) { return l.name; }) };
      }
      return { balance: lastEntry ? lastEntry.balance : 0, asOf: lastEntry ? (lastEntry.day || lastEntry.date) : '',
               spent: spent ? { day: spent.day || spent.date, desc: spent.desc, amount: spent.expense } : null, round: round };
    },
    orders: function () {
      var open = orderList_({}, member).orders.filter(function (o) { return o.state === '요청' || o.state === '주문함'; });
      return { count: open.length, latest: open.slice(0, 3).map(function (o) {
        return { id: o.id, item: o.item, requester: o.requester, date: o.date, state: o.state };
      }) };
    },
    overdue: function () {
      return workData_().tasks.filter(function (t) { return !t.done && t.date && t.date < today; }).map(function (t) {
        return { id: t.id, title: t.title || t.project, project: t.project, date: t.date, people: t.people };
      }).slice(0, 5);
    }
  };
  Object.keys(parts).forEach(function (k) {
    try { lab[k] = parts[k](); } catch (e) { lab[k] = { error: e.userFacing ? e.message : '불러오지 못함' }; }
  });
  return lab;
}

/** Today's lab attendance for a manager (live): who has no record yet, who is late, who is on leave. */
function labAttendance_(member) {
  var m = attendanceMonth_({ ym: ym_() }, member);
  var row = null;
  m.days.forEach(function (d) { if (d.date === m.today) row = d; });
  var out = { present: 0, total: m.people.length, late: [], leave: [], none: [] };
  m.people.forEach(function (p) {
    var v = row ? String(row.cells[p] || '').trim() : '';
    if (inOf_(v)) { out.present++; if (row.late[p] === 'late') out.late.push(p); }
    else if (v) out.leave.push({ name: p, text: v });
    else out.none.push(p);
  });
  return out;
}

// ---- the 데일리 브리핑 tab ------------------------------------------------------------------

function briefTable_() {
  var book = db_();
  var sh = book.getSheetByName(BRIEF_TAB_);
  if (!sh) {
    sh = book.insertSheet(BRIEF_TAB_);
    sh.getRange(1, 1, 1, BRIEF_HEAD_.length).setValues([BRIEF_HEAD_]).setFontWeight('bold');
    sh.setFrozenRows(1);
  }
  return sh;
}

/** action home / the tap answer: my row from the tab, or null when there is none for today. */
function briefRow_(name) {
  var all;
  try { all = briefRows_(); } catch (e) { return null; }   // no DB yet: live
  var hit = all[name];
  if (!hit || String(hit.made).slice(0, 10) !== today_()) return null;
  return hit;
}

function briefRows_() {
  return cached_('brief', 'rows', function () {
    var sh = briefTable_();
    var n = sh.getLastRow();
    var out = {};
    if (n < 2) return out;
    sh.getRange(2, 1, n - 1, BRIEF_HEAD_.length).getValues().forEach(function (r) {
      var who = String(r[0] || '').trim();
      if (!who) return;
      try { out[who] = { made: String(r[2] || ''), data: JSON.parse(String(r[7] || '{}')) }; } catch (e) { /* broken row: live */ }
    });
    return out;
  });
}

/** The widget's 주문 view: counts and the first two of each group (one line each). */
function widgetLanes_(l) {
  l = l && !l.error ? l : { doing: [], mine: [], incoming: [], arrived: {} };
  var pick = function (x) { return (x || []).slice(0, 2).map(function (o) { return { item: o.item, who: o.requester, owner: o.owner, state: o.state, date: String(o.date || '').slice(0, 10), ordered: o.ordered || '' }; }); };
  return { counts: { doing: (l.doing || []).length, mine: (l.mine || []).length, incoming: (l.incoming || []).length },
           doing: pick(l.doing), mine: pick(l.mine), incoming: pick(l.incoming) };
}

/** Build every member's 요약 and overwrite the tab. Called by the triggers (and by hand to test). */
function buildBriefings() {
  var rows = [];
  var made = stamp_();
  members_().forEach(function (m) {
    var b = personalBrief_(m);
    var todayItems = (Array.isArray(b.schedule) ? b.schedule : []).filter(function (i) { return String(i.start).slice(0, 10) <= today_() && String(i.end || i.start).slice(0, 10) >= today_(); });
    var duty = (Array.isArray(b.duties) ? b.duties : []).filter(function (t) { return t.date === today_(); }).map(function (t) { return t.project || t.title; });
    var asks = (Array.isArray(b.asks) ? b.asks.length : 0) + (Array.isArray(b.requests) ? b.requests.length : 0);
    rows.push([m.name, m.manager ? '매니저' : '', made, todayItems.length, duty.join(', '), asks,
               (b.notices && b.notices.unread) || 0, JSON.stringify(b)]);
  });
  var sh = briefTable_();
  var old = sh.getLastRow();
  if (old > 1) sh.getRange(2, 1, old - 1, BRIEF_HEAD_.length).setValues(
    Array.from({ length: old - 1 }, function () { return BRIEF_HEAD_.map(function () { return ''; }); }));
  if (rows.length) {
    sh.getRange(2, 1, rows.length, BRIEF_HEAD_.length).setNumberFormat('@');
    sh.getRange(2, 1, rows.length, BRIEF_HEAD_.length).setValues(rows.map(function (r) { return r.map(String); }));
  }
  PropertiesService.getScriptProperties().setProperty('BRIEF_STAMP', JSON.stringify(sourceStamp_()));
  flushRole_('brief');
  return rows.length;
}

/** What the 요약 is made from, as {file id: modified ms, calendar: hash}. */
function sourceStamp_() {
  var out = {};
  var ids = ids_();
  ['work', 'notices', 'order_requests', 'reservations', 'budget'].forEach(function (role) {
    if (!ids[role]) return;
    try { out[role] = DriveApp.getFileById(ids[role]).getLastUpdated().getTime(); } catch (e) { out[role] = 0; }
  });
  try { out.config = DriveApp.getFileById(prop_('CONFIG_FILE_ID') || DEFAULT_IDS.overlay).getLastUpdated().getTime(); } catch (e) { out.config = 0; }
  out.calendar = calendarHash_();
  return out;
}

/** A short fingerprint of the lab calendars for this week and next (changes when an event changes). */
function calendarHash_() {
  var today = today_(), from = weekStart_(today), to = addDays_(from, 13);
  var text = '';
  labCalendars_().forEach(function (c) {
    try {
      listEvents_(c.id, from, to).forEach(function (ev) {
        text += [ev.id, ev.updated || '', ev.summary || '', JSON.stringify(ev.start || {}), JSON.stringify(ev.end || {})].join('|') + '\n';
      });
    } catch (e) { text += c.id + ':x\n'; }
  });
  var h = 0;
  for (var i = 0; i < text.length; i++) h = (h * 31 + text.charCodeAt(i)) | 0;
  return h + ':' + text.length;
}

/** 07:00 trigger: always build. */
function briefingMorning() { return buildBriefings(); }

/** Every-2-hours trigger: build again only when a source changed since the last build. */
function checkBriefings() {
  var hour = +fmt_(now_(), 'HH');
  if (hour < BRIEF_HOURS_.first || hour > BRIEF_HOURS_.last) return 'skip';
  var before = {};
  try { before = JSON.parse(prop_('BRIEF_STAMP') || '{}'); } catch (e) { before = {}; }
  var stale = !briefMadeToday_();
  var now = sourceStamp_();
  var changed = stale || Object.keys(now).some(function (k) { return String(now[k]) !== String(before[k]); });
  if (!changed) return 'same';
  buildBriefings();
  return 'built';
}

function briefMadeToday_() {
  var sh = briefTable_();
  if (sh.getLastRow() < 2) return false;
  return String(sh.getRange(2, 3).getValues()[0][0] || '').slice(0, 10) === today_();
}

/** Run once in the script editor: 07:00 every day + a check every 2 hours. Builds once right away. */
function installBriefing() {
  ScriptApp.getProjectTriggers().forEach(function (t) {
    var f = t.getHandlerFunction();
    if (f === 'briefingMorning' || f === 'checkBriefings') ScriptApp.deleteTrigger(t);
  });
  ScriptApp.newTrigger('briefingMorning').timeBased().everyDays(1).atHour(7).nearMinute(0).inTimezone(TZ).create();
  ScriptApp.newTrigger('checkBriefings').timeBased().everyHours(2).create();
  var n = buildBriefings();
  Logger.log('데일리 브리핑: ' + n + '명 요약을 만들었어요. 매일 07시에 만들고, 2시간마다 바뀐 게 있을 때만 다시 만들어요.');
}

/** The caller just changed something (a request, a booking, a notice they read…): until the next build,
 * their own 요약 is worked out live so they see it at once. Others see it after the next 2-hour check. */
function markOwnChange_(name) {
  CacheService.getScriptCache().put('brief_own:' + name, stamp_(), 3 * 3600);
}

// ---- answers --------------------------------------------------------------------------

/** action home: {live} → the 요약 screen. From the 데일리 브리핑 row when there is one for today. */
function home_(body, member) {
  var row = body && body.live ? null : briefRow_(member.name);
  // I changed something here after the row was made: show me my own change (the others get it at the next check)
  var mine = CacheService.getScriptCache().get('brief_own:' + member.name);
  if (row && mine && mine >= row.made) row = null;
  var out = row ? row.data : personalBrief_(member);
  out.member = member.name;
  out.now = stamp_();
  out.source = row ? { kind: 'brief', made: row.made } : { kind: 'live', made: stamp_() };
  // 이번 주 당번 is checked off right here: always worked out now (the work file is cached)
  try { out.duties = myDuties_(member); } catch (e) { out.duties = { error: e.userFacing ? e.message : '불러오지 못함' }; }
  try { out.swaps = mySwaps_(member).filter(function (s) { return s.toMe && s.state === '요청'; }); } catch (e) { out.swaps = []; }
  try { out.attendance = attendanceToday_(member); } catch (e) { out.attendance = { error: e.userFacing ? e.message : '불러오지 못함' }; }
  if (member.manager && out.lab) {
    try { out.lab.attendance = labAttendance_(member); } catch (e) { out.lab.attendance = { error: '불러오지 못함' }; }
  }
  if (member.manager) out.manager = true;
  return out;
}

/** action widget: a small answer for the home-screen widget (Scriptable). */
/**
 * action widget → what the Scriptable home-screen widget draws. Things to do come first
 * (주문 요청 · 업무 요청 · 오늘 일정 · 장비 예약 · 안 읽은 공지); clock-in is one small value.
 * The old fields (mine, items, duties, asks, unread …) stay so widgets set up before keep working.
 */
function widget_(body, member) {
  var h = home_({}, member);
  var today = today_(), now = stamp_();
  var a = h.attendance || {};
  var list = function (x) { return Array.isArray(x) ? x : []; };
  var hm = function (v) { return String(v || '').replace('T', ' ').slice(11, 16); };
  var todays = list(h.schedule).filter(function (i) {
    var s = String(i.start).replace('T', ' ').slice(0, 16), e = String(i.end || i.start).replace('T', ' ').slice(0, 16);
    if (i.allDay) return s.slice(0, 10) <= today && e.slice(0, 10) >= today;
    return s.slice(0, 10) === today && (e || s) > now;
  }).sort(function (x, y) { return (x.allDay ? '' : String(x.start)) < (y.allDay ? '' : String(y.start)) ? -1 : 1; });
  var items = todays.map(function (i) { return { time: i.allDay ? '' : hm(i.start), title: i.title, kind: i.kind }; });
  var slot = function (i) {
    var s = String(i.start).replace('T', ' ');
    return { time: i.allDay ? '종일' : hm(i.start), end: i.allDay ? '' : hm(i.end), title: i.title,
             now: !i.allDay && s.slice(0, 16) <= now };
  };
  var events = todays.filter(function (i) { return i.kind !== 'reservation'; }).map(slot);
  var reservations = todays.filter(function (i) { return i.kind === 'reservation'; }).map(slot);
  var orders = list(h.requests).map(function (o) { return { item: o.item, who: o.requester, state: o.state }; });
  var asks = list(h.asks).map(function (r) { return { memo: r.memo, from: r.from, work: r.work, date: String(r.date || '').slice(0, 10) }; });
  var nt = h.notices || {};
  var notices = list(nt.unreadList).length ? nt.unreadList : list(nt.latest).filter(function (x) { return !x.read; });
  notices = notices.map(function (x) { return { title: x.title, author: x.author, date: String(x.date || '').slice(0, 10) }; });
  var duties = list(h.duties).filter(function (t) { return t.date === today || t.overdue; })
    .map(function (t) { return { title: t.project || t.title, overdue: !!t.overdue }; });
  var clock = /^\d\d:\d\d$/.test(a.mine || '');
  return {
    name: member.name, date: today, dow: weekday_(today), made: h.source.made,
    mine: clock ? a.mine : '', word: clock ? '' : (a.mine || ''),
    late: a.mineLate ? 'late' : a.mineExcused ? 'excused' : a.mine ? 'ok' : '',
    work: a.work !== false, reason: a.reason || '', deadline: a.deadline || '',
    present: a.present || 0, total: a.total || 0, month: (a.stats && a.stats.present) || 0,
    counts: { orders: orders.length, asks: asks.length, events: events.length, reservations: reservations.length,
              notices: Number(nt.unread) || notices.length },
    orders: orders.slice(0, 5), requests: asks.slice(0, 5), events: events.slice(0, 5),
    orders3: widgetLanes_(h.orders3),
    reservations: reservations.slice(0, 5), notices: notices.slice(0, 5),
    // older widget scripts
    items: items, duties: duties, asks: asks.length + orders.length, unread: Number(nt.unread) || 0
  };
}
