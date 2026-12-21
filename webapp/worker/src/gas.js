/* The Google services the server code uses, backed by D1.
 *
 * A request works on an in-memory copy of the data (books → tabs → grid of cells), runs the
 * server code (synchronous, like Apps Script), then writes back only what changed in one D1
 * batch. Each tab row has a version: if another request changed the same tab meanwhile, the
 * batch fails as a whole and the request runs again on fresh data (this replaces LockService).
 *
 * Tab grid JSON: {"v": [[cell, …], …], "n": {"row:col": note}} (1-based row/col, notes from the desktop app).
 */
import { createHmac, randomUUID } from 'node:crypto';
import { Buffer } from 'node:buffer';

export const TZ = 'Asia/Seoul';
// Tabs that are only appended to and never read by the server: kept as rows in `logs`.
const APPEND_ONLY = { db: ['태깅로그', '감사로그'] };
// Cache keys that must outlive one request (others are per request: the data is in memory anyway).
const KEEP_CACHE = /^(pinfail|touch|brief_own):/;

function colNum(letters) {
  let n = 0;
  for (const ch of letters) n = n * 26 + (ch.charCodeAt(0) - 64);
  return n;
}

export function formatDate(d, tz, pattern) {
  const parts = {};
  new Intl.DateTimeFormat('en-GB', { timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' })
    .formatToParts(d).forEach(p => { parts[p.type] = p.value; });
  return pattern.replace('yyyy', parts.year).replace('MM', parts.month).replace('dd', parts.day)
    .replace('HH', parts.hour).replace('mm', parts.minute).replace('ss', parts.second);
}

const signed = buf => Array.from(buf).map(b => (b > 127 ? b - 256 : b));
const unsigned = arr => Buffer.from(arr.map(b => b & 0xff));
const asBuf = x => (typeof x === 'string' ? Buffer.from(x, 'utf8') : unsigned(x));

class Range {
  constructor(sheet, row, col, nr, nc) { Object.assign(this, { sheet, row, col, nr, nc }); }
  getValues() {
    const data = this.sheet.data, out = [];
    for (let r = 0; r < this.nr; r++) {
      const line = [];
      for (let c = 0; c < this.nc; c++) {
        const v = (data[this.row - 1 + r] || [])[this.col - 1 + c];
        // a date the desktop wrote ({d: wall time in Seoul}) reads as a Date, like Sheets gives
        line.push(v === undefined || v === null ? '' : typeof v === 'object' && v.d ? new Date(v.d + '+09:00') : v);
      }
      out.push(line);
    }
    return out;
  }
  getDisplayValues() { return this.getValues().map(r => r.map(v => String(v))); }
  setValues(vals) {
    vals.forEach((line, r) => line.forEach((v, c) => this.sheet.set(this.row + r, this.col + c, v)));
    return this;
  }
  setValue(v) { this.sheet.set(this.row, this.col, v); return this; }
  setNumberFormat() { return this; }
  setFontWeight() { return this; }
}

class Sheet {
  constructor(book, name, raw, ver) {
    Object.assign(this, { book, name, raw, ver, dirty: false, isNew: raw === null });
    this.appendOnly = (APPEND_ONLY[book.id] || []).includes(name);
    this.appended = [];
  }
  get data() { this._load(); return this._data; }
  _load() {
    if (this._data) return;
    const g = this.raw ? JSON.parse(this.raw) : { v: [] };
    this._data = g.v || [];
    this.notes = g.n || {};
  }
  toJSON() { this._load(); return JSON.stringify({ v: this._data, n: this.notes }); }
  getName() { return this.name; }
  getIndex() { return this.book.sheets.indexOf(this) + 1; }
  set(r, c, v) {
    v = typeof v === 'string' && v.startsWith("'") ? v.slice(1) : v;
    if (v instanceof Date) v = formatDate(v, TZ, 'yyyy-MM-dd HH:mm');
    if (this.appendOnly && r > 1) {                     // a log line: header row only stays in the grid
      (this.appended[r] = this.appended[r] || [])[c - 1] = v;
      return;
    }
    const data = this.data;
    while (data.length < r) data.push([]);
    const row = data[r - 1];
    while (row.length < c) row.push('');
    if (row[c - 1] === v) return;
    row[c - 1] = v;
    this.dirty = true;
  }
  getLastRow() {
    if (this.appendOnly && this.appended.length > 1) return this.appended.length - 1;
    const data = this.data;
    for (let r = data.length; r > 0; r--) if ((data[r - 1] || []).some(v => v !== '' && v !== undefined && v !== null)) return r;
    return 0;
  }
  getLastColumn() {
    let w = 0;
    this.data.forEach(row => { for (let c = row.length; c > w; c--) if (row[c - 1] !== '' && row[c - 1] !== undefined) { w = c; break; } });
    return w;
  }
  getRange(a, b, c, d) {
    if (typeof a === 'string') {
      const m = a.match(/^([A-Z]+)\d*:([A-Z]+)\d*$/);
      return new Range(this, 1, colNum(m[1]), 1000, colNum(m[2]) - colNum(m[1]) + 1);
    }
    return new Range(this, a, b, c || 1, d || 1);
  }
  deleteRow(r) {
    this.data.splice(r - 1, 1);
    const n = {};
    for (const k of Object.keys(this.notes)) {           // notes below move up with their rows
      const [rr, cc] = k.split(':').map(Number);
      if (rr < r) n[k] = this.notes[k]; else if (rr > r) n[(rr - 1) + ':' + cc] = this.notes[k];
    }
    this.notes = n;
    this.dirty = true;
  }
  setFrozenRows() {} setFrozenColumns() {}
}

class Book {
  constructor(id, tabs) {
    this.id = id;
    this.deleted = [];
    this.sheets = tabs.map(t => new Sheet(this, t.tab, t.grid, t.ver));
  }
  getId() { return this.id; }
  getUrl() { return 'd1://' + this.id; }
  getSheets() { return this.sheets; }
  getSheetByName(n) { return this.sheets.find(s => s.name === n) || null; }
  insertSheet(n, index) {
    const s = new Sheet(this, n, null, 0);
    s.dirty = true;
    if (index === undefined) this.sheets.push(s); else this.sheets.splice(index, 0, s);
    return s;
  }
  deleteSheet(s) {
    this.sheets.splice(this.sheets.indexOf(s), 1);
    if (!s.isNew) this.deleted.push(s.name);
  }
}

/** What this isolate last read from D1. Only tabs/files whose version moved are read again. */
export class Snapshot {
  constructor() { this.tabs = new Map(); this.files = new Map(); }

  async refresh(db) {
    const [tabs, files, props, cache] = await db.batch([
      db.prepare('SELECT book, tab, pos, ver, updated_at FROM tabs ORDER BY book, pos'),
      db.prepare('SELECT id, name, mime, ver, updated_at FROM files'),
      db.prepare('SELECT k, v FROM props'),
      db.prepare('SELECT k, v, until FROM cache WHERE until > ?').bind(Date.now())
    ]);
    const key = r => r.book + '\u0001' + r.tab;
    const staleTabs = tabs.results.filter(r => (this.tabs.get(key(r)) || {}).ver !== r.ver).map(key);
    const staleFiles = files.results.filter(r => (this.files.get(r.id) || {}).ver !== r.ver).map(r => r.id);
    const reads = [];
    if (staleTabs.length) reads.push(db.prepare("SELECT book, tab, grid, ver FROM tabs WHERE book || char(1) || tab IN (SELECT value FROM json_each(?))").bind(JSON.stringify(staleTabs)));
    if (staleFiles.length) reads.push(db.prepare('SELECT id, text, ver FROM files WHERE id IN (SELECT value FROM json_each(?))').bind(JSON.stringify(staleFiles)));
    const got = reads.length ? await db.batch(reads) : [];
    let i = 0;
    if (staleTabs.length) for (const r of got[i++].results) this.tabs.set(key(r), { grid: r.grid, ver: r.ver });
    if (staleFiles.length) for (const r of got[i++].results) this.files.set(r.id, { text: r.text, ver: r.ver });
    const liveTabs = new Set(tabs.results.map(key));
    for (const k of [...this.tabs.keys()]) if (!liveTabs.has(k)) this.tabs.delete(k);
    this.meta = {
      tabs: tabs.results,
      files: Object.fromEntries(files.results.map(r => [r.id, r])),
      props: Object.fromEntries(props.results.map(r => [r.k, r.v])),
      cache: Object.fromEntries(cache.results.map(r => [r.k, { v: r.v, until: r.until }]))
    };
  }

  /** Fresh mutable objects for one request. */
  open() {
    const byBook = {};
    for (const r of this.meta.tabs) {
      const c = this.tabs.get(r.book + '\u0001' + r.tab);
      (byBook[r.book] = byBook[r.book] || []).push({ tab: r.tab, grid: c.grid, ver: c.ver });
    }
    return new Gas(this, byBook);
  }
}

/** The services handed to the server code for one request, and the list of changes to write. */
export class Gas {
  constructor(snap, byBook) {
    this.snap = snap;
    this.books = {};
    for (const id of Object.keys(byBook)) this.books[id] = new Book(id, byBook[id]);
    this.props = { ...snap.meta.props };
    this.propsChanged = {};
    this.cache = {};
    for (const [k, c] of Object.entries(snap.meta.cache)) this.cache[k] = c;
    this.cacheChanged = {};
    this.files = {};          // id -> new text
    this.newBooks = [];
    this.outbox = [];
    this.verifiedEmail = '';
    this.ownerEmail = '';
  }

  file(id) {
    const meta = this.snap.meta.files[id];
    if (meta) {
      const text = id in this.files ? this.files[id] : this.snap.files.get(id).text;
      return { name: meta.name, mime: meta.mime, text, updated: meta.updated_at };
    }
    // An inventory category the desktop listed (id → name), e.g. for order categories.
    const cat = this.snap.meta.files.catalog && JSON.parse(this.snap.files.get('catalog').text || '{}');
    if (cat && cat[id]) return { name: cat[id].name || id, mime: '', text: '', updated: '' };
    return null;
  }

  services() {
    const self = this;
    const now = () => Date.now();
    const cacheSvc = {
      get: k => (self.cache[k] && self.cache[k].until > now() ? self.cache[k].v : null),
      put: (k, v, sec) => {
        self.cache[k] = { v: String(v), until: now() + (sec || 600) * 1000 };
        if (KEEP_CACHE.test(k)) self.cacheChanged[k] = self.cache[k];
      },
      remove: k => { delete self.cache[k]; if (KEEP_CACHE.test(k)) self.cacheChanged[k] = null; },
      removeAll: ks => ks.forEach(k => cacheSvc.remove(k))
    };
    return {
      console,
      VERIFIED_EMAIL_: self.verifiedEmail,
      OWNER_EMAIL_: self.ownerEmail,
      Utilities: {
        formatDate,
        getUuid: () => randomUUID(),
        newBlob: s => ({ getBytes: () => signed(Buffer.from(String(s), 'utf8')) }),
        base64Decode: s => signed(Buffer.from(s, 'base64')),
        base64Encode: a => unsigned(a).toString('base64'),
        base64EncodeWebSafe: a => unsigned(a).toString('base64').replace(/\+/g, '-').replace(/\//g, '_'),
        MacAlgorithm: { HMAC_SHA_256: 'sha256' },
        computeHmacSignature: (alg, value, key) => signed(createHmac(alg, asBuf(key)).update(asBuf(value)).digest()),
        computeHmacSha256Signature: (value, key) => signed(createHmac('sha256', asBuf(key)).update(asBuf(value)).digest())
      },
      PropertiesService: { getScriptProperties: () => ({
        getProperty: k => (k in self.props ? self.props[k] : null),
        setProperty: (k, v) => { self.props[k] = String(v); self.propsChanged[k] = String(v); } }) },
      CacheService: { getScriptCache: () => cacheSvc },
      LockService: { getScriptLock: () => ({ tryLock: () => true, releaseLock: () => {} }) },
      SpreadsheetApp: {
        openById: id => {
          if (!self.books[id]) self.books[id] = new Book(id, []);   // empty until its first tab is made
          return self.books[id];
        },
        create: () => { throw new Error('SpreadsheetApp.create is not used on the Worker'); }
      },
      DriveApp: {
        getFileById: id => {
          const f = self.file(id);
          if (!f) throw new Error('no file ' + id);
          return {
            getBlob: () => ({ getDataAsString: () => (id in self.files ? self.files[id] : f.text) }),
            getMimeType: () => f.mime || 'application/json', getName: () => f.name, isTrashed: () => false,
            setContent: t => { self.files[id] = String(t); },
            getLastUpdated: () => new Date(self.tabStamp(id) || f.updated || 0),
            getParents: () => ({ next: () => ({}) })
          };
        },
        getFoldersByName: () => ({ hasNext: () => false })
      },
      Calendar: { Events: { list: (calId, q) => self.calendarList(calId, q) } },
      MailApp: { sendEmail: m => { self.outbox.push(m); } },
      Logger: { log: () => {} }
    };
  }

  /** Latest change time of a book's tabs (the server compares these to see what changed). */
  tabStamp(id) {
    let best = '';
    for (const r of this.snap.meta.tabs) if (r.book === id && r.updated_at > best) best = r.updated_at;
    return best;
  }

  /** Events from the calendar copy the cron keeps (file `calendar:<id>`). */
  calendarList(calId, q) {
    const f = this.file('calendar:' + calId);
    const items = f ? (JSON.parse(f.text || '{}').items || []) : [];
    const t = x => new Date(x.dateTime || (x.date + 'T00:00:00+09:00')).getTime();
    const lo = new Date(q.timeMin).getTime(), hi = new Date(q.timeMax).getTime();
    return { items: items.filter(ev => t(ev.start) < hi && lo < t(ev.end)) };
  }

  /** D1 statements that write every change of this request (one atomic batch). */
  statements(db, who) {
    const at = new Date().toISOString();
    const out = [];
    for (const book of Object.values(this.books)) {
      book.sheets.forEach((s, pos) => {
        if (s.appendOnly) {
          s.appended.forEach(row => { if (row) out.push(db.prepare('INSERT INTO logs (book, tab, row, at) VALUES (?, ?, ?, ?)').bind(book.id, s.name, JSON.stringify(row), at)); });
        }
        if (!s.dirty) return;
        if (s.isNew) {
          out.push(db.prepare('INSERT INTO tabs (book, tab, pos, grid, ver, updated_at, updated_by) VALUES (?, ?, ?, ?, 1, ?, ?)')
            .bind(book.id, s.name, pos, s.toJSON(), at, who));
        } else {
          out.push(db.prepare('UPDATE tabs SET grid = ?, pos = ?, ver = ?, updated_at = ?, updated_by = ? WHERE book = ? AND tab = ?')
            .bind(s.toJSON(), pos, s.ver + 1, at, who, book.id, s.name));
        }
      });
      for (const name of book.deleted) out.push(db.prepare('DELETE FROM tabs WHERE book = ? AND tab = ?').bind(book.id, name));
    }
    for (const [id, text] of Object.entries(this.files)) {
      const ver = (this.snap.meta.files[id] || {}).ver || 0;
      out.push(db.prepare('UPDATE files SET text = ?, ver = ?, updated_at = ? WHERE id = ?').bind(text, ver + 1, at, id));
    }
    for (const [k, v] of Object.entries(this.propsChanged)) out.push(db.prepare('INSERT OR REPLACE INTO props (k, v) VALUES (?, ?)').bind(k, v));
    for (const [k, c] of Object.entries(this.cacheChanged)) {
      out.push(c ? db.prepare('INSERT OR REPLACE INTO cache (k, v, until) VALUES (?, ?, ?)').bind(k, c.v, c.until)
                 : db.prepare('DELETE FROM cache WHERE k = ?').bind(k));
    }
    for (const m of this.outbox) out.push(db.prepare('INSERT INTO outbox (msg, at) VALUES (?, ?)').bind(JSON.stringify(m), at));
    return out;
  }
}
