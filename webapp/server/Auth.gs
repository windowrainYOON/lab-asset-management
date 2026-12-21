/**
 * Who may call the server.
 * 1. A phone signs in with Google (the Worker checks the account), then — for an account not linked yet —
 *    the lab password (settings JSON webapp.pin, PBKDF2-SHA256; 5 wrong tries per Google account per 10 minutes,
 *    30 wrong tries in the whole lab lock the password step for an hour) and the member it belongs to.
 *    The link stays in the DB tab 'Google 계정'. A link to a member whose settings e-mail is another address
 *    waits (상태 '대기') until a manager approves it (link.approve / link.reject, 2026-12-21).
 * 2. Entry key: "<device>.<version>.<member>.<signature>" (member = base64url of the name), signed with the
 *    property ENTRY_SECRET (made on first use). A key only works for its own member, and stays valid while
 *    webapp.pin.version is unchanged (the desktop app bumps the version when "이미 들어온 휴대폰은 계속 열어 두기"
 *    is off, so every phone has to sign in again). Deleting ENTRY_SECRET signs every phone out (README 복구).
 * 3. Member: the name sent must be in the settings JSON members list.
 */

function pinRecord_() {
  var w = config_().webapp || {};
  var p = w.pin;
  if (p && p.salt && p.hash) return { salt: p.salt, hash: p.hash, iterations: +p.iterations || 2000, version: +p.version || 1 };
  throw fail_('연구실 비밀번호가 아직 정해지지 않았어요. 데스크톱 앱에서 정해 주세요.', 'config');
}

/** PBKDF2-HMAC-SHA256 with one 32-byte block, base64. Same as Python hashlib.pbkdf2_hmac. */
function pbkdf2_(password, saltB64, iterations) {
  var pw = Utilities.newBlob(String(password)).getBytes();
  var salt = Utilities.base64Decode(saltB64);
  var u = Utilities.computeHmacSignature(Utilities.MacAlgorithm.HMAC_SHA_256, salt.concat([0, 0, 0, 1]), pw);
  var t = u.slice();
  for (var i = 1; i < iterations; i++) {
    u = Utilities.computeHmacSignature(Utilities.MacAlgorithm.HMAC_SHA_256, u, pw);
    for (var j = 0; j < t.length; j++) t[j] ^= u[j];
  }
  return Utilities.base64Encode(t);
}

function entrySecret_() {
  var props = PropertiesService.getScriptProperties();
  var s = props.getProperty('ENTRY_SECRET');
  if (!s) {
    s = Utilities.getUuid() + Utilities.getUuid();
    props.setProperty('ENTRY_SECRET', s);
  }
  return s;
}

function sign_(text) {
  var sig = Utilities.computeHmacSha256Signature(text, entrySecret_());
  return Utilities.base64EncodeWebSafe(sig).replace(/=+$/, '');
}

function cleanDevice_(d) {
  var s = String(d || '');
  if (!/^[A-Za-z0-9_-]{8,64}$/.test(s)) throw fail_('이 휴대폰을 알아보지 못했어요. 새로 고쳐 주세요.', 'device');
  return s;
}

var PIN_TRIES_ = 5, PIN_LAB_TRIES_ = 30;

/** The lab password check (google.pin step): {pin, device, email}. Wrong tries are counted per Google account
 * (the phone's device ID is made up by the phone, so it cannot be the limit) and for the whole lab. */
function enter_(body) {
  var device = cleanDevice_(body.device);
  var who = String(body.email || '').toLowerCase();
  if (!who) throw fail_('Google 로그인을 확인하지 못했어요.', 'need_pin');
  var cache = CacheService.getScriptCache();
  var tries = +(cache.get('pinfail:' + who) || 0);
  var lab = +(cache.get('pinfail:lab') || 0);
  if (lab >= PIN_LAB_TRIES_) throw fail_('비밀번호를 틀린 시도가 많아 잠시 막았어요. 1시간 뒤에 다시 해 주세요.', 'locked');
  if (tries >= PIN_TRIES_) throw fail_('비밀번호를 여러 번 틀렸어요. 10분 뒤에 다시 해 주세요.', 'locked');
  var rec = pinRecord_();
  var ok = String(body.pin || '').length > 0 && pbkdf2_(body.pin, rec.salt, rec.iterations) === rec.hash;
  if (!ok) {
    cache.put('pinfail:' + who, String(tries + 1), 600);
    cache.put('pinfail:lab', String(lab + 1), 3600);   // shortcut: the hour restarts at each wrong try (sliding), fine for a lab
    log_('접속 비밀번호 틀림', '', device, '', '', '거부 ' + who);
    throw fail_('비밀번호가 맞지 않아요.' + (tries + 1 >= PIN_TRIES_ ? ' 10분 뒤에 다시 해 주세요.' : ''), 'wrong_pin');
  }
  cache.remove('pinfail:' + who);
  return {};
}

function b64name_(name) {
  return Utilities.base64EncodeWebSafe(Utilities.newBlob(String(name)).getBytes()).replace(/=+$/, '');
}

/** Throws unless the entry key is genuine, current and made for the member sent. */
function checkKey_(body) {
  var device = cleanDevice_(body.device);
  var parts = String(body.key || '').split('.');
  if (parts.length !== 4 || parts[0] !== device) throw fail_('연구실 비밀번호를 넣어 주세요.', 'need_pin');
  var payload = parts.slice(0, 3).join('.');
  if (sign_(payload) !== parts[3]) throw fail_('연구실 비밀번호를 넣어 주세요.', 'need_pin');
  if (+parts[1] !== pinRecord_().version) throw fail_('연구실 비밀번호가 바뀌었어요. 새 비밀번호를 넣어 주세요.', 'need_pin');
  if (parts[2] !== b64name_(String(body.member || '').trim())) throw fail_('다시 로그인해 주세요.', 'need_pin');
  return device;
}

/** The calling member {name, email, english}, or throws (asks the phone to pick a name). */
function checkMember_(body) {
  var m = memberByName_(body.member);
  if (!m) throw fail_('누구인지 골라 주세요.', 'need_member');
  return m;
}

// ---- Google sign-in: 1) Google account → 2) lab password → 3) member (2 and 3 only for an account seen first) ----
// The account ↔ member links live in the DB tab 'Google 계정' (one account → one member; a member may have several).
// The mail still goes to the member's address in the settings JSON.

var GOOGLE_TAB_ = 'Google 계정';

function googleTable_() { return dbTable_(GOOGLE_TAB_); }

var WAITING_ = '대기';

/** The approved link of this account (rows with 상태 '대기' wait for a manager). */
function googleLink_(email) {
  var hit = null;
  googleTable_().rows.forEach(function (r) {
    if (String(r['Google 계정']).toLowerCase() === email && r['상태'] !== WAITING_) hit = r;
  });
  return hit && memberByName_(hit['이름']) ? hit : null;
}

function googleWaiting_(email, t) {
  var hit = null;
  (t || googleTable_()).rows.forEach(function (r) {
    if (String(r['Google 계정']).toLowerCase() === email && r['상태'] === WAITING_) hit = r;
  });
  return hit;
}

/** A short-lived signed pass for the next step: stage.device.email.expiry.signature */
function googleTicket_(stage, device, email) {
  var payload = ['g' + stage, device, Utilities.base64EncodeWebSafe(Utilities.newBlob(email).getBytes()).replace(/=+$/, ''),
                 String(now_().getTime() + 15 * 60000)].join('.');
  return payload + '.' + sign_(payload);
}

function checkTicket_(ticket, stage, device) {
  var p = String(ticket || '').split('.');
  if (p.length !== 5 || p[0] !== 'g' + stage || p[1] !== device || sign_(p.slice(0, 4).join('.')) !== p[4] || +p[3] < now_().getTime()) {
    throw fail_('시간이 지났어요. Google 로그인부터 다시 해 주세요.', 'need_pin');
  }
  var b = p[2].replace(/-/g, '+').replace(/_/g, '/');
  while (b.length % 4) b += '=';
  // UTF-8 bytes back to text (an address may hold non-ASCII letters)
  return decodeURIComponent(Utilities.base64Decode(b).map(function (x) { return '%' + ('0' + (x & 0xff).toString(16)).slice(-2); }).join(''));
}

function entryKey_(device, name) {
  var payload = device + '.' + pinRecord_().version + '.' + b64name_(name);
  return payload + '.' + sign_(payload);
}

/** action google (1): the Worker checked the Google sign-in and passes the e-mail in VERIFIED_EMAIL_
 * (never from the request body). Linked account → {key, member}; waiting for a manager → {step: 'wait', member}
 * (unless {restart: true}: the phone starts over to pick another name); else {step: 'pin', ticket, email}. */
function googleEnter_(body) {
  var device = cleanDevice_(body.device);
  var email = typeof VERIFIED_EMAIL_ === 'undefined' ? '' : String(VERIFIED_EMAIL_ || '').toLowerCase();
  if (!email) throw fail_('Google 로그인을 확인하지 못했어요.', 'need_pin');
  var link = googleLink_(email);
  if (link) {
    touchDevice_(link['이름'], device, true);
    return { key: entryKey_(device, link['이름']), member: link['이름'] };
  }
  var wait = googleWaiting_(email);
  if (wait && !body.restart) return { step: 'wait', member: wait['이름'], email: email };
  return { step: 'pin', ticket: googleTicket_(1, device, email), email: email };
}

/** action google.pin (2): {ticket, pin} → {ticket, email, members: [{name, linked}], suggest} */
function googlePin_(body) {
  var device = cleanDevice_(body.device);
  var email = checkTicket_(body.ticket, 1, device);
  enter_({ device: device, pin: body.pin, email: email });
  var linked = {};
  googleTable_().rows.forEach(function (r) { if (r['상태'] !== WAITING_) linked[r['이름']] = true; });
  var suggest = '';
  var list = members_().map(function (m) {
    if (String(m.email || '').toLowerCase() === email) suggest = m.name;
    return { name: m.name, linked: !!linked[m.name] };
  });
  return { ticket: googleTicket_(2, device, email), email: email, members: list, suggest: suggest };
}

/** action google.link (3): {ticket, member} → {key, member}, or {step: 'wait'} until a manager approves.
 * Linked at once only when the account is the member's own address in the settings JSON. */
function googleLinkMember_(body) {
  var device = cleanDevice_(body.device);
  var email = checkTicket_(body.ticket, 2, device);
  var m = checkMember_(body);
  var own = String(m.email || '').toLowerCase() === email;
  var res = withLock_(function () {
    var t = googleTable_();
    if (googleLink_(email)) throw fail_('이 Google 계정은 이미 다른 이름에 연결돼 있어요.', 'rule');
    var old = googleWaiting_(email, t);            // one waiting request per account: the new pick replaces it
    if (old) t.sheet.deleteRow(old._row);
    if (!own) t.ensureColumn('상태');
    t.append({ 'Google 계정': email, '이름': m.name, '연결한 날': stamp_(), '기기 ID': device, '상태': own ? '' : WAITING_ });
    audit_(m.name, device, own ? 'Google 계정 연결' : 'Google 연결 요청', '웹앱 DB', email, null, { '이름': m.name });
    if (!own) return { step: 'wait', member: m.name, email: email };
    touchDevice_(m.name, device, true);
    return { key: entryKey_(device, m.name), member: m.name };
  });
  if (res.step === 'wait') mailLinkRequest_(email, m);
  return res;
}

/** Managers' addresses (+ the lab owner account), for link requests. */
function managerMails_() {
  var to = members_().filter(function (x) { return x.manager && x.email; }).map(function (x) { return String(x.email).toLowerCase(); });
  var owner = ownerEmail_();
  if (owner && to.indexOf(owner) < 0) to.push(owner);
  return to;
}

function mailLinkRequest_(email, m) {
  var to = managerMails_();
  if (!to.length) return;
  var why = !m.email ? '구성원 목록에 ' + m.name + '의 이메일이 없어요.' : '구성원 목록의 ' + m.name + ' 이메일과 다른 계정이에요.';
  sendMail_(to.join(','), '[연구실 웹앱] 새 계정 연결 요청 · ' + m.name,
    email + ' 계정이 연구실 비밀번호를 맞히고\n\'' + m.name + '\'(으)로 연결해 달라고 요청했어요. (' + stamp_() + ')\n\n' +
    '- ' + why + '\n- 승인·거절: 웹앱 요약 맨 위 \'새 계정 연결\'\n\n' +
    '본인이 아니거나 모르는 계정이면 거절해 주세요.\n여러 번 이런 메일이 오면 연구실 비밀번호를 바꾸는 게 좋아요.');
}

/** Waiting link requests, for a manager's 요약: [{email, name, at, note}]. */
function waitingLinks_() {
  return googleTable_().rows.filter(function (r) { return r['상태'] === WAITING_; }).map(function (r) {
    var m = memberByName_(r['이름']);
    return { email: String(r['Google 계정']).toLowerCase(), name: r['이름'], at: r['연결한 날'],
             note: !m ? '구성원 목록에 없는 이름이에요' : !m.email ? '구성원 목록에 이메일이 없어요' : '구성원 목록의 이메일과 달라요' };
  });
}

/** action link.approve / link.reject {email}: managers only. Reject removes the request. */
function linkDecide_(body, member, device, approve) {
  if (!member.manager) throw fail_('연결 승인은 매니저만 할 수 있어요.', 'not_manager');
  var email = String(body.email || '').toLowerCase();
  return withLock_(function () {
    var t = googleTable_();
    var r = googleWaiting_(email, t);
    if (!r) throw fail_('이미 처리된 요청이에요.', 'gone');
    if (approve) t.sheet.getRange(r._row, t.col['상태']).setValue('');
    else t.sheet.deleteRow(r._row);
    audit_(member.name, device, approve ? 'Google 연결 승인' : 'Google 연결 거절', '웹앱 DB', email, null, { '이름': r['이름'] });
    return { links: waitingLinks_() };
  });
}
function linkApprove_(body, member, device) { return linkDecide_(body, member, device, true); }
function linkReject_(body, member, device) { return linkDecide_(body, member, device, false); }
