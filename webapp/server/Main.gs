/**
 * The web app entry (the Worker calls handle_ for POST /api). The phone sends a JSON body
 * {action, device, key, member, ...}. Every answer is {ok:true, ...} or {ok:false, error, code}.
 */

// A function, not a top-level value: Apps Script runs files in editor order, so a value here
// could point at functions of files that have not run yet.
function actions_() {
  return {
  // need a member
  'home': { fn: home_ },
  'batch': { fn: batch_ },
  'tap': { fn: tapWithBrief_ },
  'widget': { fn: widget_ },
  'tap.switch': { fn: tapSwitch_ },
  'attendance.month': { fn: attendanceMonth_ },
  'schedule.range': { fn: scheduleRange_ },
  'equipment.list': { fn: function () { return equipmentList_(); } },
  'reservation.list': { fn: reservationList_ },
  'reservation.create': { fn: reservationCreate_ },
  'reservation.update': { fn: reservationUpdate_ },
  'reservation.cancel': { fn: reservationCancel_ },
  'work.board': { fn: workBoard_ },
  'work.check': { fn: workCheck_ },
  'work.takeover': { fn: workTakeOver_ },
  'work.goal': { fn: workGoal_ },
  'work.guide': { fn: workGuide_ },
  'work.guideCheck': { fn: workGuideCheck_ },
  'stock.search': { fn: stockSearch_ },
  'stock.set': { fn: stockSet_ },
  'stock.resolve': { fn: stockResolve_ },
  'leave.list': { fn: leaveList_ },
  'leave.create': { fn: leaveCreate_ },
  'leave.cancel': { fn: leaveCancel_ },
  'request.list': { fn: requestList_ },
  'request.create': { fn: requestCreate_ },
  'request.ack': { fn: requestAck_ },
  'notice.list': { fn: noticeList_ },
  'notice.get': { fn: noticeGet_ },
  'notice.create': { fn: noticeCreate_ },
  'notice.update': { fn: noticeUpdate_ },
  'notice.delete': { fn: noticeDelete_ },
  'notice.vote': { fn: noticeVote_ },
  'order.list': { fn: orderList_ },
  'order.create': { fn: orderCreate_ },
  'order.update': { fn: orderUpdate_ },
  'order.status': { fn: orderStatus_ },
  'budget.mine': { fn: budgetMine_ },
  'duty.list': { fn: dutyList_ },
  'duty.create': { fn: dutyCreate_ },
  'duty.order': { fn: dutyOrder_ },
  'duty.remove': { fn: dutyRemove_ },
  'duty.restart': { fn: dutyRestart_ },
  'duty.swap': { fn: dutySwap_ },
  'duty.standIn': { fn: dutyStandIn_ },
  'duty.cancelStandIn': { fn: dutyCancelStandIn_ },
  'duty.useCard': { fn: dutyUseCard_ },
  'duty.card': { fn: dutyCard_ },
  'attendance.set': { fn: attendanceSet_ },
  'budget.lab': { fn: budgetLab_ },
  'link.approve': { fn: linkApprove_ },
  'link.reject': { fn: linkReject_ },
  'cache.clear': { fn: function () { clearCaches_(); return { cleared: true }; } }
  };
}

function handle_(body) {
  READ_CACHE_ = {};
  try {
    var action = String(body.action || '');
    if (action === 'google') return ok_(googleEnter_(body));
    if (action === 'google.pin') return ok_(googlePin_(body));
    if (action === 'google.link') return ok_(googleLinkMember_(body));
    var spec = actions_()[action];
    if (!spec) throw fail_('알 수 없는 요청이에요.', 'bad_request');
    var device = checkKey_(body);
    var member = null;
    if (spec.member !== false) {
      member = checkMember_(body);
      touchDevice_(member.name, device, false);
    }
    var res = ok_(spec.fn(body, member, device));
    if (member && NOT_WRITES_.indexOf(action) < 0) markOwnChange_(member.name);
    return res;
  } catch (err) {
    if (err && err.userFacing) {
      var out = { ok: false, error: err.message, code: err.code };
      if (err.owner) out.owner = err.owner;
      return out;
    }
    console.error(err && err.stack || err);
    return { ok: false, error: '서버에서 문제가 생겼어요. 잠시 뒤 다시 해 주세요.', code: 'server' };
  }
}

/** An agent (POST /mcp): the Worker checked its token, which acts as the member `name`. Same rules as the
 * phone (no lab password key); `device` = 'agent:<token name>' shows in the 감사로그. */
function handleAgent_(body, name, device) {
  READ_CACHE_ = {};
  try {
    var spec = actions_()[String(body.action || '')];
    if (!spec || spec.member === false || body.action === 'batch') throw fail_('알 수 없는 요청이에요.', 'bad_request');
    var member = memberByName_(name);
    if (!member) throw fail_('연구실 구성원 목록에 없는 이름이에요: ' + name, 'need_member');
    var res = ok_(spec.fn(body, member, device));
    if (NOT_WRITES_.indexOf(body.action) < 0) markOwnChange_(member.name);
    return res;
  } catch (err) {
    if (err && err.userFacing) return { ok: false, error: err.message, code: err.code };
    console.error(err && err.stack || err);
    return { ok: false, error: '서버에서 문제가 생겼어요.', code: 'server' };
  }
}

function ok_(data) {
  data = data || {};
  data.ok = true;
  return data;
}

// ---- read cache: 30 s per file, dropped on every write to that file ---------------------

function cacheVersion_(role) {
  return CacheService.getScriptCache().get('ver:' + role) || '0';
}

function cached_(role, key, fn) {
  var cache = CacheService.getScriptCache();
  var k = role + ':' + cacheVersion_(role) + ':' + key;
  var hit = cache.get(k);
  if (hit) return JSON.parse(hit);
  var v = fn();
  try { cache.put(k, JSON.stringify(v), 30); } catch (e) { /* over 100 KB: not cached */ }
  return v;
}

function flushRole_(role) {
  CacheService.getScriptCache().put('ver:' + role, Utilities.getUuid().slice(0, 8), 21600);
  READ_CACHE_ = {};
}

function clearCaches_() {
  ROLES_.concat(['calendar', 'brief']).forEach(flushRole_);
  CacheService.getScriptCache().removeAll(['config', 'ids', 'order_categories']);
}

// ---- batch: several reads in one call (the app fetches everything once when it opens) ---

// Actions that change nothing the 요약 shows (anything else marks the caller's own 요약 for live reading).
var NOT_WRITES_ = ['home', 'batch', 'widget', 'tap', 'tap.switch', 'attendance.month', 'schedule.range', 'equipment.list',
                   'reservation.list', 'work.board', 'request.list', 'notice.list', 'order.list', 'budget.lab', 'budget.mine',
                   'work.guide', 'stock.search', 'leave.list', 'duty.list'];

// Reads only: no writes, and not notice.get (opening a notice marks it read).
var BATCH_READS_ = ['home', 'attendance.month', 'schedule.range', 'equipment.list', 'reservation.list',
                    'work.board', 'request.list', 'notice.list', 'order.list', 'budget.lab', 'budget.mine', 'stock.search', 'duty.list'];

/** action batch: {calls: [{action, data}]} → {results: [{ok, ...}]}, one result per call, in order. */
function batch_(body, member, device) {
  var acts = actions_();
  var calls = (body.calls || []).slice(0, 15);
  return {
    results: calls.map(function (c) {
      try {
        var action = String(c && c.action || '');
        if (BATCH_READS_.indexOf(action) < 0) throw fail_('알 수 없는 요청이에요.', 'bad_request');
        var b = Object.assign({}, (c && c.data) || {}, { action: action, device: body.device, key: body.key, member: body.member });
        return ok_(acts[action].fn(b, member, device));
      } catch (err) {
        if (!(err && err.userFacing)) console.error(err && err.stack || err);
        return { ok: false, error: err && err.userFacing ? err.message : '불러오지 못했어요.', code: err && err.code || 'server' };
      }
    })
  };
}

// ---- home (요약): everything the first screen needs, in one call -----------------------

/** Monday of the week that holds ymd ('YYYY-MM-DD'). */
function weekStart_(ymd) {
  var p = String(ymd).split('-');
  var dow = new Date(Date.UTC(+p[0], +p[1] - 1, +p[2])).getUTCDay();
  return addDays_(ymd, -((dow + 6) % 7));
}

// home_ (the 요약 screen) lives in Briefing.gs: it reads the 데일리 브리핑 row made ahead of time.

/** action tap: record the tap, then add my 요약 (from the 데일리 브리핑 row) so the result screen is the briefing. */
function tapWithBrief_(body, member, device) {
  var r = tap_(body, member, device);
  if (body.brief !== false) {
    try { r.briefing = home_({}, member); } catch (e) { r.briefing = null; }
  }
  return r;
}
