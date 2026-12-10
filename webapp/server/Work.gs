/**
 * 업무 workbook: 프로젝트 (ID 이름 종류 담당자 주기 시작일 기간 업무 이름 메모 회차 인원 간격)
 * and 업무 (ID 프로젝트 ID 프로젝트 날짜 담당자 업무 완료 완료 시각 완료한 사람 넘김).
 * The current task of a project = its first task not done (by date); the next = the one after it.
 * 종류 '담당' = an owner duty: no dates, only the people in charge (not on the schedule).
 *
 * 당번 (2026-12-04): 단위 = 주 (매주, N주마다: 주기 '매주' + 간격 N; old '격주' = 2) · 날짜 (매일 · 평일마다 ·
 * N일마다 · 매달) · 필요할 때 (no dates: one open turn; 완료 hands it to the next 순번 box today).
 * The members in order, 회차 인원 to a box, are the 순번 boxes. Each person checks their own part
 * ('완료한 사람' = "이름 YYYY-MM-DD, …"); the turn is 완료 when everyone on it checked.
 * 이어받기 (필요할 때 only): the people of the box right after the open turn take it early; the open
 * turn ends today with 넘김 = who took it. The web app never edits the order or the 방식.
 *
 * 스프린트 (2026-12-08): a 마일스톤 업무 is split into sprints, like GitHub milestones. Tab 스프린트
 * (ID 프로젝트 ID 번호 이름 시작일 마감일 목표 닫힘 닫은 시각); each 업무 row with a 스프린트 ID is one 목표
 * (a checkable goal, 담당자 optional). A sprint never closes by itself: past its 마감일 it stays open
 * (overdue) until someone closes it in the desktop app. The web app only checks my own goals.
 */

function workKind_(text) {
  var k = String(text || '');
  if (/담당|owner/i.test(k)) return 'owner';
  return /마일스톤|milestone/i.test(k) ? 'milestone' : 'rotation';
}

function workUnit_(freq) {
  var f = String(freq || '');
  if (/필요할|asneeded/i.test(f)) return 'asneeded';
  return /주|weekly/i.test(f) ? 'week' : 'date';
}

function workStep_(freq, every) {
  if (/격주|격일|biweekly|alternate/i.test(String(freq || ''))) return 2;
  var n = parseInt(every, 10);
  return n > 0 ? n : 1;
}

/** "나 2026-12-04, 박서준 2026-12-05" → {나: '2026-12-04', 박서준: '2026-12-05'} */
function parseChecks_(text) {
  var out = {};
  String(text || '').replace(/\n/g, ',').split(',').forEach(function (part) {
    part = part.trim();
    if (!part) return;
    var m = /^(.*?)\s+(\d{4}-\d{2}-\d{2})$/.exec(part);
    if (m && m[1].trim()) out[m[1].trim()] = m[2]; else out[part] = '';
  });
  return out;
}

function formatChecks_(checks) {
  return Object.keys(checks).map(function (n) { return (n + ' ' + (checks[n] || '')).trim(); }).join(', ');
}

/** The 순번 boxes: the members in order, 회차 인원 to a box (the last may be short). */
function workGroups_(p) {
  var k = Math.max(1, Math.min(p.perTurn || 1, p.members.length || 1)), out = [];
  for (var i = 0; i < p.members.length; i += k) out.push(p.members.slice(i, i + k));
  return out;
}

function groupOf_(p, name) {
  var gs = workGroups_(p);
  for (var i = 0; i < gs.length; i++) if (includesName_(gs[i], name)) return i;
  return -1;
}

/** The box after the one that has this turn (the first box when unknown). */
function nextGroup_(p, t) {
  var gs = workGroups_(p);
  if (!gs.length) return [];
  var i = -1;
  (t ? t.people : []).some(function (n) { i = groupOf_(p, n); return i >= 0; });
  return i < 0 ? gs[0] : gs[(i + 1) % gs.length];
}

/** The days a turn covers: 주 = its date to the day before the next turn, 날짜 = that day,
 * 필요할 때 = taken → ended (today while open). */
function turnSpan_(p, t, today) {
  if (!t.date) return null;
  if (p.unit === 'week') return [t.date, addDays_(t.date, 6)];   // N주마다: one week on, the rest empty
  if (p.unit === 'asneeded') {
    var end = t.done ? (String(t.doneAt || '').slice(0, 10) || t.date) : (today || today_());
    return [t.date, end < t.date ? t.date : end];
  }
  return [t.date, t.date];
}

function workData_() {
  return cached_('work', 'all', function () {
    var book = book_('work');
    var projects = table_(book, '프로젝트').rows.filter(function (r) { return r.ID; }).map(function (r) {
      var kind = r['종류'] || '';
      var freq = r['주기'] || '';
      return {
        id: r.ID, name: r['이름'], kind: workKind_(kind), memo: r['메모'] || '',
        freq: freq, duty: r['업무 이름'] || r['이름'], members: splitNames_(String(r['담당자'] || '').replace(/\n/g, ',')),
        perTurn: Math.max(1, parseInt(r['회차 인원'], 10) || 1), unit: workUnit_(freq), step: workStep_(freq, r['간격'])
      };
    });
    var tasks = table_(book, '업무').rows.filter(function (r) { return r.ID; }).map(function (r) {
      return {
        id: r.ID, projectId: r['프로젝트 ID'], project: r['프로젝트'], date: parseYmd_(r['날짜']) || '',
        people: splitNames_(String(r['담당자'] || '').replace(/\n/g, ',')), title: r['업무'] || '',
        done: truthy_(r['완료']) || /^(✔|완료)$/.test(r['완료'] || ''), doneAt: r['완료 시각'] || '',
        checks: parseChecks_(r['완료한 사람']), handed: r['넘김'] || '', sprintId: r['스프린트 ID'] || ''
      };
    }).sort(function (a, b) { return a.date < b.date ? -1 : a.date > b.date ? 1 : a.id < b.id ? -1 : 1; });
    var guides = onboardingRows_(book);
    // 2026-12-10: onboarding is always shown (the old '온보딩 보이기' column is ignored)
    projects.forEach(function (p) { p.onboarding = guides[p.id] || []; });
    var sprints = [];
    if (book.getSheetByName('스프린트')) {
      sprints = table_(book, '스프린트').rows.filter(function (r) { return r.ID; }).map(function (r) {
        return { id: r.ID, projectId: r['프로젝트 ID'], no: parseInt(r['번호'], 10) || 0, name: r['이름'] || '',
                 start: parseYmd_(r['시작일']) || '', due: parseYmd_(r['마감일']) || '', goal: r['목표'] || '',
                 closed: truthy_(r['닫힘']) || /^(✔|닫힘)$/.test(r['닫힘'] || '') };
      }).sort(function (a, b) { return a.start < b.start ? -1 : a.start > b.start ? 1 : a.no - b.no; });
    }
    return { projects: projects, tasks: tasks, sprints: sprints };
  });
}

/** '온보딩' tab (written by the desktop app, read-only here): 업무 ID · 순서 · 제목 · 내용 · 체크박스
 * (one checkbox per line). Missing tab = no onboarding anywhere. → {projectId: [{title, body, checks}]} */
function onboardingRows_(book) {
  var sh = book.getSheetByName('온보딩');
  if (!sh) return {};
  var out = {};
  new SheetTable_(sh).rows.forEach(function (r) {
    var id = r['업무 ID'], title = String(r['제목'] || '').trim();
    if (!id || !title) return;
    var checks = String(r['체크박스'] || '').split(/\r?\n/).map(function (c) { return c.trim(); }).filter(String);
    (out[id] = out[id] || []).push({ order: parseFloat(r['순서']) || 0, title: title, body: String(r['내용'] || ''), checks: checks });
  });
  Object.keys(out).forEach(function (id) {
    out[id].sort(function (x, y) { return x.order - y.order; });
    out[id].forEach(function (s) { delete s.order; });
  });
  return out;
}

function checkedBy_(t, name) {
  var hit = null;
  Object.keys(t.checks || {}).forEach(function (n) { if (samePerson_(n, name)) hit = n; });
  return hit;
}

/** 내 일 (당번 part) for one person: my turns that touch this week, and 필요할 때 duties I hold now or
 * am next for. Past turns that were never checked are left out (2026-12-08: only work that is mine now). Newest shape for 요약 and the 업무 tab; the old
 * fields (title, project, date, overdue) stay for widgets set up before. */
function myDuties_(member, today) {
  today = today || today_();
  var d = workData_(), from = weekStart_(today), to = addDays_(from, 6), tomorrow = addDays_(today, 1);
  var last = to > tomorrow ? to : tomorrow;
  var out = [];
  d.projects.filter(function (p) { return p.kind === 'rotation'; }).forEach(function (p) {
    var ts = d.tasks.filter(function (t) { return t.projectId === p.id; });
    if (p.unit === 'asneeded') {
      var open = ts.filter(function (t) { return !t.done; })[0];
      if (!open) return;
      var mineNow = includesName_(open.people, member.name);
      var nxt = nextGroup_(p, open);
      var mineNext = !mineNow && includesName_(nxt, member.name);
      if (!mineNow && !mineNext) return;
      var lastDone = ts.filter(function (t) { return t.done; }).slice(-1)[0];
      out.push({ id: open.id, projectId: p.id, project: p.name, title: p.duty, unit: p.unit, date: open.date,
                 from: open.date, to: today, since: open.date, holder: open.people, state: mineNow ? 'mine' : 'next',
                 canTakeOver: mineNext, overdue: false, done: false,
                 days: Math.round((dateOf_(today) - dateOf_(open.date)) / 86400000) + 1,
                 lastEnded: lastDone ? String(lastDone.doneAt || '').slice(0, 10) : '' });
      return;
    }
    var mine = ts.filter(function (t) { return includesName_(t.people, member.name); });
    mine.forEach(function (t, i) {
      var span = turnSpan_(p, t, today);
      if (!span) return;
      var who = checkedBy_(t, member.name);
      var done = t.done || !!who;
      if (span[1] < from || span[0] > last) return;   // past weeks (checked or not) and later weeks stay out
      if (done && span[0] < from) return;   // finished last week's turn that runs into this week
      var later = mine.slice(i + 1).filter(function (x) { return x.date > t.date; })[0];
      out.push({ id: t.id, projectId: p.id, project: p.name, title: p.duty, unit: p.unit, date: t.date,
                 from: span[0], to: span[1], done: done, doneDay: who ? t.checks[who] : (t.done ? String(t.doneAt).slice(0, 10) : ''),
                 overdue: false, people: t.people, state: 'turn',
                 next: later ? { from: later.date, to: turnSpan_(p, later, today)[1] } : null });
    });
  });
  return out.sort(function (a, b) {
    return (a.state === 'turn' ? 0 : 1) - (b.state === 'turn' ? 0 : 1) || (a.from < b.from ? -1 : a.from > b.from ? 1 : 0);
  });
}

/** 이번 스프린트 내 목표: for each open sprint that has started (overdue ones too), my goals in it
 * (done ones stay so the check can be undone) with the sprint's progress over all its goals. */
function mySprints_(member, today) {
  today = today || today_();
  var d = workData_(), out = [];
  var names = {};
  d.projects.forEach(function (p) { names[p.id] = p.name; });
  (d.sprints || []).filter(function (s) { return !s.closed && (!s.start || s.start <= today); }).forEach(function (s) {
    var goals = d.tasks.filter(function (t) { return t.sprintId === s.id; });
    var mine = goals.filter(function (t) { return includesName_(t.people, member.name); });
    if (!mine.length) return;
    var done = goals.filter(function (t) { return t.done; }).length;
    var left = s.due ? Math.round((dateOf_(s.due) - dateOf_(today)) / 86400000) : null;
    out.push({ id: s.id, projectId: s.projectId, project: names[s.projectId] || '', no: s.no, name: s.name, goal: s.goal,
               start: s.start, due: s.due, daysLeft: left, overdue: left !== null && left < 0,
               total: goals.length, done: done, open: goals.length - done,
               goals: mine.map(function (t) { return { id: t.id, title: t.title, done: t.done, doneAt: String(t.doneAt || '').slice(0, 10) }; }) });
  });
  return out.sort(function (a, b) { return (b.overdue - a.overdue) || (a.due < b.due ? -1 : a.due > b.due ? 1 : 0); });
}

/** action work.goal: {id, on} — check (or uncheck) one of my sprint goals. */
function workGoal_(body, member, device) {
  var d = workData_();
  var t = d.tasks.filter(function (x) { return x.id === body.id; })[0];
  if (!t || !t.sprintId) throw fail_('그 사이에 지워진 목표예요. 새로 고쳐 주세요.', 'gone');
  var s = (d.sprints || []).filter(function (x) { return x.id === t.sprintId; })[0];
  if (s && s.closed) throw fail_('닫힌 스프린트의 목표는 바꿀 수 없어요.', 'rule');
  if (!includesName_(t.people, member.name)) throw fail_('나에게 맡겨진 목표만 체크할 수 있어요.', 'rule');
  var on = body.on !== false;
  return withLock_(function () {
    var tb = workTable_();
    if (!tb.byId(t.id)) throw fail_('그 사이에 지워진 목표예요.', 'gone');
    var ch = tb.update(t.id, { '완료': on ? '완료' : '', '완료 시각': on ? stamp_() : '', '완료한 사람': on ? member.name + ' ' + today_() : '' });
    audit_(member.name, device, on ? '목표 완료' : '목표 완료 취소', '업무', t.id, ch.before, ch.after);
    flushRole_('work');
    return { id: t.id, on: on, day: on ? today_() : '' };
  });
}

function workTable_() {
  var t = table_(book_('work'), '업무');
  ['완료한 사람', '넘김'].forEach(function (h) { t.ensureColumn(h); });
  return t;
}

/** action work.check: {id, on} — I did my part of this turn (on=false: undo). The day is kept. */
function workCheck_(body, member, device) {
  var d = workData_();
  var t = d.tasks.filter(function (x) { return x.id === body.id; })[0];
  if (!t) throw fail_('그 사이에 지워진 당번이에요. 새로 고쳐 주세요.', 'gone');
  var p = d.projects.filter(function (x) { return x.id === t.projectId; })[0];
  if (!includesName_(t.people, member.name)) throw fail_('내 차례인 당번만 체크할 수 있어요.', 'rule');
  var on = body.on !== false;
  return withLock_(function () {
    var tb = workTable_();
    var rec = tb.byId(t.id);
    if (!rec) throw fail_('그 사이에 지워진 당번이에요.', 'gone');
    var checks = parseChecks_(rec['완료한 사람']);
    var mine = null;
    Object.keys(checks).forEach(function (n) { if (samePerson_(n, member.name)) mine = n; });
    if (on) checks[mine || member.name] = today_(); else if (mine) delete checks[mine];
    var people = splitNames_(String(rec['담당자'] || '').replace(/\n/g, ','));
    var all = people.length && people.every(function (n) { return Object.keys(checks).some(function (c) { return samePerson_(c, n); }); });
    var wasDone = /^(완료|o|O|✓|✔|y|yes|true|1)$/i.test(String(rec['완료'] || ''));
    var ch = tb.update(t.id, { '완료한 사람': formatChecks_(checks), '완료': all ? '완료' : '',
                              '완료 시각': all ? (rec['완료 시각'] || stamp_()) : '' });
    var handed = null;
    if (all && !wasDone && p && p.unit === 'asneeded') {
      var stillOpen = d.tasks.some(function (x) { return x.projectId === p.id && !x.done && x.id !== t.id; });
      var nxt = nextGroup_(p, t);
      if (!stillOpen && nxt.length) {
        handed = { 'ID': newId_(tb.ids()), '프로젝트 ID': p.id, '프로젝트': p.name, '날짜': today_(),
                   '담당자': nxt.join(', '), '업무': p.duty };
        tb.append(handed);
      }
    }
    audit_(member.name, device, on ? '당번 완료' : '당번 완료 취소', '업무', t.id, ch.before, ch.after);
    flushRole_('work');
    return { id: t.id, on: on, done: !!all, day: on ? today_() : '', next: handed ? handed['담당자'] : '' };
  });
}

/** action work.takeover: {projectId} — 필요할 때 only: the person right after the open turn takes it now. */
function workTakeOver_(body, member, device) {
  var d = workData_();
  var p = d.projects.filter(function (x) { return x.id === body.projectId; })[0];
  if (!p || p.unit !== 'asneeded') throw fail_('필요할 때 당번만 이어받을 수 있어요.', 'rule');
  var open = d.tasks.filter(function (x) { return x.projectId === p.id && !x.done; })[0];
  if (!open) throw fail_('지금 맡은 사람이 없어요.', 'rule');
  if (includesName_(open.people, member.name)) throw fail_('지금 내가 맡고 있어요.', 'rule');
  var nxt = nextGroup_(p, open);
  if (!includesName_(nxt, member.name)) throw fail_('바로 다음 차례인 사람만 이어받을 수 있어요.', 'rule');
  return withLock_(function () {
    var tb = workTable_();
    var ch = tb.update(open.id, { '완료': '완료', '완료 시각': stamp_(), '넘김': member.name });
    var rec = { 'ID': newId_(tb.ids()), '프로젝트 ID': p.id, '프로젝트': p.name, '날짜': today_(),
                '담당자': nxt.join(', '), '업무': p.duty };
    tb.append(rec);
    audit_(member.name, device, '당번 이어받기', '업무', open.id, ch.before, ch.after);
    flushRole_('work');
    return { id: rec.ID, from: open.people, to: nxt };
  });
}

function includesName_(people, name) {
  return people.some(function (p) { return samePerson_(p, name); });
}

/** action work.board */
function workBoard_(body, member) {
  var d = workData_(), today = today_();
  var byProject = {};
  d.tasks.forEach(function (t) { (byProject[t.projectId] = byProject[t.projectId] || []).push(t); });
  var owners = d.projects.filter(function (p) { return p.kind === 'owner'; }).map(function (p) {
    return { id: p.id, name: p.name, people: p.members, memo: p.memo, mine: includesName_(p.members, member.name) };
  });
  var cards = d.projects.filter(function (p) { return p.kind !== 'owner'; }).map(function (p) {
    var open = (byProject[p.id] || []).filter(function (t) { return !t.done; });
    var card = { id: p.id, name: p.name, kind: p.kind, freq: p.freq, duty: p.duty,
                 current: open[0] || null, next: open[1] || null, remaining: open.length };
    if (p.kind === 'milestone') card.steps = open.filter(function (t) { return !t.sprintId; }).slice(0, 6);
    card.mineNow = !!(card.current && includesName_(card.current.people, member.name));
    return card;
  });
  var mine = d.tasks.filter(function (t) {
    return !t.done && t.date >= today && includesName_(t.people, member.name);
  }).slice(0, 12);
  var overdue = d.tasks.filter(function (t) {
    return !t.done && t.date && t.date < today && includesName_(t.people, member.name);
  });
  var guides = d.projects.filter(function (p) { return p.onboarding.length; }).map(function (p) {
    return { id: p.id, name: p.name, kind: p.kind, people: p.members, mine: includesName_(p.members, member.name), steps: p.onboarding };
  });
  try { guideAttach_(guides); } catch (e) { /* no shared checks yet: the list still shows */ }
  var duties = myDuties_(member, today);
  var count = {};
  guides.forEach(function (g) { count[g.id] = g.steps.length; });
  duties.forEach(function (t) { t.onboarding = count[t.projectId] || 0; });
  var swaps = [];
  try { swaps = mySwaps_(member, today); } catch (e) { swaps = []; }
  addSwapOptions_(d, duties, swaps, member, today);
  return { today: today, projects: cards, owners: owners, mine: mine, overdue: overdue, duties: duties,
           sprints: mySprints_(member, today), onboardings: guides, swaps: swaps };
}

/** 차례 바꾸기 on 내 일: each open dated turn of mine gets the turns it could trade with, or the swap that waits. */
function addSwapOptions_(d, duties, swaps, member, today) {
  var proj = {};
  d.projects.forEach(function (p) { proj[p.id] = p; });
  duties.forEach(function (t) {
    var p = proj[t.projectId];
    if (!p || t.state !== 'turn' || t.done || p.unit === 'asneeded') return;
    var wait = swaps.filter(function (s) { return s.state === '요청' && ((s.mine && s.mine.id === t.id) || (s.theirs && s.theirs.id === t.id)); })[0];
    if (wait) { t.swap = { id: wait.id, with: wait.toMe ? wait.from : wait.to, toMe: wait.toMe }; return; }
    var task = d.tasks.filter(function (x) { return x.id === t.id; })[0];
    if (task) t.swapWith = swapCandidates_(d, p, task, member, today);
  });
}

/** Tasks in a date range (for 일정). Owner duties have no dated tasks. */
function workBetween_(from, to) {
  var owner = {};
  workData_().projects.forEach(function (p) { if (p.kind === 'owner') owner[p.id] = true; });
  return workData_().tasks.filter(function (t) { return !owner[t.projectId]; }).filter(function (t) { return t.date >= from && t.date <= to; });
}
