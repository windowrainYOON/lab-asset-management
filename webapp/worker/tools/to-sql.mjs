/* JSON data set → SQL for `wrangler d1 execute --file` (the one-time move into an empty D1).
 * node tools/to-sql.mjs data.json > seed.sql      data: {books, files, props} (see src/seed.js)
 * node tools/to-sql.mjs --sample > seed.sql       the made-up data of tests/sample.js */
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { seedStatements } from '../src/seed.js';

const lit = v => (v === null || v === undefined ? 'NULL' : typeof v === 'number' ? String(v) : "'" + String(v).replace(/'/g, "''") + "'");
const db = { prepare: q => ({ bind: (...a) => ({ q, a }) }) };

let data;
if (process.argv[2] === '--sample') {
  const o = createRequire(import.meta.url)('../../tests/sample.js').options();
  const role = Object.fromEntries(Object.entries(o.ids).map(([r, id]) => [id, r]));
  data = { books: {}, files: { config: { name: 'Asset Manager 설정.json', text: JSON.stringify(o.config) } }, props: { ALLOW_PLAIN_TAP: '1' } };
  for (const [id, tabs] of Object.entries(o.books)) data.books[id === 'DB' ? 'db' : role[id]] = tabs;
  Object.assign(data.files, o.files);
} else data = JSON.parse(readFileSync(process.argv[2], 'utf8'));

for (const s of seedStatements(db, data)) {
  let i = 0;
  console.log(s.q.replace(/\?/g, () => lit(s.a[i++])) + ';');
}
