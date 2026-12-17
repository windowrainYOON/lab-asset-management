/**
 * 재고 찾기 (2026-12-10, edits 2026-12-17). The stock files live in Dropbox. The Mac that syncs them
 * (desktop app, every 2 minutes) keeps a copy on this server and sends a small index (file "stock",
 * id in the settings JSON under webapp.stock_index).
 * Index: {version: 1, made: 'YYYY-MM-DD HH:mm', items: [{name, scope: 'common'|'personal', owner, file,
 *         qty, unit, location, cat, maker, low, out, ref: {fid, sheet, row, col, anchor, raw}}]}
 * ref = where the quantity cell is (0-based row/col of the sheet), raw = its text as read.
 *
 * Edits from here go to the db tab '재고 수정' (상태 대기); the syncing Mac writes them into the
 * Dropbox file, then removes the row. If Excel changed the same cell meanwhile the row becomes 상태 충돌
 * (Dropbox 값 = what the file holds) until someone picks: the person who made the edit or a manager.
 * Everybody sees and may change every item (common and personal).
 */

var STOCK_EDITS_ = '재고 수정';

function stockIndex_() {
  var id = ((config_().webapp || {}).stock_index) || '';
  if (!id) return null;
  return cached_('stock', 'index:' + id, function () {
    var data = JSON.parse(DriveApp.getFileById(id).getBlob().getDataAsString('UTF-8') || '{}');
    var items = (data.items || []).filter(function (x) { return x && x.name; }).map(function (x) {
      var ref = x.ref && x.ref.fid ? { fid: String(x.ref.fid), sheet: String(x.ref.sheet || ''), row: +x.ref.row, col: +x.ref.col,
                                       anchor: x.ref.anchor || null, raw: String(x.ref.raw === undefined || x.ref.raw === null ? '' : x.ref.raw) } : null;
      return { name: String(x.name).slice(0, 200), scope: x.scope === 'personal' ? 'personal' : 'common', owner: String(x.owner || ''),
               file: String(x.file || ''), qty: x.qty === undefined || x.qty === null ? '' : String(x.qty), unit: String(x.unit || ''),
               location: String(x.location || '').slice(0, 200), cat: String(x.cat || ''), maker: String(x.maker || ''),
               low: !!x.low, out: !!x.out, ref: ref };
    });
    return { made: String(data.made || ''), items: items };
  });
}

function cellKey_(fid, sheet, row, col) { return [fid, sheet, row, col].join('|'); }

/** The waiting and conflicted cell edits, by cell. */
function stockEdits_() {
  var out = {};
  dbTable_(STOCK_EDITS_).rows.forEach(function (r) {
    var op;
    try { op = JSON.parse(r['수정'] || '{}'); } catch (e) { return; }
    if (op.op !== 'set') return;
    out[cellKey_(r['파일'], op.sheet, op.row, op.col)] = { id: r.ID, op: op, who: r['누가'], at: r['언제'],
      state: r['상태'] === '충돌' ? 'conflict' : 'wait', cur: r['Dropbox 값'] };
  });
  return out;
}

/** '2병' + 1 → '1병' keeps the unit text; a plain number stays a number. */
function withQty_(raw, n) {
  var m = String(raw || '').match(/^(\s*)(-?\d+(?:\.\d+)?)(.*)$/);
  return m ? m[1] + n + m[3] : String(n);
}

/** action stock.search: {q} → items whose name / Cat# / maker / 위치 / 종류 / owner hold every word of q
 * (mine first). With no q: what is low or out. At most 60. Each item shows a waiting edit's value. */
function stockSearch_(body, member) {
  var idx = stockIndex_();
  if (!idx) return { ready: false, items: [], made: '', total: 0 };
  var edits = stockEdits_();
  var words = String(body.q || '').toLowerCase().split(/\s+/).filter(String).slice(0, 6);
  var hits;
  if (!words.length) hits = idx.items.filter(function (x) { return x.low || x.out; });
  else hits = idx.items.filter(function (x) {
    var hay = [x.name, x.cat, x.maker, x.location, x.file, x.owner].join(' ').toLowerCase();
    return words.every(function (w) { return hay.indexOf(w) >= 0; });
  });
  var w0 = words[0] || '';
  var mine = function (x) { return x.scope === 'personal' && samePerson_(x.owner, member.name) ? 0 : 1; };
  hits.sort(function (a, b) {
    var sa = a.name.toLowerCase().indexOf(w0) === 0 ? 0 : 1, sb = b.name.toLowerCase().indexOf(w0) === 0 ? 0 : 1;
    return sa - sb || mine(a) - mine(b) || (a.name < b.name ? -1 : a.name > b.name ? 1 : 0);
  });
  var waiting = 0;
  Object.keys(edits).forEach(function (k) { if (edits[k].state === 'wait') waiting++; });
  return { ready: true, made: idx.made, total: hits.length, waiting: waiting, synced: prop_('STOCK_SYNCED') || '',
    items: hits.slice(0, 60).map(function (x) {
      var out = { name: x.name, scope: x.scope, owner: x.owner, mine: mine(x) === 0, file: x.file, qty: x.qty, unit: x.unit,
                  location: x.location, cat: x.cat, maker: x.maker, low: x.low, out: x.out, ref: x.ref };
      var e = x.ref && edits[cellKey_(x.ref.fid, x.ref.sheet, x.ref.row, x.ref.col)];
      if (e) {
        out.edit = { id: e.id, state: e.state, value: String(e.op.value), cur: e.cur, who: e.who, at: e.at,
                     canPick: e.state === 'conflict' && (samePerson_(e.who, member.name) || !!member.manager) };
        if (e.state === 'wait') { out.qty = String(e.op.value).replace(/[^\d.\-].*$/, '') || out.qty; out.out = /^\s*0(\D|$)/.test(String(e.op.value)); }
      }
      return out;
    }) };
}

/** action stock.set: {ref, qty} or {ref, out: true} → a waiting edit of the quantity cell (replaces my
 * earlier waiting edit of the same cell; its 'old' stays the value the file had). */
function stockSet_(body, member, device) {
  var ref = body.ref || {};
  if (!ref.fid || ref.row === undefined || ref.col === undefined) throw fail_('이 품목은 아직 여기서 고칠 수 없어요. 데스크톱 앱에서 고쳐 주세요.', 'rule');
  var n = body.out ? 0 : Number(body.qty);
  if (!isFinite(n) || n < 0 || n > 1e6) throw fail_('수량을 확인해 주세요.', 'rule');
  var value = withQty_(ref.raw, n);
  return withLock_(function () {
    var t = dbTable_(STOCK_EDITS_);
    var key = cellKey_(ref.fid, ref.sheet, +ref.row, +ref.col);
    var hit = null;
    t.rows.forEach(function (r) {
      var op; try { op = JSON.parse(r['수정'] || '{}'); } catch (e) { return; }
      if (op.op === 'set' && cellKey_(r['파일'], op.sheet, op.row, op.col) === key) hit = { r: r, op: op };
    });
    if (hit && hit.r['상태'] === '충돌') throw fail_('이 칸은 충돌을 먼저 골라야 해요.', 'rule');
    var now = fmt_(now_(), 'yyyy-MM-dd HH:mm');
    if (hit) {
      hit.op.value = value;
      t.update(hit.r.ID, { '수정': JSON.stringify(hit.op), '누가': member.name, '어디서': 'web', '언제': now });
      return { id: hit.r.ID, value: value };
    }
    var op = { op: 'set', sheet: String(ref.sheet || ''), row: +ref.row, col: +ref.col, value: value, old: String(ref.raw || ''),
               anchor: ref.anchor || null };
    var id = Utilities.getUuid().slice(0, 8);
    t.append({ ID: id, '파일': ref.fid, '수정': JSON.stringify(op), '누가': member.name, '어디서': 'web', '언제': now, '상태': '대기' });
    return { id: id, value: value };
  });
}

/** action stock.resolve: {id, pick: 'dropbox'|'mine'} → a conflicted edit is dropped, or goes again
 * over what Excel wrote. Only the person who made the edit or a manager. */
function stockResolve_(body, member) {
  return withLock_(function () {
    var t = dbTable_(STOCK_EDITS_);
    var r = t.byId(String(body.id || ''));
    if (!r || r['상태'] !== '충돌') throw fail_('이미 정리된 충돌이에요.', 'gone');
    if (!samePerson_(r['누가'], member.name) && !member.manager) throw fail_('수정한 사람이나 매니저만 고를 수 있어요.', 'rule');
    if (body.pick === 'mine') {
      var op = JSON.parse(r['수정'] || '{}');
      if (r['Dropbox 값'] === '(행을 못 찾음)' && op.op === 'set' && op.anchor) {   // its row is gone: a new row at the end
        var values = {};
        values[op.anchor[0]] = op.anchor[1];
        values[op.col] = op.value;
        op = { op: 'append_row', sheet: op.sheet, values: values };
      } else op.force = true;
      t.update(r.ID, { '수정': JSON.stringify(op), '상태': '대기', 'Dropbox 값': '' });
      return { id: r.ID, pick: 'mine' };
    }
    t.remove(r.ID);
    return { id: r.ID, pick: 'dropbox' };
  });
}
