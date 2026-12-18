/**
 * 당번 rules on the server (2026-12-18): the one place the turns are laid out. The desktop app asks
 * for the layout (desk op duty_layout → dutyLayout_), the web app and the agents (MCP) call the duty.*
 * actions below, so every client lays turns out the same way.
 *
 * A project / task here has the desktop app's shape (core/work.py WorkProject, WorkTask):
 *   project {id, name, kind: rotation|milestone|owner, members, freq: daily|weekdays|alternate|weekly|
 *            biweekly|monthly|asneeded, start, until: '2026-2', title, note, perTurn, every, cards: {'A>B': n}}
 *   task    {id, projectId, date, assignee: 'A, B', title, done, doneAt, doneBy, handed, sprintId,
 *            movedFrom, standIn}
 * Pure functions (dl*) take and return these; the duty.* actions read and write the 업무 book.
 */

var DUTY_KINDS_ = { rotation: '당번제', milestone: '마일스톤', owner: '담당' };
var DUTY_FREQS_ = { daily: '매일', weekdays: '평일마다', alternate: '격일', weekly: '매주', biweekly: '격주',
                    monthly: '매달', asneeded: '필요할 때' };

// ---- dates (ISO 'YYYY-MM-DD') -------------------------------------------------------------
function dlMon_(ymd) { return (dow_(ymd) + 6) % 7; }   // Monday = 0
function dlWeekStart_(ymd) { return addDays_(ymd, -dlMon_(ymd)); }
function dlAddMonth_(ymd, n) {
  var y = +ymd.slice(0, 4), m = +ymd.slice(5, 7) - 1 + n, d = +ymd.slice(8, 10);
  y += Math.floor(m / 12); m = ((m % 12) + 12) % 12;
  var last = new Date(Date.UTC(y, m + 1, 0)).getUTCDate();
  return y + '-' + ('0' + (m + 1)).slice(-2) + '-' + ('0' + Math.min(d, last)).slice(-2);
}
function dlHalfOf_(ymd) { return [+ymd.slice(0, 4), +ymd.slice(5, 7) <= 6 ? 1 : 2]; }
function dlHalfEnd_(yh) { return yh[0] + (yh[1] === 1 ? '-06-30' : '-12-31'); }
/** '2026-2', '2026 하반기', '2026년 상반기' → [2026, 2]; null when unreadable. */
function dlParseHalf_(text) {
  var m = /^\s*(\d{4})\D*?(상반기|하반기|[12])?\s*$/.exec(String(text || ''));
  if (!m) return null;
  var h = m[2] || '1';
  return [+m[1], h === '2' || h === '하반기' ? 2 : 1];
}
function dlUntilHalf_(p) { return dlParseHalf_(p.until) || dlHalfOf_(p.start || today_()); }
function dlFirstOn_(d, freq) {
  if (freq === 'weekdays') while (dlMon_(d) >= 5) d = addDays_(d, 1);
  return d;
}
function dlNext_(d, freq, anchor, step) {
  step = Math.max(1, +step || 1);
  if (freq === 'daily') return addDays_(d, step);
  if (freq === 'weekdays') return dlFirstOn_(addDays_(d, 1), freq);
  if (freq === 'alternate') return addDays_(d, 2);
  if (freq === 'weekly') return addDays_(d, 7 * step);
  if (freq === 'biweekly') return addDays_(d, 14);
  if (freq === 'monthly') {   // keep the anchor's day of month (31 → 30 → 31)
    var a = anchor || d;
    var months = (+d.slice(0, 4) - +a.slice(0, 4)) * 12 + (+d.slice(5, 7) - +a.slice(5, 7)) + 1;
    return dlAddMonth_(a, months);
  }
  throw fail_('알 수 없는 주기예요: ' + freq, 'rule');
}
function dlDates_(start, freq, step, end, count) {
  var out = [], d = dlFirstOn_(start, freq);
  while (count != null ? out.length < count : d <= end) {
    out.push(d);
    d = dlNext_(d, freq, start, step);
  }
  return out;
}

// ---- the project ------------------------------------------------------------------------------
function dlUnit_(p) {
  if (p.freq === 'asneeded') return 'asneeded';
  return p.freq === 'weekly' || p.freq === 'biweekly' ? 'week' : 'date';
}
function dlStep_(p) { return p.freq === 'biweekly' || p.freq === 'alternate' ? 2 : Math.max(1, +p.every || 1); }
function dlFreq_(p) { return dlUnit_(p) === 'week' ? 'weekly' : p.freq === 'alternate' ? 'daily' : p.freq; }
/** perTurn people from place `start` on, round the list (every turn has the same head count). */
function dlTake_(p, start) {
  var n = p.members.length, out = [];
  for (var j = 0; j < Math.max(1, Math.min(p.perTurn || 1, n)) && n; j++) out.push(p.members[(start + j) % n]);
  return out;
}
function dlPeople_(t) { return splitNames_(String(t.assignee || '').replace(/\n/g, ',')); }
function dlJoin_(names) {
  var out = [];
  names.forEach(function (n) { n = String(n || '').trim(); if (n && out.indexOf(n) < 0) out.push(n); });
  return out.join(', ');
}
function dlCopy_(o) { return JSON.parse(JSON.stringify(o)); }
function dlNewId_() { return Utilities.getUuid().replace(/-/g, '').slice(0, 8); }
function dlOf_(tasks, pid) {
  return tasks.filter(function (t) { return t.projectId === pid; }).sort(function (a, b) {
    return a.date < b.date ? -1 : a.date > b.date ? 1 : a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
  });
}
function dlCurrent_(tasks, pid) { return dlOf_(tasks, pid).filter(function (t) { return !t.done; })[0] || null; }
function dlChecked_(t) { return !!String(t.doneBy || '').trim(); }

/** Drop this project's open turns from `start` on and lay out new ones from `start` through `end`
 * (or exactly `count`), from `first` in the project's order. Done ones stay. */
function dlFill_(p, tasks, first, start, end, count) {
  var unit = dlUnit_(p);
  var days = unit === 'asneeded' ? [start] : dlDates_(start, dlFreq_(p), dlStep_(p), end, count);
  var keep = tasks.filter(function (t) {
    if (t.projectId !== p.id || t.done) return true;
    return unit !== 'asneeded' && t.date && t.date < start;
  });
  var q = p.members.length || !first ? p : Object.assign({}, p, { members: [first] });
  var s0 = Math.max(0, q.members.indexOf(first)), k = dlTake_(q, 0).length;
  return keep.concat(days.map(function (d, i) {
    return { id: dlNewId_(), projectId: p.id, date: d, assignee: dlJoin_(dlTake_(q, s0 + i * k)),
             title: p.title || p.name, done: false, doneAt: '', doneBy: '', handed: '', sprintId: '', movedFrom: '', standIn: '' };
  }));
}

/** The people after this turn's: the next perTurn in order from the one after its first person. */
function dlNextGroup_(p, t) {
  var i = -1;
  (t ? dlPeople_(t) : []).some(function (n) { i = p.members.indexOf(n); return i >= 0; });
  return dlTake_(p, i < 0 ? 0 : i + dlTake_(p, 0).length);
}

/** Move the period on a half when it ends within 8 weeks of `day`. → [project, end] */
function dlStretch_(p, day) {
  var end = dlHalfEnd_(dlUntilHalf_(p)), far = addDays_(day, 56);
  if (end >= far) return [p, end];
  var yh = dlHalfOf_(far);
  return [Object.assign({}, p, { until: yh[0] + '-' + yh[1] }), dlHalfEnd_(yh)];
}

/** After the 방식 or the 순번 changed: the turn on now stays, the open turns after it are laid out
 * again from the next people in the new order. 필요할 때 keeps only the open turn. → {project, tasks} */
function dlRelay_(p, tasks, today) {
  today = today || today_();
  var cur = dlCurrent_(tasks, p.id), first = p.members[0] || '';
  if (dlUnit_(p) === 'asneeded') {
    if (!cur) return { project: p, tasks: first ? dlFill_(p, tasks, first, today) : tasks };
    return { project: p, tasks: tasks.filter(function (t) { return t.projectId !== p.id || t.done || t.id === cur.id; }) };
  }
  var se = dlStretch_(p, today);
  p = se[0];
  if (!cur || !cur.date) {
    var start = dlUnit_(p) === 'week' ? dlWeekStart_(today) : today;
    return { project: p, tasks: first ? dlFill_(p, tasks, first, start, se[1]) : tasks };
  }
  var from = dlNext_(cur.date, dlFreq_(p), cur.date, dlStep_(p));
  var nxt = dlNextGroup_(p, cur);
  var out = tasks.filter(function (t) {
    return t.projectId !== p.id || t.done || t.id === cur.id || (t.date && t.date < cur.date);
  });
  return { project: p, tasks: dlFill_(p, out, nxt[0] || '', from, se[1]) };
}

/** 처음부터 다시: start again on `start` (주: that week's Monday) from person `box` of the order. Done or
 * checked turns stay; the rest is laid out again. */
function dlRestart_(p, tasks, start, box) {
  if (dlUnit_(p) === 'asneeded') return { project: p, tasks: tasks };
  if (dlUnit_(p) === 'week') start = dlWeekStart_(start);
  var se = dlStretch_(p, start);
  var q = Object.assign({}, se[0], { start: start });
  var keep = tasks.filter(function (t) { return t.projectId !== p.id || t.done || dlChecked_(t); });
  var first = q.members.length ? q.members[((+box || 0) % q.members.length + q.members.length) % q.members.length] : '';
  return { project: q, tasks: first ? dlFill_(q, keep, first, start, se[1]) : keep };
}

/** Re-lay the open turns from `start` on: same number, dates again from the first one's, people from its person. */
function dlResort_(p, tasks, start) {
  var open = dlOf_(tasks, p.id).filter(function (t) { return !t.done && t.date && t.date >= start; });
  if (!open.length) return { project: p, tasks: tasks };
  return { project: p, tasks: dlFill_(p, tasks, dlPeople_(open[0])[0] || '', open[0].date, null, open.length) };
}

/** Take someone out of the 순번: the next person fills their place in the turn on now, the rest is laid
 * out again without them, and cards for or on them go. */
function dlRemove_(p, tasks, name, today) {
  var gi = p.members.indexOf(name);
  if (gi < 0) return { project: p, tasks: tasks };
  var cards = {};
  Object.keys(p.cards || {}).forEach(function (k) { if (k.split('>').indexOf(name) < 0) cards[k] = p.cards[k]; });
  var q = Object.assign({}, p, { members: p.members.filter(function (m) { return m !== name; }), cards: cards });
  var cur = dlCurrent_(tasks, p.id);
  if (cur && dlPeople_(cur).indexOf(name) >= 0) {
    var people = dlPeople_(cur), rest = people.filter(function (x) { return x !== name; }), n = q.members.length, cand = '';
    for (var j = 0; j < n && !cand; j++) if (rest.indexOf(q.members[(gi + j) % n]) < 0) cand = q.members[(gi + j) % n];
    var put = cand ? people.map(function (x) { return x === name ? cand : x; }) : rest;
    tasks = tasks.map(function (t) { return t.id === cur.id ? Object.assign({}, t, { assignee: dlJoin_(put), standIn: '' }) : t; });
  }
  if (!q.members.length) return { project: q, tasks: tasks.filter(function (t) { return t.projectId !== q.id || t.done; }) };
  return dlRelay_(q, tasks, today);
}

/** The desktop's door: {layout, project, tasks, ...} → {project, tasks}. layout: fill | relay | restart | resort | remove. */
function dutyLayout_(body) {
  var p = body.project, tasks = body.tasks || [], today = body.today || today_();
  if (!p || !p.id) throw fail_('업무가 없어요.', 'bad_request');
  p = Object.assign({ members: [], cards: {}, perTurn: 1, every: 1 }, p);
  if (body.layout === 'fill') {
    var start = dlUnit_(p) === 'week' ? dlWeekStart_(body.start) : body.start;
    return { project: p, tasks: dlFill_(p, tasks, body.first || p.members[0] || '', start, body.end || dlHalfEnd_(dlUntilHalf_(p))) };
  }
  if (body.layout === 'relay') return dlRelay_(p, tasks, today);
  if (body.layout === 'restart') return dlRestart_(p, tasks, body.start, body.box);
  if (body.layout === 'resort') return dlResort_(p, tasks, body.start);
  if (body.layout === 'remove') return dlRemove_(p, tasks, body.name, today);
  throw fail_('알 수 없는 계산이에요: ' + body.layout, 'bad_request');
}

// ---- the 업무 book ↔ projects / tasks ----------------------------------------------------------
function dlParseCards_(text) {
  var out = {};
  String(text || '').split(',').forEach(function (part) {
    var m = /^\s*(.+?>.+?)\s+(\d+)\s*$/.exec(part);
    if (m && +m[2] > 0) out[m[1].trim()] = +m[2];
  });
  return out;
}
function dlFormatCards_(cards) {
  return Object.keys(cards || {}).filter(function (k) { return cards[k] > 0; }).map(function (k) { return k + ' ' + cards[k]; }).join(', ');
}
function dlKey_(label, map, fallback) {
  for (var k in map) if (map[k] === label || k === label) return k;
  return fallback;
}
function dlProjectOf_(r) {
  var kind = dlKey_(r['종류'], DUTY_KINDS_, 'rotation');
  var half = kind === 'milestone' ? null : dlParseHalf_(r['기간']);
  return { id: r.ID, name: r['이름'] || '', kind: kind, members: splitNames_(String(r['담당자'] || '').replace(/\n/g, ',')),
           freq: dlKey_(r['주기'], DUTY_FREQS_, 'weekly'), start: (parseYmd_(r['시작일']) || today_()),
           until: half ? half[0] + '-' + half[1] : '', title: r['업무 이름'] || '', note: r['메모'] || '',
           perTurn: Math.max(1, parseInt(r['회차 인원'], 10) || 1), every: Math.max(1, parseInt(r['간격'], 10) || 1),
           cards: dlParseCards_(r['카드']) };
}
function dlTaskOf_(r) {
  return { id: r.ID, projectId: r['프로젝트 ID'] || '', date: parseYmd_(r['날짜']) || '', assignee: r['담당자'] || '',
           title: r['업무'] || '', done: truthy_(r['완료']) || /^(✔|✓|완료)$/.test(r['완료'] || ''), doneAt: r['완료 시각'] || '',
           doneBy: r['완료한 사람'] || '', handed: r['넘김'] || '', sprintId: r['스프린트 ID'] || '',
           movedFrom: r['옮긴 곳'] || '', standIn: r['대신'] || '' };
}
function dlProjectRow_(p) {
  var rot = p.kind === 'rotation', yh = rot ? dlUntilHalf_(p) : null;
  return { '이름': p.name, '종류': DUTY_KINDS_[p.kind] || p.kind, '담당자': p.members.join(', '),
           '주기': rot ? DUTY_FREQS_[p.freq] || p.freq : '', '시작일': p.start,
           '기간': rot ? yh[0] + '년 ' + (yh[1] === 1 ? '상반기' : '하반기') : (p.kind === 'milestone' ? p.until || '' : ''),
           '업무 이름': p.title || '', '메모': p.note || '', '회차 인원': rot ? String(p.perTurn) : '',
           '간격': rot ? (p.every > 1 ? String(p.every) : '') : (p.kind === 'milestone' ? String(p.every || 2) : ''),
           '카드': dlFormatCards_(p.cards) };
}
function dlTaskRow_(t, projectName) {
  return { '프로젝트 ID': t.projectId, '프로젝트': projectName, '날짜': t.date, '담당자': t.assignee, '업무': t.title,
           '완료': t.done ? '완료' : '', '완료 시각': t.doneAt || '', '완료한 사람': t.doneBy || '', '넘김': t.handed || '',
           '스프린트 ID': t.sprintId || '', '옮긴 곳': t.movedFrom || '', '대신': t.standIn || '' };
}

/** Read the book, run change({projects, tasks}) → {project?, tasks?, result}, write what changed. Locked. */
function dlEdit_(member, device, what, change) {
  return withLock_(function () {
    var book = book_('work');
    var tp = table_(book, '프로젝트'), tt = table_(book, '업무');
    tp.ensureColumn('카드');
    ['완료한 사람', '넘김', '대신'].forEach(function (h) { tt.ensureColumn(h); });
    var projects = tp.rows.filter(function (r) { return r.ID; }).map(dlProjectOf_);
    var tasks = tt.rows.filter(function (r) { return r.ID; }).map(dlTaskOf_);
    var out = change({ projects: projects, tasks: tasks });
    if (out.project) {
      var row = dlProjectRow_(out.project);
      if (tp.byId(out.project.id)) tp.update(out.project.id, row);
      else tp.append(Object.assign({ ID: out.project.id }, row));
    }
    var names = {};
    projects.concat(out.project ? [out.project] : []).forEach(function (p) { names[p.id] = p.name; });
    var counts = { added: 0, changed: 0, removed: 0 };
    if (out.tasks) {
      var before = {}, after = {};
      tasks.forEach(function (t) { before[t.id] = t; });
      out.tasks.forEach(function (t) { after[t.id] = t; });
      Object.keys(before).forEach(function (id) { if (!after[id]) { tt.remove(id); counts.removed++; } });
      out.tasks.forEach(function (t) {
        var row = dlTaskRow_(t, names[t.projectId] || '');
        if (!before[t.id]) { tt.append(Object.assign({ ID: t.id }, row)); counts.added++; }
        else if (JSON.stringify(dlTaskRow_(before[t.id], names[t.projectId] || '')) !== JSON.stringify(row)) {
          tt.update(t.id, row); counts.changed++;
        }
      });
    }
    audit_(member.name, device, what, '업무', out.project ? out.project.id : '', null, Object.assign({}, out.result || {}, counts));
    flushRole_('work');
    return Object.assign({ turns: counts }, out.result || {});
  });
}

function dlFind_(d, pid) {
  var p = d.projects.filter(function (x) { return x.id === pid; })[0];
  if (!p) throw fail_('그 업무를 찾지 못했어요.', 'gone');
  return p;
}
function dlTask_(d, tid) {
  var t = d.tasks.filter(function (x) { return x.id === tid; })[0];
  if (!t) throw fail_('그 차례를 찾지 못했어요.', 'gone');
  if (t.done) throw fail_('끝난 차례는 바꿀 수 없어요.', 'rule');
  return t;
}
function dlNeedManager_(member) { if (!member.manager) throw fail_('매니저만 할 수 있어요.', 'not_manager'); }
/** 순번 · 방식 changes: a manager, or one of the project's people. */
function dlNeedOwner_(member, p) {
  if (!member.manager && p.members.indexOf(member.name) < 0) throw fail_('이 업무의 담당자나 매니저만 바꿀 수 있어요.', 'rule');
}
function dlPut_(t, old, nw, standIn) {
  return Object.assign({}, t, { assignee: dlJoin_(dlPeople_(t).map(function (x) { return x === old ? nw : x; })), standIn: standIn || '' });
}
function dlReplace_(tasks, t) { return tasks.map(function (x) { return x.id === t.id ? t : x; }); }
function dlAddCard_(p, holder, target, n) {
  var cards = Object.assign({}, p.cards), k = holder + '>' + target;
  cards[k] = Math.max(0, (cards[k] || 0) + n);
  if (!cards[k]) delete cards[k];
  return Object.assign({}, p, { cards: cards });
}

// ---- actions ------------------------------------------------------------------------------------

/** action duty.list: {projectId?} → every 업무 with its order and the next turns (cards, 대신: managers only). */
function dutyList_(body, member) {
  var book = book_('work');
  var projects = table_(book, '프로젝트').rows.filter(function (r) { return r.ID; }).map(dlProjectOf_);
  var tasks = table_(book, '업무').rows.filter(function (r) { return r.ID; }).map(dlTaskOf_);
  return {
    projects: projects.filter(function (p) { return !body.projectId || p.id === body.projectId; }).map(function (p) {
      var open = dlOf_(tasks, p.id).filter(function (t) { return !t.done && !t.sprintId; }).slice(0, +body.limit || 12);
      return {
        id: p.id, name: p.name, kind: p.kind, freq: p.freq, unit: dlUnit_(p), every: p.every, perTurn: p.perTurn,
        members: p.members, duty: p.title || p.name, until: p.until, note: p.note,
        cards: member.manager ? p.cards : undefined,
        turns: open.map(function (t) {
          var o = { id: t.id, date: t.date, people: dlPeople_(t), mine: dlPeople_(t).indexOf(member.name) >= 0 };
          if (t.standIn) o.standIn = member.manager ? t.standIn : true;
          return o;
        })
      };
    })
  };
}

/** action duty.create: {name, kind, members, freq, every, perTurn, start, until, title, note} */
function dutyCreate_(body, member, device) {
  var kind = DUTY_KINDS_[body.kind] ? body.kind : 'rotation';
  var name = String(body.name || '').trim();
  if (!name) throw fail_('업무 이름을 넣어 주세요.', 'rule');
  var members = (body.members || []).map(function (n) { return String(n).trim(); }).filter(String);
  members.forEach(function (n) { if (!memberByName_(n)) throw fail_('연구실 구성원이 아니에요: ' + n, 'rule'); });
  var start = parseYmd_(body.start) || today_();
  var p = { id: dlNewId_(), name: name, kind: kind, members: members, freq: DUTY_FREQS_[body.freq] ? body.freq : 'weekly',
            start: start, until: '', title: String(body.title || ''), note: String(body.note || ''),
            perTurn: Math.max(1, +body.perTurn || 1), every: Math.max(1, +body.every || (kind === 'milestone' ? 2 : 1)), cards: {} };
  if (kind === 'rotation') {
    var yh = dlParseHalf_(body.until) || dlHalfOf_(start);
    p.until = yh[0] + '-' + yh[1];
    if (!members.length) throw fail_('당번은 순번에 사람이 있어야 해요.', 'rule');
  } else if (kind === 'milestone') p.until = parseYmd_(body.until) || '';
  return dlEdit_(member, device, '업무 만들기', function (d) {
    var tasks = d.tasks;
    if (kind === 'rotation') {
      var s = dlUnit_(p) === 'week' ? dlWeekStart_(start) : start;
      tasks = dlFill_(p, tasks, members[0], s, dlHalfEnd_(dlUntilHalf_(p)));
    }
    return { project: p, tasks: tasks, result: { id: p.id, name: p.name } };
  });
}

/** action duty.order: {projectId, members} — the new 순번; the turn on now stays, the rest is laid out again
 * (당번 바꾸기 and 대신 서기 after it go; cards stay). New people must be lab members. */
function dutyOrder_(body, member, device) {
  return dlEdit_(member, device, '순번 바꾸기', function (d) {
    var p = dlFind_(d, body.projectId);
    dlNeedOwner_(member, p);
    var ms = (body.members || []).map(function (n) { return String(n).trim(); }).filter(String);
    ms.forEach(function (n) { if (!memberByName_(n)) throw fail_('연구실 구성원이 아니에요: ' + n, 'rule'); });
    if (!ms.length) throw fail_('순번에 사람이 한 명은 있어야 해요. 빼려면 duty.remove를 써 주세요.', 'rule');
    var gone = p.members.filter(function (m) { return ms.indexOf(m) < 0; });
    var r = { project: p, tasks: d.tasks };
    gone.forEach(function (n) { r = dlRemove_(r.project, r.tasks, n); });   // their turn on now goes to the next person
    r = dlRelay_(Object.assign({}, r.project, { members: ms }), r.tasks);
    return { project: r.project, tasks: r.tasks, result: { projectId: p.id, members: ms, removed: gone } };
  });
}

/** action duty.remove: {projectId, name} — out of the 순번 (the next person fills the turn on now). */
function dutyRemove_(body, member, device) {
  return dlEdit_(member, device, '순번에서 빼기', function (d) {
    var p = dlFind_(d, body.projectId);
    dlNeedOwner_(member, p);
    if (p.members.indexOf(body.name) < 0) throw fail_('순번에 없는 사람이에요: ' + body.name, 'rule');
    var r = dlRemove_(p, d.tasks, body.name);
    return { project: r.project, tasks: r.tasks, result: { projectId: p.id, removed: body.name } };
  });
}

/** action duty.restart: {projectId, start, first} — 처음부터 다시 from that person (default: the first in order). */
function dutyRestart_(body, member, device) {
  return dlEdit_(member, device, '순번 처음부터 다시', function (d) {
    var p = dlFind_(d, body.projectId);
    dlNeedOwner_(member, p);
    if (dlUnit_(p) === 'asneeded') throw fail_('필요할 때 당번은 처음부터 다시 할 수 없어요.', 'rule');
    var box = body.first ? p.members.indexOf(body.first) : 0;
    if (box < 0) throw fail_('순번에 없는 사람이에요: ' + body.first, 'rule');
    var r = dlRestart_(p, d.tasks, parseYmd_(body.start) || today_(), box);
    return { project: r.project, tasks: r.tasks, result: { projectId: p.id, start: r.project.start, first: p.members[box] } };
  });
}

/** action duty.swap: {a: {id, name}, b: {id, name}} — 당번 바꾸기: two people trade turns at once (anyone). */
function dutySwap_(body, member, device) {
  return dlEdit_(member, device, '당번 바꾸기', function (d) {
    var a = body.a || {}, b = body.b || {};
    var ta = dlTask_(d, a.id), tb = dlTask_(d, b.id);
    if (ta.id === tb.id || ta.projectId !== tb.projectId) throw fail_('같은 당번의 다른 두 차례만 바꿀 수 있어요.', 'rule');
    var pa = dlPeople_(ta), pb = dlPeople_(tb);
    if (pa.indexOf(a.name) < 0 || pb.indexOf(b.name) < 0) throw fail_('그 차례에 없는 사람이에요.', 'rule');
    if (pa.indexOf(b.name) >= 0 || pb.indexOf(a.name) >= 0) throw fail_('이미 같은 차례에 있는 사람이에요.', 'rule');
    var tasks = dlReplace_(dlReplace_(d.tasks, dlPut_(ta, a.name, b.name)), dlPut_(tb, b.name, a.name));
    return { tasks: tasks, result: { a: { id: ta.id, date: ta.date, to: b.name }, b: { id: tb.id, date: tb.date, to: a.name } } };
  });
}

/** action duty.standIn: {id, original, sub} — 대신 서기 (매니저): sub takes the turn and gets a card on original. */
function dutyStandIn_(body, member, device) {
  dlNeedManager_(member);
  return dlEdit_(member, device, '대신 서기', function (d) {
    var t = dlTask_(d, body.id), p = dlFind_(d, t.projectId), ppl = dlPeople_(t);
    if (ppl.indexOf(body.original) < 0) throw fail_('그 차례에 없는 사람이에요: ' + body.original, 'rule');
    if (!memberByName_(body.sub) || ppl.indexOf(body.sub) >= 0) throw fail_('대신 설 사람을 다시 골라 주세요.', 'rule');
    return { project: dlAddCard_(p, body.sub, body.original, 1), tasks: dlReplace_(d.tasks, dlPut_(t, body.original, body.sub, body.original)),
             result: { id: t.id, date: t.date, sub: body.sub, original: body.original } };
  });
}

/** action duty.cancelStandIn: {id} — 대신 서기 취소 (매니저): the original person is back, the card goes. */
function dutyCancelStandIn_(body, member, device) {
  dlNeedManager_(member);
  return dlEdit_(member, device, '대신 서기 취소', function (d) {
    var t = dlTask_(d, body.id), p = dlFind_(d, t.projectId);
    if (!t.standIn) throw fail_('대신 선 차례가 아니에요.', 'rule');
    var sub = dlPeople_(t).filter(function (x) { return x !== t.standIn; }).filter(function (x) { return (p.cards[x + '>' + t.standIn] || 0) > 0; })[0]
      || dlPeople_(t)[0];
    return { project: dlAddCard_(p, sub, t.standIn, -1), tasks: dlReplace_(d.tasks, dlPut_(t, sub, t.standIn)),
             result: { id: t.id, back: t.standIn } };
  });
}

/** action duty.useCard: {id, holder, target} — 카드 쓰기 (the holder or a manager): the holder's turn goes to target. */
function dutyUseCard_(body, member, device) {
  if (!member.manager && body.holder !== member.name) throw fail_('카드 주인이나 매니저만 쓸 수 있어요.', 'rule');
  return dlEdit_(member, device, '카드 쓰기', function (d) {
    var t = dlTask_(d, body.id), p = dlFind_(d, t.projectId), ppl = dlPeople_(t);
    if (ppl.indexOf(body.holder) < 0 || ppl.indexOf(body.target) >= 0) throw fail_('카드 주인의 차례에만 쓸 수 있어요.', 'rule');
    if ((p.cards[body.holder + '>' + body.target] || 0) < 1) throw fail_('쓸 카드가 없어요.', 'rule');
    return { project: dlAddCard_(p, body.holder, body.target, -1), tasks: dlReplace_(d.tasks, dlPut_(t, body.holder, body.target)),
             result: { id: t.id, date: t.date, to: body.target } };
  });
}

/** action duty.card: {projectId, holder, target, n} — give (n > 0) or take away cards (매니저). */
function dutyCard_(body, member, device) {
  dlNeedManager_(member);
  return dlEdit_(member, device, '카드 주기', function (d) {
    var p = dlFind_(d, body.projectId), n = parseInt(body.n, 10) || 1;
    if (p.members.indexOf(body.holder) < 0 || p.members.indexOf(body.target) < 0 || body.holder === body.target) {
      throw fail_('같은 당번 순번의 두 사람을 골라 주세요.', 'rule');
    }
    var q = dlAddCard_(p, body.holder, body.target, n);
    return { project: q, result: { cards: q.cards } };
  });
}
