/**
 * 차례 바꾸기 (2026-12-10): a 당번 turn is swapped only when the other person accepts.
 * Tab '차례 바꾸기' in the 업무 workbook (made on first use; the desktop app reads the same tab):
 *   ID 날짜 업무 ID 업무 보낸 사람 받는 사람 내 차례 ID 상대 차례 ID 상태 답한 시각
 * 상태: 요청 → 수락 | 거절 | 취소. On 수락 the two 업무 rows trade people: the sender's name in the
 * sender's turn becomes the receiver's, and the other way round. Turns already done can't be swapped.
 */

var SWAP_TAB_ = '차례 바꾸기';
var SWAP_HEAD_ = ['ID', '날짜', '업무 ID', '업무', '보낸 사람', '받는 사람', '내 차례 ID', '상대 차례 ID', '상태', '답한 시각'];

function swapTable_() {
  var book = book_('work');
  var sh = book.getSheetByName(SWAP_TAB_);
  if (!sh) {
    sh = book.insertSheet(SWAP_TAB_);
    sh.getRange(1, 1, 1, SWAP_HEAD_.length).setNumberFormat('@').setValues([SWAP_HEAD_]);
    if (sh.setFrozenRows) sh.setFrozenRows(1);
  }
  var t = new SheetTable_(sh, 1);
  SWAP_HEAD_.forEach(function (h) { t.ensureColumn(h); });
  return t;
}

function swapsAll_() {
  return cached_('work', 'swaps', function () {
    var book = book_('work');
    if (!book.getSheetByName(SWAP_TAB_)) return { list: [] };
    return { list: table_(book, SWAP_TAB_).rows.filter(function (r) { return r.ID; }).map(function (r) {
      return { id: r.ID, date: r['날짜'] || '', projectId: r['업무 ID'] || '', project: r['업무'] || '', from: r['보낸 사람'] || '',
               to: r['받는 사람'] || '', mineId: r['내 차례 ID'] || '', theirsId: r['상대 차례 ID'] || '', state: r['상태'] || '요청',
               answered: r['답한 시각'] || '' };
    }) };
  }).list;
}

function turnBrief_(p, t, today) {
  var span = t ? turnSpan_(p, t, today) : null;
  return t ? { id: t.id, from: span ? span[0] : t.date, to: span ? span[1] : t.date, people: t.people, done: t.done } : null;
}

/** Turns I could trade mine for: the same 당번's other open turns from this week on that I'm not in. */
function swapCandidates_(d, p, mineTask, member, today) {
  var from = weekStart_(today);
  return d.tasks.filter(function (t) {
    if (t.projectId !== p.id || t.id === mineTask.id || t.done || !t.people.length || includesName_(t.people, member.name)) return false;
    var span = turnSpan_(p, t, today);
    return span && span[1] >= from;
  }).slice(0, 8).map(function (t) { return turnBrief_(p, t, today); });
}

/** Open swaps for me (to me or from me) + my answered ones of the last 7 days, for 요약 and the 업무 tab. */
function mySwaps_(member, today) {
  today = today || today_();
  var d = workData_(), since = addDays_(today, -7);
  var proj = {}, task = {};
  d.projects.forEach(function (p) { proj[p.id] = p; });
  d.tasks.forEach(function (t) { task[t.id] = t; });
  return swapsAll_().filter(function (s) {
    var mine = samePerson_(s.from, member.name) || samePerson_(s.to, member.name);
    return mine && (s.state === '요청' || (samePerson_(s.from, member.name) && String(s.answered).slice(0, 10) >= since));
  }).map(function (s) {
    var p = proj[s.projectId] || { unit: 'date' };
    return { id: s.id, date: s.date, projectId: s.projectId, project: s.project, from: s.from, to: s.to, state: s.state,
             answered: s.answered, toMe: samePerson_(s.to, member.name),
             mine: turnBrief_(p, task[s.mineId], today), theirs: turnBrief_(p, task[s.theirsId], today) };
  });
}

function swapPeople_(people, out, into) {
  return people.map(function (n) { return samePerson_(n, out) ? into : n; }).join(', ');
}

/** action work.swap: {id, otherId, with} — ask to trade my turn id for the turn otherId (its person 'with'). */
function workSwap_(body, member, device) {
  var d = workData_(), today = today_();
  var mine = d.tasks.filter(function (t) { return t.id === body.id; })[0];
  var other = d.tasks.filter(function (t) { return t.id === body.otherId; })[0];
  if (!mine || !other) throw fail_('그 사이에 바뀐 당번이에요. 새로 고쳐 주세요.', 'gone');
  var p = d.projects.filter(function (x) { return x.id === mine.projectId; })[0];
  if (!p || p.kind !== 'rotation' || p.unit === 'asneeded') throw fail_('날짜가 있는 당번만 차례를 바꿀 수 있어요.', 'rule');
  if (other.projectId !== mine.projectId) throw fail_('같은 당번끼리만 바꿀 수 있어요.', 'rule');
  if (!includesName_(mine.people, member.name)) throw fail_('내 차례만 바꾸자고 할 수 있어요.', 'rule');
  if (mine.done || other.done) throw fail_('이미 끝난 차례는 바꿀 수 없어요.', 'rule');
  if (includesName_(other.people, member.name)) throw fail_('나도 들어 있는 차례예요.', 'rule');
  var who = body['with'] && includesName_(other.people, body['with']) ? other.people.filter(function (n) { return samePerson_(n, body['with']); })[0] : other.people[0];
  if (!who) throw fail_('상대 차례에 사람이 없어요.', 'rule');
  var open = swapsAll_().filter(function (s) { return s.state === '요청' && (s.mineId === mine.id || s.theirsId === mine.id); })[0];
  if (open) throw fail_('이 차례는 이미 바꾸기 요청 중이에요 (' + open.from + ' → ' + open.to + ').', 'rule');
  return withLock_(function () {
    var t = swapTable_();
    var rec = { 'ID': newId_(t.ids()), '날짜': stamp_(), '업무 ID': p.id, '업무': p.name, '보낸 사람': member.name, '받는 사람': who,
                '내 차례 ID': mine.id, '상대 차례 ID': other.id, '상태': '요청' };
    t.append(rec);
    var m = memberByName_(who);
    if (m && m.email) {
      var a = turnBrief_(p, mine, today), b = turnBrief_(p, other, today);
      sendMail_(m.email, '[Asset Manager] 당번 차례 바꾸기 · ' + p.name + ' · ' + member.name,
        member.name + '님이 ‘' + p.name + '’ 차례를 바꾸자고 해요.\n\n' + member.name + ' 차례 ' + a.from + '–' + a.to + '  ↔  ' + who + ' 차례 ' + b.from + '–' + b.to +
        '\n\n웹앱 업무 탭에서 수락하거나 거절할 수 있어요. 수락하면 두 차례의 담당자가 서로 바뀌어요.');
    }
    audit_(member.name, device, '차례 바꾸기 요청', '업무', rec.ID, null, rec);
    flushRole_('work');
    return { id: rec.ID, to: who };
  });
}

/** action work.swapAnswer: {id, answer: 'accept'|'decline'|'cancel'} — the receiver accepts or declines;
 * the sender may cancel while it waits. */
function workSwapAnswer_(body, member, device) {
  var answer = { accept: '수락', decline: '거절', cancel: '취소' }[body.answer];
  if (!answer) throw fail_('알 수 없는 답이에요.', 'bad_request');
  return withLock_(function () {
    var t = swapTable_();
    var s = t.byId(body.id);
    if (!s) throw fail_('그 사이에 지워진 요청이에요.', 'gone');
    if (s['상태'] !== '요청') throw fail_('이미 ' + s['상태'] + '된 요청이에요.', 'rule');
    var sender = s['보낸 사람'], receiver = s['받는 사람'];
    if (answer === '취소' ? !samePerson_(sender, member.name) : !samePerson_(receiver, member.name)) {
      throw fail_(answer === '취소' ? '보낸 사람만 취소할 수 있어요.' : '받은 사람만 답할 수 있어요.', 'rule');
    }
    if (answer === '수락') {
      var wt = workTable_();
      var a = wt.byId(s['내 차례 ID']), b = wt.byId(s['상대 차례 ID']);
      if (!a || !b) throw fail_('그 사이에 지워진 차례예요.', 'gone');
      var done = function (r) { return /^(완료|o|O|✓|✔|y|yes|true|1)$/i.test(String(r['완료'] || '')); };
      var pa = splitNames_(String(a['담당자'] || '').replace(/\n/g, ',')), pb = splitNames_(String(b['담당자'] || '').replace(/\n/g, ','));
      if (done(a) || done(b)) throw fail_('그 사이에 끝난 차례라 바꿀 수 없어요.', 'rule');
      if (!includesName_(pa, sender) || !includesName_(pb, receiver)) throw fail_('그 사이에 담당자가 바뀌었어요. 다시 요청해 달라고 해 주세요.', 'rule');
      var ca = wt.update(a.ID, { '담당자': swapPeople_(pa, sender, receiver) });
      var cb = wt.update(b.ID, { '담당자': swapPeople_(pb, receiver, sender) });
      audit_(member.name, device, '차례 바꾸기', '업무', a.ID, ca.before, ca.after);
      audit_(member.name, device, '차례 바꾸기', '업무', b.ID, cb.before, cb.after);
    }
    var ch = t.update(s.ID, { '상태': answer, '답한 시각': stamp_() });
    audit_(member.name, device, '차례 바꾸기 ' + answer, '업무', s.ID, ch.before, ch.after);
    if (answer !== '취소') {
      var m = memberByName_(sender);
      if (m && m.email) sendMail_(m.email, '[Asset Manager] 차례 바꾸기 ' + answer + ' · ' + s['업무'],
        receiver + '님이 ‘' + s['업무'] + '’ 차례 바꾸기를 ' + (answer === '수락' ? '수락했어요. 두 차례의 담당자가 바뀌었어요.' : '거절했어요.'));
    }
    flushRole_('work');
    return { id: s.ID, state: answer };
  });
}
