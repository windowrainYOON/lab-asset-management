/**
 * 웹앱 DB (book "db" on the server). Tabs: 구성원·기기, 태그, 태깅로그, 감사로그, Google 계정 (로그인 계정 ↔ 구성원).
 * A missing tab is made when it is first needed.
 */

var DB_TABS_ = {
  '구성원·기기': ['이름', '영문 이름', '기기 ID', '처음 고른 날', '마지막 사용', '기기 수', '상태'],
  '태그': ['태그 UID', '마지막 카운터', '설치 위치', '활성', '처음 찍은 날'],
  '태깅로그': ['일시', '이름', '기기 ID', '태그 UID', '카운터', '결과'],
  '감사로그': ['일시', '이름', '기기 ID', '작업', '파일', '행 ID', '수정 전', '수정 후'],
  'Google 계정': ['Google 계정', '이름', '연결한 날', '기기 ID'],
  // stock edits waiting for the Mac that writes them into the Dropbox files (Stock.gs, worker desk.js)
  '재고 수정': ['ID', '파일', '수정', '누가', '어디서', '언제', '상태', 'Dropbox 값']
};

function db_() {
  var id = prop_('DB_SHEET_ID');
  if (!id) throw fail_('서버 준비가 아직 안 됐어요.', 'config');
  return SpreadsheetApp.openById(id);
}

function dbTable_(name) {
  var book = db_();
  if (!book.getSheetByName(name) && DB_TABS_[name]) {
    book.insertSheet(name).getRange(1, 1, 1, DB_TABS_[name].length).setValues([DB_TABS_[name]]);
  }
  return table_(book, name);
}

/** Make 구성원·기기 match the settings JSON members (add new, mark the removed 비활성). */
function syncMembers_() {
  var t = dbTable_('구성원·기기');
  var names = {};
  members_().forEach(function (m) {
    names[m.name] = true;
    var hit = null;
    t.rows.forEach(function (r) { if (r['이름'] === m.name) hit = r; });
    if (!hit) t.append({ '이름': m.name, '영문 이름': m.english || '', '상태': '활성' });
    else if (hit['상태'] !== '활성' || hit['영문 이름'] !== (m.english || '')) {
      setCells_(t, hit._row, { '상태': '활성', '영문 이름': m.english || '' });
    }
  });
  t.rows.forEach(function (r) {
    if (r['이름'] && !names[r['이름']] && r['상태'] !== '비활성') setCells_(t, r._row, { '상태': '비활성' });
  });
}

function setCells_(t, row, changes) {
  for (var k in changes) {
    var c = t.col[k];
    if (c) t.sheet.getRange(row, c).setNumberFormat('@').setValue(cellText_(changes[k]));
  }
}

/** Record that this phone is used by this member (at most once an hour unless `force`). */
function touchDevice_(name, device, force) {
  var cache = CacheService.getScriptCache();
  var key = 'touch:' + device + ':' + name;
  if (!force && cache.get(key)) return;
  cache.put(key, '1', 3600);
  try {
    withLock_(function () {
      syncMembers_();
      var t = dbTable_('구성원·기기');
      var r = null;
      t.rows.forEach(function (x) { if (x['이름'] === name) r = x; });
      if (!r) return;
      var devices = splitNames_(r['기기 ID']);
      if (devices.indexOf(device) < 0) devices.push(device);
      setCells_(t, r._row, {
        '기기 ID': devices.join(', '),
        '처음 고른 날': r['처음 고른 날'] || today_(),
        '마지막 사용': stamp_(),
        '기기 수': String(devices.length)
      });
    });
  } catch (e) { /* bookkeeping only: never block the request */ }
}

/** 태깅로그 line. */
function log_(result, name, device, uid, counter, extra) {
  try {
    dbTable_('태깅로그').append({
      '일시': fmt_(now_(), 'yyyy-MM-dd HH:mm:ss'), '이름': name || '', '기기 ID': device || '',
      '태그 UID': uid || '', '카운터': counter === undefined ? '' : String(counter),
      '결과': extra ? result + ' (' + extra + ')' : result
    });
  } catch (e) { /* the log must not break a tap */ }
}

/** 감사로그 line for every write. before/after are objects (stored as JSON). */
function audit_(who, device, action, file, id, before, after) {
  dbTable_('감사로그').append({
    '일시': fmt_(now_(), 'yyyy-MM-dd HH:mm:ss'), '이름': who, '기기 ID': device || '', '작업': action,
    '파일': file, '행 ID': id || '',
    '수정 전': before ? JSON.stringify(before) : '', '수정 후': after ? JSON.stringify(after) : ''
  });
}

/** Check and advance a tag's counter. Unknown tags with a valid signature are added. */
function tagCounter_(uid, counter) {
  var t = dbTable_('태그');
  var r = null;
  t.rows.forEach(function (x) { if (x['태그 UID'] === uid) r = x; });
  if (!r) {
    t.append({ '태그 UID': uid, '마지막 카운터': String(counter), '활성': '켬', '처음 찍은 날': stamp_() });
    return;
  }
  if (/^(끔|x|no|false|0|off)$/i.test(r['활성'] || '')) throw fail_('사용하지 않는 태그예요.', 'tag_off');
  if (counter <= +(r['마지막 카운터'] || -1)) throw fail_('이미 쓴 태그 주소예요. 태그를 다시 찍어 주세요.', 'replay');
  setCells_(t, r._row, { '마지막 카운터': String(counter) });
}

