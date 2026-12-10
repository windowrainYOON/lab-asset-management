/**
 * 재고 찾기 (2026-12-10): the stock files (xlsx in Common_Asset / Personal_Asset) can't be read here,
 * so the desktop app writes a small index JSON to Drive ("Asset Manager 재고 색인.json") whenever it
 * reads the stock, and puts its file id in the settings JSON under webapp.stock_index.
 * Index: {version: 1, made: 'YYYY-MM-DD HH:mm', items: [{name, scope: 'common'|'personal', owner, file,
 *         qty, unit, location, cat, maker, low, out}]}
 * The web app only reads it: common items + my own personal items. Nobody else's personal items.
 */

function stockIndex_() {
  var id = ((config_().webapp || {}).stock_index) || '';
  if (!id) return null;
  return cached_('stock', 'index:' + id, function () {
    var data = JSON.parse(DriveApp.getFileById(id).getBlob().getDataAsString('UTF-8') || '{}');
    var items = (data.items || []).filter(function (x) { return x && x.name; }).map(function (x) {
      return { name: String(x.name).slice(0, 200), scope: x.scope === 'personal' ? 'personal' : 'common', owner: String(x.owner || ''),
               file: String(x.file || ''), qty: x.qty === undefined || x.qty === null ? '' : String(x.qty), unit: String(x.unit || ''),
               location: String(x.location || '').slice(0, 200), cat: String(x.cat || ''), maker: String(x.maker || ''),
               low: !!x.low, out: !!x.out };
    });
    return { made: String(data.made || ''), items: items };
  });
}

/** action stock.search: {q} → common items + my personal items whose name / Cat# / maker / 위치 / 종류 hold
 * every word of q. With no q: what is low or out (common + mine). At most 60. */
function stockSearch_(body, member) {
  var idx = stockIndex_();
  if (!idx) return { ready: false, items: [], made: '', total: 0 };
  var mine = idx.items.filter(function (x) { return x.scope === 'common' || samePerson_(x.owner, member.name); });
  var words = String(body.q || '').toLowerCase().split(/\s+/).filter(String).slice(0, 6);
  var hits;
  if (!words.length) hits = mine.filter(function (x) { return x.low || x.out; });
  else hits = mine.filter(function (x) {
    var hay = [x.name, x.cat, x.maker, x.location, x.file].join(' ').toLowerCase();
    return words.every(function (w) { return hay.indexOf(w) >= 0; });
  });
  var w0 = words[0] || '';
  hits.sort(function (a, b) {
    var sa = a.name.toLowerCase().indexOf(w0) === 0 ? 0 : 1, sb = b.name.toLowerCase().indexOf(w0) === 0 ? 0 : 1;
    return sa - sb || (a.scope === b.scope ? 0 : a.scope === 'personal' ? -1 : 1) || (a.name < b.name ? -1 : a.name > b.name ? 1 : 0);
  });
  return { ready: true, made: idx.made, total: hits.length, items: hits.slice(0, 60).map(function (x) {
    return { name: x.name, scope: x.scope, file: x.file, qty: x.qty, unit: x.unit, location: x.location, cat: x.cat,
             maker: x.maker, low: x.low, out: x.out };
  }) };
}
