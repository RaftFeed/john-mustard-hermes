"""Schemas for business tools only; generic capabilities belong to upstream Hermes."""


def schema(name, description, actions, properties):
    return {'name': name, 'description': description, 'parameters': {
        'type': 'object', 'properties': {'action': {'type': 'string', 'enum': actions}, **properties},
        'required': ['action'], 'additionalProperties': False}}


STRING = {'type': 'string'}
ID = {'type': 'integer', 'minimum': 1}
TIME = {'type': ['integer', 'null'], 'description': 'Unix timestamp in milliseconds; interpret user times in Asia/Jakarta.'}
TASK_FIELDS = {'task': STRING, 'deadline': TIME, 'description': STRING, 'tag': {'type': ['string', 'null']},
               'category': STRING, 'assignee': STRING, 'done': {'type': 'boolean'}}
SCHEMAS = [
    schema('john_tasks', 'Persistent personal tasks with deadlines, distinct from the native session todo_list planner. '
           'Use actual record IDs returned by list/add. Caller scope is resolved by Hermes, never from arguments.',
           ['list', 'add', 'update', 'delete', 'reconcile'],
           {'id': ID, **{key: value for key, value in TASK_FIELDS.items() if key != 'done'},
            'changes': {'type': 'object', 'properties': TASK_FIELDS, 'additionalProperties': False}}),
    schema('john_notes', 'Read and persist John notes in the current authenticated chat scope.',
           ['list', 'save', 'delete'], {'id': ID, 'key': STRING, 'content': STRING}),
    schema('john_contacts', 'Owner-only private contact directory. This tool does not send messages.',
           ['list', 'save'], {'name': STRING, 'phone': STRING, 'role': STRING, 'notes': STRING, 'relationship': STRING}),
    schema('john_agenda', 'Read or complete existing John reminders/events. Use native cronjob_manage to create new '
           'scheduled work. Existing John rows remain available for migration and historical lookup.',
           ['list', 'complete', 'delete'], {'id': ID}),
    schema('john_vault', 'Owner-only persistent document/evidence vault. List records or resolve an actual file '
           'for native analysis or sending. Never guess IDs or paths.', ['list', 'get'], {'id': ID}),
    schema('john_logbook', 'Owner-only activity logbooks, original evidence, CSV export and one-way Sheets sync. '
           'Draft evidence before analysis. Fill date/time/location/type/category only from explicit user data; '
           'leave unknown fields empty. Update the existing draft ID instead of creating another.',
           ['status', 'books', 'new', 'use', 'list', 'draft', 'update', 'enable', 'disable', 'export', 'sync'],
           {'id': ID, 'name': STRING, 'path': STRING,
            'changes': {'type': 'object', 'properties': {key: STRING for key in
                        ['tanggal', 'mulai', 'selesai', 'keterangan', 'tipe', 'lokasi', 'berita']},
                        'additionalProperties': False}}),
]
