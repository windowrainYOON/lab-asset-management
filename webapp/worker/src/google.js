/* Google: check a sign-in (ID token), the lab owner's account (Gmail send, Calendar read), the calendar copy. */

const SCOPES = 'openid email https://www.googleapis.com/auth/gmail.send https://www.googleapis.com/auth/calendar.readonly';
let certs = null;           // {keys, until}
let access = null;          // {token, until}

const b64url = s => Uint8Array.from(atob(s.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0));
const utf8b64 = s => btoa(String.fromCharCode(...new TextEncoder().encode(s)));

/** The e-mail of a valid Google ID token for one of `audiences`, else ''. */
export async function verifyIdToken(token, audiences) {
  const parts = String(token || '').split('.');
  if (parts.length !== 3) return '';
  let head, claims;
  try {
    head = JSON.parse(new TextDecoder().decode(b64url(parts[0])));
    claims = JSON.parse(new TextDecoder().decode(b64url(parts[1])));
  } catch (e) { return ''; }
  if (!certs || certs.until < Date.now()) {
    const r = await fetch('https://www.googleapis.com/oauth2/v3/certs');
    const age = +((r.headers.get('cache-control') || '').match(/max-age=(\d+)/) || [0, 3600])[1];
    certs = { keys: (await r.json()).keys, until: Date.now() + age * 1000 };
  }
  const jwk = certs.keys.find(k => k.kid === head.kid);
  if (!jwk || head.alg !== 'RS256') return '';
  const key = await crypto.subtle.importKey('jwk', jwk, { name: 'RSASSA-PKCS1-v1_5', hash: 'SHA-256' }, false, ['verify']);
  const ok = await crypto.subtle.verify('RSASSA-PKCS1-v1_5', key, b64url(parts[2]), new TextEncoder().encode(parts[0] + '.' + parts[1]));
  if (!ok) return '';
  if (!['accounts.google.com', 'https://accounts.google.com'].includes(claims.iss)) return '';
  if (!audiences.includes(claims.aud) || claims.exp * 1000 < Date.now() || !claims.email_verified) return '';
  return String(claims.email).toLowerCase();
}

/** Page that sends the owner to Google to allow mail + calendar (one time). */
export async function ownerStart(env, origin) {
  const state = crypto.randomUUID();
  await env.DB.prepare('INSERT OR REPLACE INTO cache (k, v, until) VALUES (?, ?, ?)').bind('oauth:' + state, '1', Date.now() + 600000).run();
  const q = new URLSearchParams({ client_id: env.GOOGLE_CLIENT_ID, redirect_uri: origin + '/admin/google/callback',
    response_type: 'code', scope: SCOPES, access_type: 'offline', prompt: 'consent', state, login_hint: env.OWNER_EMAIL || '' });
  return Response.redirect('https://accounts.google.com/o/oauth2/v2/auth?' + q, 302);
}

export async function ownerCallback(env, origin, url) {
  const state = url.searchParams.get('state') || '';
  const hit = await env.DB.prepare('DELETE FROM cache WHERE k = ? AND until > ? RETURNING k').bind('oauth:' + state, Date.now()).first();
  if (!hit) return page('시간이 지났어요. 처음부터 다시 해 주세요.');
  const r = await fetch('https://oauth2.googleapis.com/token', { method: 'POST', body: new URLSearchParams({
    code: url.searchParams.get('code') || '', client_id: env.GOOGLE_CLIENT_ID, client_secret: env.GOOGLE_CLIENT_SECRET,
    redirect_uri: origin + '/admin/google/callback', grant_type: 'authorization_code' }) });
  const t = await r.json();
  const email = await verifyIdToken(t.id_token, [env.GOOGLE_CLIENT_ID]);
  // Only the lab owner account may become the sender; anyone else is refused.
  if (!email || email !== String(env.OWNER_EMAIL || '').toLowerCase()) return page('연구실 주인 계정으로 로그인해 주세요.');
  if (!t.refresh_token) return page('권한을 받지 못했어요. 다시 해 주세요.');
  await env.DB.batch([
    env.DB.prepare('INSERT OR REPLACE INTO secrets (k, v) VALUES (?, ?)').bind('owner_refresh', t.refresh_token),
    env.DB.prepare('INSERT OR REPLACE INTO secrets (k, v) VALUES (?, ?)').bind('owner_email', email)]);
  access = null;
  return page('연결했어요. 이제 메일과 캘린더를 이 계정으로 처리해요: ' + email);
}

function page(text) {
  return new Response('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">' +
    '<body style="font:17px -apple-system,sans-serif;padding:40px">' + text.replace(/</g, '&lt;') + '</body>',
  { headers: { 'Content-Type': 'text/html; charset=utf-8' } });
}

async function ownerToken(env) {
  if (access && access.until > Date.now()) return access.token;
  const row = await env.DB.prepare("SELECT v FROM secrets WHERE k = 'owner_refresh'").first();
  if (!row) throw new Error('owner account not connected (/admin/google)');
  const r = await fetch('https://oauth2.googleapis.com/token', { method: 'POST', body: new URLSearchParams({
    refresh_token: row.v, client_id: env.GOOGLE_CLIENT_ID, client_secret: env.GOOGLE_CLIENT_SECRET, grant_type: 'refresh_token' }) });
  const t = await r.json();
  if (!t.access_token) throw new Error('token refresh failed: ' + (t.error || r.status));
  access = { token: t.access_token, until: Date.now() + (t.expires_in - 120) * 1000 };
  return access.token;
}

/** RFC 822 message from the MailApp.sendEmail object the server code makes ({to, subject, body, name}). */
export function mimeOf(m, from) {
  const enc = s => '=?UTF-8?B?' + utf8b64(s) + '?=';
  const lines = [
    'From: ' + (m.name ? enc(m.name) + ' ' : '') + '<' + from + '>',
    'To: ' + m.to,
    m.cc ? 'Cc: ' + m.cc : '',
    m.replyTo ? 'Reply-To: ' + m.replyTo : '',
    'Subject: ' + enc(m.subject || ''),
    'MIME-Version: 1.0',
    'Content-Type: text/plain; charset=UTF-8',
    'Content-Transfer-Encoding: base64'
  ].filter(Boolean);
  return lines.join('\r\n') + '\r\n\r\n' + utf8b64(m.body || '').replace(/.{76}/g, '$&\r\n');
}

/** Send what the requests queued. A message that fails stays for the next cron (up to 5 tries). */
export async function flushOutbox(env) {
  const rows = (await env.DB.prepare('SELECT id, msg, tries FROM outbox WHERE tries < 5 ORDER BY id LIMIT 20').all()).results;
  if (!rows.length) return 0;
  const from = (await env.DB.prepare("SELECT v FROM secrets WHERE k = 'owner_email'").first() || {}).v;
  let sent = 0;
  for (const r of rows) {
    try {
      if (!from) throw new Error('owner account not connected');
      const raw = btoa(String.fromCharCode(...new TextEncoder().encode(mimeOf(JSON.parse(r.msg), from))))
        .replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
      const res = await fetch('https://gmail.googleapis.com/gmail/v1/users/me/messages/send', {
        method: 'POST', headers: { Authorization: 'Bearer ' + await ownerToken(env), 'Content-Type': 'application/json' },
        body: JSON.stringify({ raw }) });
      if (!res.ok) throw new Error('gmail ' + res.status + ' ' + (await res.text()).slice(0, 200));
      await env.DB.prepare('DELETE FROM outbox WHERE id = ?').bind(r.id).run();
      sent++;
    } catch (e) {
      await env.DB.prepare('UPDATE outbox SET tries = tries + 1, error = ? WHERE id = ?').bind(String(e).slice(0, 300), r.id).run();
    }
  }
  return sent;
}

/** Copy the lab calendars + holiday calendars (120 days back, 400 ahead) into files `calendar:<id>`. */
export async function refreshCalendars(env, calendarIds) {
  const token = await ownerToken(env);
  const lo = new Date(Date.now() - 120 * 86400000).toISOString(), hi = new Date(Date.now() + 400 * 86400000).toISOString();
  const at = new Date().toISOString();
  for (const id of calendarIds) {
    const items = [];
    let page = '';
    try {
      do {
        const q = new URLSearchParams({ timeMin: lo, timeMax: hi, singleEvents: 'true', orderBy: 'startTime', maxResults: '2500' });
        if (page) q.set('pageToken', page);
        const r = await fetch('https://www.googleapis.com/calendar/v3/calendars/' + encodeURIComponent(id) + '/events?' + q,
          { headers: { Authorization: 'Bearer ' + token } });
        if (!r.ok) throw new Error('calendar ' + r.status);
        const j = await r.json();
        for (const ev of j.items || []) {
          if (ev.status === 'cancelled') continue;
          items.push({ id: ev.id, status: ev.status, summary: ev.summary, description: ev.description, location: ev.location,
            start: ev.start, end: ev.end, updated: ev.updated, attendees: ev.attendees, extendedProperties: ev.extendedProperties });
        }
        page = j.nextPageToken || '';
      } while (page);
    } catch (e) { console.error('calendar', id, String(e)); continue; }
    const text = JSON.stringify({ items });
    const old = await env.DB.prepare('SELECT text FROM files WHERE id = ?').bind('calendar:' + id).first();
    if (old && old.text === text) continue;                      // unchanged: keep the version (no re-read)
    await env.DB.prepare("INSERT INTO files (id, name, mime, text, ver, updated_at) VALUES (?, ?, 'application/json', ?, 1, ?) " +
      'ON CONFLICT(id) DO UPDATE SET text = excluded.text, ver = files.ver + 1, updated_at = excluded.updated_at')
      .bind('calendar:' + id, 'calendar ' + id, text, at).run();
  }
}
