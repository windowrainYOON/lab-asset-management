/* Makes worker/src/server.gen.js: the server/*.gs files wrapped as one function, so the Worker runs
 * the same rules as Apps Script. The Google services come in as arguments (worker/src/gas.js).
 * node tools/bundle-worker.js   (wrangler runs it before every build) */
'use strict';
const fs = require('fs');
const path = require('path');
const root = path.join(__dirname, '..');
const ORDER = ['Util', 'Config', 'Table', 'Auth', 'Db', 'Sdm', 'Attendance', 'Reservations', 'Work', 'Duty', 'Guide', 'Requests', 'Notices', 'Orders', 'Budget', 'Schedule', 'Leave', 'Stock', 'Briefing', 'Main'];
const have = fs.readdirSync(path.join(root, 'server')).filter(f => f.endsWith('.gs')).map(f => f.slice(0, -3));
const missing = have.filter(f => !ORDER.includes(f));
if (missing.length) throw new Error('add to ORDER: ' + missing.join(', '));
const SERVICES = ['Utilities', 'PropertiesService', 'CacheService', 'LockService', 'SpreadsheetApp', 'DriveApp',
  'Calendar', 'MailApp', 'Logger', 'console', 'VERIFIED_EMAIL_', 'OWNER_EMAIL_'];
const ENTRY = ['handle_', 'handleAgent_', 'dutyLayout_', 'buildBriefings', 'briefingMorning', 'checkBriefings', 'sendPendingRequestMails',
  'sendPendingNoticeMails', 'labCalendars_', 'config_', 'HOLIDAY_CALENDARS'];
let out = '// Made by tools/bundle-worker.js from server/*.gs. Do not edit.\n/* eslint-disable */\n';
out += 'export function makeServer(G) {\n  const { ' + SERVICES.join(', ') + ' } = G;\n';
for (const f of ORDER) out += '\n// ===== ' + f + '.gs =====\n' + fs.readFileSync(path.join(root, 'server', f + '.gs'), 'utf8');
// In D1 each data book is stored under its role name (no Drive ids).
out += '\n// ===== worker overrides =====\nids_ = function () { var o = {}; ROLES_.forEach(function (r) { o[r] = r; }); return o; };\n' +
  "db_ = function () { return SpreadsheetApp.openById('db'); };\n" +
  "prop_ = function (k) { return k === 'CONFIG_FILE_ID' ? 'config' : PropertiesService.getScriptProperties().getProperty(k); };\n";
out += '  return { ' + ENTRY.join(', ') + ' };\n}\n';
const dest = path.join(root, 'worker', 'src', 'server.gen.js');
// unchanged: leave the file alone (wrangler dev watches src/ and would build again)
if (!fs.existsSync(dest) || fs.readFileSync(dest, 'utf8') !== out) fs.writeFileSync(dest, out);
console.log('worker/src/server.gen.js', out.split('\n').length, 'lines');
