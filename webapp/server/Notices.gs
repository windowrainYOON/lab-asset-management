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
 *
 * 게시 시각 (optional) "YYYY-MM-DD HH:MM": a scheduled notice. Until then it is left out of the
 * list, 요약, the widget and the briefings (the desktop app's list shows it as 예약); its 날짜 is
 * the same time. 메일 받는 사람: names; sendPendingNoticeMails (the 5-minute trigger) mails them
 * at 게시 시각 (or at once) and stamps 메일 보냄, so nobody gets it twice.
 */
var POLL_COLS_ = ['투표', '투표 결과', '투표 참여'];
var POST_COLS_ = ['게시 시각', '메일 받는 사람', '메일 보냄'];
var NOTICE_MAIL_DAYS_ = 3;   // a stamp-less row older than this is not mailed any more

function noticeRow_(r) {
  return {
    id: r.ID, date: r['날짜'] || '', title: r['제목'] || '', body: r['내용'] || '', author: r['작성자'] || '',
    pinned: truthy_(r['중요']), readers: splitNames_(String(r['열람'] || '').replace(/\n/g, ',')),
    poll: pollParse_(r['투표'], r['투표 결과'], r['투표 참여']),
    publishAt: stampOf_(r['게시 시각']), mailTo: splitNames_(String(r['메일 받는 사람'] || '').replace(/\n/g, ',')),
    mailed: String(r['메일 보냄'] || '')
  };
}

function stampOf_(v) {
  var m = String(v || '').replace('T', ' ').match(/(\d{4}-\d{2}-\d{2}) (\d{1,2}):(\d{2})/);
  return m ? m[1] + ' ' + ('0' + m[2]).slice(-2) + ':' + m[3] : '';
}

/** Out already (not a scheduled notice still waiting for its 게시 시각). */
function noticeOut_(n) { return !n.publishAt || stamp_() >= n.publishAt; }

/** The choice texts with the most votes after 마감 (all on a tie), '' before or with none. */
function pollResult_(p) {
  if (!p || !pollClosed_(p)) return '';
  var counts = pollCounts_(p), top = Math.max.apply(null, counts.concat([0]));
  if (!top) return '투표 없음';
  return p.options.filter(function (o, i) { return counts[i] === top; }).join(' · ');
}

/** Lab members and whether a mail can reach them (the sheet's 받는 사람 chips). */
function noticePeople_() {
  return members_().map(function (m) { return { name: m.name, mail: !!m.email }; });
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
    anonymous: p.anonymous, multi: p.multi, deadline: p.deadline, closed: pollClosed_(p), result: pollResult_(p),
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
    people: noticePeople_(),
    notices: noticesAll_().filter(noticeOut_).map(function (n) {
      var p = n.poll;
      return { id: n.id, date: n.date, title: n.title, author: n.author, pinned: n.pinned,
               preview: n.body.replace(/\s+/g, ' ').slice(0, 80), readCount: n.readers.length,
               read: includesName_(n.readers, member.name), mine: samePerson_(n.author, member.name),
               vote: p ? { anonymous: p.anonymous, voted: p.voters.length, closed: pollClosed_(p), result: pollResult_(p),
                           waiting: !pollClosed_(p) && !includesName_(p.voters, member.name) } : null };
    })
  };
}

/** action notice.get: {id} — also marks it read by me. */
function noticeGet_(body, member, device) {
  var n = null;
  noticesAll_().forEach(function (x) { if (x.id === body.id) n = x; });
  if (!n) throw fail_('지워진 공지예요.', 'gone');
  if (!noticeOut_(n)) throw fail_('아직 올라가지 않은 예약 공지예요 (' + n.publishAt + ').', 'gone');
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
  var out = { id: n.id, date: n.date, title: n.title, body: n.body, author: n.author, pinned: n.pinned, readers: n.readers,
              mailTo: n.mailTo, mailed: n.mailed };
  out.poll = pollView_(n, member);
  return { notice: out, members: names, people: noticePeople_(), mine: samePerson_(n.author, member.name) };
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

/** body.publishAt ('' = now) and body.mailTo (names) → the 게시 시각 / 메일 받는 사람 cells. */
function postInput_(body) {
  var at = stampOf_(body.publishAt);
  if (body.publishAt && !at) throw fail_('올라가는 시각을 다시 골라 주세요.', 'rule');
  if (at && at <= stamp_()) throw fail_('올라가는 시각을 지금보다 뒤로 정해 주세요. 바로 올리려면 ‘지금’을 고르세요.', 'rule');
  var to = [];
  (Array.isArray(body.mailTo) ? body.mailTo : []).forEach(function (x) {
    var m = memberByName_(x);
    if (m && m.email && to.indexOf(m.name) < 0) to.push(m.name);
  });
  if (body.mailOn && !to.length) throw fail_('메일 받을 사람을 한 명 이상 골라 주세요.', 'rule');
  return { at: at, to: to };
}

/** Mail a notice to its 메일 받는 사람 (from the script owner's account). True when sent. */
function noticeMail_(rec) {
  var to = splitNames_(String(rec['메일 받는 사람'] || '').replace(/\n/g, ',')).map(function (x) {
    var m = memberByName_(x); return m && m.email;
  }).filter(function (e) { return e; });
  if (!to.length) return false;
  var p = pollParse_(rec['투표'], '', '');
  var text = rec['작성자'] + '님이 공지를 올렸습니다 (' + rec['날짜'] + ').\n\n' + rec['제목'] + '\n\n' + rec['내용'] +
    (p ? '\n\n[투표] ' + p.options.join(' / ') + (p.deadline ? ' · 마감 ' + p.deadline : '') +
         '\n웹앱이나 데스크톱 앱의 공지사항에서 투표할 수 있어요.' : '\n\n웹앱이나 데스크톱 앱의 공지사항에서 볼 수 있어요.');
  return sendMail_(to.join(','), '[연구실 공지] ' + rec['제목'], text);
}

/** Time trigger (rides on installRequestMail's 5-minute one): mail notices whose 게시 시각 has
 * come (or that have none) and that are not stamped yet. */
function sendPendingNoticeMails() {
  var t = table_(book_('notices'), 0);
  if (t.rows.every(function (r) { return !r['메일 받는 사람'] || r['메일 보냄']; })) return 0;
  var now = stamp_(), since = stamp_(new Date(now_().getTime() - NOTICE_MAIL_DAYS_ * 86400000)), n = 0;
  return withLock_(function () {
    t = table_(book_('notices'), 0);
    t.rows.filter(function (r) {
      var at = stampOf_(r['게시 시각']) || String(r['날짜'] || '');
      return r.ID && r['메일 받는 사람'] && !r['메일 보냄'] && at <= now && at >= since;
    }).forEach(function (r) {
      if (noticeMail_(r)) { t.update(r.ID, { '메일 보냄': stamp_() }); n++; }
    });
    if (n) flushRole_('notices');
    return n;
  });
}

/** action notice.create: {title, body, pinned, poll?: {options, anonymous, multi, deadline}} */
function noticeCreate_(body, member, device) {
  var fields = noticeInput_(body);
  var poll = pollInput_(body.poll, null);
  var post = postInput_(body);
  return withLock_(function () {
    var t = table_(book_('notices'), 0);
    if (poll) POLL_COLS_.forEach(function (c) { t.ensureColumn(c); });
    if (post.at || post.to.length) POST_COLS_.forEach(function (c) { t.ensureColumn(c); });
    var rec = { 'ID': newId_(t.ids()), '날짜': post.at || stamp_(), '작성자': member.name, '열람': member.name };
    for (var k in fields) rec[k] = fields[k];
    if (poll) { var pc = pollCells_(poll); for (var c in pc) rec[c] = pc[c]; }
    if (post.at) rec['게시 시각'] = post.at;
    if (post.to.length) {
      rec['메일 받는 사람'] = post.to.join(', ');
      if (!post.at && noticeMail_(rec)) rec['메일 보냄'] = stamp_();
    }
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
    if ('publishAt' in body || 'mailTo' in body) {
      var was = noticeRow_(rec), post = postInput_(body);
      if (post.at || post.to.length || was.publishAt || was.mailTo.length) POST_COLS_.forEach(function (c) { t.ensureColumn(c); });
      fields['게시 시각'] = post.at;
      if (post.at) fields['날짜'] = post.at;
      else if (was.publishAt && !noticeOut_(was)) fields['날짜'] = stamp_();   // a scheduled one, posted now
      if (!was.mailed) fields['메일 받는 사람'] = post.to.join(', ');
    }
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
    var now = t.byId(body.id);
    if (now && now['메일 받는 사람'] && !now['메일 보냄'] && noticeOut_(noticeRow_(now)) && noticeMail_(now)) {
      t.update(body.id, { '메일 보냄': stamp_() });
    }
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
