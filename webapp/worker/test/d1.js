/* D1 stand-in on node:sqlite (same SQL engine). Every call yields once so requests interleave like on the Worker. */
import { DatabaseSync } from 'node:sqlite';
import { readFileSync } from 'node:fs';

const tick = () => new Promise(r => setImmediate(r));

export function fakeD1() {
  const sql = new DatabaseSync(':memory:');
  sql.exec(readFileSync(new URL('../schema.sql', import.meta.url), 'utf8'));
  const stmt = (q, args = []) => ({
    q, args,
    bind: (...a) => stmt(q, a),
    exec() { return { results: sql.prepare(q).all(...args) }; },
    async all() { await tick(); return this.exec(); },
    async first() { await tick(); return this.exec().results[0] || null; },
    async run() { await tick(); const r = sql.prepare(q).run(...args); return { results: [], meta: { changes: Number(r.changes) } }; }
  });
  return {
    sql,
    prepare: q => stmt(q),
    async batch(list) {
      await tick();
      sql.exec('BEGIN');
      try { const out = list.map(s => s.exec()); sql.exec('COMMIT'); return out; } catch (e) { sql.exec('ROLLBACK'); throw e; }
    }
  };
}
