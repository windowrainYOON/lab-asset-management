import test from 'node:test';
import assert from 'node:assert';
import { applyRequests, sheetId, editLinks } from '../src/desk.js';

const tabs = () => [{ title: '2026-12', v: [['날짜', '요일', '가나'], ['2026-12-01', '화', '09:00']], n: { '2:3': 'old' } }];

test('updateCells writes a value and a note; empty clears', () => {
  const t = applyRequests(tabs(), [
    { updateCells: { start: { sheetId: sheetId('2026-12'), rowIndex: 1, columnIndex: 2 }, rows: [{ values: [{ userEnteredValue: { stringValue: '09:05–18:00' }, note: 'edited' }] }], fields: 'userEnteredValue,note' } },
    { updateCells: { start: { sheetId: sheetId('2026-12'), rowIndex: 3, columnIndex: 4 }, rows: [{ values: [{ userEnteredValue: { numberValue: 3 } }] }], fields: 'userEnteredValue' } }]);
  assert.strictEqual(t[0].v[1][2], '09:05–18:00');
  assert.strictEqual(t[0].n['2:3'], 'edited');
  assert.strictEqual(t[0].v[3][4], 3);
});

test('a typed date becomes {d: wall time}', () => {
  const serial = 46000 + 0.5;   // noon
  const t = applyRequests(tabs(), [{ updateCells: { start: { sheetId: sheetId('2026-12'), rowIndex: 1, columnIndex: 0 },
    rows: [{ values: [{ userEnteredValue: { numberValue: serial }, userEnteredFormat: { numberFormat: { type: 'DATE_TIME' } } }] }], fields: 'userEnteredValue' } }]);
  assert.match(t[0].v[1][0].d, /T12:00:00$/);
});

test('add, rename, delete tabs; insert and delete rows move notes', () => {
  let t = applyRequests(tabs(), [
    { addSheet: { properties: { sheetId: 55, title: '새 탭' } } },
    { updateCells: { start: { sheetId: 55, rowIndex: 0, columnIndex: 0 }, rows: [{ values: [{ userEnteredValue: { stringValue: 'ID' } }] }], fields: 'userEnteredValue' } },
    { updateSheetProperties: { properties: { sheetId: 55, title: '이름 바꿈' }, fields: 'title' } },
    { insertDimension: { range: { sheetId: sheetId('2026-12'), dimension: 'ROWS', startIndex: 1, endIndex: 2 } } }]);
  assert.strictEqual(t[1].rename, '이름 바꿈');
  assert.deepStrictEqual(t[0].v[1], []);
  assert.strictEqual(t[0].n['3:3'], 'old');
  t = applyRequests(t, [{ deleteDimension: { range: { sheetId: sheetId('2026-12'), dimension: 'ROWS', startIndex: 1, endIndex: 2 } } },
                        { deleteSheet: { sheetId: sheetId('새 탭') } }]);
  assert.strictEqual(t.length, 1);
  assert.strictEqual(t[0].n['2:3'], 'old');
  assert.throws(() => applyRequests(tabs(), [{ mergeCells: {} }]), /unsupported/);
});

test('Google links: unlink (any case), rename follows, removed member loses links', () => {
  const rows = [['a@x.com', '가나', 'd1'], ['b@x.com', '가나', 'd2'], ['c@x.com', '라마', 'd3']];
  assert.deepStrictEqual(editLinks(rows, { unlink: ['A@X.com'] }).map(r => r[0]), ['b@x.com', 'c@x.com']);
  const r = editLinks(rows, { renames: [['가나', '가나다']], removed: ['라마'] });
  assert.deepStrictEqual(r, [['a@x.com', '가나다', 'd1'], ['b@x.com', '가나다', 'd2']]);
});

import { pickMine, MISSING } from '../src/desk.js';
test('keeping my edit: over Excel\'s value, or as a new row when its row is gone', () => {
  const op = { op: 'set', sheet: 'S', row: 4, col: 2, value: '0', old: '1', anchor: [0, 'F-12'] };
  assert.strictEqual(pickMine(op, '5').force, true);
  assert.deepStrictEqual(pickMine(op, MISSING), { op: 'append_row', sheet: 'S', values: { 0: 'F-12', 2: '0' } });
});
