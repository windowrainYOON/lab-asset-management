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

/** action leave.create: {from, to, kind} — kind full (work days from..to) | am | pm (one day). */
function leaveCreate_(body, member, device) {
  var kind = LEAVE_WORDS_[body.kind] ? body.kind : 'full';
  var from = String(body.from || ''), to = String(body.to || body.from || '');
  if (!/^\d{4}-\d{2}-\d{2}$/.test(from) || !/^\d{4}-\d{2}-\d{2}$/.test(to)) throw fail_('날짜를 골라 주세요.', 'rule');
  if (kind !== 'full') to = from;
  if (to < from) throw fail_('끝나는 날이 시작하는 날보다 앞이에요.', 'rule');
  if (dateOf_(to) - dateOf_(from) > 30 * 86400000) throw fail_('한 번에 31일까지 넣을 수 있어요.', 'rule');
  if (from < addDays_(today_(), -7)) throw fail_('일주일보다 지난 휴가는 데스크톱 앱에서 넣어 주세요.', 'rule');
  return withLock_(function () {
    var book = book_('attendance'), s = attSettings_(book), off = offDays_(from, to);
    var days = [];
    for (var d = from; d <= to; d = addDays_(d, 1)) if (dayCounts_(d, s, off).work) days.push(d);
    if (!days.length) days = [from];
    var slots = days.map(function (d) { return attSlot_(book, d, member, device, true); });
    var clash = slots.filter(function (x) { return leaveKind_(x.value); })[0];
    if (clash) throw fail_('그 날짜에 이미 내 휴가가 있어요 (' + clash.ymd.slice(5).replace('-', '/') + ' ' + LEAVE_WORDS_[leaveKind_(clash.value)] + ').', 'rule');
    slots.forEach(function (x) {
      var nv = withLeave_(inOf_(x.value), kind);
      audit_(member.name, device, '휴가 넣기', '출퇴근 기록', x.ymd, { value: x.value }, { value: nv });
      setSlot_(x, nv);
    });
    flushRole_('attendance');
    return { id: from, from: days[0], to: days[days.length - 1], kind: kind, title: member.name + ' ' + LEAVE_WORDS_[kind] };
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
