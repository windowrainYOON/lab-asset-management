/* Agents' door (2026-12-18): POST /mcp, MCP over Streamable HTTP (JSON answers, no sessions).
 * Authorization: Bearer <agent token>. A manager makes tokens in the desktop app (설정 › 연구실 › 에이전트 연결,
 * desk ops agent_*); each one acts as one lab member, read-only or read+write, until it expires or is turned off.
 * The server keeps only the token's SHA-256.
 *
 * Every tool is one web app action (server/*.gs), run with that member's rights — an agent never gets more.
 * Write tools first answer a preview (the action run on the data without saving); the same call with
 * confirm: true saves it. The 감사로그 shows the member with device 'agent:<token name>'. */

const PROTOCOL = '2025-06-18';
const s = (description, extra) => Object.assign({ type: 'string', description }, extra || {});
const n = description => ({ type: 'integer', description });
const b = description => ({ type: 'boolean', description });
const obj = (props, required) => ({ type: 'object', properties: props, required: required || [], additionalProperties: false });
const ymd = what => s(what + ' (YYYY-MM-DD)');
const stamp = what => s(what + " ('YYYY-MM-DD HH:mm', 한국 시간)");
const person = what => s(what + ' (연구실 구성원 이름)');
const turn = obj({ id: s('차례 ID (duty_board의 turns[].id)'), name: person('그 차례에서 바꿀 사람') }, ['id', 'name']);

/** [name, action, write, description, input schema] */
export const TOOLS = [
  ['duty_board', 'duty.list', false, '업무(당번·담당·마일스톤) 목록: 순번, 앞으로의 차례(id, 날짜, 사람), 매니저면 카드와 대신 서기의 원래 사람까지.',
    obj({ projectId: s('한 업무만 볼 때 그 ID'), limit: n('업무마다 보여 줄 차례 수 (기본 12)') })],
  ['my_work', 'work.board', false, '나의 업무 화면: 내 당번 차례, 업무 요청, 스프린트 목표.', obj({})],
  ['notice_list', 'notice.list', false, '공지 목록 (제목, 내용, 작성자, 중요, 읽은 사람, 투표).', obj({})],
  ['stock_search', 'stock.search', false, '공용 재고와 개인 품목 찾기 (품목, Cat#, 제조사, 위치).', obj({ q: s('찾을 말 (여러 단어면 모두 들어간 것)') }, ['q'])],
  ['attendance_month', 'attendance.month', false, '한 달 출퇴근 기록 전체 (사람별 칸, 지각, 휴가, 통계).', obj({ ym: s('YYYY-MM (기본 이번 달)') })],
  ['leave_list', 'leave.list', false, '내 휴가·출장 (오늘부터 90일).', obj({})],
  ['schedule_range', 'schedule.range', false, '연구실 일정 (캘린더, 예약, 당번, 휴가). 최대 42일.', obj({ from: ymd('시작일'), to: ymd('끝일') })],
  ['equipment_list', 'equipment.list', false, '예약할 수 있는 장비 목록 (ID, 이름, 위치, 상태, 예약 단위).', obj({})],
  ['reservation_list', 'reservation.list', false, '장비 예약 목록.', obj({ from: ymd('시작일 (기본 오늘)'), to: ymd('끝일') })],
  ['order_list', 'order.list', false, '주문 요청 목록 (최신순)과 카테고리.', obj({})],
  ['request_list', 'request.list', false, '업무 요청: 요청할 수 있는 업무, 받은 요청, 보낸 요청.', obj({})],

  ['notice_create', 'notice.create', true, '공지 쓰기.', obj({
    title: s('제목'), body: s('내용'), pinned: b('중요 공지'), publishAt: stamp('예약 게시 시각 (없으면 지금)'),
    mailOn: b('메일 보내기'), mailTo: { type: 'array', items: person('메일 받을 사람'), description: '메일 받을 사람들' },
    poll: obj({ options: { type: 'array', items: s('보기') }, anonymous: b('무기명'), multi: b('여러 개 고르기'), deadline: stamp('마감') }, ['options'])
  }, ['title'])],
  ['notice_update', 'notice.update', true, '공지 고치기 (남의 공지는 미리 보기에서 확인 요청이 뜸).', obj({
    id: s('공지 ID'), title: s('제목'), body: s('내용'), pinned: b('중요 공지'), publishAt: stamp('예약 게시 시각'),
    mailOn: b('메일 보내기'), mailTo: { type: 'array', items: person('메일 받을 사람') },
    poll: { type: ['object', 'null'], description: '투표 (null = 없앰)' }
  }, ['id', 'title'])],
  ['notice_delete', 'notice.delete', true, '공지 지우기.', obj({ id: s('공지 ID') }, ['id'])],
  ['notice_vote', 'notice.vote', true, '공지 투표 (빈 배열 = 투표 취소).', obj({ id: s('공지 ID'), choices: { type: 'array', items: n('보기 번호 (0부터)') } }, ['id', 'choices'])],
  ['work_request', 'request.create', true, '업무 요청 보내기: 그 업무의 사람들에게 메일이 갑니다.', obj({ workId: s('업무 ID (request_list의 업무)'), memo: s('내용') }, ['workId', 'memo'])],
  ['duty_check', 'work.check', true, '내 당번 차례 완료 체크 (on=false: 취소).', obj({ id: s('차례 ID'), on: b('완료 (기본 true)') }, ['id'])],
  ['duty_create', 'duty.create', true, '업무 만들기. 당번이면 반기 끝까지 차례를 깝니다.', obj({
    name: s('업무 이름'), kind: s('rotation(당번) | owner(담당) | milestone(마일스톤)', { enum: ['rotation', 'owner', 'milestone'] }),
    members: { type: 'array', items: person('순번/담당자'), description: '당번 순번 또는 담당자' },
    freq: s('당번 주기', { enum: ['weekly', 'daily', 'weekdays', 'monthly', 'asneeded'] }),
    every: n('weekly: N주마다, daily: N일마다 (기본 1); milestone: 스프린트 주 수'), perTurn: n('한 차례 인원 (기본 1)'),
    start: ymd('시작일'), until: s("당번: 반기 '2026-2'(하반기) / 마일스톤: 최종 마감 YYYY-MM-DD"),
    title: s('당번 일 이름 (없으면 업무 이름)'), note: s('메모')
  }, ['name'])],
  ['duty_order', 'duty.order', true, '순번 바꾸기 (전체 순서). 지금 차례는 그대로, 그 뒤 차례를 새 순서로 다시 깔고, 그 뒤의 당번 바꾸기·대신 서기는 사라짐. 빠진 사람의 카드도 지워짐.',
    obj({ projectId: s('업무 ID'), members: { type: 'array', items: person('순번'), description: '새 순번 전체' } }, ['projectId', 'members'])],
  ['duty_remove', 'duty.remove', true, '순번에서 빼기: 지금 차례면 다음 사람이 채움.', obj({ projectId: s('업무 ID'), name: person('뺄 사람') }, ['projectId', 'name'])],
  ['duty_restart', 'duty.restart', true, '순번 처음부터 다시: 앞으로의 차례·바꾸기·대신 서기를 지우고 start부터 first 사람으로 다시 깝니다. 끝낸 차례와 카드는 남음.',
    obj({ projectId: s('업무 ID'), start: ymd('시작일'), first: person('첫 사람 (기본 순번 1번)') }, ['projectId', 'start'])],
  ['duty_swap', 'duty.swap', true, '당번 바꾸기: 두 차례의 두 사람을 맞바꿈 (누구나, 알림 없음).', obj({ a: turn, b: turn }, ['a', 'b'])],
  ['duty_stand_in', 'duty.standIn', true, '대신 서기 (매니저): sub가 original 대신 서고, sub에게 original 대상 카드 1장.',
    obj({ id: s('차례 ID'), original: person('원래 사람'), sub: person('대신 설 사람') }, ['id', 'original', 'sub'])],
  ['duty_cancel_stand_in', 'duty.cancelStandIn', true, '대신 서기 취소 (매니저): 원래 사람으로 되돌리고 카드 1장 회수.', obj({ id: s('차례 ID') }, ['id'])],
  ['duty_use_card', 'duty.useCard', true, '카드 쓰기 (카드 주인 또는 매니저): holder의 차례를 target에게 넘김.',
    obj({ id: s('holder의 차례 ID'), holder: person('카드 가진 사람'), target: person('카드 대상') }, ['id', 'holder', 'target'])],
  ['duty_card', 'duty.card', true, '카드 주기/빼기 (매니저).', obj({ projectId: s('업무 ID'), holder: person('가진 사람'), target: person('대상'), n: n('장 수 (음수 = 빼기)') }, ['projectId', 'holder', 'target'])],
  ['reservation_create', 'reservation.create', true, '장비 예약.', obj({ equipmentId: s('장비 ID (equipment_list)'), start: stamp('시작'), end: stamp('끝'), purpose: s('용도'), notify: n('알림 (분 전)') }, ['equipmentId', 'start', 'end'])],
  ['reservation_update', 'reservation.update', true, '예약 고치기.', obj({ id: s('예약 ID'), equipmentId: s('장비 ID'), start: stamp('시작'), end: stamp('끝'), purpose: s('용도'), notify: n('알림 (분 전)') }, ['id', 'start', 'end'])],
  ['reservation_cancel', 'reservation.cancel', true, '예약 취소.', obj({ id: s('예약 ID') }, ['id'])],
  ['order_create', 'order.create', true, '주문 요청 (카테고리 담당자에게 메일).', obj({
    item: s('품목'), company: s('제조사'), catalog: s('Cat#'), qty: s('수량'), price: s('단가'), link: s('링크 (http…)'),
    category: s('카테고리 (order_list의 categories)'), note: s('용도·메모'), notify: b('상태 바뀔 때 메일')
  }, ['item'])],
  ['order_update', 'order.update', true, '주문 요청 고치기.', obj({
    id: s('주문 요청 ID'), item: s('품목'), company: s('제조사'), catalog: s('Cat#'), qty: s('수량'), price: s('단가'),
    link: s('링크'), category: s('카테고리'), note: s('용도·메모'), notify: b('상태 바뀔 때 메일')
  }, ['id'])],
  ['order_status', 'order.status', true, '주문 상태 바꾸기 (요청자에게 메일).', obj({ id: s('주문 요청 ID'), state: s('상태', { enum: ['요청', '주문함', '입고됨', '취소'] }) }, ['id', 'state'])],
  ['leave_create', 'leave.create', true, '내 휴가·출장 넣기. 당번과 겹치면 clash가 오고, force: true로 다시 부르면 넣음.', obj({
    from: ymd('시작일'), to: ymd('끝일 (연차·출장)'), kind: s('full(연차) | am(오전 반차) | pm(오후 반차) | trip(출장)', { enum: ['full', 'am', 'pm', 'trip'] }),
    force: b('당번과 겹쳐도 넣기')
  }, ['from', 'kind'])],
  ['leave_cancel', 'leave.cancel', true, '내 휴가 지우기.', obj({ id: ymd('그 날') }, ['id'])],
  ['attendance_set', 'attendance.set', true, '출퇴근 기록 한 칸 고치기 (매니저).', obj({ name: person('누구'), date: ymd('날짜'), value: s("칸 값: '09:00-18:00', '연차', '출장', '' (비우기)") }, ['name', 'date', 'value'])]
];

const json = (obj, status) => new Response(obj === null ? null : JSON.stringify(obj), {
  status: status || 200, headers: { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' } });

export async function sha256(text) {
  const d = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return [...new Uint8Array(d)].map(x => x.toString(16).padStart(2, '0')).join('');
}

let tableReady = false;
export async function agentTable(env) {
  if (tableReady) return;
  await env.DB.prepare('CREATE TABLE IF NOT EXISTS agent_tokens (id TEXT PRIMARY KEY, name TEXT NOT NULL, member TEXT NOT NULL, ' +
    'scope TEXT NOT NULL, hash TEXT NOT NULL UNIQUE, created_at TEXT, created_by TEXT, expires_at TEXT, last_used TEXT, revoked_at TEXT)').run();
  tableReady = true;
}

/** The live token row for this bearer value, or null. */
async function agentOf(env, request) {
  const raw = (request.headers.get('Authorization') || '').replace(/^Bearer\s+/i, '').trim();
  if (!/^lab_[A-Za-z0-9_-]{20,}$/.test(raw)) return null;
  await agentTable(env);
  const row = await env.DB.prepare('SELECT * FROM agent_tokens WHERE hash = ? AND revoked_at IS NULL').bind(await sha256(raw)).first();
  if (!row || (row.expires_at && row.expires_at < new Date().toISOString())) return null;
  return row;
}

const rpcError = (id, code, message) => ({ jsonrpc: '2.0', id: id ?? null, error: { code, message } });
const text = (obj, isError) => ({ content: [{ type: 'text', text: JSON.stringify(obj, null, 1) }], isError: !!isError });

export async function mcp(request, env, ctx, run, flushOutbox) {
  if (request.method !== 'POST') return json({ error: 'POST만 받아요 (MCP Streamable HTTP, JSON).' }, 405);
  const agent = await agentOf(env, request);
  if (!agent) return new Response(JSON.stringify({ error: '에이전트 토큰이 없거나 꺼졌어요.' }), { status: 401,
    headers: { 'Content-Type': 'application/json', 'WWW-Authenticate': 'Bearer realm="lab-mcp"' } });
  let msg;
  try { msg = JSON.parse(await request.text()); } catch (e) { return json(rpcError(null, -32700, 'JSON을 읽지 못했어요.'), 400); }
  if (!msg || Array.isArray(msg) || msg.jsonrpc !== '2.0') return json(rpcError(null, -32600, 'JSON-RPC 2.0 요청 하나를 보내 주세요.'), 400);
  if (msg.id === undefined) return new Response(null, { status: 202 });   // notifications (initialized, cancelled)
  const now = new Date().toISOString();
  if (!agent.last_used || agent.last_used.slice(0, 16) !== now.slice(0, 16)) {   // at most once a minute
    ctx.waitUntil(env.DB.prepare('UPDATE agent_tokens SET last_used = ? WHERE id = ?').bind(now, agent.id).run());
  }
  const write = agent.scope === 'write';
  const tools = TOOLS.filter(t => write || !t[2]);
  if (msg.method === 'initialize') {
    return json({ jsonrpc: '2.0', id: msg.id, result: {
      protocolVersion: (msg.params && msg.params.protocolVersion) || PROTOCOL,
      capabilities: { tools: { listChanged: false } },
      serverInfo: { name: 'lab-asset-manager', version: '1.0.0' },
      instructions: `연구실 서버. 이 토큰은 '${agent.member}'(으)로 행동합니다 (${write ? '읽기+쓰기' : '읽기만'}). ` +
        '쓰기 도구는 먼저 미리 보기만 돌려줍니다. 사람에게 보여 주고 확인받은 뒤 같은 인자에 confirm: true를 붙여 다시 부르면 저장됩니다.'
    } });
  }
  if (msg.method === 'ping') return json({ jsonrpc: '2.0', id: msg.id, result: {} });
  if (msg.method === 'tools/list') {
    return json({ jsonrpc: '2.0', id: msg.id, result: { tools: tools.map(([name, , w, description, schema]) => ({
      name, description: description + (w ? ' [쓰기: confirm 없이 부르면 미리 보기만]' : ''),
      inputSchema: w ? Object.assign({}, schema, { properties: Object.assign({}, schema.properties, { confirm: b('true면 저장 (없으면 미리 보기)') }) }) : schema,
      annotations: { readOnlyHint: !w, destructiveHint: w && /delete|cancel|restart|remove/.test(name) }
    })) } });
  }
  if (msg.method !== 'tools/call') return json(rpcError(msg.id, -32601, '모르는 메서드예요: ' + msg.method));
  const p = msg.params || {};
  const tool = tools.find(t => t[0] === p.name);
  if (!tool) return json(rpcError(msg.id, -32602, TOOLS.some(t => t[0] === p.name) ? '이 토큰은 읽기만 할 수 있어요.' : '모르는 도구예요: ' + p.name));
  const args = Object.assign({}, p.arguments || {});
  const confirm = tool[2] && args.confirm === true;
  const body = Object.assign(args, { action: tool[1] });
  const device = 'agent:' + agent.name;
  try {
    const { result, mails } = await run(env, srv => srv.handleAgent_(body, agent.member, device),
      { who: agent.member + ' (' + device + ')', dry: tool[2] && !confirm });
    if (mails) ctx.waitUntil(flushOutbox(env));
    if (!result.ok) return json({ jsonrpc: '2.0', id: msg.id, result: text(result, result.code !== 'confirm') });
    delete result.ok;
    const out = tool[2] && !confirm
      ? { preview: true, saved: false, note: '아직 저장하지 않았어요. 사람에게 확인받은 뒤 같은 인자에 confirm: true를 붙여 다시 부르세요.', result }
      : result;
    return json({ jsonrpc: '2.0', id: msg.id, result: text(out) });
  } catch (e) {
    console.error(e && e.stack || e);
    return json({ jsonrpc: '2.0', id: msg.id, result: text({ error: '서버에서 문제가 생겼어요.' }, true) });
  }
}

// the same 감사로그 row the desktop door writes (desk.js)
const audit = (env, who, action, id, after, at) => env.DB.prepare("INSERT INTO logs (book, tab, row, at) VALUES ('db', '감사로그', ?, ?)")
  .bind(JSON.stringify([at, who, 'desktop', action, '에이전트', id, '', after ? JSON.stringify(after) : '']), at);

/** desk ops for the desktop app (managers): agent_list · agent_create {name, member, scope, days} · agent_revoke {id}. */
export async function agentOps(env, body, member, who) {
  if (!member || !member.manager) return { ok: false, error: '에이전트 연결은 매니저만 관리해요.', code: 'not_manager' };
  await agentTable(env);
  const now = new Date();
  if (body.op === 'agent_list') {
    const rows = (await env.DB.prepare('SELECT id, name, member, scope, created_at, created_by, expires_at, last_used, revoked_at FROM agent_tokens ORDER BY created_at DESC').all()).results;
    return { ok: true, agents: rows };
  }
  if (body.op === 'agent_create') {
    const name = String(body.name || '').trim().slice(0, 60);
    if (!name) return { ok: false, error: '이름을 넣어 주세요.', code: 'rule' };
    const cfg = await env.DB.prepare("SELECT text FROM files WHERE id = 'config'").first();
    const members = cfg ? (JSON.parse(cfg.text).members || []) : [];
    if (!members.some(m => m.name === body.member)) return { ok: false, error: '연구실 구성원을 골라 주세요.', code: 'rule' };
    const days = Math.min(365, Math.max(1, parseInt(body.days, 10) || 90));
    const bytes = crypto.getRandomValues(new Uint8Array(32));
    const token = 'lab_' + btoa(String.fromCharCode(...bytes)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
    const row = { id: crypto.randomUUID().slice(0, 8), name, member: body.member, scope: body.scope === 'write' ? 'write' : 'read',
                  created_at: now.toISOString(), created_by: who, expires_at: new Date(now.getTime() + days * 86400000).toISOString() };
    await env.DB.batch([
      env.DB.prepare('INSERT INTO agent_tokens (id, name, member, scope, hash, created_at, created_by, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)')
        .bind(row.id, row.name, row.member, row.scope, await sha256(token), row.created_at, row.created_by, row.expires_at),
      audit(env, who, '에이전트 연결 만들기', row.id, { name, member: row.member, scope: row.scope, expires_at: row.expires_at }, row.created_at)
    ]);
    return { ok: true, agent: row, token };   // the token is shown this once only
  }
  if (body.op === 'agent_revoke') {
    const r = await env.DB.prepare('UPDATE agent_tokens SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL').bind(now.toISOString(), String(body.id || '')).run();
    if (!r.meta.changes) return { ok: false, error: '이미 꺼졌거나 없는 연결이에요.', code: 'gone' };
    await audit(env, who, '에이전트 연결 끄기', String(body.id), null, now.toISOString()).run();
    return { ok: true };
  }
  return null;
}
