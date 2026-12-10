/**
 * 휴가 넣기 on the phone (2026-12-10). A 휴가 is an all-day event in the lab calendar, written the same
 * way as the desktop app: private extended properties am_kind='leave', am_leave='full'|'am'|'pm',
 * am_assignee (e-mail, or 'name:<이름>') and am_assignee_name. Title '<이름> 연차' etc.
 * Needs the calendar.events scope (appsscript.json). Only my own 휴가: add, list, take back.
 */

var LEAVE_LABELS_ = { full: '연차', am: '오전 반차', pm: '오후 반차' };

function leaveCalendar_() {
  var cals = labCalendars_().filter(function (c) { return c.writable !== false; });
  if (!cals.length) throw fail_('연구실 캘린더가 아직 없어요. 데스크톱 앱 일정 탭에서 캘린더를 골라 주세요.', 'config');
  return cals[0];
}

function isMyLeave_(ev, member) {
  var p = (ev.extendedProperties || {}).private || {};
  if (p.am_kind !== 'leave') return false;
  return splitNames_(p.am_assignee_name || '').some(function (n) { return samePerson_(n, member.name); });
}

function leaveView_(ev) {
  var p = (ev.extendedProperties || {}).private || {};
  var from = ev.start.date || String(ev.start.dateTime || '').slice(0, 10);
  var to = ev.end.date ? addDays_(ev.end.date, -1) : String(ev.end.dateTime || '').slice(0, 10);
  return { id: ev.id, title: ev.summary || '', from: from, to: to < from ? from : to,
           kind: LEAVE_LABELS_[p.am_leave] ? p.am_leave : 'full', memo: String(ev.description || '').slice(0, 500) };
}

/** action leave.list → my 휴가 from today to 90 days on. */
function leaveList_(body, member) {
  var cal = leaveCalendar_(), today = today_();
  var out = listEvents_(cal.id, today, addDays_(today, 90)).filter(function (ev) { return isMyLeave_(ev, member); }).map(leaveView_);
  return { leaves: out, calendar: cal.name || '' };
}

/** action leave.create: {from, to, kind, memo} — kind full (one day or more) | am | pm (one day). */
function leaveCreate_(body, member, device) {
  var kind = LEAVE_LABELS_[body.kind] ? body.kind : 'full';
  var from = String(body.from || ''), to = String(body.to || body.from || '');
  if (!/^\d{4}-\d{2}-\d{2}$/.test(from) || !/^\d{4}-\d{2}-\d{2}$/.test(to)) throw fail_('날짜를 골라 주세요.', 'rule');
  if (kind !== 'full') to = from;
  if (to < from) throw fail_('끝나는 날이 시작하는 날보다 앞이에요.', 'rule');
  if (dateOf_(to) - dateOf_(from) > 30 * 86400000) throw fail_('한 번에 31일까지 넣을 수 있어요.', 'rule');
  if (from < addDays_(today_(), -7)) throw fail_('일주일보다 지난 휴가는 데스크톱 앱에서 넣어 주세요.', 'rule');
  var cal = leaveCalendar_();
  var clash = listEvents_(cal.id, from, to).filter(function (ev) { return isMyLeave_(ev, member); })[0];
  if (clash) throw fail_('그 날짜에 이미 내 휴가가 있어요 (' + (clash.summary || '휴가') + ').', 'rule');
  var m = memberByName_(member.name) || {};
  var ev = {
    summary: member.name + ' ' + LEAVE_LABELS_[kind], description: String(body.memo || '').slice(0, 500),
    start: { date: from }, end: { date: addDays_(to, 1) },
    extendedProperties: { private: { am_kind: 'leave', am_leave: kind, am_assignee: m.email ? m.email : 'name:' + member.name,
                                     am_assignee_name: member.name, am_notify: '0', am_notified: '' } }
  };
  var made = Calendar.Events.insert(ev, cal.id);
  audit_(member.name, device, '휴가 넣기', '캘린더', made && made.id || '', null, { from: from, to: to, kind: kind });
  flushRole_('calendar');
  return { id: made && made.id || '', from: from, to: to, kind: kind, title: ev.summary };
}

/** action leave.cancel: {id} — only my own 휴가 (one person, made by anyone). */
function leaveCancel_(body, member, device) {
  var cal = leaveCalendar_();
  var ev = Calendar.Events.get(cal.id, String(body.id || ''));
  if (!ev || ev.status === 'cancelled') throw fail_('그 사이에 지워진 휴가예요.', 'gone');
  var p = (ev.extendedProperties || {}).private || {};
  if (!isMyLeave_(ev, member) || splitNames_(p.am_assignee_name || '').length > 1) throw fail_('내 휴가만 지울 수 있어요.', 'rule');
  Calendar.Events.remove(cal.id, ev.id);
  audit_(member.name, device, '휴가 지우기', '캘린더', ev.id, leaveView_(ev), null);
  flushRole_('calendar');
  return { id: ev.id };
}
