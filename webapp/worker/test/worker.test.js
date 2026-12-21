import test from 'node:test';
import assert from 'node:assert';
import { createRequire } from 'node:module';
import { fakeD1 } from './d1.js';
import { seedStatements } from '../src/seed.js';
import worker, { run } from '../src/index.js';
import { mimeOf } from '../src/google.js';

const require = createRequire(import.meta.url);
const sample = require('../../tests/sample.js');

// The sample data as it will sit in D1: books by role, the settings JSON as file `config`.
function fresh() {
  const o = sample.options();
  const role = Object.fromEntries(Object.entries(o.ids).map(([r, id]) => [id, r]));
  const books = {};
  for (const [id, tabs] of Object.entries(o.books)) books[id === 'DB' ? 'db' : role[id]] = tabs;
  const files = { config: { name: 'Asset Manager 설정.json', text: JSON.stringify(o.config) } };
  for (const [id, f] of Object.entries(o.files)) files[id] = f;
  const db = fakeD1();
  db.batch(seedStatements(db, { books, files, props: { ALLOW_PLAIN_TAP: '1' } }));
  return { DB: db };
}
const call = (env, body, email) => run(env, s => s.handle_(body), { email, who: body.member || '' }).then(r => r.result);
const DEV = 'phone-test-0001';

const mailOf = name => sample.options().config.members.find(m => m.name === name).email;

/** Signed in on a phone the way the web app does it: Google (the member's own address), lab password, member. */
async function enter(env, name, device = DEV) {
  const g = await call(env, { action: 'google', device }, mailOf(name));
  const p = await call(env, { action: 'google.pin', device, ticket: g.ticket, pin: 'test-pin-42' });
  const k = await call(env, { action: 'google.link', device, ticket: p.ticket, member: name });
  assert.ok(k.ok, JSON.stringify(k));
  return body => call(env, Object.assign({ device, key: k.key, member: name }, body));
}

test('the password-only way in is closed; a signed-in member call reads D1', async () => {
  const env = fresh();
  const res = await worker.fetch(new Request('http://localhost/api', { method: 'POST', body: JSON.stringify({ action: 'enter', pin: 'test-pin-42', device: DEV }) }), env, { waitUntil() {} });
  assert.strictEqual((await res.json()).code, 'bad_request');
  const as = await enter(env, '김민준');
  const r = await as({ action: 'equipment.list' });
  assert.ok(r.ok, JSON.stringify(r));
  assert.ok(r.equipment.length > 0);
});

test('wrong password count lives on in D1 (5 tries per Google account)', async () => {
  const env = fresh();
  const g = await call(env, { action: 'google', device: DEV }, 'a@test.example');
  for (let i = 0; i < 5; i++) await call(env, { action: 'google.pin', device: DEV, ticket: g.ticket, pin: 'x' });
  assert.strictEqual((await call(env, { action: 'google.pin', device: DEV, ticket: g.ticket, pin: 'test-pin-42' })).code, 'locked');
});

test('a tap writes the attendance tab (makes this month) and a log row', async () => {
  const env = fresh();
  const as = await enter(env, '김민준');
  const r = await as({ action: 'tap', brief: false });
  assert.ok(r.ok, JSON.stringify(r));
  const month = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Seoul', year: 'numeric', month: '2-digit' }).format(new Date());
  const tab = env.DB.sql.prepare("SELECT grid, ver FROM tabs WHERE book = 'attendance' AND tab = ?").get(month);
  assert.ok(tab, 'month tab made');
  assert.match(tab.grid, /\d\d:\d\d/);
  assert.ok(env.DB.sql.prepare("SELECT count(*) n FROM logs WHERE tab = '태깅로그'").get().n >= 1);
});

test('two bookings at once: one waits and runs again, both are kept', async () => {
  const env = fresh();
  const a = await enter(env, '김민준'), b = await enter(env, '이서연', 'phone-test-0002');
  const eq = (await a({ action: 'equipment.list' })).equipment[0].id;
  const day = new Date(Date.now() + 3 * 86400000).toISOString().slice(0, 10);
  let conflicts = 0;
  const batch = env.DB.batch;
  env.DB.batch = async l => { try { return await batch(l); } catch (e) { conflicts++; throw e; } };
  const [r1, r2] = await Promise.all([
    a({ action: 'reservation.create', equipmentId: eq, start: day + ' 10:00', end: day + ' 11:00', purpose: 'a' }),
    b({ action: 'reservation.create', equipmentId: eq, start: day + ' 13:00', end: day + ' 14:00', purpose: 'b' })]);
  assert.ok(r1.ok && r2.ok, JSON.stringify([r1, r2]));
  const grids = env.DB.sql.prepare("SELECT grid FROM tabs WHERE book = 'reservations'").all().map(r => r.grid).join('');
  assert.ok(conflicts >= 1, 'the second write hit the first one');
  assert.ok(grids.includes(day + ' 10:00') && grids.includes(day + ' 13:00'), 'both bookings kept');
});

test('Google sign-in: account, then lab password, then member; a linked account comes straight in', async () => {
  const env = fresh();
  const g = await call(env, { action: 'google', device: DEV }, 'jiho.lab@example.org');
  assert.strictEqual(g.step, 'pin', JSON.stringify(g));
  assert.strictEqual((await call(env, { action: 'google.pin', device: DEV, ticket: g.ticket, pin: 'nope' })).code, 'wrong_pin');
  const p = await call(env, { action: 'google.pin', device: DEV, ticket: g.ticket, pin: 'test-pin-42' });
  assert.ok(p.ok && p.members.length === 12 && p.suggest === '', JSON.stringify(p));
  assert.strictEqual((await call(env, { action: 'google.link', device: DEV, ticket: g.ticket, member: '박지호' })).code, 'need_pin');
  // not 박지호's own address: waits for a manager (mail to the managers in the outbox)
  const l = await call(env, { action: 'google.link', device: DEV, ticket: p.ticket, member: '박지호' });
  assert.deepStrictEqual([l.step, l.member], ['wait', '박지호']);
  assert.match(env.DB.sql.prepare('SELECT msg FROM outbox').all().map(r => r.msg).join(), /새 계정 연결 요청/);
  assert.strictEqual((await call(env, { action: 'google', device: DEV }, 'jiho.lab@example.org')).step, 'wait');
  const boss = await enter(env, '김민준', 'phone-boss-0001');                 // the manager, own address: in at once
  assert.deepStrictEqual((await boss({ action: 'home' })).links.map(x => x.email), ['jiho.lab@example.org']);
  assert.ok((await boss({ action: 'link.approve', email: 'jiho.lab@example.org' })).ok);
  // next time, another phone: straight in, and the key only works as 박지호
  const again = await call(env, { action: 'google', device: 'phone-test-0002' }, 'Jiho.Lab@example.org');
  assert.strictEqual(again.member, '박지호');
  assert.ok(again.key.startsWith('phone-test-0002.'));
  assert.ok((await call(env, { action: 'home', device: 'phone-test-0002', key: again.key, member: '박지호' })).ok);
  assert.strictEqual((await call(env, { action: 'home', device: 'phone-test-0002', key: again.key, member: '김민준' })).code, 'need_pin');
  // the member's own mail address still needs the lab password, then links at once
  const own = await call(env, { action: 'google', device: DEV }, 'member2@example.com');
  assert.strictEqual(own.step, 'pin');
  const p2 = await call(env, { action: 'google.pin', device: DEV, ticket: own.ticket, pin: 'test-pin-42' });
  assert.strictEqual(p2.suggest, '이서연');
  assert.ok(p2.members.find(m => m.name === '박지호').linked);
  // a ticket made on one phone does not work on another; the body cannot fake the e-mail
  assert.strictEqual((await call(env, { action: 'google.pin', device: 'phone-test-0003', ticket: own.ticket, pin: 'test-pin-42' })).code, 'need_pin');
  assert.strictEqual((await call(env, { action: 'google', device: DEV, VERIFIED_EMAIL_: 'x@example.com' })).code, 'need_pin');
});

test('order request mail goes to the outbox in the same write', async () => {
  const env = fresh();
  const as = await enter(env, '이서연');
  const r = await as({ action: 'order.create', item: 'PBS', category: '세포 배양', qty: '1' });
  assert.ok(r.ok, JSON.stringify(r));
  const mail = env.DB.sql.prepare('SELECT msg FROM outbox').all();
  assert.strictEqual(mail.length, 1);
  assert.strictEqual(JSON.parse(mail[0].msg).to, 'member1@example.com');
});

test('mail text is UTF-8 base64 with an encoded subject', () => {
  const m = mimeOf({ to: 'a@example.com', subject: '[연구실 공지] 안녕', body: '내용', name: 'Asset Manager' }, 'lab@example.com');
  assert.match(m, /Subject: =\?UTF-8\?B\?/);
  assert.ok(Buffer.from(m.split('\r\n\r\n')[1], 'base64').toString() === '내용');
});

test('desktop: members see links; only a manager unlinks; renames follow on save', async () => {
  const env = fresh();
  await enter(env, '이서연');
  const desk = async (email, body) => {
    const e = Object.assign({}, env, { DEV_DESK_EMAIL: email });
    const res = await worker.fetch(new Request('http://localhost/api/desk', { method: 'POST', headers: { Authorization: 'Bearer dev' }, body: JSON.stringify(body) }), e, { waitUntil() {} });
    return res.json();
  };
  const l = await desk('member2@example.com', { op: 'links' });
  assert.deepStrictEqual(l.links.map(x => [x.email, x.name, x.state]), [['member2@example.com', '이서연', '']]);
  assert.strictEqual((await desk('member2@example.com', { op: 'unlink', email: 'member2@example.com' })).code, 'not_manager');
  assert.ok((await desk('member2@example.com', { op: 'relink', renames: [['이서연', '이서연B']] })).ok);
  assert.strictEqual((await desk('member1@example.com', { op: 'links' })).links[0].name, '이서연B');
  assert.ok((await desk('member1@example.com', { op: 'unlink', email: 'MEMBER2@example.com' })).ok);
  assert.strictEqual((await desk('member1@example.com', { op: 'links' })).links.length, 0);
  const audit = env.DB.sql.prepare("SELECT row FROM logs WHERE tab = '감사로그' AND row LIKE '%Google 연결%'").all();
  assert.strictEqual(audit.length, 2);
});

test('stock: one syncing Mac at a time; phone edits wait, become conflicts, get picked', async () => {
  const env = fresh();
  const desk = async (email, body) => {
    const e = Object.assign({}, env, { DEV_DESK_EMAIL: email });
    const res = await worker.fetch(new Request('http://localhost/api/desk', { method: 'POST', headers: { Authorization: 'Bearer dev' }, body: JSON.stringify(body) }), e, { waitUntil() {} });
    return res.json();
  };
  const A = 'member1@example.com', B = 'member2@example.com';
  assert.ok((await desk(A, { op: 'stock_lease', mac: 'mac-a' })).granted);
  assert.strictEqual((await desk(B, { op: 'stock_lease', mac: 'mac-b' })).granted, false);
  assert.strictEqual((await desk(B, { op: 'stock_put', mac: 'mac-b', files: [] })).code, 'lease');
  const fid = 'dbx:common/Reagents.xlsx';
  assert.ok((await desk(A, { op: 'stock_put', mac: 'mac-a', files: [{ id: fid, name: 'Reagents.xlsx', folder: '', data: 'QUJD', rev: 'r1' }] })).ok);
  const list = await desk(B, { op: 'stock_list' });
  assert.deepStrictEqual(list.files.map(f => [f.id, f.ver]), [[fid, 1]]);
  assert.strictEqual((await desk(B, { op: 'stock_get', id: fid })).data, 'QUJD');
  // the index the syncing Mac sends; the phone sees everyone's items and changes one
  const idx = { version: 1, made: '2026-12-17 14:00', items: [
    { name: 'Tris base', scope: 'common', file: 'Reagents', qty: '3', unit: '통', ref: { fid, sheet: 'Sheet1', row: 4, col: 2, anchor: [0, 'Tris base'], raw: '3통' } },
    { name: 'GFP mRNA', scope: 'personal', owner: '박지호', file: '박지호 시약', qty: '5' }] };
  assert.ok((await desk(A, { op: 'file', id: 'stock', name: 'idx', text: JSON.stringify(idx) })).ok);
  const cfgText = env.DB.sql.prepare("SELECT text FROM files WHERE id = 'config'").get().text;
  assert.ok((await desk(A, { op: 'file', id: 'config', name: 'cfg', text: cfgText })).ok);   // webapp.stock_index = 'stock'
  const got = await desk(A, { op: 'file_get', id: 'config' });                // every Mac reads the settings from here
  assert.strictEqual(JSON.parse(got.text).webapp.stock_index, 'stock');
  const again = await desk(A, { op: 'file', id: 'config', name: 'cfg', text: got.text });
  assert.deepStrictEqual([again.same, again.ver], [true, got.ver]);
  const as = await enter(env, '이서연');
  let r = await as({ action: 'stock.search', q: '' + 'gfp' });
  assert.deepStrictEqual(r.items.map(x => x.name), ['GFP mRNA']);            // somebody else's personal item shows
  r = await as({ action: 'stock.set', ref: idx.items[0].ref, qty: 2 });
  assert.ok(r.ok, JSON.stringify(r));
  assert.strictEqual(r.value, '2통');
  await as({ action: 'stock.set', ref: idx.items[0].ref, qty: 1 });          // the same cell: one waiting edit
  let p = await desk(A, { op: 'stock_pending' });
  assert.deepStrictEqual(p.edits.map(e => [e.op.value, e.op.old, e.state, e.who]), [['1통', '3통', '대기', '이서연']]);
  r = await as({ action: 'stock.search', q: 'tris' });
  assert.deepStrictEqual([r.items[0].qty, r.items[0].edit.state, r.waiting], ['1', 'wait', 1]);
  // Excel changed the cell meanwhile: the Mac reports a conflict
  assert.ok((await desk(A, { op: 'stock_put', mac: 'mac-a', conflicts: [{ id: p.edits[0].id, cur: '5통' }] })).ok);
  r = await as({ action: 'stock.search', q: 'tris' });
  assert.deepStrictEqual([r.items[0].qty, r.items[0].edit.state, r.items[0].edit.cur, r.items[0].edit.canPick], ['3', 'conflict', '5통', true]);
  assert.strictEqual((await desk('member3@example.com', { op: 'stock_resolve', id: p.edits[0].id, pick: 'mine' })).code, 'rule');
  r = await as({ action: 'stock.resolve', id: p.edits[0].id, pick: 'mine' });
  assert.ok(r.ok, JSON.stringify(r));
  p = await desk(A, { op: 'stock_pending' });
  assert.deepStrictEqual([p.edits[0].state, p.edits[0].op.force], ['대기', true]);
  assert.ok((await desk(A, { op: 'stock_put', mac: 'mac-a', done: [p.edits[0].id] })).ok);
  assert.strictEqual((await desk(A, { op: 'stock_pending' })).edits.length, 0);
  // a desktop edit; the manager drops a conflict
  const ids = (await desk(B, { op: 'stock_push', file_id: fid, ops: [{ op: 'set', sheet: 'Sheet1', row: 5, col: 2, value: '0', old: '1' }] })).ids;
  await desk(A, { op: 'stock_put', mac: 'mac-a', conflicts: [{ id: ids[0], cur: '' }] });
  assert.ok((await desk(A, { op: 'stock_resolve', id: ids[0], pick: 'dropbox' })).ok);
  assert.strictEqual((await desk(A, { op: 'stock_pending' })).edits.length, 0);
});

test('desktop: settings secrets stay on the server; only managers change members and the password', async () => {
  const env = fresh();
  await env.DB.batch([env.DB.prepare("INSERT INTO props (k, v) VALUES ('ENTRY_SECRET', 's3cret'), ('SDM_KEY', 'k1'), ('SDM_MAC_KEY', 'k2')")]);
  const desk = async (email, body, extra) => {
    const e = Object.assign({}, env, { DEV_DESK_EMAIL: email }, extra || {});
    const res = await worker.fetch(new Request('http://localhost/api/desk', { method: 'POST', headers: { Authorization: 'Bearer dev' }, body: JSON.stringify(body) }), e, { waitUntil() {} });
    return res.json();
  };
  const real = () => JSON.parse(env.DB.sql.prepare("SELECT text FROM files WHERE id = 'config'").get().text);
  const hash = real().webapp.pin.hash;
  // what a Mac reads: no salt / hash, no secret props
  const got = await desk('member2@example.com', { op: 'file_get', id: 'config' });
  const cfg = JSON.parse(got.text);
  assert.deepStrictEqual([cfg.webapp.pin.hash, cfg.webapp.pin.salt], ['server', '']);
  assert.ok(!got.text.includes(hash));
  const dump = await desk('member2@example.com', { op: 'dump' });
  assert.ok(!JSON.stringify(dump).includes(hash) && !JSON.stringify(dump).includes('s3cret'));
  assert.ok(!dump.props.some(p => ['ENTRY_SECRET', 'SDM_KEY', 'SDM_MAC_KEY'].includes(p.k)));
  // sending that copy back keeps the real password
  assert.ok((await desk('member2@example.com', { op: 'file', id: 'config', name: 'cfg', text: got.text })).ok);
  assert.strictEqual(real().webapp.pin.hash, hash);
  // a member (not a manager) cannot make themselves a manager or change the password; other settings go through
  const mine = JSON.parse(got.text);
  mine.members.find(m => m.email === 'member2@example.com').manager = true;
  mine.webapp.pin = { salt: 'AAAA', hash: 'BBBB', iterations: 2000, version: 9 };
  mine.location_sets = [{ name: '새 위치' }];
  const r = await desk('member2@example.com', { op: 'file', id: 'config', name: 'cfg', text: JSON.stringify(mine) });
  assert.deepStrictEqual(r.kept, ['members', 'webapp']);
  assert.ok(!real().members.find(m => m.email === 'member2@example.com').manager);
  assert.strictEqual(real().webapp.pin.hash, hash);
  assert.deepStrictEqual(real().location_sets, [{ name: '새 위치' }]);
  // the old settings are kept for 복구
  assert.ok(env.DB.sql.prepare("SELECT COUNT(*) AS n FROM logs WHERE book = 'files' AND tab = 'config:이서연'").get().n >= 1);
  // the manager changes the members list, but not to zero managers
  const m1 = JSON.parse((await desk('member1@example.com', { op: 'file_get', id: 'config' })).text);
  m1.members.find(m => m.email === 'member2@example.com').manager = true;
  assert.deepStrictEqual((await desk('member1@example.com', { op: 'file', id: 'config', name: 'cfg', text: JSON.stringify(m1) })).kept, []);
  assert.ok(real().members.find(m => m.email === 'member2@example.com').manager);
  m1.members.forEach(m => { m.manager = false; });
  const zero = await desk('member1@example.com', { op: 'file', id: 'config', name: 'cfg', text: JSON.stringify(m1) });
  assert.deepStrictEqual([zero.ok, zero.code], [false, 'rule']);
  // the lab owner account is a manager even when not in the members list
  const own = JSON.parse((await desk('boss@lab.example', { op: 'file_get', id: 'config' }, { OWNER_EMAIL: 'Boss@lab.example' })).text);
  own.members.find(m => m.email === 'member3@example.com').manager = true;
  assert.deepStrictEqual((await desk('boss@lab.example', { op: 'file', id: 'config', name: 'cfg', text: JSON.stringify(own) }, { OWNER_EMAIL: 'Boss@lab.example' })).kept, []);
  assert.ok(real().members.find(m => m.email === 'member3@example.com').manager);
  assert.strictEqual((await desk('stranger@lab.example', { op: 'file_get', id: 'config' })).code, 'not_member');
});

test('desktop: a Google account waiting for approval is not let in', async () => {
  const env = fresh();
  const g = await call(env, { action: 'google', device: DEV }, 'outsider@gmail.com');
  const p = await call(env, { action: 'google.pin', device: DEV, ticket: g.ticket, pin: 'test-pin-42' });
  assert.strictEqual((await call(env, { action: 'google.link', device: DEV, ticket: p.ticket, member: '김민준' })).step, 'wait');
  const desk = async body => (await worker.fetch(new Request('http://localhost/api/desk', { method: 'POST', headers: { Authorization: 'Bearer dev' }, body: JSON.stringify(body) }),
    Object.assign({}, env, { DEV_DESK_EMAIL: 'outsider@gmail.com' }), { waitUntil() {} })).json();
  assert.strictEqual((await desk({ op: 'dump' })).code, 'not_member');
  const links = await worker.fetch(new Request('http://localhost/api/desk', { method: 'POST', headers: { Authorization: 'Bearer dev' }, body: JSON.stringify({ op: 'links' }) }),
    Object.assign({}, env, { DEV_DESK_EMAIL: 'member1@example.com' }), { waitUntil() {} });
  assert.deepStrictEqual((await links.json()).links.map(l => [l.email, l.state]), [['outsider@gmail.com', '대기']]);
});
