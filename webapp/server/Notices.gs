/**
 * 공지사항 sheet (first tab): ID 날짜 제목 내용 작성자 중요 열람 투표 투표 결과 투표 참여.
 * 열람 = names, comma separated (opening a notice adds me). Pinned (★) first, then newest first.
 * Anyone may write, change or delete (trust based).
 *
 * 투표 (optional poll), same format as the desktop app (desktop/app/core/notices.py):
 *   투표       "공개 · 여러 개 · 마감 2026-12-05 18:00 | 선택지 1 | 선택지 2"
 *   투표 결과  one ballot per voter "열쇠=1,3 | 열쇠=2" (choices from 1). 열쇠 = the name in a
 *              공개 poll; in a 무기명 poll HMAC-SHA256(lab vote key, "<id>\n<name>") hex[:8], so the
 *              sheet shows no names but the same person can change their vote from any device.
 *              The lab vote key is `notice_vote.key` in the settings JSON (made once if missing).
 *   투표 참여  who has voted (names).
 * Votes can be changed or taken back until 마감. Once someone has voted, the kind of poll and the
 * existing choices stay; only new choices and the deadline can change.
 */
var POLL_COLS_ = ['투표', '투표 결과', '투표 참여'];

function noticeRow_(r) {
  return {
    id: r.ID, date: r['날짜'] || '', title: r['제목'] || '', body: r['내용'] || '', author: r['작성자'] || '',
    pinned: truthy_(r['중요']), readers: splitNames_(String(r['열람'] || '').replace(/\n/g, ',')),
    poll: pollParse_(r['투표'], r['투표 결과'], r['투표 참여'])
  };
}

// ---- poll text ----------------------------------------------------------------------------
function cleanOption_(t) { return String(t || '').replace(/\|/g, '/').replace(/\s+/g, ' ').trim().slice(0, 100); }

function pollParse_(spec, ballots, voters) {
  var parts = String(spec || '').split('|').map(function (x) { return x.trim(); });
  if (parts.length < 2) return null;
  var head = parts[0];
  var m = head.match(/(\d{4}-\d{2}-\d{2}) (\d{1,2}):(\d{2})/);
  var p = { options: parts.slice(1).filter(String), anonymous: head.indexOf('무기명') >= 0, multi: head.indexOf('여러') >= 0,
            deadline: m ? m[1] + ' ' + ('0' + m[2]).slice(-2) + ':' + m[3] : '', ballots: {}, voters: [] };
  String(ballots || '').split('|').forEach(function (chunk) {
    chunk = chunk.trim();
    var i = chunk.lastIndexOf('=');
    if (i <= 0) return;
    var key = chunk.slice(0, i).trim(), picks = [];
    chunk.slice(i + 1).split(',').forEach(function (x) {
      x = x.trim();
      var n = /^\d+$/.test(x) ? +x : 0;
      if (n > 0 && n <= p.options.length && picks.indexOf(n - 1) < 0) picks.push(n - 1);
    });
    if (key && picks.length) p.ballots[key] = picks;
  });
  p.voters = splitNames_(String(voters || '').replace(/\n/g, ','));
  return p;
}

function pollSpec_(p) {
  var head = [p.anonymous ? '무기명' : '공개', p.multi ? '여러 개' : '하나만'];
  if (p.deadline) head.push('마감 ' + p.deadline);
  return [head.join(' · ')].concat(p.options.map(cleanOption_)).join(' | ');
}

function pollBallots_(p) {
  return Object.keys(p.ballots).filter(function (k) { return p.ballots[k].length; })
    .map(function (k) { return k + '=' + p.ballots[k].map(function (c) { return c + 1; }).join(','); }).join(' | ');
}

function pollCells_(p) {
  return p ? { '투표': pollSpec_(p), '투표 결과': pollBallots_(p), '투표 참여': p.voters.join(', ') }
           : { '투표': '', '투표 결과': '', '투표 참여': '' };
}

function pollClosed_(p) { return !!p.deadline && stamp_() >= p.deadline; }

function pollCounts_(p) {
  var out = p.options.map(function () { return 0; });
  Object.keys(p.ballots).forEach(function (k) { p.ballots[k].forEach(function (c) { if (c < out.length) out[c]++; }); });
  return out;
}

function hasBallots_(p) { return !!p && Object.keys(p.ballots).some(function (k) { return p.ballots[k].length; }); }

// ---- anonymous ballot keys ------------------------------------------------------------------
/** The lab's key for anonymous ballots, kept in the settings JSON (`notice_vote.key`). Made once. */
function labVoteKey_() {
  var nv = config_().notice_vote;
  if (nv && nv.key) return String(nv.key);
  var id = prop_('CONFIG_FILE_ID') || DEFAULT_IDS.overlay;
  var file = DriveApp.getFileById(id);
  var cfg = JSON.parse(file.getBlob().getDataAsString('UTF-8'));   // fresh: the desktop app may have just written it
  if (!(cfg.notice_vote && cfg.notice_vote.key)) {
    cfg.notice_vote = cfg.notice_vote || {};
    cfg.notice_vote.key = (Utilities.getUuid() + Utilities.getUuid()).replace(/-/g, '').slice(0, 32);
    file.setContent(JSON.stringify(cfg, null, 1));
  }
  CacheService.getScriptCache().remove('config');
  return String(cfg.notice_vote.key);
}

function ballotKey_(noticeId, name, labKey) {
  var sig = Utilities.computeHmacSha256Signature(noticeId + '\n' + String(name).trim(), labKey);
  return sig.map(function (b) { return ('0' + (b & 0xff).toString(16)).slice(-2); }).join('').slice(0, 8);
}

function voterKey_(n, name, labKey) {
  return n.poll && n.poll.anonymous ? ballotKey_(n.id, name, labKey || labVoteKey_()) : String(name).trim();
}

/** What a phone needs to draw the poll for `member`. */
function pollView_(n, member) {
  var p = n.poll;
  if (!p) return null;
  var names = members_().map(function (m) { return m.name; });
  var counts = pollCounts_(p);
  var mine = [];
  try { mine = p.ballots[voterKey_(n, member.name)] || []; } catch (e) { mine = []; }
  return {
    options: p.options.map(function (o, i) {
      return { text: o, count: counts[i], mine: mine.indexOf(i) >= 0,
               names: p.anonymous ? [] : Object.keys(p.ballots).filter(function (k) { return p.ballots[k].indexOf(i) >= 0; }) };
    }),
    anonymous: p.anonymous, multi: p.multi, deadline: p.deadline, closed: pollClosed_(p),
    voted: p.voters.length, total: names.concat(p.voters.filter(function (v) { return names.indexOf(v) < 0; })).length,
    notYet: names.filter(function (x) { return !includesName_(p.voters, x); }),
    hasBallots: hasBallots_(p)
  };
}

function noticeSort_(a, b) {
  if (a.pinned !== b.pinned) return a.pinned ? -1 : 1;
  return a.date < b.date ? 1 : a.date > b.date ? -1 : 0;
}

function noticesAll_() {
  return cached_('notices', 'all', function () {
    return { list: table_(book_('notices'), 0).rows.map(noticeRow_).filter(function (n) { return n.id; }).sort(noticeSort_) };
  }).list;
}

/** action notice.list */
function noticeList_(body, member) {
  var total = members_().length;
  return {
    members: total,
    notices: noticesAll_().map(function (n) {
      var p = n.poll;
      return { id: n.id, date: n.date, title: n.title, author: n.author, pinned: n.pinned,
               preview: n.body.replace(/\s+/g, ' ').slice(0, 80), readCount: n.readers.length,
               read: includesName_(n.readers, member.name), mine: samePerson_(n.author, member.name),
               vote: p ? { anonymous: p.anonymous, voted: p.voters.length, closed: pollClosed_(p),
                           waiting: !pollClosed_(p) && !includesName_(p.voters, member.name) } : null };
    })
  };
}

/** action notice.get: {id} — also marks it read by me. */
function noticeGet_(body, member, device) {
  var n = null;
  noticesAll_().forEach(function (x) { if (x.id === body.id) n = x; });
  if (!n) throw fail_('지워진 공지예요.', 'gone');
  if (!includesName_(n.readers, member.name)) {
    withLock_(function () {
      var t = table_(book_('notices'), 0);
      var rec = t.byId(n.id);
      if (!rec) return;
      var readers = splitNames_(String(rec['열람'] || '').replace(/\n/g, ','));
      if (!includesName_(readers, member.name)) {
        readers.push(member.name);
        t.update(n.id, { '열람': readers.join(', ') });
      }
      n.readers = readers;
      flushRole_('notices');
    });
  }
  var names = members_().map(function (m) { return m.name; });
  var out = { id: n.id, date: n.date, title: n.title, body: n.body, author: n.author, pinned: n.pinned, readers: n.readers };
  out.poll = pollView_(n, member);
  return { notice: out, members: names, mine: samePerson_(n.author, member.name) };
}

/** body.poll from the phone → a poll (or null), merged with the one already on the sheet. */
function pollInput_(input, old) {
  var p = null;
  if (input && typeof input === 'object') {
    var seen = {};
    var options = (input.options || []).map(cleanOption_).filter(function (o) {
      if (!o || seen[o]) return false;
      seen[o] = true;
      return true;
    }).slice(0, 30);
    if (options.length < 2) throw fail_('투표 선택지를 두 개 이상 적어 주세요.', 'rule');
    var dl = String(input.deadline || '').replace('T', ' ').match(/^(\d{4}-\d{2}-\d{2}) (\d{1,2}):(\d{2})/);
    p = { options: options, anonymous: !!input.anonymous, multi: !!input.multi,
          deadline: dl ? dl[1] + ' ' + ('0' + dl[2]).slice(-2) + ':' + dl[3] : '', ballots: {}, voters: [] };
  }
  if (!hasBallots_(old)) return p;
  if (!p) throw fail_('이미 투표한 사람이 있어서 투표를 뗄 수 없어요.', 'rule');
  var same = old.options.every(function (o, i) { return p.options[i] === o; });
  if (!same) throw fail_('이미 투표한 사람이 있어서 기존 선택지는 바꾸거나 지울 수 없어요. 새 선택지만 더할 수 있어요.', 'rule');
  return { options: p.options, anonymous: old.anonymous, multi: old.multi, deadline: p.deadline,
           ballots: old.ballots, voters: old.voters };
}

/** action notice.vote: {id, choices:[0-based]} — cast, change or (empty) take back my vote until 마감. */
function noticeVote_(body, member, device) {
  return withLock_(function () {
    var t = table_(book_('notices'), 0);
    var rec = t.byId(body.id);
    if (!rec) throw fail_('그 사이에 지워진 공지예요.', 'gone');
    var n = noticeRow_(rec);
    var p = n.poll;
    if (!p) throw fail_('투표가 없는 공지예요.', 'rule');
    if (pollClosed_(p)) throw fail_('마감된 투표예요.', 'closed');
    var picks = [];
    (body.choices || []).forEach(function (c) {
      c = Number(c);
      if (c >= 0 && c < p.options.length && c === Math.floor(c) && picks.indexOf(c) < 0) picks.push(c);
    });
    if (!p.multi) picks = picks.slice(-1);
    var key = voterKey_(n, member.name);
    delete p.ballots[key];
    if (picks.length) p.ballots[key] = picks;
    p.voters = p.voters.filter(function (v) { return !samePerson_(v, member.name); });
    if (picks.length) p.voters.push(member.name);
    POLL_COLS_.forEach(function (c) { t.ensureColumn(c); });
    var cells = pollCells_(p);
    if (!includesName_(n.readers, member.name)) cells['열람'] = n.readers.concat([member.name]).join(', ');
    t.update(body.id, cells);
    audit_(member.name, device, picks.length ? '투표' : '투표 취소', '공지사항', body.id, null,
           p.anonymous ? { '투표': '무기명' } : { '투표': picks.map(function (c) { return p.options[c]; }).join(', ') });
    flushRole_('notices');
    return { id: body.id, poll: pollView_(n, member) };
  });
}

function noticeInput_(body) {
  var title = String(body.title || '').trim().slice(0, 200);
  if (!title) throw fail_('제목을 넣어 주세요.', 'rule');
  return { '제목': title, '내용': String(body.body || '').slice(0, 20000), '중요': body.pinned ? '★' : '' };
}

/** action notice.create: {title, body, pinned, poll?: {options, anonymous, multi, deadline}} */
function noticeCreate_(body, member, device) {
  var fields = noticeInput_(body);
  var poll = pollInput_(body.poll, null);
  return withLock_(function () {
    var t = table_(book_('notices'), 0);
    if (poll) POLL_COLS_.forEach(function (c) { t.ensureColumn(c); });
    var rec = { 'ID': newId_(t.ids()), '날짜': stamp_(), '작성자': member.name, '열람': member.name };
    for (var k in fields) rec[k] = fields[k];
    if (poll) { var pc = pollCells_(poll); for (var c in pc) rec[c] = pc[c]; }
    t.append(rec);
    audit_(member.name, device, '공지 쓰기', '공지사항', rec.ID, null, rec);
    flushRole_('notices');
    return { id: rec.ID };
  });
}

/** action notice.update: {id, title, body, pinned, poll?, confirm?} (poll null = no poll) */
function noticeUpdate_(body, member, device) {
  var fields = noticeInput_(body);
  return withLock_(function () {
    var t = table_(book_('notices'), 0);
    var rec = t.byId(body.id);
    if (!rec) throw fail_('그 사이에 지워진 공지예요.', 'gone');
    needConfirm_(rec['작성자'], member, body, '공지');
    if ('poll' in body) {
      var old = noticeRow_(rec).poll;
      var poll = pollInput_(body.poll, old);
      if (poll || old) {
        POLL_COLS_.forEach(function (c) { t.ensureColumn(c); });
        var pc = pollCells_(poll);
        for (var c in pc) fields[c] = pc[c];
      }
    }
    var ch = t.update(body.id, fields);
    if (Object.keys(ch.after).length) audit_(member.name, device, '공지 고치기', '공지사항', body.id, ch.before, ch.after);
    flushRole_('notices');
    return { id: body.id };
  });
}

/** action notice.delete: {id, confirm?} */
function noticeDelete_(body, member, device) {
  return withLock_(function () {
    var t = table_(book_('notices'), 0);
    var rec = t.byId(body.id);
    if (!rec) throw fail_('이미 지워진 공지예요.', 'gone');
    needConfirm_(rec['작성자'], member, body, '공지');
    var removed = t.remove(body.id);
    delete removed._row;
    audit_(member.name, device, '공지 삭제(행 삭제)', '공지사항', body.id, removed, null);
    flushRole_('notices');
    return { deleted: body.id };
  });
}
