// Pure view logic for the dashboard. No DOM, no network: tested in tests/dashboard-view-model.test.js.
const MINUTE = 60_000, HOUR = 60 * MINUTE, DAY = 24 * HOUR;
const wibDay = timestamp => Math.floor((timestamp + 7 * HOUR) / DAY);
const byDeadline = (a, b) => (a.deadline || Infinity) - (b.deadline || Infinity) || 0;

// Overdue work first, then whatever is due within two days.
export function attention(todos, now = Date.now()) {
  return (todos || []).filter(row => !row.done && row.deadline && row.deadline <= now + 2 * DAY).sort(byDeadline);
}

export function sortTodos(rows) {
  return [...rows].sort((a, b) => Number(Boolean(a.done)) - Number(Boolean(b.done)) || byDeadline(a, b));
}

export function sortAgenda(rows, now = Date.now()) {
  const at = row => row.event_at || row.remind_at;
  const past = row => Number(at(row) < now);
  return [...rows].sort((a, b) => past(a) - past(b) || (past(a) ? at(b) - at(a) : at(a) - at(b)));
}

export function weekAhead(todos, agenda, now = Date.now()) {
  const first = wibDay(now);
  const days = Array.from({ length: 7 }, (_, index) => ({ date: now + index * DAY, tasks: 0, agenda: 0 }));
  for (const row of todos || []) {
    if (!row.done && row.deadline && days[wibDay(row.deadline) - first]) days[wibDay(row.deadline) - first].tasks++;
  }
  for (const row of agenda || []) {
    const day = days[wibDay(row.event_at || row.remind_at) - first];
    if (row.status === 'pending' && day) day.agenda++;
  }
  return days;
}

export function relative(timestamp, now = Date.now()) {
  if (!timestamp) return 'tanpa tanggal';
  const gap = Math.abs(timestamp - now), late = timestamp < now;
  if (gap < MINUTE) return 'sekarang';
  const days = Math.abs(wibDay(timestamp) - wibDay(now));
  if (!late && gap >= DAY && days === 1) return 'besok';
  const text = gap < HOUR ? `${Math.floor(gap / MINUTE)} menit` : gap < DAY ? `${Math.floor(gap / HOUR)} jam` : `${days} hari`;
  return late ? `lewat ${text}` : `${text} lagi`;
}

export const todoViews = (now = Date.now()) => [
  { id: 'open', label: 'Aktif', match: row => !row.done },
  { id: 'late', label: 'Terlewat', match: row => !row.done && Boolean(row.deadline) && row.deadline < now },
  { id: 'done', label: 'Selesai', match: row => Boolean(row.done) },
  { id: 'all', label: 'Semua', match: () => true },
];

export const agendaViews = (now = Date.now()) => {
  const upcoming = row => row.status !== 'sent' || (row.event_at || 0) >= now;
  return [
    { id: 'next', label: 'Mendatang', match: upcoming },
    { id: 'past', label: 'Riwayat', match: row => !upcoming(row) },
    { id: 'all', label: 'Semua', match: () => true },
  ];
};
