/* Server tests with made-up data. Run: node tests/run.js */
'use strict';
const assert = require('assert');
const crypto = require('crypto');
const { load } = require('./harness');

const PIN = 'test-pin-42';
function pinRecord(pin, version) {
  const salt = crypto.randomBytes(16);
  // the desktop app does the same with Python hashlib.pbkdf2_hmac('sha256', pin, salt, 2000)
  return { salt: salt.toString('base64'), hash: crypto.pbkdf2Sync(pin, salt, 2000, 32, 'sha256').toString('base64'),
           iterations: 2000, version: version || 1 };
}

const MEMBERS = [{ name: '가나다', email: 'a@example.com', english: 'Gana' },
                 { name: '라마바', email: 'b@example.com' }, { name: '사아자', email: 'c@example.com' }];
const CONFIG = {
  members: MEMBERS,
  webapp: { pin: pinRecord(PIN, 1), pin_history: [] },
  calendar: { calendars: [{ id: 'labcal', name: '연구실', color: '#3949ab' }] },
  categories: { CATFILE: { owner: { name: '라마바', email: 'b@example.com' }, sort_order: 0 } },
  orders: { contact: { name: '사아자', email: 'c@example.com' } },
  location_sets: []
};
const IDS = { attendance: 'ATT', reservations: 'RES', notices: 'NOT', order_requests: 'ORD', work: 'WRK',
              budget: 'BUD', overlay: 'CONFIG' };

function books() {
  return {
    ATT: {
      '2026-11': [['날짜', '요일', '가나다', '라마바'],
        ...Array.from({ length: 30 }, (_, i) => {
          const d = '2026-11-' + String(i + 1).padStart(2, '0');
          return [d, '월화수목금토일'[(new Date(d).getUTCDay() + 6) % 7], i === 10 ? '' : '', i === 10 ? '휴가' : ''];
        })],
      '설정': [['항목', '값'], ['출근 시간', '09:00'], ['지각 허용(분)', '10'], ['근무 요일', '월,화,수,목,금']]
    },
    RES: {
      '장비': [['ID', '이름', '위치', '담당자', '상태', '색', '단위(분)', '최대(시간)', '메모'],
        ['eq000001', '공초점 현미경', '301호', '가나다', '사용 가능', '#0a84ff', '30', '4', ''],
        ['eq000002', 'FACS', '302호', '라마바', '점검 중', '', '60', '', '']],
      '예약': [['ID', '장비 ID', '장비', '예약자', '시작', '끝', '용도', '알림(분)', '만든 시각'],
        ['r0000001', 'eq000001', '공초점 현미경', '라마바', '2026-11-12 10:00', '2026-11-12 12:00', '이미징', '', '2026-11-10 09:00']]
    },
    NOT: { '공지사항': [['ID', '날짜', '제목', '내용', '작성자', '중요', '열람'],
      ['n0000001', '2026-11-01 09:00', '대청소', '금요일 대청소', '라마바', '★', '라마바'],
      ['n0000002', '2026-11-05 09:00', '세미나', '수요일 세미나', '사아자', '', '']] },
    ORD: { '주문 요청': [['ID', '요청일', '요청자', '요청자 이메일', '품목', '제조사', 'Cat#', '수량', '단가', '링크', '카테고리',
      '담당자', '담당자 이메일', '용도·메모', '상태', '담당자 메일', '주문일', '입고일', '알림']] },
    WRK: {
      '프로젝트': [['ID', '이름', '종류', '담당자', '주기', '시작일', '기간', '업무 이름', '메모', '회차 인원'],
        ['p0000001', '청소 당번', '당번제', '가나다, 라마바', '매주', '2026-11-02', '', '청소', '', '1']],
      '업무': [['ID', '프로젝트 ID', '프로젝트', '날짜', '담당자', '업무', '완료', '완료 시각'],
        ['t0000001', 'p0000001', '청소 당번', '2026-11-04', '라마바', '청소', 'O', ''],
        ['t0000002', 'p0000001', '청소 당번', '2026-11-13', '가나다', '청소', '', ''],
        ['t0000003', 'p0000001', '청소 당번', '2026-11-20', '라마바', '청소', '', '']]
    },
    BUD: {
      Sheet1: [['날짜', '내용', '수입', '지출', '잔액'],
        ['2026.10.01', '이월', ' ₩ 100,000 ', '', ' ₩ 100,000 '],
        ['2026.10.20', '간식', '', ' ₩ 12,930 ', ' ₩ 87,070 '],
        ['2026.11.11', '가나다 랩비', ' ₩ 19,360 ', '', '']],
      '랩비 2026.10': [['Lab fee 2026.10'], ['기준일', '2026-11-10'], ['Current balance', '₩87,070'], ['Target amount', '₩300,000'],
        ['Lab fee', '₩19,360'], [], ['Name', '이름', 'Unpaid carryover', 'Lab fee', 'Total', '직접 수정', '메모'],
        ['Gana', '가나다', '₩0', '₩19,360', '₩19,360'], ['Lama', '라마바', '₩5,000', '₩19,360', '₩24,360'],
        ['Total', '', '₩5,000', '₩38,720', '₩43,720']]
    },
    DBX: { '구성원·기기': [['이름', '영문 이름', '기기 ID', '처음 고른 날', '마지막 사용', '기기 수', '상태']],
           '태그': [['태그 UID', '마지막 카운터', '설치 위치', '활성', '처음 찍은 날']],
           '태깅로그': [['일시', '이름', '기기 ID', '태그 UID', '카운터', '결과']],
           '감사로그': [['일시', '이름', '기기 ID', '작업', '파일', '행 ID', '수정 전', '수정 후']] }
  };
}

let failures = 0, count = 0;
function test(name, fn) {
  count++;
  try { fn(); console.log('  ok  ' + name); }
  catch (e) { failures++; console.log('  FAIL ' + name + '\n       ' + (e.stack || e).split('\n').slice(0, 3).join('\n       ')); }
}

function fresh(extra) {
  const h = load(Object.assign({
    books: books(), config: JSON.parse(JSON.stringify(CONFIG)), ids: IDS,
    props: { DB_SHEET_ID: 'DBX' }, now: '2026-11-11T08:55:00+09:00',
    files: { CATFILE: { name: '항체.xlsx', mime: 'application/vnd.google-apps.spreadsheet' } },
    calendars: {
      labcal: [{ id: 'e1', summary: '랩 워크숍', start: { date: '2026-11-20' }, end: { date: '2026-11-21' },
                 extendedProperties: { private: { am_attendance_exclude: '1' } } },
               { id: 'e2', summary: '가나다 미팅', start: { dateTime: '2026-11-12T14:00:00+09:00' }, end: { dateTime: '2026-11-12T15:00:00+09:00' } }],
      'ko.south_korea.official#holiday@group.v.calendar.google.com': []
    }
  }, extra || {}));
  const device = 'dev_' + crypto.randomBytes(6).toString('hex');
  const r = h.enter({ pin: PIN, device, email: 'tester@example.com' });
  assert.ok(r.ok, JSON.stringify(r));
  h.keyOf = member => h.run(`entryKey_(${JSON.stringify(device)}, ${JSON.stringify(member)})`);
  h.as = (member, body) => h.call(Object.assign({ device, key: h.keyOf(member), member }, body));
  h.device = device; h.key = h.keyOf('가나다');
  return h;
}

console.log('비밀번호 · 입장 열쇠');
test('PBKDF2 in the script equals Python/Node pbkdf2', () => {
  const h = load({ config: CONFIG });
  const salt = crypto.randomBytes(16).toString('base64');
  const want = crypto.pbkdf2Sync('비밀 번호 ✓', Buffer.from(salt, 'base64'), 2000, 32, 'sha256').toString('base64');
  assert.strictEqual(h.run(`pbkdf2_(${JSON.stringify('비밀 번호 ✓')}, ${JSON.stringify(salt)}, 2000)`), want);
});
test('wrong PIN 5 times locks the Google account for 10 minutes, whatever phone ID it sends', () => {
  const h = load({ books: books(), config: CONFIG, ids: IDS, props: { DB_SHEET_ID: 'DBX' } });
  for (let i = 0; i < 5; i++) assert.strictEqual(h.enter({ pin: 'nope', device: 'phone_00000' + i, email: 'x@gmail.com' }).code, 'wrong_pin');
  assert.strictEqual(h.enter({ pin: PIN, device: 'phone_000009', email: 'x@gmail.com' }).code, 'locked');
  assert.ok(h.enter({ pin: PIN, device: 'phone_000001', email: 'y@gmail.com' }).ok);
  assert.strictEqual(h.enter({ pin: PIN, device: 'phone_000001' }).code, 'need_pin');   // no account, no try
});
test('30 wrong PINs in the lab lock the password step for everyone (an hour)', () => {
  const h = load({ books: books(), config: CONFIG, ids: IDS, props: { DB_SHEET_ID: 'DBX' } });
  for (let i = 0; i < 30; i++) assert.strictEqual(h.enter({ pin: 'nope', device: 'phone_000001', email: 'u' + i + '@gmail.com' }).code, 'wrong_pin');
  assert.strictEqual(h.enter({ pin: PIN, device: 'phone_000001', email: 'new@gmail.com' }).code, 'locked');
});
test('no lab password set yet → config', () => {
  const h = load({ config: { members: MEMBERS } });
  assert.strictEqual(h.enter({ pin: 'x', device: 'phone_000009', email: 'x@gmail.com' }).code, 'config');
});
test('the old password-only and name-picking actions are gone', () => {
  const h = fresh();
  for (const a of ['enter', 'members', 'pick']) assert.strictEqual(h.call({ action: a, device: h.device, key: h.key, pin: PIN }).code, 'bad_request');
});
test('no key / forged key / other phone → need_pin', () => {
  const h = fresh();
  assert.strictEqual(h.call({ action: 'home', device: h.device, member: '가나다' }).code, 'need_pin');
  assert.strictEqual(h.call({ action: 'home', device: h.device, member: '가나다', key: h.key.slice(0, -2) + 'xx' }).code, 'need_pin');
  assert.strictEqual(h.call({ action: 'home', device: 'other_phone1', member: '가나다', key: h.key }).code, 'need_pin');
  assert.ok(h.as('가나다', { action: 'home' }).ok);
});
function linkTo(h, email, member, dev, restart) {
  const g = h.google(email, { device: dev, restart });
  assert.strictEqual(g.step, 'pin', JSON.stringify(g));
  const p = h.call({ action: 'google.pin', device: dev, ticket: g.ticket, pin: PIN });
  assert.ok(p.ok, JSON.stringify(p));
  return { p, l: h.call({ action: 'google.link', device: dev, ticket: p.ticket, member }) };
}
test('Google: own settings e-mail links at once; the key works only for that member', () => {
  const h = fresh();
  const dev = 'phone_g00001';
  const { p, l } = linkTo(h, 'A@example.com', '가나다', dev);
  assert.deepStrictEqual(p.members.map(x => x.name), ['가나다', '라마바', '사아자']);
  assert.ok(!JSON.stringify(p.members).includes('@'));
  assert.strictEqual(l.member, '가나다');
  const me = h.books.DBX.getSheetByName('구성원·기기').data.find(r => r[0] === '가나다');
  assert.ok(me[2].includes(dev) && me[6] === '활성');
  assert.deepStrictEqual(h.books.DBX.getSheetByName('Google 계정').data[1].slice(0, 2), ['a@example.com', '가나다']);
  assert.ok(h.call({ action: 'home', device: dev, key: l.key, member: '가나다' }).ok);
  assert.strictEqual(h.call({ action: 'home', device: dev, key: l.key, member: '라마바' }).code, 'need_pin');   // no posing as others
  assert.strictEqual(h.google('a@example.com', { device: 'phone_g00002' }).member, '가나다');
  assert.strictEqual(h.mails.length, 0);
});
test('Google: another account waits for a manager; approve lets it in, reject sends it back to the password', () => {
  const h = fresh({ config: Object.assign(JSON.parse(JSON.stringify(CONFIG)), { members: MEMBERS.map((m, i) => i === 1 ? Object.assign({}, m, { manager: true }) : m) }) });
  const dev = 'phone_g00001';
  const { l } = linkTo(h, 'ga.na@gmail.com', '가나다', dev);
  assert.deepStrictEqual([l.step, l.member, l.key], ['wait', '가나다', undefined]);
  assert.deepStrictEqual(h.mails.map(m => m.to), ['b@example.com']);
  assert.ok(/ga\.na@gmail\.com/.test(h.mails[0].body) && /새 계정 연결 요청 · 가나다/.test(h.mails[0].subject));
  assert.strictEqual(h.google('ga.na@gmail.com', { device: dev }).step, 'wait');
  // a second pick replaces the waiting request (one per account)
  const again = linkTo(h, 'ga.na@gmail.com', '사아자', 'phone_g00003', true);
  assert.strictEqual(again.l.step, 'wait');
  assert.deepStrictEqual(h.as('라마바', { action: 'home' }).links.map(x => x.name + ':' + x.email), ['사아자:ga.na@gmail.com']);
  assert.ok(!h.as('가나다', { action: 'home' }).links);                                   // not a manager
  assert.strictEqual(h.as('가나다', { action: 'link.approve', email: 'ga.na@gmail.com' }).code, 'not_manager');
  assert.deepStrictEqual(h.as('라마바', { action: 'link.approve', email: 'ga.na@gmail.com' }).links, []);
  const ok = h.google('ga.na@gmail.com', { device: dev });
  assert.strictEqual(ok.member, '사아자');
  assert.ok(h.call({ action: 'home', device: dev, key: ok.key, member: '사아자' }).ok);
  // reject: the request is gone, the account starts at the password again
  assert.strictEqual(linkTo(h, 'out@gmail.com', '가나다', 'phone_g00004').l.step, 'wait');
  assert.ok(h.as('라마바', { action: 'link.reject', email: 'out@gmail.com' }).ok);
  assert.strictEqual(h.google('out@gmail.com', { device: 'phone_g00004' }).step, 'pin');
  assert.strictEqual(h.as('라마바', { action: 'link.reject', email: 'out@gmail.com' }).code, 'gone');
  const audit = h.books.DBX.getSheetByName('감사로그').data.map(r => r[3]);
  for (const a of ['Google 연결 요청', 'Google 연결 승인', 'Google 연결 거절']) assert.ok(audit.includes(a), a);
});
test('the lab owner account (OWNER_EMAIL) counts as a manager: gets the mail, can approve', () => {
  const h = fresh();                                     // no manager in the settings
  h.ctx.OWNER_EMAIL_ = 'C@example.com';                  // 사아자's address
  linkTo(h, 'ga.na@gmail.com', '가나다', 'phone_g00001');
  assert.deepStrictEqual(h.mails.map(m => m.to), ['c@example.com']);
  assert.strictEqual(h.as('사아자', { action: 'home' }).links.length, 1);
  assert.ok(h.as('사아자', { action: 'link.approve', email: 'ga.na@gmail.com' }).ok);
});
test('old keys (no member in them) ask to sign in again', () => {
  const h = fresh();
  const old = h.run(`(function () { var p = ${JSON.stringify(h.device)} + '.1'; return p + '.' + sign_(p); })()`);
  assert.strictEqual(h.call({ action: 'home', device: h.device, key: old, member: '가나다' }).code, 'need_pin');
});
test('unknown name → need_member', () => {
  assert.strictEqual(fresh().as('외부인', { action: 'home' }).code, 'need_member');
});
test('PIN changed with "keep phones" off (version up) → phones must enter again', () => {
  const h = fresh();
  const cfg = JSON.parse(JSON.stringify(CONFIG)); cfg.webapp.pin = pinRecord('new-pin', 2);
  h.setConfig(cfg);
  assert.strictEqual(h.call({ action: 'home', device: h.device, key: h.key, member: '가나다' }).code, 'need_pin');   // key made before
  assert.strictEqual(h.enter({ pin: PIN, device: h.device, email: 'x@gmail.com' }).code, 'wrong_pin');
  assert.ok(h.enter({ pin: 'new-pin', device: h.device, email: 'x@gmail.com' }).ok);
});
test('PIN changed with "keep phones" on (same version) → phones stay in', () => {
  const h = fresh();
  const cfg = JSON.parse(JSON.stringify(CONFIG)); cfg.webapp.pin = pinRecord('new-pin', 1);
  h.setConfig(cfg);
  assert.ok(h.as('가나다', { action: 'home' }).ok);
});

console.log('출근 태깅');
test('NTAG 424 SDM example (AN12196) decodes', () => {
  const h = load({});
  const r = h.run("sdmVerify_('EF963FF7828658A599F3041510671E88','94EED9EE65337086','00000000000000000000000000000000')");
  assert.deepStrictEqual(JSON.parse(JSON.stringify(r)), { uid: '04DE5F1EACC040', counter: 61 });
  assert.throws(() => h.run("sdmVerify_('EF963FF7828658A599F3041510671E88','94EED9EE65337087','00000000000000000000000000000000')"));
});
test('a tap without the tag is refused unless ALLOW_PLAIN_TAP=1', () => {
  const h = fresh();
  assert.strictEqual(h.as('가나다', { action: 'tap' }).code, 'need_tag');
});
test('tag tap writes HH:MM once; the same tag URL again is refused (counter)', () => {
  const h = fresh({ props: { DB_SHEET_ID: 'DBX', SDM_KEY: '00000000000000000000000000000000' } });
  const tag = { picc: 'EF963FF7828658A599F3041510671E88', cmac: '94EED9EE65337086' };
  const r = h.as('가나다', Object.assign({ action: 'tap' }, tag));
  assert.ok(r.ok && r.result === '기록' && r.time === '08:55', JSON.stringify(r));
  const sh = h.books.ATT.getSheetByName('2026-11');
  assert.strictEqual(sh.data[11][2], '08:55');
  assert.strictEqual(h.as('가나다', Object.assign({ action: 'tap' }, tag)).code, 'replay');
  const tags = h.books.DBX.getSheetByName('태그').data;
  assert.strictEqual(tags[1][0], '04DE5F1EACC040');
  assert.strictEqual(tags[1][1], '61');
});
test('already in / text cell (휴가) are kept; late is flagged', () => {
  const h = fresh({ props: { DB_SHEET_ID: 'DBX', ALLOW_PLAIN_TAP: '1' } });
  h.setNow('2026-11-11T09:20:00+09:00');
  let r = h.as('라마바', { action: 'tap' });
  assert.strictEqual(r.result, '텍스트 있음');
  assert.strictEqual(h.books.ATT.getSheetByName('2026-11').data[11][3], '휴가');
  r = h.as('가나다', { action: 'tap' });
  assert.ok(r.result === '기록' && r.message.includes('지각'));
  h.setNow('2026-11-11T09:40:00+09:00');
  r = h.as('가나다', { action: 'tap' });
  assert.ok(r.result === '이미 출근' && r.message.includes('09:20'));
});
test('a new month makes the tab; a member without a column gets one at the right end', () => {
  const h = fresh({ props: { DB_SHEET_ID: 'DBX', ALLOW_PLAIN_TAP: '1' } });
  h.setNow('2026-12-01T08:30:00+09:00');
  const r = h.as('사아자', { action: 'tap' });
  assert.ok(r.ok && r.result === '기록', JSON.stringify(r));
  const sh = h.books.ATT.getSheetByName('2026-12');
  assert.deepStrictEqual(sh.data[0], ['날짜', '요일', '가나다', '라마바', '사아자']);
  assert.strictEqual(sh.data.length, 32);
  assert.deepStrictEqual(sh.data[1].slice(0, 2), ['2026-12-01', '화']);
  assert.strictEqual(sh.data[1][4], '08:30');
  const audit = h.books.DBX.getSheetByName('감사로그').data.map(r => r[3]);
  assert.ok(audit.includes('월 탭 만들기') && audit.includes('열 추가') && audit.includes('출근'));
});
test('month view: stats, excluded day from the lab calendar', () => {
  const h = fresh({ props: { DB_SHEET_ID: 'DBX', ALLOW_PLAIN_TAP: '1' } });
  h.as('가나다', { action: 'tap' });
  const m = h.as('가나다', { action: 'attendance.month', ym: '2026-11' });
  const d20 = m.days.find(d => d.date === '2026-11-20');
  assert.ok(!d20.work && d20.reason === '랩 워크숍');
  assert.strictEqual(m.days.find(d => d.date === '2026-11-15').kind, 'weekend');
  assert.deepStrictEqual([m.stats['가나다'].workdays, m.stats['가나다'].present], [8, 1]);
});
test('the tagging log keeps every tap with the phone id', () => {
  const h = fresh({ props: { DB_SHEET_ID: 'DBX', ALLOW_PLAIN_TAP: '1' } });
  h.as('가나다', { action: 'tap' });
  h.as('가나다', { action: 'tap' });
  const log = h.books.DBX.getSheetByName('태깅로그').data.slice(1);
  assert.strictEqual(log.length, 2);
  assert.ok(log.every(r => r[2] === h.device));
});

console.log('퇴근 태깅');
function plain() { return fresh({ props: { DB_SHEET_ID: 'DBX', ALLOW_PLAIN_TAP: '1' } }); }
function cell(h, ymd) { return h.books.ATT.getSheetByName(ymd.slice(0, 7)).data[+ymd.slice(8)][2]; }
test('a later tap is the clock-out (switchable); inside the clock-in range it is "already"', () => {
  const h = plain();
  assert.strictEqual(h.as('가나다', { action: 'tap' }).kind, 'in');
  h.setNow('2026-11-11T09:50:00+09:00');
  assert.strictEqual(h.as('가나다', { action: 'tap' }).kind, 'already');
  h.setNow('2026-11-11T19:10:00+09:00');
  let r = h.as('가나다', { action: 'tap' });
  assert.deepStrictEqual([r.kind, r.choices, r.inTime, r.outTime], ['out', ['in', 'out'], '08:55', '19:10']);
  assert.strictEqual(cell(h, '2026-11-11'), '08:55–19:10');
  r = h.as('가나다', { action: 'tap.switch', kind: 'in' });
  assert.strictEqual(r.kind, 'already');
  assert.strictEqual(cell(h, '2026-11-11'), '08:55');
  h.as('가나다', { action: 'tap.switch', kind: 'out' });
  assert.strictEqual(cell(h, '2026-11-11'), '08:55–19:10');
  h.setNow('2026-11-11T21:30:00+09:00');
  h.as('가나다', { action: 'tap' });
  assert.strictEqual(cell(h, '2026-11-11'), '08:55–21:30');
});
test('before 08:30 the tap closes yesterday; at/after 03:00 the next clock-in is not late', () => {
  const h = plain();
  h.as('가나다', { action: 'tap' });
  h.setNow('2026-11-12T03:40:00+09:00');
  let r = h.as('가나다', { action: 'tap' });
  assert.deepStrictEqual([r.kind, r.day, r.lateLeave, r.choices], ['out_y', '2026-11-11', true, ['out_y', 'in']]);
  assert.strictEqual(cell(h, '2026-11-11'), '08:55–03:40');
  h.setNow('2026-11-12T11:20:00+09:00');
  r = h.as('가나다', { action: 'tap' });
  assert.deepStrictEqual([r.kind, r.late, r.choices], ['in', 'excused', []]);
  const home = h.as('가나다', { action: 'home' }).attendance;
  assert.deepStrictEqual([home.mine, home.mineLate, home.mineExcused], ['11:20', false, true]);
  const m = h.as('가나다', { action: 'attendance.month', ym: '2026-11' });
  assert.deepStrictEqual([m.stats['가나다'].late, m.stats['가나다'].excused, m.stats['가나다'].lateLeave], [0, 1, 1]);
});
test('leaving before 03:00 does not excuse; weekend days are left out of the rule', () => {
  let h = plain();
  h.as('가나다', { action: 'tap' });
  h.setNow('2026-11-12T02:30:00+09:00');
  assert.strictEqual(h.as('가나다', { action: 'tap' }).lateLeave, false);
  h.setNow('2026-11-12T11:20:00+09:00');
  assert.strictEqual(h.as('가나다', { action: 'tap' }).late, 'late');
  h = plain();
  h.setNow('2026-11-13T09:00:00+09:00');
  h.as('가나다', { action: 'tap' });
  h.setNow('2026-11-14T04:00:00+09:00');
  assert.strictEqual(h.as('가나다', { action: 'tap' }).lateLeave, false);   // Friday night → Saturday
  h.setNow('2026-11-16T10:30:00+09:00');
  assert.strictEqual(h.as('가나다', { action: 'tap' }).late, 'late');       // Monday is not excused
});
test('08:00–08:30 with yesterday open: clock-in first, can switch to yesterday\'s clock-out', () => {
  const h = plain();
  h.as('가나다', { action: 'tap' });
  h.setNow('2026-11-12T08:10:00+09:00');
  let r = h.as('가나다', { action: 'tap' });
  assert.deepStrictEqual([r.kind, r.choices], ['in', ['out_y', 'in']]);
  assert.strictEqual(cell(h, '2026-11-12'), '08:10');
  r = h.as('가나다', { action: 'tap.switch', kind: 'out_y' });
  assert.strictEqual(r.kind, 'out_y');
  assert.deepStrictEqual([cell(h, '2026-11-12'), cell(h, '2026-11-11')], ['', '08:55–08:10']);
});
test('a double read within a minute writes nothing; switching expires after 10 minutes', () => {
  const h = plain();
  h.as('가나다', { action: 'tap' });
  h.setNow('2026-11-11T19:10:00+09:00');
  h.as('가나다', { action: 'tap' });
  h.setNow('2026-11-11T19:10:30+09:00');
  const r = h.as('가나다', { action: 'tap' });
  assert.ok(r.repeat && r.kind === 'out' && r.outTime === '19:10');
  h.setNow('2026-11-11T19:25:00+09:00');
  assert.strictEqual(h.as('가나다', { action: 'tap.switch', kind: 'in' }).code, 'switch_expired');
});
test('typed cells like "8:55 ~ 19:10" read as clock-in and clock-out', () => {
  const h = plain();
  h.books.ATT.getSheetByName('2026-11').data[10][2] = '8:55 ~ 3:30';
  h.setNow('2026-11-11T12:00:00+09:00');
  assert.strictEqual(h.as('가나다', { action: 'tap' }).late, 'excused');
});

console.log('장비 예약');
const NEW = { action: 'reservation.create', equipmentId: 'eq000001', start: '2026-11-12 13:00', end: '2026-11-12 15:00', purpose: '실험' };
test('create, then overlap / unit / max / past / 점검 중 are refused', () => {
  const h = fresh();
  const r = h.as('가나다', NEW);
  assert.ok(r.ok, JSON.stringify(r));
  const row = h.books.RES.getSheetByName('예약').data[2];
  assert.deepStrictEqual(row.slice(1, 7), ['eq000001', '공초점 현미경', '가나다', '2026-11-12 13:00', '2026-11-12 15:00', '실험']);
  assert.ok(/^[0-9a-f]{8}$/.test(row[0]));
  const bad = [
    [{ start: '2026-11-12 11:30', end: '2026-11-12 13:00' }, '겹쳐요'],
    [{ start: '2026-11-12 16:15', end: '2026-11-12 17:00' }, '30분 단위'],
    [{ start: '2026-11-12 16:00', end: '2026-11-12 21:00' }, '4시간까지'],
    [{ start: '2026-11-10 16:00', end: '2026-11-10 17:00' }, '지난 시각'],
    [{ start: '2026-11-12 17:00', end: '2026-11-12 16:00' }, '늦어야'],
    [{ equipmentId: 'eq000002', start: '2026-11-13 10:00', end: '2026-11-13 11:00' }, '점검 중']
  ];
  bad.forEach(([chg, text]) => {
    const x = h.as('가나다', Object.assign({}, NEW, chg));
    assert.ok(!x.ok && x.error.includes(text), text + ' → ' + JSON.stringify(x));
  });
});
test("someone else's booking: confirm first, then change; audit keeps before/after", () => {
  const h = fresh();
  let r = h.as('가나다', { action: 'reservation.update', id: 'r0000001', end: '2026-11-12 13:00' });
  assert.strictEqual(r.code, 'confirm'); assert.strictEqual(r.owner, '라마바');
  r = h.as('가나다', { action: 'reservation.update', id: 'r0000001', end: '2026-11-12 13:00', confirm: true });
  assert.ok(r.ok, JSON.stringify(r));
  assert.strictEqual(h.books.RES.getSheetByName('예약').data[1][5], '2026-11-12 13:00');
  const a = h.books.DBX.getSheetByName('감사로그').data.pop();
  assert.ok(a[1] === '가나다' && a[3] === '예약 고치기' && a[6].includes('12:00') && a[7].includes('13:00'));
});
test('a booking already started can only move its end', () => {
  const h = fresh();
  h.setNow('2026-11-12T11:00:00+09:00');
  let r = h.as('라마바', { action: 'reservation.update', id: 'r0000001', start: '2026-11-12 10:30' });
  assert.ok(!r.ok && r.error.includes('끝 시각만'));
  r = h.as('라마바', { action: 'reservation.update', id: 'r0000001', end: '2026-11-12 13:00' });
  assert.ok(r.ok, JSON.stringify(r));
});
test('cancel deletes the row and keeps it in the audit log', () => {
  const h = fresh();
  const r = h.as('라마바', { action: 'reservation.cancel', id: 'r0000001' });
  assert.ok(r.ok);
  assert.strictEqual(h.books.RES.getSheetByName('예약').data.length, 1);
  const a = h.books.DBX.getSheetByName('감사로그').data.pop();
  assert.ok(a[3].startsWith('예약 취소') && JSON.parse(a[6])['용도'] === '이미징');
});
test('list marks my bookings; formula-like text is made safe', () => {
  const h = fresh();
  h.as('가나다', Object.assign({}, NEW, { purpose: '=HYPERLINK("x")' }));
  assert.strictEqual(h.books.RES.getSheetByName('예약').data[2][6], '=HYPERLINK("x")');
  const w = h.books.RES.getSheetByName('예약').writes;
  assert.ok(w.some(x => x[2] === '\'=HYPERLINK("x")'), 'written with a leading quote');
  const l = h.as('가나다', { action: 'reservation.list', from: '2026-11-12' });
  assert.deepStrictEqual(l.reservations.map(r => r.mine), [false, true]);
});

console.log('공지 · 주문 · 예산 · 업무 · 일정');
test('notices: pinned first, opening marks read, create / edit / delete', () => {
  const h = fresh();
  let l = h.as('가나다', { action: 'notice.list' });
  assert.deepStrictEqual(l.notices.map(n => n.id), ['n0000001', 'n0000002']);
  assert.ok(!l.notices[0].read);
  const g = h.as('가나다', { action: 'notice.get', id: 'n0000001' });
  assert.deepStrictEqual(g.notice.readers, ['라마바', '가나다']);
  assert.strictEqual(h.books.NOT.getSheetByName('공지사항').data[1][6], '라마바, 가나다');
  const c = h.as('가나다', { action: 'notice.create', title: '새 공지', body: '내용', pinned: true });
  const row = h.books.NOT.getSheetByName('공지사항').data[3];
  assert.deepStrictEqual([row[0], row[2], row[4], row[5], row[6]], [c.id, '새 공지', '가나다', '★', '가나다']);
  assert.strictEqual(h.as('가나다', { action: 'notice.update', id: 'n0000002', title: 'x' }).code, 'confirm');
  assert.ok(h.as('가나다', { action: 'notice.update', id: c.id, title: '고친 공지', body: '내용', pinned: false }).ok);
  assert.ok(h.as('가나다', { action: 'notice.delete', id: c.id }).ok);
  assert.strictEqual(h.books.NOT.getSheetByName('공지사항').data.length, 3);
});
test('notice votes: public names, anonymous keys (same as the desktop app), change until 마감', () => {
  const h = fresh();
  const sheet = () => h.books.NOT.getSheetByName('공지사항');
  const col = name => sheet().data[0].indexOf(name);
  // a poll needs two choices
  assert.strictEqual(h.as('가나다', { action: 'notice.create', title: 't', poll: { options: ['하나'] } }).code, 'rule');
  const c = h.as('가나다', { action: 'notice.create', title: '회식', poll: { options: ['수', '목|금', '수'], multi: true, deadline: '2026-11-12T18:00' } });
  assert.ok(c.ok, JSON.stringify(c));
  const row = () => sheet().data.find(r => r[0] === c.id);
  assert.strictEqual(row()[col('투표')], '공개 · 여러 개 · 마감 2026-11-12 18:00 | 수 | 목/금');
  assert.ok(h.as('가나다', { action: 'notice.vote', id: c.id, choices: [0, 1] }).ok);
  assert.ok(h.as('라마바', { action: 'notice.vote', id: c.id, choices: [1] }).ok);
  assert.strictEqual(row()[col('투표 결과')], '가나다=1,2 | 라마바=2');
  assert.strictEqual(row()[col('투표 참여')], '가나다, 라마바');
  assert.ok(row()[col('열람')].includes('라마바'), 'voting marks it read');
  let g = h.as('사아자', { action: 'notice.get', id: c.id }).notice.poll;
  assert.deepStrictEqual(g.options.map(o => [o.count, o.names, o.mine]), [[1, ['가나다'], false], [2, ['가나다', '라마바'], false]]);
  assert.deepStrictEqual([g.voted, g.total, g.notYet, g.closed], [2, 3, ['사아자'], false]);
  let l = h.as('사아자', { action: 'notice.list' }).notices.find(n => n.id === c.id);
  assert.deepStrictEqual(l.vote, { anonymous: false, voted: 2, closed: false, result: '', waiting: true });
  assert.strictEqual(h.as('사아자', { action: 'home' }).notices.toVote, 1);
  // change, then take back
  h.as('가나다', { action: 'notice.vote', id: c.id, choices: [1] });
  h.as('라마바', { action: 'notice.vote', id: c.id, choices: [] });
  assert.strictEqual(row()[col('투표 결과')], '가나다=2');
  assert.strictEqual(row()[col('투표 참여')], '가나다');
  // after 마감: locked
  h.setNow('2026-11-12T18:00:00+09:00');
  assert.strictEqual(h.as('라마바', { action: 'notice.vote', id: c.id, choices: [0] }).code, 'closed');
  const closed = h.as('라마바', { action: 'notice.get', id: c.id }).notice.poll;
  assert.ok(closed.closed);
  assert.strictEqual(closed.result, '목/금');
  assert.strictEqual(h.as('라마바', { action: 'notice.list' }).notices.find(n => n.id === c.id).vote.result, '목/금');
  // editing once someone voted: kind and existing choices stay
  assert.strictEqual(h.as('가나다', { action: 'notice.update', id: c.id, title: '회식', poll: { options: ['목/금', '수'] } }).code, 'rule');
  assert.strictEqual(h.as('가나다', { action: 'notice.update', id: c.id, title: '회식', poll: null }).code, 'rule');
  assert.ok(h.as('가나다', { action: 'notice.update', id: c.id, title: '회식', poll: { options: ['수', '목/금', '토'], anonymous: true, deadline: '2026-11-13 09:00' } }).ok);
  assert.strictEqual(row()[col('투표')], '공개 · 여러 개 · 마감 2026-11-13 09:00 | 수 | 목/금 | 토');
  assert.strictEqual(row()[col('투표 결과')], '가나다=2');
});
test('notices: 예약 게시 is hidden until its time, 메일 goes to the chosen people once', () => {
  const h = fresh();
  assert.strictEqual(h.as('가나다', { action: 'notice.create', title: 'x', publishAt: '2026-11-10 09:00' }).code, 'rule');
  assert.strictEqual(h.as('가나다', { action: 'notice.create', title: 'x', mailOn: true, mailTo: [] }).code, 'rule');
  const now = h.as('가나다', { action: 'notice.create', title: '지금 공지', body: '본문', mailOn: true, mailTo: ['라마바', '사아자', '없는 사람'] });
  assert.ok(now.ok);
  assert.strictEqual(h.mails.length, 1);
  assert.ok(h.mails[0].to.includes('b@example.com') && h.mails[0].to.includes('c@example.com') && !h.mails[0].to.includes('a@'));
  assert.ok(h.mails[0].subject.includes('지금 공지'));
  const later = h.as('가나다', { action: 'notice.create', title: '예약 공지', publishAt: '2026-11-12T09:00', mailOn: true, mailTo: ['가나다'] });
  assert.ok(later.ok);
  assert.strictEqual(h.mails.length, 1, 'scheduled: no mail yet');
  assert.ok(!h.as('라마바', { action: 'notice.list' }).notices.some(n => n.id === later.id));
  assert.strictEqual(h.as('라마바', { action: 'notice.get', id: later.id }).code, 'gone');
  const people = h.as('라마바', { action: 'notice.list' }).people;
  assert.deepStrictEqual(people.map(p => p.name), ['가나다', '라마바', '사아자']);
  h.setNow('2026-11-12T09:01:00+09:00');
  h.ctx.sendPendingNoticeMails();
  assert.strictEqual(h.mails.length, 2);
  assert.strictEqual(h.mails[1].to, 'a@example.com');
  h.ctx.sendPendingNoticeMails();
  assert.strictEqual(h.mails.length, 2, 'once');
  const l = h.as('라마바', { action: 'notice.list' }).notices.find(n => n.id === later.id);
  assert.ok(l && l.date.startsWith('2026-11-12 09:00'));
  const g = h.as('가나다', { action: 'notice.get', id: later.id }).notice;
  assert.ok(g.mailed);
});
test('anonymous votes: no names on the sheet, the lab key is made once in the settings JSON', () => {
  const h = fresh();
  const sheet = () => h.books.NOT.getSheetByName('공지사항');
  const c = h.as('가나다', { action: 'notice.create', title: '청소', poll: { options: ['배양실', '실험대'], anonymous: true } });
  assert.ok(h.as('가나다', { action: 'notice.vote', id: c.id, choices: [1, 0] }).ok);   // 하나만: the last one
  const key = JSON.parse(h.files.CONFIG.text).notice_vote.key;
  assert.ok(/^[0-9a-f]{32}$/.test(key));
  const row = sheet().data.find(r => r[0] === c.id);
  const ballots = row[sheet().data[0].indexOf('투표 결과')];
  const want = crypto.createHmac('sha256', key).update(c.id + '\n가나다').digest('hex').slice(0, 8);
  assert.strictEqual(ballots, want + '=1');   // the desktop app's ballot_key() makes the same
  assert.ok(!ballots.includes('가나다'));
  h.as('라마바', { action: 'notice.vote', id: c.id, choices: [1] });
  h.as('가나다', { action: 'notice.vote', id: c.id, choices: [1] });   // change from any device
  const p = h.as('가나다', { action: 'notice.get', id: c.id }).notice.poll;
  assert.deepStrictEqual(p.options.map(o => [o.count, o.names.length, o.mine]), [[0, 0, false], [2, 0, true]]);
  assert.strictEqual(JSON.parse(h.files.CONFIG.text).notice_vote.key, key, 'made once');
});
test('orders: owner from category, mail sent and stamped, state flow mails requester', () => {
  const h = fresh();
  const c = h.as('가나다', { action: 'order.create', item: 'Anti-GFP', company: 'Abcam', catalog: 'ab290', qty: '2', category: '항체', note: '실험용' });
  assert.ok(c.ok && c.mailed, JSON.stringify(c));
  const row = h.books.ORD.getSheetByName('주문 요청').data[1];
  assert.deepStrictEqual([row[2], row[3], row[4], row[11], row[12], row[14], row[18]], ['가나다', 'a@example.com', 'Anti-GFP', '라마바', 'b@example.com', '요청', '켬']);
  assert.strictEqual(h.mails[0].to, 'b@example.com');
  const s = h.as('라마바', { action: 'order.status', id: c.id, state: '주문함' });
  assert.ok(s.ok && s.mailed && s.order.ordered === '2026-11-11');
  assert.strictEqual(h.mails[1].to, 'a@example.com');
  const l = h.as('라마바', { action: 'order.list' });
  assert.ok(l.orders[0].mineHandle && !l.orders[0].mineRequest);
  assert.deepStrictEqual(l.categories.map(x => x.name), ['항체']);
  const n = h.as('사아자', { action: 'order.create', item: '튜브' });
  assert.strictEqual(h.books.ORD.getSheetByName('주문 요청').data[2][11], '사아자');   // orders.contact
  assert.ok(h.as('가나다', { action: 'order.status', id: n.id, state: '취소' }).ok);
  assert.strictEqual(h.books.ORD.getSheetByName('주문 요청').data.length, 3);           // the row stays
});
test('budget: my lab fee and payment, everyone in the round, balance', () => {
  const h = fresh();
  const m = h.as('가나다', { action: 'budget.mine' });
  assert.deepStrictEqual([m.round.label, m.mine.total, m.mine.paid, m.mine.state], ['2026.10', 19360, 19360, '납부 완료']);
  const lab = h.as('라마바', { action: 'budget.lab' });
  assert.strictEqual(lab.balance, 106430);
  assert.deepStrictEqual(lab.round.lines.map(l => l.state), ['납부 완료', '미납']);
  assert.strictEqual(lab.mine.left, 24360);
});
test('work: this turn / next turn, my next tasks', () => {
  const h = fresh();
  const w = h.as('가나다', { action: 'work.board' });
  assert.strictEqual(w.projects[0].current.id, 't0000002');
  assert.strictEqual(w.projects[0].next.id, 't0000003');
  assert.ok(w.projects[0].mineNow);
  assert.deepStrictEqual(w.mine.map(t => t.id), ['t0000002']);
});
test('work: onboarding steps from the 온보딩 tab, hidden by 온보딩 보이기, counted on my duties', () => {
  const withGuides = hide => {
    const b = books();
    b.WRK['프로젝트'][0].push('온보딩 보이기');
    b.WRK['프로젝트'][1].push(hide ? '끔' : '');
    b.WRK['프로젝트'].push(['p0000002', '냉장고', '담당', '라마바', '', '', '', '', '', '', '']);
    b.WRK['온보딩'] = [['업무 ID', '순서', '제목', '내용', '체크박스'],
      ['p0000001', '2', '벤치 소독', '70% 에탄올로 닦아요.', '벤치 닦았어요\n피펫 거치대 닦았어요\n\n1분 말렸어요'],
      ['p0000001', '1', '장갑 끼기', '', '장갑 꼈어요'],
      ['p0000001', '3', '', '제목 없는 단계는 빠져요', ''],
      ['p0000002', '1', '라벨 확인', '이름 없는 시약을 골라요.', '']];
    return fresh({ books: b });
  };
  let w = withGuides(false).as('가나다', { action: 'work.board' });
  assert.deepStrictEqual(w.onboardings.map(x => x.id + ':' + x.kind + ':' + x.mine), ['p0000001:rotation:true', 'p0000002:owner:false']);
  const g = w.onboardings[0];
  assert.deepStrictEqual(g.steps.map(s => s.title), ['장갑 끼기', '벤치 소독']);
  assert.deepStrictEqual(g.steps[1].checks, ['벤치 닦았어요', '피펫 거치대 닦았어요', '1분 말렸어요']);
  assert.ok(w.duties.length && w.duties.every(t => t.onboarding === 2));
  w = withGuides(true).as('가나다', { action: 'work.board' });   // 2026-12-10: always shown, '끔' is ignored
  assert.deepStrictEqual(w.onboardings.map(x => x.id), ['p0000001', 'p0000002']);
  assert.ok(w.duties.every(t => t.onboarding === 2));
  assert.deepStrictEqual(fresh().as('가나다', { action: 'work.board' }).onboardings, []);   // no tab at all
});
test('schedule: calendar + bookings + work, mine flags', () => {
  const h = fresh();
  const s = h.as('가나다', { action: 'schedule.range', from: '2026-11-12', to: '2026-11-13' });
  assert.deepStrictEqual(s.items.map(i => i.kind + ':' + i.mine), ['reservation:false', 'event:true', 'work:true']);
});
test('home answers in one call', () => {
  const h = fresh({ props: { DB_SHEET_ID: 'DBX', ALLOW_PLAIN_TAP: '1' } });
  h.as('가나다', { action: 'tap' });
  const r = h.as('가나다', { action: 'home' });
  assert.ok(r.ok);
  assert.deepStrictEqual([r.attendance.mine, r.attendance.present, r.attendance.total, r.notices.unread], ['08:55', 1, 2, 2]);
  ['attendance', 'duties', 'requests', 'schedule', 'notices', 'orders'].forEach(k => assert.ok(!r[k].error, k + ': ' + JSON.stringify(r[k])));
});
test('home 요약: this week\'s duties (no past turns), requests to me, my schedule', () => {
  const h = fresh();
  h.books.WRK.getSheetByName('업무').data.push(
    ['t0000004', 'p0000001', '청소 당번', '2026-11-02', '가나다', '정리', '', ''],     // last week, not done → not shown any more
    ['t0000005', 'p0000001', '청소 당번', '2026-11-17', '가나다', '청소', '', ''],     // next week → not shown
    ['t0000006', 'p0000001', '청소 당번', '2026-11-10', '가나다', '청소', 'O', '']);   // done this week → shown checked
  const o = h.as('사아자', { action: 'order.create', item: 'Anti-GFP', category: '항체' });   // 항체 → 라마바 in charge
  assert.ok(o.ok, JSON.stringify(o));
  const r = h.as('가나다', { action: 'home' });
  assert.deepStrictEqual(r.week, { from: '2026-11-09', to: '2026-11-15' });
  assert.deepStrictEqual(r.duties.map(t => t.id + ':' + t.overdue + ':' + t.done), ['t0000006:false:true', 't0000002:false:false']);
  assert.deepStrictEqual(r.requests, []);
  assert.deepStrictEqual(r.schedule.map(i => i.kind + ':' + i.title), ['event:가나다 미팅']);
  const m = h.as('라마바', { action: 'home' });
  assert.deepStrictEqual(m.requests.map(x => x.item + ':' + x.requester + ':' + x.state), ['Anti-GFP:사아자:요청']);
  assert.deepStrictEqual(m.schedule.map(i => i.kind + ':' + i.title), ['reservation:공초점 현미경']);
  assert.deepStrictEqual(m.duties, []);
});
test('당번: each person checks their part (day kept), undo, the turn is done when all checked', () => {
  const h = fresh();
  const sh = h.books.WRK.getSheetByName('업무');
  sh.data.push(['t0000007', 'p0000001', '청소 당번', '2026-11-09', '가나다, 라마바', '청소', '', '']);
  let r = h.as('가나다', { action: 'work.check', id: 't0000007' });
  assert.ok(r.ok && !r.done && r.day === '2026-11-11', JSON.stringify(r));
  let d = h.as('가나다', { action: 'home' }).duties.filter(t => t.id === 't0000007')[0];
  assert.deepStrictEqual([d.done, d.doneDay, d.from, d.to], [true, '2026-11-11', '2026-11-09', '2026-11-15']);
  assert.ok(!h.as('라마바', { action: 'home' }).duties.filter(t => t.id === 't0000007')[0].done);
  r = h.as('라마바', { action: 'work.check', id: 't0000007' });
  assert.ok(r.done);
  const row = sh.data.filter(x => x[0] === 't0000007')[0];
  const head = sh.data[0];
  assert.strictEqual(row[head.indexOf('완료한 사람')], '가나다 2026-11-11, 라마바 2026-11-11');
  assert.strictEqual(row[head.indexOf('완료')], '완료');
  r = h.as('가나다', { action: 'work.check', id: 't0000007', on: false });
  assert.ok(r.ok && !r.done);
  assert.strictEqual(h.as('사아자', { action: 'work.check', id: 't0000007' }).code, 'rule');   // not my turn
});
test('당번 필요할 때: 완료 hands to the next box today, only the next person can 이어받기', () => {
  const h = fresh();
  h.books.WRK.getSheetByName('프로젝트').data.push(['p0000009', '액체질소', '당번제', '가나다, 라마바, 사아자', '필요할 때', '', '', '', '', '1']);
  h.books.WRK.getSheetByName('업무').data.push(['t0000090', 'p0000009', '액체질소', '2026-11-10', '가나다', '액체질소', '', '']);
  let mine = h.as('가나다', { action: 'work.board' }).duties.filter(t => t.projectId === 'p0000009')[0];
  assert.deepStrictEqual([mine.state, mine.since, mine.days], ['mine', '2026-11-10', 2]);
  let nx = h.as('라마바', { action: 'home' }).duties.filter(t => t.projectId === 'p0000009')[0];
  assert.deepStrictEqual([nx.state, nx.canTakeOver, nx.holder], ['next', true, ['가나다']]);
  assert.strictEqual(h.as('사아자', { action: 'work.takeover', projectId: 'p0000009' }).code, 'rule');   // not next
  const t = h.as('라마바', { action: 'work.takeover', projectId: 'p0000009' });
  assert.ok(t.ok, JSON.stringify(t));
  mine = h.as('라마바', { action: 'work.board' }).duties.filter(x => x.projectId === 'p0000009')[0];
  assert.deepStrictEqual([mine.state, mine.since], ['mine', '2026-11-11']);
  const sh = h.books.WRK.getSheetByName('업무'), head = sh.data[0];
  assert.strictEqual(sh.data.filter(x => x[0] === 't0000090')[0][head.indexOf('넘김')], '라마바');
  // 라마바 finishes: 사아자 holds it from today
  const c = h.as('라마바', { action: 'work.check', id: mine.id });
  assert.ok(c.done && c.next === '사아자', JSON.stringify(c));
  assert.strictEqual(h.as('사아자', { action: 'home' }).duties.filter(x => x.projectId === 'p0000009')[0].state, 'mine');
});
test('당번 2주마다: a turn covers its own week only, the week between stays empty', () => {
  const h = fresh();
  h.books.WRK.getSheetByName('프로젝트').data.push(['p0000008', '배양기 소독', '당번제', '가나다, 라마바', '격주', '', '', '', '', '1']);
  h.books.WRK.getSheetByName('업무').data.push(['t0000080', 'p0000008', '배양기 소독', '2026-11-02', '가나다', '배양기 소독', '', '']);
  h.books.WRK.getSheetByName('업무').data.push(['t0000081', 'p0000008', '배양기 소독', '2026-11-16', '라마바', '배양기 소독', '', '']);
  // today 2026-11-11: 가나다's turn (11/2–11/8) covers only its own week, so it is over and not listed
  assert.strictEqual(h.as('가나다', { action: 'home' }).duties.filter(t => t.projectId === 'p0000008').length, 0);
  assert.strictEqual(h.as('라마바', { action: 'home' }).duties.filter(t => t.projectId === 'p0000008').length, 0);
});
test('work: 담당 (owner) duties are listed apart and never on the schedule', () => {
  const h = fresh();
  h.books.WRK.getSheetByName('프로젝트').data.push(['p0000002', '액체질소 관리', '담당', '라마바', '', '', '', '', '금요일 충전', '']);
  const w = h.as('가나다', { action: 'work.board' });
  assert.deepStrictEqual(w.projects.map(p => p.id), ['p0000001']);
  assert.deepStrictEqual(w.owners, [{ id: 'p0000002', name: '액체질소 관리', people: ['라마바'], memo: '금요일 충전', mine: false }]);
  assert.ok(h.as('라마바', { action: 'work.board' }).owners[0].mine);
});
test('업무 요청: memo to the 업무 people, mailed at once, 확인, shows in 요약', () => {
  const h = fresh();
  h.books.WRK.getSheetByName('프로젝트').data.push(['p0000002', '액체질소 관리', '담당', '라마바', '', '', '', '', '', '']);
  const l = h.as('가나다', { action: 'request.list' });
  assert.deepStrictEqual(l.works.map(w => w.name + ':' + w.people.join('/') + ':' + w.mine), ['청소 당번:가나다:true', '액체질소 관리:라마바:false']);
  assert.strictEqual(h.as('가나다', { action: 'request.create', workId: 'p0000002', memo: '  ' }).code, 'rule');
  const c = h.as('가나다', { action: 'request.create', workId: 'p0000002', memo: '내일 문 열어 주세요' });
  assert.ok(c.ok && c.mailed, JSON.stringify(c));
  assert.deepStrictEqual(c.to, ['라마바']);
  assert.strictEqual(h.mails[0].to, 'b@example.com');
  assert.ok(h.mails[0].body.includes('내일 문 열어 주세요'));
  const row = h.books.WRK.getSheetByName('요청').data;
  assert.deepStrictEqual(row[0].slice(0, 8), ['ID', '날짜', '업무 ID', '업무', '보낸 사람', '받는 사람', '내용', '상태']);
  const home = h.as('라마바', { action: 'home' });
  assert.deepStrictEqual(home.asks.map(x => x.memo + ':' + x.from), ['내일 문 열어 주세요:가나다']);
  const r = h.as('라마바', { action: 'request.list' });
  assert.ok(r.toMe[0].toMe && !r.toMe[0].acked);
  assert.ok(h.as('라마바', { action: 'request.ack', id: c.id }).ok);
  assert.deepStrictEqual(h.as('라마바', { action: 'home' }).asks, []);
  const mine = h.as('가나다', { action: 'request.list' }).fromMe[0];
  assert.deepStrictEqual([mine.acked, mine.ackBy, mine.fromMe], [true, '라마바', true]);
  // a request on a rotation goes to this turn's people
  const c2 = h.as('라마바', { action: 'request.create', workId: 'p0000001', memo: '청소 도구 채워 주세요' });
  assert.deepStrictEqual(c2.to, ['가나다']);
});
test('업무 요청 rows the desktop app adds are mailed by the 5-minute trigger, once', () => {
  const h = fresh();
  h.as('가나다', { action: 'request.create', workId: 'p0000001', memo: '웹에서' });
  const sh = h.books.WRK.getSheetByName('요청');
  sh.data.push(['q0000009', '2026-11-11 08:50', 'p0000001', '청소 당번', '라마바', '가나다', '데스크톱에서', '보냄', '', '', ''],
               ['q0000008', '2026-11-01 08:50', 'p0000001', '청소 당번', '라마바', '가나다', '오래된 것', '보냄', '', '', '']);
  const before = h.mails.length;
  assert.strictEqual(h.run('sendPendingRequestMails()'), 1);
  assert.strictEqual(h.mails.length, before + 1);
  assert.ok(h.mails[before].body.includes('데스크톱에서'));
  assert.ok(sh.data[2][10], 'stamped');
  assert.strictEqual(h.run('sendPendingRequestMails()'), 0);
});
test('batch answers several reads in one call, refuses writes', () => {
  const h = fresh();
  const r = h.as('가나다', { action: 'batch', calls: [
    { action: 'home' }, { action: 'work.board' }, { action: 'notice.list' },
    { action: 'reservation.list', data: { from: '2026-11-11', to: '2026-11-11' } },
    { action: 'reservation.create', data: { equipmentId: 'x' } }, { action: 'notice.get', data: { id: 'n1' } }] });
  assert.ok(r.ok, JSON.stringify(r));
  assert.strictEqual(r.results.length, 6);
  assert.deepStrictEqual(r.results.slice(0, 4).map(x => x.ok), [true, true, true, true]);
  assert.strictEqual(r.results[0].member, '가나다');
  assert.ok(Array.isArray(r.results[3].reservations));
  assert.deepStrictEqual([r.results[4].code, r.results[5].code], ['bad_request', 'bad_request']);
  // same answers as the single calls
  assert.deepStrictEqual(r.results[1], h.as('가나다', { action: 'work.board' }));
});
test('an empty web app DB gets its tabs when first needed', () => {
  const h = load({ books: { DBX: {} }, config: CONFIG, props: { DB_SHEET_ID: 'DBX' } });
  const g = h.google('b@example.com', { device: 'phone_g00001' });
  assert.strictEqual(g.step, 'pin');
  const p = h.call({ action: 'google.pin', device: 'phone_g00001', ticket: g.ticket, pin: PIN });
  assert.ok(h.call({ action: 'google.link', device: 'phone_g00001', ticket: p.ticket, member: '라마바' }).ok);
  const tabs = h.books.DBX.getSheets().map(s => s.getName());
  for (const t of ['구성원·기기', '감사로그', 'Google 계정']) assert.ok(tabs.includes(t), t);
  assert.ok(h.props.ENTRY_SECRET.length > 40);
});

test('a read right after a write sees the write (cache is dropped)', () => {
  const h = fresh();
  assert.strictEqual(h.as('가나다', { action: 'notice.list' }).notices.length, 2);
  const c = h.as('가나다', { action: 'notice.create', title: '바로 보여야 함' });
  assert.strictEqual(h.as('가나다', { action: 'notice.list' }).notices.length, 3);
  assert.ok(h.as('가나다', { action: 'notice.get', id: c.id }).ok);
});


console.log('데일리 브리핑 · 위젯');
function managerConfig() {
  const c = JSON.parse(JSON.stringify(CONFIG));
  c.members[1].manager = true;   // 라마바
  return c;
}
test('07:00 build writes one row per member; home then reads the row (and today\'s attendance live)', () => {
  const h = fresh({ props: { DB_SHEET_ID: 'DBX', ALLOW_PLAIN_TAP: '1' }, now: '2026-11-11T07:00:00+09:00' });
  assert.strictEqual(h.run('buildBriefings()'), 3);
  const rows = h.books.DBX.getSheetByName('데일리 브리핑').data;
  assert.deepStrictEqual(rows[0], ['이름', '역할', '만든 시각', '오늘 일정', '당번', '받은 요청', '안 읽은 공지', '앱용 데이터']);
  assert.deepStrictEqual(rows.slice(1).map(r => r[0] + ':' + r[2]), ['가나다:2026-11-11 07:00', '라마바:2026-11-11 07:00', '사아자:2026-11-11 07:00']);
  assert.ok(JSON.parse(rows[1][7]).duties);
  h.setNow('2026-11-11T08:55:00+09:00');
  const t = h.as('가나다', { action: 'tap' });
  assert.strictEqual(t.kind, 'in');
  assert.strictEqual(t.briefing.source.kind, 'brief');
  assert.strictEqual(t.briefing.attendance.mine, '08:55');       // the tap just now is in, live
  const r = h.as('가나다', { action: 'home' });
  assert.deepStrictEqual([r.source.kind, r.source.made], ['brief', '2026-11-11 07:00']);
  assert.strictEqual(h.as('가나다', { action: 'home', live: true }).source.kind, 'live');
});
test('no row for today (trigger not run, or yesterday\'s) → home works it out live', () => {
  const h = fresh({ now: '2026-11-10T07:00:00+09:00' });
  h.run('buildBriefings()');
  h.setNow('2026-11-11T09:00:00+09:00');
  assert.strictEqual(h.as('가나다', { action: 'home' }).source.kind, 'live');
  const none = fresh();
  delete none.props.DB_SHEET_ID;                                  // server not set up: still answers
  assert.strictEqual(none.as('가나다', { action: 'home' }).source.kind, 'live');
});
test('my own change after the build: my 요약 goes live, the others keep the row', () => {
  const h = fresh({ now: '2026-11-11T07:00:00+09:00' });
  h.run('buildBriefings()');
  h.setNow('2026-11-11T10:00:00+09:00');
  assert.ok(h.as('사아자', { action: 'order.create', item: 'Anti-GFP', category: '항체' }).ok);
  assert.strictEqual(h.as('사아자', { action: 'home' }).source.kind, 'live');
  const lama = h.as('라마바', { action: 'home' });
  assert.strictEqual(lama.source.kind, 'brief');
  assert.deepStrictEqual(lama.requests, []);                    // not yet: next check
});
test('2-hour check: builds again only when a data file or the calendar changed', () => {
  const mt = { WRK: 1000, NOT: 1000, ORD: 1000, RES: 1000, BUD: 1000, CONFIG: 1000 };
  const h = fresh({ now: '2026-11-11T07:00:00+09:00', mtimes: mt });
  h.run('buildBriefings()');
  h.setNow('2026-11-11T09:10:00+09:00');
  assert.strictEqual(h.run('checkBriefings()'), 'same');
  assert.strictEqual(h.books.DBX.getSheetByName('데일리 브리핑').data[1][2], '2026-11-11 07:00');
  mt.NOT = 2000;
  assert.strictEqual(h.run('checkBriefings()'), 'built');
  assert.strictEqual(h.books.DBX.getSheetByName('데일리 브리핑').data[1][2], '2026-11-11 09:10');
  assert.strictEqual(h.run('checkBriefings()'), 'same');
  h.setNow('2026-11-11T23:10:00+09:00');
  mt.WRK = 3000;
  assert.strictEqual(h.run('checkBriefings()'), 'skip');
});
test('manager: lab schedule, budget, open orders, unfinished duties + live lab attendance', () => {
  const h = fresh({ config: managerConfig(), props: { DB_SHEET_ID: 'DBX', ALLOW_PLAIN_TAP: '1' }, now: '2026-11-12T07:00:00+09:00' });
  h.books.WRK.getSheetByName('업무').data.push(['t0000009', 'p0000001', '청소 당번', '2026-11-05', '가나다', '정리', '', '']);
  h.run('buildBriefings()');
  assert.strictEqual(h.books.DBX.getSheetByName('데일리 브리핑').data[2][1], '매니저');
  h.setNow('2026-11-12T08:40:00+09:00');
  const t = h.as('라마바', { action: 'tap' });
  const lab = t.briefing.lab;
  assert.ok(t.briefing.manager);
  assert.deepStrictEqual(lab.schedule.events.map(e => e.title), ['가나다 미팅']);
  assert.deepStrictEqual([lab.schedule.reservations.count, lab.schedule.reservations.from, lab.schedule.reservations.to], [1, '10:00', '12:00']);
  assert.strictEqual(lab.budget.balance, 106430);
  assert.deepStrictEqual(lab.budget.spent, { day: '2026-10-20', desc: '간식', amount: 12930 });
  assert.deepStrictEqual([lab.budget.round.label, lab.budget.round.paid, lab.budget.round.total, lab.budget.round.unpaid], ['2026.10', 1, 2, ['라마바']]);
  assert.deepStrictEqual(lab.overdue.map(x => x.id), ['t0000009']);
  assert.deepStrictEqual([lab.attendance.present, lab.attendance.total, lab.attendance.none], [1, 2, ['가나다']]);
  assert.ok(!h.as('가나다', { action: 'home' }).lab);           // not a manager
});
test('widget: today only, short fields', () => {
  const h = fresh({ props: { DB_SHEET_ID: 'DBX', ALLOW_PLAIN_TAP: '1' }, now: '2026-11-12T07:00:00+09:00' });
  h.run('buildBriefings()');
  h.setNow('2026-11-12T09:20:00+09:00');
  h.as('가나다', { action: 'tap' });
  const w = h.as('가나다', { action: 'widget' });
  assert.deepStrictEqual([w.mine, w.late, w.date, w.dow], ['09:20', 'late', '2026-11-12', '목']);
  assert.deepStrictEqual(w.items, [{ time: '14:00', title: '가나다 미팅', kind: 'event' }]);
  const r = h.as('라마바', { action: 'widget' });
  assert.deepStrictEqual([r.mine, r.late, r.items.map(i => i.title)], ['', '', ['공초점 현미경']]);
});

test('widget: things to do first (orders · requests · events · reservations · notices)', () => {
  const h = fresh({ props: { DB_SHEET_ID: 'DBX', ALLOW_PLAIN_TAP: '1' }, now: '2026-11-12T09:00:00+09:00' });
  h.books.WRK.getSheetByName('프로젝트').data.push(['p0000002', '액체질소 관리', '담당', '라마바', '', '', '', '', '', '']);
  assert.ok(h.as('사아자', { action: 'order.create', item: 'Anti-GFP', category: '항체' }).ok);
  assert.ok(h.as('가나다', { action: 'request.create', workId: 'p0000002', memo: '내일 문 열어 주세요' }).ok);
  const w = h.as('라마바', { action: 'widget' });
  assert.deepStrictEqual(w.counts, { orders: 1, asks: 1, events: 0, reservations: 1, notices: 1 });
  assert.deepStrictEqual(w.orders, [{ item: 'Anti-GFP', who: '사아자', state: '요청' }]);
  assert.deepStrictEqual(w.requests.map(r => r.memo + ':' + r.from), ['내일 문 열어 주세요:가나다']);
  assert.deepStrictEqual(w.reservations, [{ time: '10:00', end: '12:00', title: '공초점 현미경', now: false }]);
  assert.deepStrictEqual(w.notices.map(n => n.title + ':' + n.author), ['세미나:사아자']);
  h.setNow('2026-11-12T10:30:00+09:00');
  assert.ok(h.as('라마바', { action: 'widget' }).reservations[0].now);       // going on now
  const g = h.as('가나다', { action: 'widget' });
  assert.deepStrictEqual([g.counts.orders, g.counts.asks, g.events.map(e => e.time + ' ' + e.title)], [0, 0, ['14:00 가나다 미팅']]);
  assert.strictEqual(typeof g.asks, 'number');                                // old widget field kept
});

test('스프린트: my goals in open, started sprints; check / undo; closed and others rejected', () => {
  const h = fresh();
  h.books.WRK.getSheetByName('프로젝트').data.push(['p0000003', '세포주 구축', '마일스톤', '가나다, 라마바', '2주', '2026-10-27', '', '', '', '']);
  const sp = h.books.WRK.insertSheet('스프린트');
  sp.data.push(['ID', '프로젝트 ID', '번호', '이름', '시작일', '마감일', '목표', '닫힘', '닫은 시각'],
    ['s0000001', 'p0000003', '1', '설계', '2026-10-27', '2026-11-09', 'gRNA', '닫힘', '2026-11-09 18:00'],
    ['s0000002', 'p0000003', '2', '형질주입', '2026-11-10', '2026-11-23', '선별까지', '', ''],
    ['s0000003', 'p0000003', '3', '클론', '2026-11-24', '2026-12-07', '', '', '']);
  const wk = h.books.WRK.getSheetByName('업무');
  wk.data[0].push('완료한 사람', '넘김', '스프린트 ID');
  wk.data.push(['t0000011', 'p0000003', '세포주 구축', '', '가나다', 'gRNA 설계', '완료', '', '', '', 's0000001'],
    ['t0000012', 'p0000003', '세포주 구축', '', '가나다', '형질주입', '', '', '', '', 's0000002'],
    ['t0000013', 'p0000003', '세포주 구축', '', '라마바', '선별', '완료', '', '', '', 's0000002'],
    ['t0000014', 'p0000003', '세포주 구축', '', '', '사진 정리', '', '', '', '', 's0000002'],
    ['t0000015', 'p0000003', '세포주 구축', '', '가나다', '클론 키우기', '', '', '', '', 's0000003']);
  let w = h.as('가나다', { action: 'work.board' });
  assert.deepStrictEqual(w.sprints.map(s => [s.id, s.total, s.done, s.daysLeft, s.goals.map(g => g.id).join()]),
    [['s0000002', 3, 1, 12, 't0000012']]);                                    // closed and not-yet-started left out
  assert.strictEqual(w.projects.filter(p => p.id === 'p0000003')[0].steps.length, 0);   // goals are not old steps
  let r = h.as('가나다', { action: 'work.goal', id: 't0000012' });
  assert.ok(r.ok && r.on, JSON.stringify(r));
  w = h.as('가나다', { action: 'work.board' });
  assert.deepStrictEqual([w.sprints[0].done, w.sprints[0].goals[0].done], [2, true]);
  assert.ok(h.as('가나다', { action: 'work.goal', id: 't0000012', on: false }).ok);
  assert.strictEqual(h.as('가나다', { action: 'work.board' }).sprints[0].done, 1);
  assert.strictEqual(h.as('가나다', { action: 'work.goal', id: 't0000013' }).code, 'rule');   // not mine
  assert.strictEqual(h.as('가나다', { action: 'work.goal', id: 't0000011', on: false }).code, 'rule');   // closed sprint
  assert.strictEqual(h.as('가나다', { action: 'work.goal', id: 't0000002' }).code, 'gone');   // a 당번 turn, not a goal
  h.setNow('2026-11-25T09:00:00+09:00');
  w = h.as('가나다', { action: 'work.board' });
  assert.deepStrictEqual(w.sprints.map(s => s.id + ':' + s.overdue), ['s0000002:true', 's0000003:false']);   // overdue first
});
test('orders in three groups: 진행 중 · 내 요청 · 들어온 요청 (+ 입고 kept 7 days)', () => {
  const h = fresh({ props: { DB_SHEET_ID: 'DBX', ALLOW_PLAIN_TAP: '1' }, now: '2026-11-12T09:00:00+09:00' });
  const id = h.as('사아자', { action: 'order.create', item: 'Anti-GFP', category: '항체' }).id;
  const lane = (who) => h.as(who, { action: 'order.list' }).orders.filter(o => o.id === id)[0].lane;
  assert.deepStrictEqual([lane('라마바'), lane('사아자'), lane('가나다')], ['incoming', 'mine', '']);
  let w = h.as('라마바', { action: 'widget' });
  assert.deepStrictEqual(w.orders3.counts, { doing: 0, mine: 0, incoming: 1 });
  assert.deepStrictEqual(w.orders3.incoming.map(o => o.item + ':' + o.who), ['Anti-GFP:사아자']);
  assert.ok(h.as('라마바', { action: 'order.status', id, state: '주문함' }).ok);
  assert.deepStrictEqual([lane('라마바'), lane('사아자')], ['doing', 'mine']);
  assert.deepStrictEqual(h.as('사아자', { action: 'widget' }).orders3.counts, { doing: 0, mine: 1, incoming: 0 });
  assert.ok(h.as('라마바', { action: 'order.status', id, state: '입고됨' }).ok);
  assert.deepStrictEqual([lane('라마바'), lane('사아자')], ['doing', 'mine']);   // arrived: kept, shown faded
  const home = h.as('라마바', { action: 'home', live: true });
  assert.deepStrictEqual([home.orders3.doing.length, home.orders3.arrived.doing], [0, 1]);
  h.setNow('2026-11-20T09:00:00+09:00');
  assert.deepStrictEqual([lane('라마바'), lane('사아자')], ['', '']);           // gone after 7 days
});


console.log('7묶음 (2026-12-10)');
function guideBooks() {
  const b = books();
  b.WRK['온보딩'] = [['업무 ID', '순서', '제목', '내용', '체크박스'],
    ['p0000001', '1', '장갑 끼기', '', '장갑 꼈어요'],
    ['p0000001', '2', '벤치 소독', '', '벤치 닦았어요\n피펫 거치대 닦았어요'],
    ['p0000001', '3', '마무리', '읽기만 하는 단계', '']];
  return b;
}
test('온보딩 함께 체크: anyone, any order; only the checker unchecks; the last box ends the round', () => {
  const h = fresh({ books: guideBooks() });
  let g = h.as('가나다', { action: 'work.board' }).onboardings[0];
  assert.deepStrictEqual([g.round, g.total, g.filled, g.last], [1, 4, 0, null]);   // the step with no box has one
  let r = h.as('라마바', { action: 'work.guideCheck', projectId: 'p0000001', step: 3, box: 1 });   // a later step first
  assert.ok(r.ok && r.filled === 1 && !r.complete, JSON.stringify(r));
  r = h.as('사아자', { action: 'work.guideCheck', projectId: 'p0000001', step: 3, box: 1 });       // already checked: no new row
  assert.strictEqual(r.already, '라마바');
  assert.strictEqual(h.as('가나다', { action: 'work.guideCheck', projectId: 'p0000001', step: 3, box: 1, on: false }).code, 'rule');
  assert.ok(h.as('가나다', { action: 'work.guideCheck', projectId: 'p0000001', step: 1, box: 1 }).ok);
  assert.ok(h.as('가나다', { action: 'work.guideCheck', projectId: 'p0000001', step: 2, box: 2 }).ok);
  g = h.as('사아자', { action: 'work.guide', projectId: 'p0000001' });
  assert.deepStrictEqual(g.checks.map(c => c.step + '-' + c.box + ':' + c.who), ['1-1:가나다', '2-2:가나다', '3-1:라마바']);
  assert.ok(h.as('가나다', { action: 'work.guideCheck', projectId: 'p0000001', step: 2, box: 2, on: false }).filled === 2);   // my own: OK
  assert.ok(h.as('가나다', { action: 'work.guideCheck', projectId: 'p0000001', step: 2, box: 2 }).ok);
  r = h.as('사아자', { action: 'work.guideCheck', projectId: 'p0000001', step: 2, box: 1 });
  assert.ok(r.complete && r.round === 2 && r.filled === 0 && r.last.round === 1, JSON.stringify(r));
  assert.strictEqual(h.as('가나다', { action: 'work.guideCheck', projectId: 'p0000001', step: 9, box: 1 }).code, 'gone');
  const sh = h.books.WRK.getSheetByName('온보딩 체크');
  assert.deepStrictEqual(sh.data[0], ['ID', '업무 ID', '회차', '단계', '칸', '누가', '언제']);
});
test('당번 겹침: 연차·출장 over my whole 주 turn → clash until force; 출장 is written as the word', () => {
  const h = fresh({ props: { DB_SHEET_ID: 'DBX', ALLOW_PLAIN_TAP: '1' } });
  h.setNow('2026-11-12T08:55:00+09:00');
  const cell = (d, c) => h.books.ATT.getSheetByName('2026-11').data[d][c];
  // 가나다's 주 turn 11/13 covers 11/13–19; work days 13, 16, 17, 18, 19
  assert.strictEqual(h.as('가나다', { action: 'leave.create', from: '2026-11-16', to: '2026-11-17', kind: 'full' }).clash, undefined);
  let r = h.as('가나다', { action: 'leave.create', from: '2026-11-13', to: '2026-11-19', kind: 'trip' });
  assert.deepStrictEqual(r.clash.map(c => c.id), ['t0000002'], JSON.stringify(r));
  assert.strictEqual(cell(13, 2), '');                                     // nothing written yet
  r = h.as('가나다', { action: 'leave.create', from: '2026-11-13', to: '2026-11-13', kind: 'trip', force: true });
  assert.ok(r.ok && r.title === '가나다 출장', JSON.stringify(r));
  assert.strictEqual(cell(13, 2), '출장');
});
test('휴가 넣기: written in my 출퇴근 cell (연차 on work days, 반차 keeps the clock-in); overlap refused; only mine removed', () => {
  const h = fresh({ props: { DB_SHEET_ID: 'DBX', ALLOW_PLAIN_TAP: '1' } });
  h.setNow('2026-11-13T08:55:00+09:00');
  const cell = (d, c) => h.books.ATT.getSheetByName('2026-11').data[d][c];
  let r = h.as('가나다', { action: 'leave.create', from: '2026-11-16', to: '2026-11-17', kind: 'full' });
  assert.ok(r.ok, JSON.stringify(r));
  assert.deepStrictEqual([cell(16, 2), cell(17, 2)], ['연차', '연차']);
  assert.strictEqual(h.as('가나다', { action: 'leave.create', from: '2026-11-17', kind: 'am' }).code, 'rule');   // overlaps
  h.as('가나다', { action: 'tap' });                                       // 08:55 clock-in today
  r = h.as('가나다', { action: 'leave.create', from: '2026-11-13', kind: 'pm' });
  assert.ok(r.ok && r.to === '2026-11-13' && r.title === '가나다 오후 반차', JSON.stringify(r));
  assert.strictEqual(cell(13, 2), '08:55–12:00 오후 반차');
  h.as('가나다', { action: 'leave.create', from: '2026-11-18', kind: 'am' });
  h.setNow('2026-11-18T13:10:00+09:00');
  assert.strictEqual(h.as('가나다', { action: 'tap' }).result, '기록');   // 오전 반차: the afternoon tap is the clock-in
  assert.strictEqual(cell(18, 2), '13:10 오전 반차');
  h.setNow('2026-11-13T09:00:00+09:00');
  assert.deepStrictEqual(h.as('가나다', { action: 'leave.list' }).leaves.map(l => l.from + ':' + l.kind),
    ['2026-11-13:pm', '2026-11-16:full', '2026-11-17:full', '2026-11-18:am']);
  assert.strictEqual(h.as('라마바', { action: 'leave.list' }).leaves.length, 0);
  assert.strictEqual(h.as('라마바', { action: 'leave.cancel', id: '2026-11-16' }).code, 'gone');      // not in my cell
  assert.ok(h.as('가나다', { action: 'leave.cancel', id: '2026-11-13' }).ok);
  assert.strictEqual(cell(13, 2), '08:55');                                 // the clock-in stays
  assert.strictEqual(h.as('가나다', { action: 'leave.create', from: '2026-11-20', to: '2026-11-18' }).code, 'rule');
  h.setNow('2026-11-30T20:00:00+09:00');                                  // stats count days up to today
  const m = h.as('가나다', { action: 'attendance.month', ym: '2026-11' });
  const st = m.stats['가나다'];
  assert.deepStrictEqual([st.leave, st.halfday], [2, 1]);                  // 11/16·17 연차, 11/18 오전 반차
  assert.strictEqual(m.days.find(d => d.date === '2026-11-18').cells['가나다'], '13:10 오전 반차');
  assert.ok(!m.days.find(d => d.date === '2026-11-18').late['가나다']);    // never late
});
test('재고 찾기: everyone\'s items from the desktop index, my own first; no index → ready false', () => {
  assert.deepStrictEqual(fresh().as('가나다', { action: 'stock.search', q: 'x' }).ready, false);
  const cfg = JSON.parse(JSON.stringify(CONFIG));
  cfg.webapp.stock_index = 'STOCKIDX';
  const idx = { version: 1, made: '2026-11-11 08:00', items: [
    { name: 'Anti-GFP', scope: 'common', file: '항체', qty: 2, location: '-20 A칸', cat: 'ab290' },
    { name: 'Anti-Actin', scope: 'common', file: '항체', qty: 0, out: true, location: '-20 A칸' },
    { name: 'GFP plasmid', scope: 'personal', owner: '가나다', file: '가나다 플라스미드', qty: 1, low: true },
    { name: 'GFP mRNA', scope: 'personal', owner: '라마바', file: '라마바 시약', qty: 5 }] };
  const h = fresh({ config: cfg, files: { CATFILE: { name: '항체.xlsx', mime: 'application/vnd.google-apps.spreadsheet' },
                                          STOCKIDX: { name: 'Asset Manager 재고 색인.json', text: JSON.stringify(idx) } } });
  let r = h.as('가나다', { action: 'stock.search', q: 'gfp' });
  assert.deepStrictEqual(r.items.map(x => x.name + ':' + x.scope), ['GFP plasmid:personal', 'GFP mRNA:personal', 'Anti-GFP:common']);
  assert.strictEqual(r.made, '2026-11-11 08:00');
  r = h.as('라마바', { action: 'stock.search', q: 'GFP' });
  assert.deepStrictEqual(r.items.map(x => x.name), ['GFP mRNA', 'GFP plasmid', 'Anti-GFP']);
  r = h.as('가나다', { action: 'stock.search', q: '' });   // nothing typed: what runs low
  assert.deepStrictEqual(r.items.map(x => x.name), ['GFP plasmid', 'Anti-Actin']);
  assert.deepStrictEqual(h.as('가나다', { action: 'stock.search', q: '-20 actin' }).items.map(x => x.name), ['Anti-Actin']);
});

// ---- 당번 rules on the server (Duty.gs, 2026-12-18) ----
function dutyTasks(h) {
  return h.as('가나다', { action: 'duty.list', limit: 99 }).projects[0].turns.map(t => t.date + ' ' + t.people.join('+'));
}
test('당번 layout: fill wraps round so every turn keeps its head count; relay keeps the turn on now', () => {
  const h = fresh();
  const L = b => JSON.parse(JSON.stringify(h.ctx.dutyLayout_(b)));
  const P = { id: 'p1', name: 'x', kind: 'rotation', members: ['A', 'B', 'C'], freq: 'weekly', start: '2026-11-02',
              until: '2026-2', perTurn: 2, every: 1, cards: {} };
  let r = L({ layout: 'fill', project: P, tasks: [], start: '2026-11-04', end: '2026-11-30' });
  assert.deepStrictEqual(r.tasks.map(t => t.date + ' ' + t.assignee),
    ['2026-11-02 A, B', '2026-11-09 C, A', '2026-11-16 B, C', '2026-11-23 A, B', '2026-11-30 C, A']);
  const done = r.tasks.map((t, i) => i === 0 ? Object.assign({}, t, { done: true }) : t);
  r = L({ layout: 'relay', project: Object.assign({}, P, { members: ['C', 'B', 'A'] }), tasks: done, today: '2026-11-10' });
  const open = r.tasks.filter(t => !t.done).map(t => t.date + ' ' + t.assignee);
  assert.deepStrictEqual(open.slice(0, 3), ['2026-11-09 C, A', '2026-11-16 A, C', '2026-11-23 B, A']);
  r = L({ layout: 'fill', project: Object.assign({}, P, { freq: 'monthly', perTurn: 1 }), tasks: [], start: '2026-01-31', end: '2026-04-30' });
  assert.deepStrictEqual(r.tasks.map(t => t.date), ['2026-01-31', '2026-02-28', '2026-03-31', '2026-04-30']);
  r = L({ layout: 'remove', project: P, tasks: done, name: 'C', today: '2026-11-10' });
  assert.strictEqual(r.tasks.filter(t => !t.done)[0].assignee, 'B, A');   // C's place on the turn now: the next person
  assert.ok(r.tasks.every(t => !/C/.test(t.assignee)));
});
test('당번 actions: create, swap, stand-in + card, use card, order change clears trades, restart; rights', () => {
  const h = fresh({ config: managerConfig() });   // 라마바 = manager
  h.setNow('2026-11-11T09:00:00+09:00');
  let r = h.as('가나다', { action: 'duty.create', name: '분리수거', members: ['가나다', '라마바', '사아자'], freq: 'weekly', start: '2026-11-11', until: '2026-2' });
  assert.ok(r.ok, JSON.stringify(r));
  const pid = r.id;
  const list = () => h.as('라마바', { action: 'duty.list', projectId: pid, limit: 99 }).projects[0];
  let ts = list().turns;
  assert.deepStrictEqual(ts.slice(0, 3).map(t => t.date + ' ' + t.people[0]), ['2026-11-09 가나다', '2026-11-16 라마바', '2026-11-23 사아자']);
  r = h.as('사아자', { action: 'duty.swap', a: { id: ts[0].id, name: '가나다' }, b: { id: ts[2].id, name: '사아자' } });
  assert.ok(r.ok, JSON.stringify(r));                                    // anyone may trade
  assert.deepStrictEqual(list().turns.slice(0, 3).map(t => t.people[0]), ['사아자', '라마바', '가나다']);
  assert.strictEqual(h.as('가나다', { action: 'duty.standIn', id: ts[1].id, original: '라마바', sub: '가나다' }).code, 'not_manager');
  r = h.as('라마바', { action: 'duty.standIn', id: ts[1].id, original: '라마바', sub: '가나다' });
  assert.ok(r.ok, JSON.stringify(r));
  let p = list();
  assert.deepStrictEqual(p.cards, { '가나다>라마바': 1 });
  assert.strictEqual(p.turns[1].standIn, '라마바');
  assert.strictEqual(h.as('가나다', { action: 'duty.list', projectId: pid }).projects[0].turns[1].standIn, true);   // members: only a mark
  r = h.as('가나다', { action: 'duty.useCard', id: p.turns[2].id, holder: '가나다', target: '라마바' });
  assert.ok(r.ok, JSON.stringify(r));
  p = list();
  assert.deepStrictEqual([p.turns[2].people[0], p.cards], ['라마바', {}]);
  assert.strictEqual(h.as('가나다', { action: 'duty.useCard', id: p.turns[2].id, holder: '가나다', target: '라마바' }).code, 'rule');
  r = h.as('가나다', { action: 'duty.order', projectId: pid, members: ['사아자', '가나다', '라마바'] });
  assert.ok(r.ok, JSON.stringify(r));
  p = list();   // turn on now (사아자 after the trade) stays; after it: 가나다, 라마바, 사아자 … from the new order
  assert.deepStrictEqual(p.turns.slice(0, 4).map(t => t.people[0]), ['사아자', '가나다', '라마바', '사아자']);
  assert.ok(p.turns.every(t => !t.standIn));
  assert.strictEqual(h.as('라마바', { action: 'duty.restart', projectId: pid, start: '2026-11-25', first: '라마바' }).ok, true);
  p = list();
  assert.deepStrictEqual(p.turns.slice(0, 2).map(t => t.date + ' ' + t.people[0]), ['2026-11-23 라마바', '2026-11-30 사아자']);
  // someone outside the 업무 cannot change its order
  h.as('라마바', { action: 'duty.remove', projectId: pid, name: '사아자' });
  assert.strictEqual(h.as('사아자', { action: 'duty.order', projectId: pid, members: ['가나다'] }).code, 'rule');
  const audit = h.books.DBX.getSheetByName('감사로그').data.map(r => r[3]);
  assert.ok(audit.includes('당번 바꾸기') && audit.includes('대신 서기') && audit.includes('순번 처음부터 다시'));
});
test('출퇴근 고치기 (attendance.set): managers only, one cell as written', () => {
  const h = fresh({ config: managerConfig(), props: { DB_SHEET_ID: 'DBX', ALLOW_PLAIN_TAP: '1' } });
  assert.strictEqual(h.as('가나다', { action: 'attendance.set', name: '라마바', date: '2026-11-03', value: '연차' }).code, 'not_manager');
  const r = h.as('라마바', { action: 'attendance.set', name: '가나다', date: '2026-11-03', value: '09:01-18:00' });
  assert.ok(r.ok, JSON.stringify(r));
  assert.strictEqual(h.books.ATT.getSheetByName('2026-11').data[3][2], '09:01-18:00');
});

console.log(`\n${count - failures}/${count} passed`);
process.exit(failures ? 1 : 0);
