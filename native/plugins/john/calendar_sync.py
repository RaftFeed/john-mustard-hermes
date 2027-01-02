"""Two-way owner Calendar sync. Only a scoped database link grants update authority."""
from datetime import datetime
import hashlib
import json
import random
import secrets
from zoneinfo import ZoneInfo

from .agenda import WIB
from .calendar_api import OWNER, CalendarError
from .store import now_ms, timestamp

DAY = 86400000
RULES = {'RRULE:FREQ=' + freq.upper(): freq for freq in ('daily', 'weekly', 'monthly', 'yearly')}
PREFIX = {'todo': '[TODO] ', 'event': '', 'reminder': '[REMINDER] '}


def dump(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'))


def digest(value):
    return hashlib.sha256(dump(value).encode()).hexdigest()


def private(event):
    return event.get('extendedProperties', {}).get('private', {})


def summary(event):
    title = event.get('summary', '').strip()
    done = title.startswith('[DONE]')
    return done, title.removeprefix('[DONE]').strip()


def classify(event):
    _, title = summary(event)
    if title.startswith('[TODO]') or 'date' in event.get('start', {}):
        return 'todo'
    if title.startswith('[REMINDER]'):
        return 'reminder'
    return 'event'


def remote_value(event, kind):
    if event.get('status') == 'cancelled':
        return None
    done, title = summary(event)
    prefix = PREFIX[kind].strip()
    if prefix:
        title = title.removeprefix(prefix).strip()
    if not title or '\n' in title:
        raise ValueError()
    start, end = event['start'], event['end']
    all_day = 'date' in start
    if all_day:
        if kind != 'todo':
            raise ValueError()
        day = datetime.strptime(start['date'], '%Y-%m-%d').replace(tzinfo=WIB)
        at = int(day.timestamp()) * 1000 + DAY - 1000
        duration = (datetime.strptime(end['date'], '%Y-%m-%d').date() - day.date()).days * DAY
    else:
        at = timestamp(start['dateTime'])
        duration = timestamp(end['dateTime']) - at
    rules = event.get('recurrence', [])
    if duration <= 0 or (rules and (kind == 'todo' or len(rules) != 1 or rules[0] not in RULES
                                  or start.get('timeZone', 'Asia/Jakarta') != 'Asia/Jakarta')):
        raise ValueError()
    return dict(title=title, description=event.get('description', '').strip(), done=done, at=at,
                duration=duration, all_day=all_day, recurrence=RULES[rules[0]] if rules else None)


def local_value(row, kind, base):
    if row['deleted_at'] is not None:
        return None
    if kind == 'todo':
        at = row['deadline']
        if not at:
            return None
        title, description, done = row['task'], row['description'] or '', bool(row['done'])
    else:
        at = row['event_at'] if kind == 'event' else row['remind_at']
        title, _, description = row['message'].partition('\n')
        done = row['status'] == 'completed'
    base = base or {}
    all_day = base.get('all_day', False) and at % DAY == base['at'] % DAY
    duration = base.get('duration', 900000 if kind == 'todo' else 3600000)
    if base.get('all_day') and not all_day:
        duration = 900000
    return dict(title=title, description=description, done=done, at=at, duration=duration,
                all_day=all_day, recurrence=row.get('recurrence'))


def payload(link, value, zone):
    kind = link['kind']
    if value['recurrence']:
        zone = ZoneInfo('Asia/Jakarta')
    tz = WIB if value['all_day'] else zone
    start = datetime.fromtimestamp(value['at'] / 1000, tz)
    end = datetime.fromtimestamp((value['at'] + value['duration']) / 1000, tz)

    def point(dt):
        if value['all_day']:
            return {'date': dt.date().isoformat()}
        return {'dateTime': dt.isoformat(), 'timeZone': str(zone)}

    marker = dict(john_version='1', john_kind=kind, john_id=str(link['local_id']),
                  john_generation=str(link['generation']), john_hash=digest(value),
                  john_done=str(int(value['done'])))
    rule = value['recurrence']
    body = dict(summary=('[DONE] ' if value['done'] else '') + PREFIX[kind] + value['title'],
                description=value['description'], start=point(start), end=point(end),
                recurrence=['RRULE:FREQ=' + rule.upper()] if rule else [],
                extendedProperties={'private': marker})
    base = json.loads(link['base'])
    if base:
        if not rule and all(base[k] == value[k] for k in ('at', 'all_day', 'duration')):
            del body['start'], body['end']
        if base['recurrence'] == rule:
            del body['recurrence']
        if base['description'] == value['description']:
            del body['description']
    return body


def merge(base, local, remote):
    if local == remote or remote == base:
        return local
    if local == base:
        return remote
    if not (base and local and remote):
        raise ValueError('delete/edit')
    combined = local.copy()
    for field in base:
        if remote[field] != base[field]:
            if local[field] not in (base[field], remote[field]):
                raise ValueError('overlap')
            combined[field] = remote[field]
    return combined


def schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS john_calendar_state(
        scope TEXT PRIMARY KEY, activated INTEGER, seed TEXT, token TEXT, config TEXT, last_success INTEGER,
        aliases TEXT, reminders INTEGER);
    CREATE TABLE IF NOT EXISTS john_calendar_links(
        scope TEXT, kind TEXT, local_id INTEGER, eid TEXT, generation INTEGER DEFAULT 1,
        etag TEXT, base TEXT DEFAULT 'null', dirty INTEGER DEFAULT 1, deleted INTEGER DEFAULT 0,
        retry_count INTEGER DEFAULT 0, retry_at INTEGER DEFAULT 0, last_error TEXT,
        reminder_pending INTEGER DEFAULT 0, sent TEXT,
        PRIMARY KEY(scope,kind,local_id), UNIQUE(scope,eid));
    CREATE TABLE IF NOT EXISTS john_calendar_conflicts(
        scope TEXT, eid TEXT, reason TEXT, local TEXT, remote TEXT, detected INTEGER, choice TEXT,
        PRIMARY KEY(scope,eid));
    CREATE TRIGGER IF NOT EXISTS john_calendar_new_task AFTER INSERT ON todos
        WHEN NEW.deadline IS NOT NULL BEGIN
        INSERT INTO john_calendar_links(scope,kind,local_id,eid)
            SELECT scope,'todo',NEW.id,seed || '0' || NEW.id FROM john_calendar_state
            WHERE NEW.chat_id IN (SELECT value FROM json_each(aliases));
        END;
    CREATE TRIGGER IF NOT EXISTS john_calendar_new_agenda AFTER INSERT ON reminders
        WHEN NEW.task_type IN ('acara','reminder') BEGIN
        INSERT INTO john_calendar_links(scope,kind,local_id,eid)
            SELECT scope,CASE NEW.task_type WHEN 'acara' THEN 'event' ELSE 'reminder' END,
                   NEW.id,seed || '1' || NEW.id FROM john_calendar_state
            WHERE NEW.chat_id IN (SELECT value FROM json_each(aliases))
              AND ((NEW.task_type='acara' AND NEW.event_at IS NOT NULL) OR
                   (NEW.task_type='reminder' AND reminders=1));
        END;
    CREATE TRIGGER IF NOT EXISTS john_calendar_task AFTER UPDATE OF task,description,deadline,done,deleted_at
        ON todos BEGIN UPDATE john_calendar_links SET dirty=1 WHERE kind='todo' AND local_id=NEW.id; END;
    CREATE TRIGGER IF NOT EXISTS john_calendar_agenda AFTER UPDATE OF message,event_at,remind_at,
        status,recurrence,deleted_at ON reminders BEGIN
        UPDATE john_calendar_links SET dirty=1 WHERE kind IN ('event','reminder') AND local_id=NEW.id; END;
    """)


class CalendarSync:
    def __init__(self, store, caller, api, tasks, agenda, *, reminders=False, history=False,
                 timezone='Asia/Jakarta', dry=False, clock=now_ms):
        caller.require_owner()
        self.store, self.db, self.caller = store, store.db, caller
        self.clause, self.aliases = store._scope(caller)
        if any(alias.endswith('@g.us') for alias in self.aliases):
            raise PermissionError()
        self.api, self.tasks, self.agenda = api, tasks, agenda
        self.scope = dump([OWNER, api.calendar])
        self.reminders, self.history = reminders, history
        self.zone, self.dry, self.clock = ZoneInfo(timezone), dry, clock
        schema(self.db)
        with self.db:
            self.sql('INSERT OR IGNORE INTO john_calendar_state(scope,activated,seed) VALUES(?,?,?)',
                     self.scope, clock(), secrets.token_hex(16))
            self.sql('UPDATE john_calendar_state SET aliases=NULL WHERE scope<>?', self.scope)
            self.sql('UPDATE john_calendar_state SET aliases=?, reminders=? WHERE scope=?',
                     dump(self.aliases), int(reminders), self.scope)

    def sql(self, query, *args):
        return self.db.execute(query, args)

    def links(self, condition='1', *args):
        query = f'''SELECT * FROM john_calendar_links WHERE scope=? AND (? OR kind<>'reminder')
                    AND ((kind='todo' AND local_id IN (SELECT id FROM todos WHERE {self.clause}))
                      OR (kind<>'todo' AND local_id IN (SELECT id FROM reminders WHERE {self.clause}
                          AND task_type IN ('acara','reminder')))) AND '''
        return [dict(r) for r in self.sql(query + condition, self.scope, self.reminders,
                                         *self.aliases, *self.aliases, *args)]

    def change(self, key, **fields):
        self.sql('UPDATE john_calendar_links SET ' + ','.join(k+'=?' for k in fields)
                 + ' WHERE scope=? AND eid=?', *fields.values(), self.scope, key)

    def row(self, link):
        table = 'todos' if link['kind'] == 'todo' else 'reminders'
        row = self.sql(f'SELECT * FROM {table} WHERE id=? AND {self.clause}',
                       link['local_id'], *self.aliases).fetchone()
        if row and (table == 'todos' or row['task_type'] == ('acara' if link['kind'] == 'event' else 'reminder')):
            return dict(row)

    def conflicts(self):
        return [dict(r) for r in self.sql('SELECT eid,reason,detected FROM john_calendar_conflicts WHERE scope=?',
                                          self.scope)]

    def resolve(self, key, choice):
        if choice not in ('john', 'google'):
            raise ValueError()
        with self.db:
            if not self.sql("UPDATE john_calendar_conflicts SET choice=? WHERE scope=? AND eid=? AND reason='overlap'",
                            choice, self.scope, key).rowcount:
                raise ValueError()

    def conflict(self, event, reason, local=None):
        event = {k: event[k] for k in ('id', 'etag', 'status', 'summary', 'description', 'start', 'end',
                                      'recurrence', 'recurringEventId') if k in event}
        self.sql('INSERT OR REPLACE INTO john_calendar_conflicts VALUES(?,?,?,?,?,?,NULL)',
                 self.scope, event['id'], reason, dump(local), dump(event), self.clock())

    def event_id(self, kind, ident, generation):
        return digest([self.state['seed'], kind, ident, generation])

    def backfill(self):
        for kind, table, condition in [('todo', 'todos', 'deadline IS NOT NULL AND done=0'),
                                       ('event', 'reminders', "task_type='acara' AND event_at IS NOT NULL"),
                                       ('reminder', 'reminders', "task_type='reminder'")]:
            if kind == 'reminder' and not self.reminders:
                continue
            if kind != 'todo':
                condition += " AND status='pending'"
            for row in self.sql(f'SELECT id FROM {table} WHERE {self.clause} AND deleted_at IS NULL AND '
                                + condition + ' AND NOT EXISTS(SELECT 1 FROM john_calendar_links WHERE '
                                f'scope=? AND kind=? AND local_id={table}.id) LIMIT 100',
                                *self.aliases, self.scope, kind):
                self.sql('INSERT OR IGNORE INTO john_calendar_links(scope,kind,local_id,eid) VALUES(?,?,?,?)',
                         self.scope, kind, row[0], self.event_id(kind, row[0], 1))

    def apply(self, kind, row, value):
        s, c = self.store, self.caller
        if not value:
            method = s.update_task if kind == 'todo' else s.update_reminder
            return method(c, row['id'], {'deleted_at': self.clock()})
        at = value['at']
        if kind == 'todo':
            if not row:
                row = s.add_task(c, value['title'], deadline=at, description=value['description'])
                if not value['done']:
                    return row
            elif row['deleted_at'] is not None:
                s.restore_task(c, row['id'])
            patch = dict(task=value['title'], description=value['description'], done=value['done'])
            if row['deadline'] != at:
                patch['deadline'] = at
            return s.update_task(c, row['id'], patch)
        message = value['title'] + ('\n' + value['description'] if value['description'] else '')
        lead = row['event_at'] - row['remind_at'] if row and row['event_at'] else 3600000
        fields = dict(message=message, recurrence=value['recurrence'], event_at=at if kind == 'event' else None,
                      remind_at=at - lead if kind == 'event' else at)
        if not row:
            row = s.add_reminder(c, task_type='acara' if kind == 'event' else kind, **fields)
            if not value['done']:
                return row
        return s.update_reminder(c, row['id'], dict(fields, deleted_at=None,
                                                     status='completed' if value['done'] else 'pending'))

    def receive(self, event):
        key = event['id']
        with self.db:
            self.sql('BEGIN IMMEDIATE')
            link = self.sql('SELECT * FROM john_calendar_links WHERE scope=? AND eid=?', self.scope, key).fetchone()
            kind = link['kind'] if link else classify(event)
            if kind == 'reminder' and not self.reminders:
                return
            row = self.row(link) if link else None
            if link and not row:
                return
            if not link:
                if event.get('status') == 'cancelled' or event.get('eventType', 'default') != 'default':
                    return
                if private(event).get('john_id'):
                    return self.conflict(event, 'unlinked marker')
                if not (self.api.dedicated or self.history) and (
                        not event.get('created') or timestamp(event['created']) < self.state['activated']):
                    return
            base = json.loads(link['base']) if link else None
            local = local_value(row, kind, base) if row else None
            pending = self.sql('SELECT * FROM john_calendar_conflicts WHERE scope=? AND eid=?',
                               self.scope, key).fetchone()
            if (link and not pending and not link['sent'] and event.get('etag')
                    and link['etag'] == event['etag'] and not link['dirty']):
                return
            if pending and pending['reason'] == 'series exception':
                return
            try:
                remote = remote_value(event, kind)
                if remote and not event.get('etag'):
                    raise ValueError()
            except (KeyError, TypeError, ValueError, OverflowError):
                return self.conflict(event, 'unsupported', local)
            if link and link['sent'] and dump(remote) == link['sent']:
                if remote and not link['etag'] and private(event).get('john_hash') != digest(remote):
                    return self.conflict(event, 'collision', local)
                base = remote
            elif link and not link['etag'] and not link['deleted'] and remote:
                return self.conflict(event, 'collision', local)
            choice = pending and pending['choice']
            if choice and (json.loads(pending['remote']).get('etag') != event.get('etag')
                           or pending['local'] != dump(local)):
                return self.conflict(event, 'overlap', local)
            try:
                target = (local if choice == 'john' else remote if choice == 'google'
                          else merge(base, local, remote))
            except ValueError:
                return self.conflict(event, 'overlap', local)
            changed = local != target
            if changed:
                self.sql('SAVEPOINT import_row')
                try:
                    row = self.apply(kind, row, target)
                except ValueError:
                    self.sql('ROLLBACK TO import_row')
                    return self.conflict(event, 'invalid fields', local)
                self.counts['delete' if not target else 'update' if link else 'create'] += 1
            if not link:
                self.sql('INSERT INTO john_calendar_links(scope,kind,local_id,eid) VALUES(?,?,?,?) '
                         'ON CONFLICT(scope,kind,local_id) DO UPDATE SET eid=excluded.eid',
                         self.scope, kind, row['id'], key)
            self.change(key, base=dump(remote), etag=event.get('etag'), deleted=int(remote is None),
                        dirty=int(target != remote), reminder_pending=int(changed or (link and link['reminder_pending']) or 0),
                        sent=None, retry_count=0, retry_at=0, last_error=None)
            self.sql('DELETE FROM john_calendar_conflicts WHERE scope=? AND eid=?', self.scope, key)

    def push(self, link):
        key, kind = link['eid'], link['kind']
        with self.db:
            self.sql('BEGIN IMMEDIATE')
            row = self.row(link)
            if not row:
                return
            base = json.loads(link['base'])
            value = local_value(row, kind, base)
            if not value and not base and link['sent'] and not link['etag']:
                # Never delete an unconfirmed create. Rotate the ID in case the old request arrives late.
                self.change(key, dirty=0, deleted=1, sent=None)
                return
            if value and (not value['at'] or value['recurrence'] not in (None, *RULES.values())
                          or '\n' in value['title'] or (kind == 'event' and value['title'].startswith('[DONE]'))):
                self.conflict({'id': key}, 'invalid local fields', value)
                return
            if value == base and not link['sent']:
                self.change(key, dirty=0)
                return
            if link['deleted'] and value:
                generation = link['generation'] + 1
                new = self.event_id(kind, row['id'], generation)
                self.change(key, eid=new, generation=generation, etag=None, deleted=0)
                link.update(eid=new, generation=generation, etag=None, deleted=0)
                key = new
            action = 'delete' if not value else 'update' if link['etag'] else 'create'
            self.counts[action] += 1
            if self.dry:
                return
            body = payload(link, value, self.zone) if value else None
            self.change(key, sent=dump(value))
        try:
            result = self.api.write(key, body, link['etag'])
        except CalendarError as exc:
            if exc.status in (409, 412):
                self.receive(self.api.get(key))
                return
            raise
        with self.db:
            self.sql('BEGIN IMMEDIATE')
            current = self.row(link)
            dirty = not current or local_value(current, kind, value) != value
            self.change(key, base=dump(value), etag=result['etag'] if value else None,
                        deleted=int(not value), dirty=int(dirty), retry_count=0, retry_at=0,
                        last_error=None, sent=None)

    def reconcile(self):
        if self.dry:
            return
        for link in self.links('reminder_pending=1 LIMIT 100'):
            row = self.row(link)
            if row:
                sync = self.tasks.sync_task if link['kind'] == 'todo' else self.agenda.sync
                if sync(self.caller, row)['ok']:
                    with self.db:
                        self.change(link['eid'], reminder_pending=0)

    def run(self):
        self.counts = dict(create=0, update=0, delete=0, failed=0)
        self.state = self.sql('SELECT * FROM john_calendar_state WHERE scope=?', self.scope).fetchone()
        config = digest([self.reminders, self.history, self.api.dedicated, self.aliases])
        token = self.state['token'] if self.state['config'] == config else None
        self.reconcile()
        with self.db:
            self.backfill()
        try:
            events, cursor = self.api.changes(token)
        except CalendarError as exc:
            if exc.status != 410 or not token:
                raise
            token = None
            events, cursor = self.api.changes(None)
        if not token:
            for link in self.links('deleted=0 AND etag IS NOT NULL'):
                if link['eid'] not in events:
                    try:
                        events[link['eid']] = self.api.get(link['eid'])
                    except CalendarError as exc:
                        if exc.status != 404:
                            raise
                        with self.db:
                            self.conflict({'id': link['eid']}, 'missing')
        for conflict in self.sql('SELECT eid FROM john_calendar_conflicts WHERE scope=? AND choice IS NOT NULL',
                                 self.scope):
            key = conflict[0]
            if key not in events:
                events[key] = self.api.get(key)
        with self.db:
            for event in events.values():
                if event.get('recurringEventId'):
                    master = event['recurringEventId']
                    if (self.api.dedicated or self.history or self.links('eid=?', master)
                            or (master in events and events[master].get('created')
                                and timestamp(events[master]['created']) >= self.state['activated'])):
                        self.conflict(dict(event, id=master), 'series exception')
        try:
            for event in events.values():
                if not self.dry and sum(self.counts.values()) >= 100:
                    # Replay this cursor next time. Applied revisions are skipped by ETag.
                    return dict(self.counts, conflicts=len(self.conflicts()), backlog=True)
                if not event.get('recurringEventId'):
                    self.receive(event)
            with self.db:
                self.sql('UPDATE john_calendar_state SET token=?,config=?,last_success=? WHERE scope=?',
                         cursor, config, self.clock(), self.scope)
            for link in self.links('''dirty=1 AND retry_at<=? AND eid NOT IN
                    (SELECT eid FROM john_calendar_conflicts WHERE scope=?) ORDER BY retry_at LIMIT 100''',
                                   self.clock(), self.scope):
                try:
                    self.push(link)
                except (CalendarError, OSError) as exc:
                    count = link['retry_count'] + 1
                    delay = min(3600, 30 * 2 ** min(count, 7)) + random.randrange(30)
                    with self.db:
                        self.change(link['eid'], retry_count=count, retry_at=self.clock()+delay*1000,
                                    last_error=str(getattr(exc, 'status', 'network')))
                    self.counts['failed'] += 1
        finally:
            self.reconcile()
        return dict(self.counts, conflicts=len(self.conflicts()))
