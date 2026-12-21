/* Lab web app on Cloudflare: the phone screens (static files in ../web) + /api (the server rules in
 * ../server/*.gs, run on D1 data) + crons (briefing, mails, calendar copy). */
import { makeServer } from './server.gen.js';
import { Snapshot } from './gas.js';
import { desk } from './desk.js';
import { mcp } from './mcp.js';
import { verifyIdToken, ownerStart, ownerCallback, flushOutbox, refreshCalendars } from './google.js';

const snap = new Snapshot();

/** Run fn(server) on fresh data and write what it changed. Runs again when another write got there first. */
export async function run(env, fn, opts = {}) {
  for (let attempt = 0; ; attempt++) {
    await snap.refresh(env.DB);
    const gas = snap.open();
    gas.verifiedEmail = opts.email || '';
    gas.ownerEmail = String(env.OWNER_EMAIL || '').toLowerCase();
    const result = fn(makeServer(gas.services()));
    const writes = gas.statements(env.DB, opts.who || '');
    if (!writes.length || opts.dry) return { result, mails: 0 };   // dry: an agent's preview, nothing saved
    try {
      await env.DB.batch(writes);
      return { result, mails: gas.outbox.length };
    } catch (e) {
      if (attempt < 4 && /conflict|UNIQUE/.test(String(e && e.message || e))) continue;
      throw e;
    }
  }
}

const json = (obj, status) => new Response(JSON.stringify(obj), { status: status || 200,
  headers: { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' } });

async function api(request, env, ctx) {
  let body;
  try { body = JSON.parse(await request.text() || '{}'); } catch (e) { return json({ ok: false, error: '요청을 읽지 못했어요.', code: 'bad_request' }); }
  if (!body || typeof body !== 'object') return json({ ok: false, error: '요청을 읽지 못했어요.', code: 'bad_request' });
  let email = '';
  if (body.action === 'google') {
    // local testing only (wrangler dev + .dev.vars DEV_GOOGLE_EMAIL): credential "dev" signs in as that address
    const local = /^(localhost|127\.0\.0\.1)$/.test(new URL(request.url).hostname);
    email = local && env.DEV_GOOGLE_EMAIL && body.credential === 'dev' ? env.DEV_GOOGLE_EMAIL
      : await verifyIdToken(body.credential, [env.GOOGLE_CLIENT_ID]);
    if (!email) return json({ ok: false, error: 'Google 로그인을 확인하지 못했어요. 다시 해 주세요.', code: 'google' });
  }
  try {
    const { result, mails } = await run(env, s => s.handle_(body), { email, who: String(body.member || '') });
    if (mails) ctx.waitUntil(flushOutbox(env));
    return json(result);
  } catch (e) {
    console.error(e && e.stack || e);
    return json({ ok: false, error: '서버에서 문제가 생겼어요. 잠시 뒤 다시 해 주세요.', code: 'server' });
  }
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (url.pathname === '/api') {
      if (request.method === 'GET') return json({ ok: true, app: 'lab-webapp', time: new Date().toISOString() });
      if (request.method === 'POST') return api(request, env, ctx);
    }
    if (url.pathname === '/api/desk' && request.method === 'POST') {
      try { return await desk(request, env, run); } catch (e) {
        console.error(e && e.stack || e);
        return json({ ok: false, error: String(e && e.message || e), code: 'server' }, 500);
      }
    }
    if (url.pathname === '/mcp') return mcp(request, env, ctx, run, flushOutbox);
    if (url.pathname === '/js/config.js') {
      let js = 'window.LAB_CONFIG = ' + JSON.stringify({ apiUrl: '/api', googleClientId: env.GOOGLE_CLIENT_ID || '' }) + ';';
      if (env.DEV_GOOGLE_EMAIL && /^(localhost|127\.0\.0\.1)$/.test(url.hostname)) {   // local testing: a stand-in Google button
        js += 'window.google={accounts:{id:{initialize:function(o){window.__gsi=o.callback},renderButton:function(e){var b=document.createElement("button");' +
          'b.textContent="Google (local test)";b.id="gsi-dev";b.onclick=function(){window.__gsi({credential:"dev"})};e.appendChild(b)}}}};';
      }
      return new Response(js,
        { headers: { 'Content-Type': 'text/javascript; charset=utf-8', 'Cache-Control': 'no-cache' } });
    }
    if (url.pathname === '/admin/google') return ownerStart(env, url.origin);
    if (url.pathname === '/admin/google/callback') return ownerCallback(env, url.origin, url);
    return env.ASSETS.fetch(request);
  },

  async scheduled(event, env, ctx) {
    const job = async () => {
      if (event.cron === '0 22 * * *') return run(env, s => s.briefingMorning(), { who: 'cron' });   // 07:00 KST
      if (event.cron === '0 */2 * * *') return run(env, s => s.checkBriefings(), { who: 'cron' });
      // every 5 minutes: calendar copy, desktop requests / notices mail, then send the queue
      const { result: ids } = await run(env, s => s.labCalendars_().map(c => c.id).concat(s.HOLIDAY_CALENDARS));
      try { await refreshCalendars(env, ids); } catch (e) { console.error('calendars', String(e)); }
      await run(env, s => s.sendPendingRequestMails(), { who: 'cron' });
      await flushOutbox(env);
    };
    ctx.waitUntil(job());
  }
};
