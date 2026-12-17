/* Statements that load a whole data set into an empty D1 (the one-time move, and tests).
 * data: {books: {book: {tab: rows}}, files: {id: {name, mime, text}}, props: {k: v}} */
export function seedStatements(db, data, at) {
  at = at || new Date().toISOString();
  const out = [];
  for (const [book, tabs] of Object.entries(data.books || {})) {
    Object.entries(tabs).forEach(([tab, rows], pos) => {
      const grid = { v: rows.map(r => r.map(v => (v === null || v === undefined ? '' : String(v)))), n: {} };
      out.push(db.prepare('INSERT INTO tabs (book, tab, pos, grid, ver, updated_at, updated_by) VALUES (?, ?, ?, ?, 1, ?, ?)')
        .bind(book, tab, pos, JSON.stringify(grid), at, 'import'));
    });
  }
  for (const [id, f] of Object.entries(data.files || {})) {
    out.push(db.prepare('INSERT INTO files (id, name, mime, text, ver, updated_at) VALUES (?, ?, ?, ?, 1, ?)')
      .bind(id, f.name || id, f.mime || 'application/json', f.text || '', at));
  }
  for (const [k, v] of Object.entries(data.props || {})) out.push(db.prepare('INSERT INTO props (k, v) VALUES (?, ?)').bind(k, String(v)));
  return out;
}
