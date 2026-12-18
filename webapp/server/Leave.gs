/**
 * 휴가 넣기 on the phone. Since 2026-12-16 a 휴가 is written in my own cell of the 출퇴근 기록 sheet,
 * the same way as the desktop app: '연차'; '오전 반차' (or '13:10 오전 반차'); '오후 반차' (or
 * '08:58–12:00 오후 반차'). A clock-in already there stays. Only my own cells: add, list, take back.
 * 휴가 events made in the calendar before then are still read by the desktop app.
 */


/** My cells with a 휴가 word from..to: [{id: ymd, from, to, kind, title}] (one per day). */
function myLeaves_(book, member, from, to) {
  var out = [], seen = {};
  for (var d = from; d <= to; d = addDays_(d, 1)) {
    var ym = d.slice(0, 7);
    if (!(ym in seen)) {
      var sh = book.getSheetByName(ym);
      seen[ym] = sh ? readMonth_(sh) : null;
    }
    var m = seen[ym], info = m && m.days[d];
    var k = info ? leaveKind_(info.cells[member.name] || '') : '';
    if (k) out.push({ id: d, from: d, to: d, kind: k, title: LEAVE_WORDS_[k] });
  }
  return out;
}

/** action leave.list → my 휴가 from today to 90 days on. */
function leaveList_(body, member) {
  var today = today_();
  return { leaves: myLeaves_(book_('attendance'), member, today, addDays_(today, 90)), calendar: '' };
}

/**
 * 당번 겹침 (2026-12-18): my open 당번 turns these days leave empty — 날짜 단위: the day is in;
 * 주 단위: every 근무 요일 of the turn's week is in. 필요할 때 never counts. Only a warning.
 */
function dutyClash_(member, days, workdays) {
  var d = workData_(), proj = {}, set = {}, out = [];
  d.projects.forEach(function (p) { proj[p.id] = p; });
  days.forEach(function (x) { set[x] = true; });
  d.tasks.forEach(function (t) {
    var p = proj[t.projectId];
    if (!p || p.kind !== 'rotation' || p.unit === 'asneeded' || t.done || !t.date || !includesName_(t.people, member.name)) return;
    var hit;
    if (p.unit === 'week') {
      var need = [];
      for (var i = 0; i < 7; i++) { var x = addDays_(t.date, i); if (workdays.indexOf(dow_(x)) >= 0) need.push(x); }
      hit = need.length > 0 && need.every(function (x) { return set[x]; });
    } else hit = !!set[t.date];
    if (hit) out.push({ id: t.id, date: t.date, project: p.name, duty: p.duty, unit: p.unit });
  });
  return out;
}

/** action leave.create: {from, to, kind, force} — kind full (work days from..to) | am | pm (one day) | trip
 * (출장, written as the word). full · trip over my 당번 turn → {clash: [...]} until force (a warning, not a rule). */
function leaveCreate_(body, member, device) {
  var kind = LEAVE_WORDS_[body.kind] || body.kind === 'trip' ? body.kind : 'full';
  var from = String(body.from || ''), to = String(body.to || body.from || '');
  if (!/^\d{4}-\d{2}-\d{2}$/.test(from) || !/^\d{4}-\d{2}-\d{2}$/.test(to)) throw fail_('날짜를 골라 주세요.', 'rule');
  if (kind !== 'full' && kind !== 'trip') to = from;
  if (to < from) throw fail_('끝나는 날이 시작하는 날보다 앞이에요.', 'rule');
  if (dateOf_(to) - dateOf_(from) > 30 * 86400000) throw fail_('한 번에 31일까지 넣을 수 있어요.', 'rule');
  if (from < addDays_(today_(), -7)) throw fail_('일주일보다 지난 휴가는 데스크톱 앱에서 넣어 주세요.', 'rule');
  if ((kind === 'full' || kind === 'trip') && !body.force) {
    var all = [];
    for (var a = from; a <= to; a = addDays_(a, 1)) all.push(a);
    var hits = dutyClash_(member, all, attSettings_(book_('attendance')).workdays);
    if (hits.length) return { clash: hits };
  }
  return withLock_(function () {
    var book = book_('attendance'), s = attSettings_(book), off = offDays_(from, to);
    var days = [];
    for (var d = from; d <= to; d = addDays_(d, 1)) if (dayCounts_(d, s, off).work) days.push(d);
    if (!days.length) days = [from];
    var slots = days.map(function (d) { return attSlot_(book, d, member, device, true); });
    var clash = slots.filter(function (x) { return leaveKind_(x.value); })[0];
    if (clash) throw fail_('그 날짜에 이미 내 휴가가 있어요 (' + clash.ymd.slice(5).replace('-', '/') + ' ' + LEAVE_WORDS_[leaveKind_(clash.value)] + ').', 'rule');
    slots.forEach(function (x) {
      var nv = kind === 'trip' ? '출장' : withLeave_(inOf_(x.value), kind);
      audit_(member.name, device, '휴가 넣기', '출퇴근 기록', x.ymd, { value: x.value }, { value: nv });
      setSlot_(x, nv);
    });
    flushRole_('attendance');
    return { id: from, from: days[0], to: days[days.length - 1], kind: kind, title: member.name + ' ' + (kind === 'trip' ? '출장' : LEAVE_WORDS_[kind]) };
  });
}

/** action attendance.set: {name, date, value} — a manager writes one cell of the 출퇴근 기록 as it is
 * ('09:12-18:30', '연차', '출장', '' to clear). */
function attendanceSet_(body, member, device) {
  if (!member.manager) throw fail_('출퇴근 기록은 매니저만 고칠 수 있어요.', 'not_manager');
  var who = memberByName_(body.name);
  if (!who) throw fail_('연구실 구성원이 아니에요: ' + body.name, 'rule');
  var ymd = parseYmd_(body.date);
  if (!ymd) throw fail_('날짜를 골라 주세요.', 'rule');
  var value = String(body.value == null ? '' : body.value).trim().slice(0, 100);
  return withLock_(function () {
    var slot = attSlot_(book_('attendance'), ymd, who, device, true);
    audit_(member.name, device, '출퇴근 고치기', '출퇴근 기록', ymd + ' ' + who.name, { value: slot.value }, { value: value });
    setSlot_(slot, value);
    flushRole_('attendance');
    return { name: who.name, date: ymd, before: slot.value, value: value };
  });
}

/** action leave.cancel: {id: ymd} — takes the 휴가 word off my cell; a clock-in stays. */
function leaveCancel_(body, member, device) {
  var ymd = String(body.id || '');
  if (!/^\d{4}-\d{2}-\d{2}$/.test(ymd)) throw fail_('내 휴가만 지울 수 있어요.', 'rule');
  return withLock_(function () {
    var slot = attSlot_(book_('attendance'), ymd, member, device, false);
    var lv = leaveOf_(slot.value);
    if (!slot.row || !slot.col || !lv.kind) throw fail_('그 사이에 지워진 휴가예요.', 'gone');
    var sp = parseSpan_(slot.value);
    var nv = !sp ? '' : lv.kind === 'pm' && sp.out === PM_OUT_ ? sp['in'] : normCell_(lv.rest);
    audit_(member.name, device, '휴가 지우기', '출퇴근 기록', ymd, { value: slot.value }, { value: nv });
    setSlot_(slot, nv);
    flushRole_('attendance');
    return { id: ymd };
  });
}
