/**
 * Who may call the server.
 * 1. A phone signs in with Google (the Worker checks the account), then — for an account not linked yet —
 *    the lab password (settings JSON webapp.pin, PBKDF2-SHA256; 5 wrong tries per phone per 10 minutes)
 *    and the member it belongs to. The link stays in the DB tab 'Google 계정'.
 * 2. Entry key: "<device>.<version>.<signature>", signed with the property ENTRY_SECRET (made on first use).
 *    A key stays valid while webapp.pin.version is unchanged (the desktop app bumps the version
 *    when "이미 들어온 휴대폰은 계속 열어 두기" is off, so every phone has to sign in again).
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

/** The lab password check (google.pin step): {pin, device} → {key}. 5 wrong tries per phone per 10 minutes. */
function enter_(body) {
  var device = cleanDevice_(body.device);
  var cache = CacheService.getScriptCache();
  var tries = +(cache.get('pinfail:' + device) || 0);
  if (tries >= 5) throw fail_('비밀번호를 여러 번 틀렸어요. 10분 뒤에 다시 해 주세요.', 'locked');
  var rec = pinRecord_();
  var ok = String(body.pin || '').length > 0 && pbkdf2_(body.pin, rec.salt, rec.iterations) === rec.hash;
  if (!ok) {
    cache.put('pinfail:' + device, String(tries + 1), 600);
    log_('접속 비밀번호 틀림', '', device, '', '', '거부');
    throw fail_('비밀번호가 맞지 않아요.' + (tries + 1 >= 5 ? ' 10분 뒤에 다시 해 주세요.' : ''), 'wrong_pin');
  }
  cache.remove('pinfail:' + device);
  var payload = device + '.' + rec.version;
  return { key: payload + '.' + sign_(payload) };
}

/** Throws unless the entry key is genuine and current. */
function checkKey_(body) {
  var device = cleanDevice_(body.device);
  var parts = String(body.key || '').split('.');
  if (parts.length !== 3 || parts[0] !== device) throw fail_('연구실 비밀번호를 넣어 주세요.', 'need_pin');
  var payload = parts[0] + '.' + parts[1];
  if (sign_(payload) !== parts[2]) throw fail_('연구실 비밀번호를 넣어 주세요.', 'need_pin');
  if (+parts[1] !== pinRecord_().version) throw fail_('연구실 비밀번호가 바뀌었어요. 새 비밀번호를 넣어 주세요.', 'need_pin');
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

function googleLink_(email) {
  var hit = null;
  googleTable_().rows.forEach(function (r) { if (String(r['Google 계정']).toLowerCase() === email) hit = r; });
  return hit && memberByName_(hit['이름']) ? hit : null;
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

function entryKey_(device) {
  var payload = device + '.' + pinRecord_().version;
  return payload + '.' + sign_(payload);
}

/** action google (1): the Worker checked the Google sign-in and passes the e-mail in VERIFIED_EMAIL_
 * (never from the request body). Linked account → {key, member}; else {step: 'pin', ticket, email}. */
function googleEnter_(body) {
  var device = cleanDevice_(body.device);
  var email = typeof VERIFIED_EMAIL_ === 'undefined' ? '' : String(VERIFIED_EMAIL_ || '').toLowerCase();
  if (!email) throw fail_('Google 로그인을 확인하지 못했어요.', 'need_pin');
  var link = googleLink_(email);
  if (link) {
    touchDevice_(link['이름'], device, true);
    return { key: entryKey_(device), member: link['이름'] };
  }
  return { step: 'pin', ticket: googleTicket_(1, device, email), email: email };
}

/** action google.pin (2): {ticket, pin} → {ticket, email, members: [{name, linked}], suggest} */
function googlePin_(body) {
  var device = cleanDevice_(body.device);
  var email = checkTicket_(body.ticket, 1, device);
  enter_({ device: device, pin: body.pin });          // same password check and 5-tries rule
  var linked = {};
  googleTable_().rows.forEach(function (r) { linked[r['이름']] = true; });
  var suggest = '';
  var list = members_().map(function (m) {
    if (String(m.email || '').toLowerCase() === email) suggest = m.name;
    return { name: m.name, linked: !!linked[m.name] };
  });
  return { ticket: googleTicket_(2, device, email), email: email, members: list, suggest: suggest };
}

/** action google.link (3): {ticket, member} → {key, member}. The account is linked to that member. */
function googleLinkMember_(body) {
  var device = cleanDevice_(body.device);
  var email = checkTicket_(body.ticket, 2, device);
  var m = checkMember_(body);
  return withLock_(function () {
    var t = googleTable_();
    if (googleLink_(email)) throw fail_('이 Google 계정은 이미 다른 이름에 연결돼 있어요.', 'rule');
    t.append({ 'Google 계정': email, '이름': m.name, '연결한 날': stamp_(), '기기 ID': device });
    audit_(m.name, device, 'Google 계정 연결', '웹앱 DB', email, null, { '이름': m.name });
    touchDevice_(m.name, device, true);
    return { key: entryKey_(device), member: m.name };
  });
}
