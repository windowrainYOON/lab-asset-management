/**
 * Where the data lives and the shared settings (Asset Manager 설정.json, file "config" on the server).
 * Properties: ENTRY_SECRET (made automatically), SDM_KEY (NFC tag key, 32 hex), ALLOW_PLAIN_TAP ('1' = accept
 * a tap without the tag signature, for testing before the tags are set up).
 */

var DEFAULT_IDS = {};   // tests: file ids by role (the server stores each book under its role name)
var ROLES_ = ['attendance', 'reservations', 'notices', 'order_requests', 'work', 'budget'];
var SHEET_MIME_ = 'application/vnd.google-apps.spreadsheet';

var HOLIDAY_CALENDARS = ['ko.south_korea.official#holiday@group.v.calendar.google.com',
                         'ko.south_korea#holiday@group.v.calendar.google.com'];

function prop_(key) { return PropertiesService.getScriptProperties().getProperty(key); }

/** The settings JSON, cached for 60 s. */
function config_(fresh) {
  var cache = CacheService.getScriptCache();
  if (!fresh) {
    var hit = cache.get('config');
    if (hit) return JSON.parse(hit);
  }
  var id = prop_('CONFIG_FILE_ID') || DEFAULT_IDS.overlay;
  if (!id) throw fail_('설정 파일 위치(CONFIG_FILE_ID)가 없어요.', 'config');
  var text = DriveApp.getFileById(id).getBlob().getDataAsString('UTF-8');
  var cfg = JSON.parse(text);
  try { cache.put('config', JSON.stringify(cfg), 60); } catch (e) { /* > 100 KB: just don't cache */ }
  return cfg;
}

/** Drive id of each data file. Only these ids are ever opened (the whitelist). */
function ids_() {
  var cache = CacheService.getScriptCache();
  var hit = cache.get('ids');
  if (hit) return JSON.parse(hit);
  var out = {};
  var sets = (config_().location_sets || []);
  var locs = sets.length ? (sets[0].locations || {}) : {};
  ROLES_.forEach(function (role) {
    var id = locs[role] && locs[role].id;
    var ok = false;
    if (id) {
      try { ok = DriveApp.getFileById(id).getMimeType() === SHEET_MIME_; } catch (e) { ok = false; }
    }
    out[role] = ok ? id : DEFAULT_IDS[role];
  });
  cache.put('ids', JSON.stringify(out), 21600);
  return out;
}

function book_(role) {
  var id = ids_()[role];
  if (!id) throw fail_('데이터 위치를 찾지 못했습니다: ' + role, 'config');
  return SpreadsheetApp.openById(id);
}

/** The lab owner account (Worker secret OWNER_EMAIL), lower case; '' when not set. */
function ownerEmail_() {
  return typeof OWNER_EMAIL_ === 'undefined' ? '' : String(OWNER_EMAIL_ || '').toLowerCase();
}

/** Lab members from the settings JSON: [{name, email, english, manager}]. The member whose e-mail is the
 * lab owner account always counts as a manager (the way back when no manager is left, README 복구). */
function members_() {
  var owner = ownerEmail_();
  return (config_().members || []).filter(function (m) { return m && m.name; }).map(function (m) {
    return owner && !m.manager && String(m.email || '').toLowerCase() === owner ? Object.assign({}, m, { manager: true }) : m;
  });
}

function memberByName_(name) {
  var n = String(name || '').trim();
  var hit = null;
  members_().forEach(function (m) { if (m.name === n) hit = m; });
  return hit;
}
