import { Storage } from '../../../src/db.js';

const store = new Storage(process.argv[2]);
// Fixtures must not retain the production-shaped default contact directory.
store.db.prepare('DELETE FROM contacts').run();
store.db.prepare('INSERT INTO contacts(name, phone, updated_at) VALUES (?, ?, ?)')
  .run('Fixture contact', '15551230002', 1700000000000);
store.db.prepare('INSERT INTO todos(chat_id, task, deadline, created_at) VALUES (?, ?, ?, ?)')
  .run('15551230001@c.us', 'Existing task', 1800000000000, 1700000000000);
store.db.prepare('INSERT INTO notes(chat_id, key, content, updated_at) VALUES (?, ?, ?, ?)')
  .run('15551230001@c.us', 'fixture', 'Existing private note', 1700000000000);
store.db.prepare('INSERT INTO reminders(chat_id, message, remind_at) VALUES (?, ?, ?)')
  .run('15551230001@c.us', 'Existing reminder', 1800000000000);
store.db.prepare('INSERT INTO lid_mappings(lid, phone, verified, updated_at) VALUES (?, ?, ?, ?)')
  .run('90001', '15551230001', 1, 1700000000000);
store.db.close();
