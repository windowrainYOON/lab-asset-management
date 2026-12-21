/* The desktop app's door (POST /api/desk, Authorization: Bearer <Google access token of a member>).
 * The desktop keeps treating each data book like a Google Sheet: it reads whole books, and writes
 * Sheets API batchUpdate requests, which are applied here to the tab grids.
 *
 * ops: versions → {revs: {book: rev}}
 *      book {book} → {rev, tabs: [{title, sheetId, v, n}]}
 *      batch {book, requests} → {rev}
 *      file {id, name, text} → {ver} (settings JSON = id config, stock index = id stock, catalog)
 *      file_get {id: config} → {text, ver}: the shared settings live only here (every Mac reads them)
 *      duty_layout {layout, project, tasks, …} → {project, tasks}: 당번 turns laid out by server/Duty.gs (nothing saved)
 *      agent_list · agent_create {name, member, scope, days} → {token} · agent_revoke {id}: managers (mcp.js)
 *
 * Stock files (Dropbox, 2026-12-17): every Mac reads its copy here; edits wait in the db tab '재고 수정'
 * until the Mac holding the sync lease writes them into the Dropbox files (desktop core/stock_sync.py).
 *      stock_list → {files: [{id, name, folder, ver, rev, synced_at}], lease, synced}
 *      stock_get {id} → {id, name, folder, ver, data (base64)}
 *      stock_push {file_id, ops} → queue edits (상태 대기)
 *      stock_pending → {edits: [{id, file_id, op, who, src, at, state, cur}]}
 *      stock_lease {mac, name} → {granted, lease}: one syncing Mac at a time, for 3 minutes
 *      stock_put {mac, files, removed, done, conflicts} → the lease holder's sync result
 *      stock_resolve {id, pick: 'dropbox'|'mine'} → the editor, the file's owner or a manager
 */
import { agentOps } from './mcp.js';

const EDITS_TAB = '재고 수정';
const EDITS_HEAD = ['ID', '파일', '수정', '누가', '어디서', '언제', '상태', 'Dropbox 값'];
const EDIT_KEYS = { ID: 'id', '파일': 'file_id', '수정': 'op', '누가': 'who', '어디서': 'src', '언제': 'at', '상태': 'state', 'Dropbox 값': 'cur' };
const LEASE_MS = 3 * 60 * 1000;

/** Read the edit queue, let change(rows) edit the list of {id, file_id, op (object), who, src, at, state, cur},
 * and write it back (again on fresh data when someone else wrote first). Returns change's result. */
export async function changeEdits(env, who, change) {
  for (let attempt = 0; ; attempt++) {
    const t = await env.DB.prepare("SELECT grid, ver FROM tabs WHERE book = 'db' AND tab = ?").bind(EDITS_TAB).first();
    const g = t ? JSON.parse(t.grid) : { v: [EDITS_HEAD.slice()], n: {} };
    const head = (g.v[0] || []).map(String);
    for (const h of EDITS_HEAD) if (!head.includes(h)) head.push(h);
    const rows = g.v.slice(1).filter(r => r.some(c => c !== '' && c !== null)).map(r => {
      const o = {};
      head.forEach((h, i) => { if (EDIT_KEYS[h]) o[EDIT_KEYS[h]] = r[i] === undefined || r[i] === null ? '' : String(r[i]); });
      try { o.op = JSON.parse(o.op || '{}'); } catch (e) { o.op = {}; }
      return o;
    });
    const before = JSON.stringify(rows);
    const result = await change(rows);
    if (JSON.stringify(rows) === before) return result;
    const v = [head].concat(rows.map(o => head.map(h => (EDIT_KEYS[h] === 'op' ? JSON.stringify(o.op) : String(o[EDIT_KEYS[h]] ?? '')))));
    const at = new Date().toISOString();
    const st = t
      ? env.DB.prepare("UPDATE tabs SET grid = ?, ver = ?, updated_at = ?, updated_by = ? WHERE book = 'db' AND tab = ?")
        .bind(JSON.stringify({ v, n: g.n || {} }), t.ver + 1, at, who, EDITS_TAB)
      : env.DB.prepare("INSERT INTO tabs (book, tab, pos, grid, ver, updated_at, updated_by) VALUES ('db', ?, (SELECT COALESCE(MAX(pos), -1) + 1 FROM tabs WHERE book = 'db'), ?, 1, ?, ?)")
        .bind(EDITS_TAB, JSON.stringify({ v, n: {} }), at, who);
    try { await st.run(); return result; } catch (e) {
      if (attempt < 4 && /conflict|UNIQUE/.test(String(e && e.message || e))) continue;
      throw e;
    }
  }
}

export const MISSING = '(행을 못 찾음)';
/** "Keep my edit": over what Excel wrote, or, when its row is gone, as a new row at the end. */
export function pickMine(op, cur) {
  if (cur === MISSING && op.op === 'set' && op.anchor) {
    return { op: 'append_row', sheet: op.sheet, values: { [op.anchor[0]]: op.anchor[1], [op.col]: op.value } };
  }
  return Object.assign({}, op, { force: true });
}

const cellOf = o => (o.op && o.op.op === 'set' ? [o.file_id, o.op.sheet, o.op.row, o.op.col].join('|') : '');

/** Add edits to the queue; a waiting edit of the same cell takes the new value (its 'old' stays). */
export function queueEdits(rows, fileId, ops, who, src, at) {
  const ids = [];
  for (const op of ops) {
    const o = { id: crypto.randomUUID().slice(0, 8), file_id: fileId, op, who, src, at, state: '대기', cur: '' };
    const same = cellOf(o) && rows.find(r => r.state === '대기' && cellOf(r) === cellOf(o));
    if (same) { same.op = Object.assign({}, op, { old: same.op.old }); same.who = who; same.src = src; same.at = at; ids.push(same.id); }
    else { rows.push(o); ids.push(o.id); }
  }
  return ids;
}

async function getProp(env, k) {
  const r = await env.DB.prepare('SELECT v FROM props WHERE k = ?').bind(k).first();
  return r ? r.v : null;
}

/** The sync lease: granted when free, run out, or already this Mac's (compare-and-swap on the props row). */
async function takeLease(env, mac, name) {
  const now = Date.now();
  const old = await getProp(env, 'STOCK_LEASE');
  let cur = null;
  try { cur = old && JSON.parse(old); } catch (e) { cur = null; }
  if (cur && cur.mac !== mac && cur.until > now) return { granted: false, lease: cur };
  const next = { mac, name, until: now + LEASE_MS };
  const r = old === null
    ? await env.DB.prepare("INSERT OR IGNORE INTO props (k, v) VALUES ('STOCK_LEASE', ?)").bind(JSON.stringify(next)).run()
    : await env.DB.prepare("UPDATE props SET v = ? WHERE k = 'STOCK_LEASE' AND v = ?").bind(JSON.stringify(next), old).run();
  if (!r.meta.changes) return { granted: false, lease: JSON.parse(await getProp(env, 'STOCK_LEASE') || 'null') };
  return { granted: true, lease: next };
}

let tokens = new Map();     // access token -> {email, until}

/** The member e-mail of a Google access token made for the desktop app, else ''. */
async function tokenEmail(env, token) {
  const hit = tokens.get(token);
  if (hit && hit.until > Date.now()) return hit.email;
  const r = await fetch('https://oauth2.googleapis.com/tokeninfo?access_token=' + encodeURIComponent(token));
  if (!r.ok) return '';
  const t = await r.json();
  const apps = String(env.DESKTOP_CLIENT_ID || '').split(',').filter(Boolean);
  if (!apps.includes(t.azp || t.aud) || !t.email || String(t.email_verified) !== 'true') return '';
  if (tokens.size > 200) tokens = new Map();
  const email = String(t.email).toLowerCase();
  tokens.set(token, { email, until: Date.now() + Math.min(+t.expires_in || 0, 3600) * 1000 });
  return email;
}

/** Stable sheet id for a tab title (the desktop only uses it inside one read-then-write). */
export function sheetId(title) {
  let h = 7;
  for (const ch of title) h = (h * 31 + ch.codePointAt(0)) % 2000000000;
  return h + 1;
}

const rev = rows => rows.map(r => r.tab + ':' + r.ver).join('|');

function cellValue(cd) {
  const u = cd.userEnteredValue;
  if (!u) return '';
  if ('stringValue' in u) return u.stringValue;
  if ('formulaValue' in u) return u.formulaValue;
  if ('boolValue' in u) return u.boolValue;
  if ('numberValue' in u) {
    const kind = cd.userEnteredFormat && cd.userEnteredFormat.numberFormat && cd.userEnteredFormat.numberFormat.type;
    if (kind === 'DATE' || kind === 'DATE_TIME' || kind === 'TIME') {
      // Sheets serial day number (1899-12-30 = 0), wall time: kept as {d: 'YYYY-MM-DDTHH:MM:SS'}
      const ms = Math.round(u.numberValue * 86400000) + Date.UTC(1899, 11, 30);
      return { d: new Date(ms).toISOString().slice(0, 19) };
    }
    return u.numberValue;
  }
  return '';
}

/** Apply Sheets batchUpdate requests to {title: {v, n}} grids (in tab order). Unknown kinds are refused. */
export function applyRequests(tabs, requests) {
  const byId = new Map(tabs.map(t => [sheetId(t.title), t]));
  const get = id => { const t = byId.get(id); if (!t) throw new Error('no sheet ' + id); return t; };
  for (const req of requests) {
    const [kind] = Object.keys(req);
    const q = req[kind];
    if (kind === 'appendDimension' || kind === 'updateDimensionProperties') continue;   // grids grow by themselves
    if (kind === 'addSheet') {
      const t = { title: q.properties.title, v: [], n: {}, isNew: true };
      if (tabs.some(x => x.title === t.title)) throw new Error('sheet exists ' + t.title);
      tabs.splice(q.properties.index ?? tabs.length, 0, t);
      byId.set(q.properties.sheetId, t);
    } else if (kind === 'deleteSheet') {
      const t = get(q.sheetId);
      tabs.splice(tabs.indexOf(t), 1);
      t.deleted = true;
    } else if (kind === 'updateSheetProperties') {
      if (q.properties.title) get(q.properties.sheetId).rename = q.properties.title;
    } else if (kind === 'updateCells') {
      const t = get(q.start.sheetId);
      const fields = String(q.fields || 'userEnteredValue');
      (q.rows || []).forEach((row, i) => (row.values || []).forEach((cd, j) => {
        const r = q.start.rowIndex + i, c = q.start.columnIndex + j;
        if (/userEnteredValue/.test(fields)) {
          while (t.v.length <= r) t.v.push([]);
          while (t.v[r].length <= c) t.v[r].push('');
          t.v[r][c] = cellValue(cd);
        }
        if (/\bnote\b/.test(fields)) {
          const k = (r + 1) + ':' + (c + 1);
          if (cd.note) t.n[k] = cd.note; else delete t.n[k];
        }
      }));
      t.dirty = true;
    } else if (kind === 'insertDimension' || kind === 'deleteDimension') {
      const t = get(q.range.sheetId);
      const { startIndex: s, endIndex: e, dimension } = q.range;
      const k = e - s;
      const moveNotes = f => { const n = {}; for (const [key, v] of Object.entries(t.n)) { const m = f(...key.split(':').map(Number)); if (m) n[m] = v; } t.n = n; };
      if (dimension === 'ROWS') {
        if (kind === 'insertDimension') { t.v.splice(s, 0, ...Array.from({ length: k }, () => [])); moveNotes((r, c) => (r > s ? (r + k) : r) + ':' + c); }
        else { t.v.splice(s, k); moveNotes((r, c) => (r <= s ? r + ':' + c : r > e ? (r - k) + ':' + c : null)); }
      } else {
        for (const row of t.v) { if (kind === 'insertDimension') row.splice(s, 0, ...Array(k).fill('')); else row.splice(s, k); }
        moveNotes((r, c) => (kind === 'insertDimension' ? r + ':' + (c > s ? c + k : c) : c <= s ? r + ':' + c : c > e ? r + ':' + (c - k) : null));
      }
      t.dirty = true;
    } else throw new Error('unsupported request ' + kind);
  }
  return tabs;
}

/** Google 계정 tab rows [account, name, linked at, device]: unlink accounts, follow renames, drop removed members. */
export function editLinks(rows, { unlink = [], renames = [], removed = [] }) {
  const gone = new Set(unlink.map(e => String(e).toLowerCase()));
  const to = new Map(renames);
  return rows.filter(r => !gone.has(String(r[0] || '').toLowerCase()) && !removed.includes(r[1]))
    .map(r => to.has(r[1]) ? [r[0], to.get(r[1])].concat(r.slice(2)) : r);
}

async function readBook(env, book) {
  const rows = (await env.DB.prepare('SELECT tab, pos, grid, ver FROM tabs WHERE book = ? ORDER BY pos').bind(book).all()).results;
  return rows;
}

export const PIN_HIDDEN = 'server';
const SECRET_PROPS = ['ENTRY_SECRET', 'SDM_KEY', 'SDM_MAC_KEY'];
const managers = c => (c.members || []).filter(m => m && m.manager).length;

/** The settings JSON as the Macs get it: the lab password's salt and hash stay on the server
 * (hash = 'server' so the desktop still sees "a password is set"). */
export function hidePin(text) {
  let cfg;
  try { cfg = JSON.parse(text); } catch (e) { return text; }
  const pin = cfg && cfg.webapp && cfg.webapp.pin;
  if (!pin || !pin.hash) return text;
  cfg.webapp = Object.assign({}, cfg.webapp, { pin: Object.assign({}, pin, { salt: '', hash: PIN_HIDDEN }) });
  return JSON.stringify(cfg);
}

/** The settings JSON a Mac sends, merged with the server's copy → {text, kept} or {error}.
 * Keeps what only the server makes; only a manager changes the members list and the web app password;
 * a change that leaves no manager is refused. */
export function mergeConfig(oldText, newText, manager) {
  const cfg = JSON.parse(newText);
  let old = null;
  try { old = oldText ? JSON.parse(oldText) : null; } catch (e) { old = null; }
  const kept = [];
  const o = old || {};
  if (o.notice_vote && o.notice_vote.key && !(cfg.notice_vote && cfg.notice_vote.key)) {
    cfg.notice_vote = Object.assign({}, cfg.notice_vote, { key: o.notice_vote.key });
  }
  const oldPin = o.webapp && o.webapp.pin;
  if (cfg.webapp && cfg.webapp.pin && cfg.webapp.pin.hash === PIN_HIDDEN) {   // the copy the Mac got from file_get
    cfg.webapp = Object.assign({}, cfg.webapp, { pin: oldPin || null });
  }
  if (old && !manager) {
    for (const k of ['members', 'webapp']) {
      if (JSON.stringify(cfg[k] ?? null) !== JSON.stringify(o[k] ?? null)) kept.push(k);
      if (k in o) cfg[k] = o[k]; else delete cfg[k];
    }
  }
  if (old && managers(o) > 0 && managers(cfg) === 0) {
    return { error: '매니저가 한 명은 있어야 해요. 다른 사람을 먼저 매니저로 정해 주세요.' };
  }
  cfg.webapp = Object.assign({}, cfg.webapp, { stock_index: 'stock' });   // the index the desktop sends here
  return { text: JSON.stringify(cfg), kept };
}

export async function desk(request, env, run) {
  const json = (o, s) => new Response(JSON.stringify(o), { status: s || 200, headers: { 'Content-Type': 'application/json; charset=utf-8' } });
  const token = (request.headers.get('Authorization') || '').replace(/^Bearer\s+/i, '');
  // local testing only (wrangler dev, .dev.vars): token "dev" = DEV_DESK_EMAIL
  const local = /^(localhost|127\.0\.0\.1)$/.test(new URL(request.url).hostname);
  const email = local && env.DEV_DESK_EMAIL && token === 'dev' ? env.DEV_DESK_EMAIL : token && await tokenEmail(env, token);
  if (!email) return json({ ok: false, error: 'Google 로그인을 확인하지 못했어요.', code: 'auth' }, 401);
  const cfgRow = await env.DB.prepare("SELECT text FROM files WHERE id = 'config'").first();
  const members = cfgRow ? (JSON.parse(cfgRow.text).members || []) : [];
  // Before the first settings file arrives only the lab owner account may send it; after that, members.
  let member = members.find(m => String(m.email || '').toLowerCase() === email);
  if (!member) {   // a Google account linked on a phone (db tab 'Google 계정': account, name, …, 상태); '대기' = not approved yet
    const t = await env.DB.prepare("SELECT grid FROM tabs WHERE book = 'db' AND tab = 'Google 계정'").first();
    const g = t && JSON.parse(t.grid).v;
    const st = g ? (g[0] || []).indexOf('상태') : -1;
    const row = g && g.slice(1).find(r => String(r[0] || '').toLowerCase() === email && !(st >= 0 && r[st] === '대기'));
    member = row && members.find(m => m.name === row[1]);
  }
  // The lab owner account is always a manager here: the way back when no manager is left (README 복구).
  const owner = !!env.OWNER_EMAIL && email === String(env.OWNER_EMAIL).toLowerCase();
  if (owner && member) member = Object.assign({}, member, { manager: true });
  const manager = owner || !!(member && member.manager);
  if (!cfgRow && !owner && email !== String(env.DEV_DESK_EMAIL || '').toLowerCase()) {
    return json({ ok: false, error: '처음 설정은 연구실 주인 계정으로 보내 주세요.', code: 'not_owner' }, 403);
  }
  if (cfgRow && !member && !owner) return json({ ok: false, error: '연구실 구성원 목록에 없는 계정이에요: ' + email, code: 'not_member' }, 403);
  const who = member ? member.name : email;
  const body = await request.json();
  const at = new Date().toISOString();

  if (/^agent_/.test(body.op)) {
    const out = await agentOps(env, body, member, who);
    if (out) return json(out, out.ok ? 200 : 403);
  }
  // 당번 layout (2026-12-18): the one place turns are laid out; the desktop app sends its project and tasks
  if (body.op === 'duty_layout') {
    const { result } = await run(env, s => { try { return { ok: true, ...s.dutyLayout_(body) }; } catch (e) { return { ok: false, error: e.message || String(e), code: e.code || 'server' }; } }, { dry: true });
    return json(result, result.ok ? 200 : 400);
  }
  if (body.op === 'versions') {
    const rows = (await env.DB.prepare('SELECT book, tab, ver FROM tabs ORDER BY book, pos').all()).results;
    const revs = {};
    for (const r of rows) revs[r.book] = (revs[r.book] ? revs[r.book] + '|' : '') + r.tab + ':' + r.ver;
    return json({ ok: true, revs });
  }
  if (body.op === 'book') {
    const rows = await readBook(env, body.book);
    return json({ ok: true, rev: rev(rows), tabs: rows.map(r => Object.assign({ title: r.tab, sheetId: sheetId(r.tab) }, JSON.parse(r.grid))) });
  }
  if (body.op === 'batch') {
    for (let attempt = 0; ; attempt++) {
      const rows = await readBook(env, body.book);
      const tabs = rows.map(r => Object.assign({ title: r.tab, ver: r.ver }, JSON.parse(r.grid)));
      const all = tabs.slice();
      try { applyRequests(tabs, body.requests || []); } catch (e) { return json({ ok: false, error: String(e.message || e), code: 'bad_request' }, 400); }
      const st = [];
      for (const t of all.concat(tabs.filter(x => x.isNew))) {
        if (t.deleted) { st.push(env.DB.prepare('DELETE FROM tabs WHERE book = ? AND tab = ?').bind(body.book, t.title)); continue; }
        const pos = tabs.indexOf(t);
        const grid = JSON.stringify({ v: t.v, n: t.n });
        if (t.isNew) st.push(env.DB.prepare('INSERT INTO tabs (book, tab, pos, grid, ver, updated_at, updated_by) VALUES (?, ?, ?, ?, 1, ?, ?)').bind(body.book, t.rename || t.title, pos, grid, at, who));
        else if (t.dirty || t.rename || pos !== rows.find(r => r.tab === t.title).pos) {
          st.push(env.DB.prepare('UPDATE tabs SET tab = ?, pos = ?, grid = ?, ver = ?, updated_at = ?, updated_by = ? WHERE book = ? AND tab = ?')
            .bind(t.rename || t.title, pos, grid, t.ver + 1, at, who, body.book, t.title));
        }
      }
      try {
        if (st.length) await env.DB.batch(st);
        return json({ ok: true, rev: rev(await readBook(env, body.book)) });
      } catch (e) {
        if (attempt < 4 && /conflict|UNIQUE/.test(String(e && e.message || e))) continue;
        throw e;
      }
    }
  }
  if (body.op === 'links') {
    const t = await env.DB.prepare("SELECT grid FROM tabs WHERE book = 'db' AND tab = 'Google 계정'").first();
    const rows = t ? JSON.parse(t.grid).v.slice(1) : [];
    const st = t ? (JSON.parse(t.grid).v[0] || []).indexOf('상태') : -1;
    return json({ ok: true, links: rows.filter(r => r[0]).map(r => ({ email: r[0], name: r[1], at: r[2] || '', device: r[3] || '',
      state: st >= 0 && r[st] === '대기' ? '대기' : '' })) });
  }
  // unlink: managers only (the 구성원 관리 popover). relink: renames / removed members when 구성원 관리 is saved.
  if (body.op === 'unlink' || body.op === 'relink') {
    if (body.op === 'unlink' && !manager) return json({ ok: false, error: '연결은 매니저만 끊을 수 있어요.', code: 'not_manager' }, 403);
    const edit = body.op === 'unlink' ? { unlink: [String(body.email || '')] }
      : { renames: (body.renames || []).map(p => [String(p[0]), String(p[1])]), removed: (body.removed || []).map(String) };
    for (let attempt = 0; ; attempt++) {
      const t = await env.DB.prepare("SELECT grid, ver FROM tabs WHERE book = 'db' AND tab = 'Google 계정'").first();
      if (!t) return json({ ok: true, changed: 0 });
      const g = JSON.parse(t.grid);
      const rows = editLinks(g.v.slice(1), edit);
      const changed = JSON.stringify(rows) !== JSON.stringify(g.v.slice(1));
      if (!changed) return json({ ok: true, changed: 0 });
      const before = g.v.length - 1;
      g.v = [g.v[0]].concat(rows);
      const audit = [at, who, 'desktop', 'Google 연결 ' + (body.op === 'unlink' ? '끊기' : '이름 반영'), 'Google 계정', '', JSON.stringify(edit), String(rows.length) + '/' + before];
      try {
        await env.DB.batch([
          env.DB.prepare("UPDATE tabs SET grid = ?, ver = ?, updated_at = ?, updated_by = ? WHERE book = 'db' AND tab = 'Google 계정'").bind(JSON.stringify(g), t.ver + 1, at, who),
          env.DB.prepare("INSERT INTO logs (book, tab, row, at) VALUES ('db', '감사로그', ?, ?)").bind(JSON.stringify(audit), at)]);
        return json({ ok: true, changed: before - rows.length || 1 });
      } catch (e) {
        if (attempt < 4 && /conflict/.test(String(e && e.message || e))) continue;
        throw e;
      }
    }
  }
  if (body.op === 'dump') {   // weekly copy on the Mac: everything but the logs, cache and secrets (keys, password hash)
    const [tabs, files, props] = await env.DB.batch([
      env.DB.prepare('SELECT book, tab, pos, grid, ver, updated_at, updated_by FROM tabs ORDER BY book, pos'),
      env.DB.prepare("SELECT id, name, mime, text, ver, updated_at FROM files WHERE id NOT LIKE 'calendar:%'"),
      env.DB.prepare('SELECT k, v FROM props')]);
    return json({ ok: true, at, tabs: tabs.results,
      files: files.results.map(f => (f.id === 'config' ? Object.assign({}, f, { text: hidePin(f.text) }) : f)),
      props: props.results.filter(p => !SECRET_PROPS.includes(p.k)) });
  }
  if (body.op === 'file') {
    const id = String(body.id || '');
    if (!/^(config|stock|catalog)$/.test(id)) return json({ ok: false, error: 'unknown file', code: 'bad_request' }, 400);
    let text = String(body.text || '');
    const old = await env.DB.prepare('SELECT text, ver FROM files WHERE id = ?').bind(id).first();
    let kept = [];
    if (id === 'config') {
      const m = mergeConfig(old && old.text, text, manager);
      if (m.error) return json({ ok: false, error: m.error, code: 'rule' }, 409);
      text = m.text; kept = m.kept;
    }
    if (old && old.text === text) return json({ ok: true, same: true, ver: old.ver, kept });
    const st = [env.DB.prepare("INSERT INTO files (id, name, mime, text, ver, updated_at) VALUES (?, ?, 'application/json', ?, 1, ?) " +
      'ON CONFLICT(id) DO UPDATE SET name = excluded.name, text = excluded.text, ver = files.ver + 1, updated_at = excluded.updated_at')
      .bind(id, String(body.name || id), text, at)];
    // the settings before this change (tab = 'config:<who changed it>'), to go back to (README 복구)
    if (id === 'config' && old) st.push(env.DB.prepare("INSERT INTO logs (book, tab, row, at) VALUES ('files', ?, ?, ?)").bind('config:' + who, old.text, at));
    await env.DB.batch(st);
    return json({ ok: true, ver: old ? old.ver + 1 : 1, kept });
  }
  if (body.op === 'file_get') {   // the shared settings live here (2026-12-17): every Mac reads them
    const id = String(body.id || '');
    if (id !== 'config') return json({ ok: false, error: 'unknown file', code: 'bad_request' }, 400);
    const row = await env.DB.prepare('SELECT text, ver FROM files WHERE id = ?').bind(id).first();
    return json({ ok: true, text: row ? hidePin(row.text) : '', ver: row ? row.ver : 0 });
  }
  if (String(body.op || '').startsWith('stock_')) return json(await stockOp(env, body, member, who, at), 200);
  return json({ ok: false, error: 'unknown op', code: 'bad_request' }, 400);
}

async function stockOp(env, body, member, who, at) {
  const lease = async () => JSON.parse(await getProp(env, 'STOCK_LEASE') || 'null');
  if (body.op === 'stock_list') {
    const files = (await env.DB.prepare('SELECT id, name, folder, ver, rev, synced_at FROM stock_files ORDER BY id').all()).results;
    return { ok: true, files, lease: await lease(), synced: await getProp(env, 'STOCK_SYNCED') || '' };
  }
  if (body.op === 'stock_get') {
    const f = await env.DB.prepare('SELECT id, name, folder, ver, data FROM stock_files WHERE id = ?').bind(String(body.id || '')).first();
    return f ? Object.assign({ ok: true }, f) : { ok: false, error: '서버에 없는 재고 파일이에요: ' + body.id, code: 'gone' };
  }
  if (body.op === 'stock_push') {
    const ops = Array.isArray(body.ops) ? body.ops : [];
    if (!body.file_id || !ops.length) return { ok: false, error: 'no edits', code: 'bad_request' };
    const ids = await changeEdits(env, who, rows => queueEdits(rows, String(body.file_id), ops, who, 'desktop', at));
    return { ok: true, ids };
  }
  if (body.op === 'stock_pending') {
    const edits = await changeEdits(env, who, rows => rows.map(r => Object.assign({}, r)));
    return { ok: true, edits, lease: await lease(), synced: await getProp(env, 'STOCK_SYNCED') || '' };
  }
  if (body.op === 'stock_lease') {
    return Object.assign({ ok: true }, await takeLease(env, String(body.mac || ''), String(body.name || who)));
  }
  if (body.op === 'stock_put') {
    const l = await lease();
    if (!l || l.mac !== String(body.mac || '') || l.until < Date.now()) return { ok: false, error: '동기화 담당권이 없어요.', code: 'lease' };
    const st = [];
    for (const f of body.files || []) {
      st.push(env.DB.prepare('INSERT INTO stock_files (id, name, folder, data, rev, ver, synced_at) VALUES (?, ?, ?, ?, ?, 1, ?) ' +
        'ON CONFLICT(id) DO UPDATE SET name = excluded.name, folder = excluded.folder, data = excluded.data, rev = excluded.rev, ' +
        'ver = stock_files.ver + 1, synced_at = excluded.synced_at')
        .bind(String(f.id), String(f.name || ''), String(f.folder || ''), String(f.data || ''), String(f.rev || ''), at));
    }
    for (const id of body.removed || []) st.push(env.DB.prepare('DELETE FROM stock_files WHERE id = ?').bind(String(id)));
    st.push(env.DB.prepare("INSERT INTO props (k, v) VALUES ('STOCK_SYNCED', ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v").bind(at));
    await env.DB.batch(st);
    const done = new Set((body.done || []).map(String));
    const conflicts = new Map((body.conflicts || []).map(c => [String(c.id), String(c.cur ?? '')]));
    if (done.size || conflicts.size) {
      await changeEdits(env, who, rows => {
        for (let i = rows.length - 1; i >= 0; i--) if (done.has(rows[i].id)) rows.splice(i, 1);
        for (const r of rows) if (conflicts.has(r.id)) { r.state = '충돌'; r.cur = conflicts.get(r.id); }
      });
    }
    return { ok: true, synced: at };
  }
  if (body.op === 'stock_resolve') {
    const cfg = await env.DB.prepare("SELECT text FROM files WHERE id = 'config'").first();
    const cats = cfg ? (JSON.parse(cfg.text).categories || {}) : {};
    return changeEdits(env, who, rows => {
      const r = rows.find(x => x.id === String(body.id || ''));
      if (!r || r.state !== '충돌') return { ok: false, error: '이미 정리된 충돌이에요.', code: 'gone' };
      const owner = ((cats[r.file_id] || {}).owner || {}).name;
      if (!(member && member.manager) && r.who !== who && owner !== who) return { ok: false, error: '수정한 사람, 파일 담당자, 매니저만 고를 수 있어요.', code: 'rule' };
      if (body.pick === 'mine') { r.op = pickMine(r.op, r.cur); r.state = '대기'; r.cur = ''; }
      else rows.splice(rows.indexOf(r), 1);
      return { ok: true, id: r.id, pick: body.pick === 'mine' ? 'mine' : 'dropbox' };
    });
  }
  return { ok: false, error: 'unknown op', code: 'bad_request' };
}
