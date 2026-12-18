import test from 'node:test';
import assert from 'node:assert';
import { createRequire } from 'node:module';
import { fakeD1 } from './d1.js';
import { seedStatements } from '../src/seed.js';
import worker from '../src/index.js';

const require = createRequire(import.meta.url);
const sample = require('../../tests/sample.js');

function fresh() {
  const o = sample.options();
  const role = Object.fromEntries(Object.entries(o.ids).map(([r, id]) => [id, r]));
  const books = {};
  for (const [id, tabs] of Object.entries(o.books)) books[id === 'DB' ? 'db' : role[id]] = tabs;
  const files = { config: { name: 'Asset Manager 설정.json', text: JSON.stringify(o.config) } };
  for (const [id, f] of Object.entries(o.files)) files[id] = f;
  const db = fakeD1();
  db.batch(seedStatements(db, { books, files, props: {} }));
  // desk door on localhost: token "dev" = this address (member1 = 김민준, a manager)
  return { env: { DB: db, DEV_DESK_EMAIL: 'member1@example.com' }, members: o.config.members };
}
const ctx = { waitUntil() {} };
const desk = (env, body, email) => worker.fetch(new Request('http://localhost/api/desk', { method: 'POST',
  headers: { Authorization: 'Bearer dev' }, body: JSON.stringify(body) }), Object.assign({}, env, email ? { DEV_DESK_EMAIL: email } : {}), ctx).then(r => r.json());
let rpcId = 0;
const rpc = (env, token, method, params) => worker.fetch(new Request('http://localhost/mcp', { method: 'POST',
  headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
  body: JSON.stringify({ jsonrpc: '2.0', id: ++rpcId, method, params }) }), env, ctx);
const callTool = async (env, token, name, args) => {
  const r = await (await rpc(env, token, 'tools/call', { name, arguments: args })).json();
  return { isError: r.result && r.result.isError, error: r.error, data: r.result && JSON.parse(r.result.content[0].text) };
};

test('agent tokens: managers only; shown once; read scope lists no write tools; revoke closes the door', async () => {
  const { env, members } = fresh();
  const notManager = await desk(env, { op: 'agent_create', name: 'x', member: members[1].name, scope: 'read' }, members[1].email);
  assert.strictEqual(notManager.code, 'not_manager');
  const made = await desk(env, { op: 'agent_create', name: 'Claude 테스트', member: members[1].name, scope: 'read' });
  assert.ok(made.ok && /^lab_/.test(made.token), JSON.stringify(made));
  const list = await desk(env, { op: 'agent_list' });
  assert.strictEqual(list.agents.length, 1);
  assert.ok(!('hash' in list.agents[0]) && !JSON.stringify(list).includes(made.token));
  assert.strictEqual((await rpc(env, 'lab_wrongwrongwrongwrongwrong', 'tools/list')).status, 401);
  const init = await (await rpc(env, made.token, 'initialize', { protocolVersion: '2025-06-18' })).json();
  assert.strictEqual(init.result.protocolVersion, '2025-06-18');
  const tools = (await (await rpc(env, made.token, 'tools/list')).json()).result.tools;
  assert.ok(tools.some(t => t.name === 'duty_board') && !tools.some(t => t.name === 'duty_swap'));
  const board = await callTool(env, made.token, 'duty_board', {});
  assert.ok(board.data.projects.length > 0 && board.data.projects[0].cards === undefined, JSON.stringify(board));   // not a manager: no cards
  assert.match((await callTool(env, made.token, 'duty_swap', {})).error.message, /읽기만/);
  assert.ok((await desk(env, { op: 'agent_revoke', id: made.agent.id })).ok);
  assert.strictEqual((await rpc(env, made.token, 'tools/list')).status, 401);
});

test('write tools preview first (nothing saved), save with confirm; 감사로그 shows the agent', async () => {
  const { env, members } = fresh();
  const made = await desk(env, { op: 'agent_create', name: 'bot', member: members[0].name, scope: 'write' });
  const before = env.DB.sql.prepare("SELECT ver FROM tabs WHERE book = 'notices' AND tab = '공지사항'").get().ver;
  const pre = await callTool(env, made.token, 'notice_create', { title: '에이전트 공지', body: '테스트' });
  assert.ok(pre.data.preview && pre.data.saved === false, JSON.stringify(pre));
  assert.strictEqual(env.DB.sql.prepare("SELECT ver FROM tabs WHERE book = 'notices' AND tab = '공지사항'").get().ver, before);
  const done = await callTool(env, made.token, 'notice_create', { title: '에이전트 공지', body: '테스트', confirm: true });
  assert.ok(done.data.id && !done.data.preview, JSON.stringify(done));
  const notices = (await callTool(env, made.token, 'notice_list', {})).data.notices;
  assert.ok(notices.some(n => n.title === '에이전트 공지'));
  const logs = env.DB.sql.prepare("SELECT row FROM logs WHERE tab = '감사로그'").all().map(r => r.row).join('\n');
  assert.match(logs, /agent:bot/);
  const bad = await callTool(env, made.token, 'attendance_set', { name: '없는사람', date: '2026-11-03', value: '연차', confirm: true });
  assert.ok(bad.isError);
});

test('duty_layout desk op: the desktop gets turns laid out by the server', async () => {
  const { env } = fresh();
  const P = { id: 'p9', name: 'x', kind: 'rotation', members: ['A', 'B'], freq: 'weekly', start: '2026-11-02', until: '2026-2' };
  assert.strictEqual((await desk(env, { op: 'duty_layout', project: P, tasks: [] })).code, 'bad_request');   // no layout given
  const ok = await desk(env, { op: 'duty_layout', layout: 'fill', project: P, tasks: [], start: '2026-11-04', end: '2026-11-23' });
  assert.deepStrictEqual(ok.tasks.map(t => t.date + ' ' + t.assignee), ['2026-11-02 A', '2026-11-09 B', '2026-11-16 A', '2026-11-23 B']);
});
