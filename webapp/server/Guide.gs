/**
 * 온보딩 함께 체크 (2026-12-10). Onboarding is always shown (the old '온보딩 보이기' column is ignored).
 * One checklist per 업무 is shared by everyone: anyone checks any box in any order (later steps first is
 * fine); a box shows who checked it and when; only that person can uncheck it. When every box is filled
 * that round ends, and the next round starts empty. A step without checkboxes has one box ('읽었어요').
 * Tab '온보딩 체크' in the 업무 workbook (made on first use; the desktop app reads and writes the same tab):
 *   ID 업무 ID 회차 단계 칸 누가 언제      (단계, 칸: from 1)
 */

var GUIDE_TAB_ = '온보딩 체크';
var GUIDE_HEAD_ = ['ID', '업무 ID', '회차', '단계', '칸', '누가', '언제'];

function guideTable_() {
  var book = book_('work');
  var sh = book.getSheetByName(GUIDE_TAB_);
  if (!sh) {
    sh = book.insertSheet(GUIDE_TAB_);
    sh.getRange(1, 1, 1, GUIDE_HEAD_.length).setNumberFormat('@').setValues([GUIDE_HEAD_]);
    if (sh.setFrozenRows) sh.setFrozenRows(1);
  }
  var t = new SheetTable_(sh, 1);
  GUIDE_HEAD_.forEach(function (h) { t.ensureColumn(h); });
  return t;
}

function guideRows_(rows) {
  return rows.filter(function (r) { return r.ID && r['업무 ID']; }).map(function (r) {
    return { id: r.ID, projectId: r['업무 ID'], round: parseInt(r['회차'], 10) || 1, step: parseInt(r['단계'], 10) || 0,
             box: parseInt(r['칸'], 10) || 0, who: r['누가'] || '', at: r['언제'] || '' };
  });
}

function guideChecksAll_() {
  return cached_('work', 'guidechecks', function () {
    var book = book_('work');
    if (!book.getSheetByName(GUIDE_TAB_)) return { list: [] };
    return { list: guideRows_(table_(book, GUIDE_TAB_).rows) };
  }).list;
}

/** Box counts per step: a step with no checkbox has one. */
function guideBoxes_(steps) {
  return steps.map(function (s) { return Math.max(1, (s.checks || []).length); });
}

function guideKey_(step, box) { return step + ':' + box; }

/** {round, checks:[{step, box, who, at}], total, filled, last:{round, at}} for one 업무 from its rows. */
function guideState_(steps, rows) {
  var boxes = guideBoxes_(steps), total = boxes.reduce(function (a, b) { return a + b; }, 0);
  var valid = function (c) { return c.step >= 1 && c.step <= boxes.length && c.box >= 1 && c.box <= boxes[c.step - 1]; };
  var byRound = {};
  rows.filter(valid).forEach(function (c) {
    var r = byRound[c.round] = byRound[c.round] || {};
    if (!r[guideKey_(c.step, c.box)]) r[guideKey_(c.step, c.box)] = c;
  });
  var rounds = Object.keys(byRound).map(Number).sort(function (a, b) { return a - b; });
  var full = function (n) { return total > 0 && Object.keys(byRound[n] || {}).length >= total; };
  var top = rounds.length ? rounds[rounds.length - 1] : 0;
  var cur = !top ? 1 : full(top) ? top + 1 : top;
  var last = null;
  rounds.filter(full).forEach(function (n) {
    var at = Object.keys(byRound[n]).map(function (k) { return byRound[n][k].at; }).sort().pop() || '';
    last = { round: n, at: at };
  });
  var checks = Object.keys(byRound[cur] || {}).map(function (k) {
    var c = byRound[cur][k];
    return { step: c.step, box: c.box, who: c.who, at: c.at };
  }).sort(function (a, b) { return a.step - b.step || a.box - b.box; });
  return { round: cur, checks: checks, total: total, filled: checks.length, last: last };
}

/** Adds the shared state to work.board's onboardings. */
function guideAttach_(guides) {
  var all = guideChecksAll_();
  guides.forEach(function (g) {
    var st = guideState_(g.steps, all.filter(function (c) { return c.projectId === g.id; }));
    Object.keys(st).forEach(function (k) { g[k] = st[k]; });
  });
  return guides;
}

function guideProject_(projectId) {
  var p = workData_().projects.filter(function (x) { return x.id === projectId; })[0];
  if (!p || !p.onboarding.length) throw fail_('이 업무에는 온보딩이 없어요.', 'gone');
  return p;
}

/** action work.guide: {projectId} → the shared checks of the round going on now. */
function workGuide_(body, member) {
  var p = guideProject_(body.projectId);
  return guideState_(p.onboarding, guideChecksAll_().filter(function (c) { return c.projectId === p.id; }));
}

/** action work.guideCheck: {projectId, step, box, on} — check a box (anyone), or uncheck my own check.
 * Filling the last box ends the round (complete: true) and the next round starts empty. */
function workGuideCheck_(body, member, device) {
  var p = guideProject_(body.projectId);
  var boxes = guideBoxes_(p.onboarding);
  var step = parseInt(body.step, 10), box = parseInt(body.box, 10), on = body.on !== false;
  if (!(step >= 1 && step <= boxes.length && box >= 1 && box <= boxes[step - 1])) throw fail_('온보딩이 그 사이에 바뀌었어요. 새로 고쳐 주세요.', 'gone');
  return withLock_(function () {
    var t = guideTable_();
    var rows = guideRows_(t.rows).filter(function (c) { return c.projectId === p.id; });
    var st = guideState_(p.onboarding, rows);
    var hit = rows.filter(function (c) { return c.round === st.round && c.step === step && c.box === box; })[0];
    var complete = false;
    if (on) {
      if (hit) {   // someone was quicker: nothing to write
        st.already = hit.who;
        return st;
      }
      var rec = { 'ID': newId_(t.ids()), '업무 ID': p.id, '회차': String(st.round), '단계': String(step), '칸': String(box),
                  '누가': member.name, '언제': stamp_() };
      t.append(rec);
      audit_(member.name, device, '온보딩 체크', '업무', rec.ID, null, rec);
      complete = st.filled + 1 >= st.total;
    } else {
      if (!hit) return st;
      if (!samePerson_(hit.who, member.name)) throw fail_(hit.who + '님이 체크한 칸이에요. 체크한 사람만 풀 수 있어요.', 'rule');
      var gone = t.remove(hit.id);
      audit_(member.name, device, '온보딩 체크 풀기', '업무', hit.id, gone, null);
    }
    flushRole_('work');
    var after = guideState_(p.onboarding, guideRows_(guideTable_().rows).filter(function (c) { return c.projectId === p.id; }));
    after.complete = complete;
    if (complete) after.done = { round: st.round, total: st.total };
    return after;
  });
}
