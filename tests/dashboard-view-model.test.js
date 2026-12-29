import test from 'node:test';
import assert from 'node:assert/strict';
import { agendaViews, attention, relative, sortTodos, todoViews, weekAhead } from '../dashboard/view-model.js';

const HOUR = 3600_000, DAY = 24 * HOUR;
const now = Date.parse('2026-12-29T15:00:00+07:00');
const todo = (id, deadline, extra = {}) => ({ id, task: 'T' + id, deadline, done: 0, ...extra });

test('attention lists overdue then the next 48 hours, never undated or finished tasks', () => {
  const rows = [todo(1, now + 47 * HOUR), todo(2, now - DAY), todo(3, null), todo(4, now + 3 * DAY), todo(5, now - 2 * DAY, { done: 1 }), todo(6, now + HOUR)];
  assert.deepEqual(attention(rows, now).map(row => row.id), [2, 6, 1]);
  assert.deepEqual(attention(null, now), []);
});

test('sortTodos puts open work first by deadline, undated after dated, finished last', () => {
  const rows = [todo(1, null), todo(2, now + DAY, { done: 1 }), todo(3, now + DAY), todo(4, now - DAY)];
  assert.deepEqual(sortTodos(rows).map(row => row.id), [4, 3, 1, 2]);
  assert.equal(rows[0].id, 1, 'input stays untouched');
});

test('weekAhead counts by WIB calendar day and skips past, sent and finished rows', () => {
  const lateTonight = Date.parse('2026-12-29T23:30:00+07:00'), afterMidnight = Date.parse('2026-12-30T00:10:00+07:00');
  const days = weekAhead([todo(1, lateTonight), todo(2, afterMidnight), todo(3, now + DAY, { done: 1 }), todo(4, now - DAY)],
    [{ remind_at: afterMidnight - HOUR, event_at: afterMidnight, status: 'pending' }, { remind_at: now + DAY, status: 'sent' }], now);
  assert.equal(days.length, 7);
  assert.deepEqual([days[0].tasks, days[0].agenda], [1, 0]);
  assert.deepEqual([days[1].tasks, days[1].agenda], [1, 1]);
  assert.equal(days[2].tasks + days[2].agenda, 0);
});

test('relative wording follows WIB days', () => {
  assert.equal(relative(now + 45 * 60_000, now), '45 menit lagi');
  assert.equal(relative(now + 6 * HOUR, now), '6 jam lagi');
  assert.equal(relative(now + 26 * HOUR, now), 'besok');
  assert.equal(relative(now + 3 * DAY, now), '3 hari lagi');
  assert.equal(relative(now - 5 * HOUR, now), 'lewat 5 jam');
  assert.equal(relative(now - 2 * DAY, now), 'lewat 2 hari');
  assert.equal(relative(now + 20_000, now), 'sekarang');
  assert.equal(relative(null, now), 'tanpa tanggal');
});

test('view filters split rows without losing any', () => {
  const rows = [todo(1, now - 1), todo(2, null), todo(3, now + 1, { done: 1 })];
  const count = Object.fromEntries(todoViews(now).map(view => [view.id, rows.filter(view.match).length]));
  assert.deepEqual(count, { open: 2, late: 1, done: 1, all: 3 });
  const agenda = [{ status: 'pending', remind_at: now + 1 }, { status: 'sent', remind_at: now - 1 }, { status: 'sent', remind_at: now - HOUR, event_at: now + HOUR }];
  assert.deepEqual(agendaViews(now).map(view => agenda.filter(view.match).length), [2, 1, 3]);
});
