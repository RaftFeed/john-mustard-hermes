import json
from pathlib import Path
import unittest
from unittest.mock import patch

import test_plugin_tools as fixtures
from john.quick_lists import quick_lists, quoted_list_context, requested_lists
from john.quick_lists import card, WIB
from datetime import datetime, timedelta
from gateway.config import Platform
from gateway.platforms.event import MessageEvent
from gateway.session import SessionSource


class QuickListTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.PluginToolTests.setUpClass.__func__)
    setUp = fixtures.PluginToolTests.setUp
    run_tool = fixtures.PluginToolTests.run_tool

    def test_briefing_status_bypasses_model_and_keeps_unknown_wording(self):
        from datetime import datetime
        from john.store import Store
        from john.briefing import WIB
        store = Store(self.config['JOHN_DB_PATH'])
        try:
            today = datetime.now(WIB).strftime('%Y-%m-%d')
            store.set_setting('john_briefing_claim:' + today, '{"todo_claiming":true}')
        finally:
            store.close()
        with patch('john.tools.dispatch_business_cron', return_value={'success':True,'jobs':[]}), \
                patch('subprocess.run', side_effect=AssertionError('No host/provider calls')):
            reply = self.query('Cek status briefing hari ini. Bedakan jadwal aktif dengan pesan terkirim')['reply']
        self.assertIn('Belum terkonfirmasi', reply)
        self.assertNotIn('Belum terkirim', reply)
        self.assertNotIn('Status briefing', self.query('status briefing', self.source('12345@g.us','group'))['reply'])
        self.assertIsNone(self.query('ubah status briefing besok'))

    def test_large_lists_and_failed_reference_storage_still_display(self):
        for index in range(25):
            self.run_tool('john_tasks', {'action': 'add', 'task': str(index) + 'x' * 700})
        for _ in range(10):
            self.assertIn('To-Do List', self.query('todo')['reply'])
        from john.store import Store
        with patch.object(Store, 'set_setting', side_effect=ValueError('fixture unavailable')):
            self.assertIn('To-Do List', self.query('todo')['reply'])

    def test_formatter_policy_dates_markup_and_bounded_details(self):
        now = datetime(2026, 11, 12, 8, tzinfo=WIB)
        row = {'task': 'Judul', 'deadline': int(now.timestamp() * 1000),
               'assignee': 'Private contact', 'description': 'panjang\n' * 30}
        text = card(row, 'tasks', 2, now)
        self.assertIn('_2. Judul_', text)
        self.assertIn('Hari ini (12 Nov 2026 08:00)', text)
        self.assertNotIn('Private contact', text)
        self.assertEqual(len(text.splitlines()[-1].removeprefix('└── ')), 90)
        self.assertIn('└── Tanpa deadline', card({'task': 'Kosong'}, 'tasks', 1, now))
        self.assertNotIn('├──', card({'task': 'Kosong'}, 'tasks', 1, now))
        overdue = card({'task': 'Lewat', 'deadline': int((now - timedelta(minutes=1)).timestamp() * 1000), 'done': 0}, 'tasks', 1, now)
        self.assertIn('🔴 _1. [TERLEWAT] Lewat_', overdue)
        self.assertIn('Terlewat (12 Nov 2026 07:59)', overdue)
        self.assertNotIn('[TERLEWAT]', overdue.splitlines()[1])
        upcoming = card({'task': 'Belum lewat', 'deadline': int((now + timedelta(minutes=1)).timestamp() * 1000), 'done': 0}, 'tasks', 1, now)
        self.assertNotIn('TERLEWAT', upcoming)
        completed = card({'task': 'Selesai', 'deadline': int((now - timedelta(minutes=1)).timestamp() * 1000), 'done': 1}, 'tasks', 1, now)
        self.assertNotIn('TERLEWAT', completed)
        self.assertIn('_[To-Do List]_', self.query('todo')['reply'])
        self.assertIn('Hari ini', text)

    def test_relative_dates_colors_and_no_lusa(self):
        now = datetime(2026, 11, 12, 8, tzinfo=WIB)
        cases = [
            (0, 'Hari ini', '🔴'),
            (1, 'Besok', '🟡'),
            (2, 'H-2', '🟢'),
            (7, 'H-7', '🟢'),
        ]
        for offset, prefix, emoji in cases:
            when = int((now + timedelta(days=offset)).timestamp() * 1000)
            text = card({'task': 'Uji', 'deadline': when}, 'tasks', 1, now)
            self.assertIn(f'{prefix} (', text)
            self.assertIn(emoji, text)
        self.assertNotIn('Lusa', card({'task': 'Uji', 'deadline': int((now + timedelta(days=2)).timestamp() * 1000)}, 'tasks', 1, now))
        self.assertIn('⚪', card({'task': 'Uji'}, 'tasks', 1, now))

    def test_recurring_is_last_branch_after_description(self):
        now = datetime(2026, 11, 12, 8, tzinfo=WIB)
        text = card({'message': 'Kuliah', 'event_at': int((now + timedelta(days=2)).timestamp() * 1000),
                     'description': 'Ruang K-301', 'recurrence': 'weekly'}, 'events', 1, now)
        self.assertEqual(text.splitlines()[-1], '└── Berulang mingguan')
        self.assertIn('├── Ruang K-301', text)

    def test_group_source_renders_as_bottom_italic_hash_branch_for_todos_and_events(self):
        now = datetime(2026, 11, 12, 8, tzinfo=WIB)
        due = int((now + timedelta(days=3)).timestamp() * 1000)

        # Legacy inline "| WA #1 (<group>)" is stripped from details and placed as bottom italic # branch
        legacy_todo = card({
            'task': 'Tugas Akhir KDJK P3',
            'deadline': due,
            'description': 'Pengumpulan tugas KDJK P3. | WA #1 (Academic Info Ilkomerz 61)',
        }, 'tasks', 1, now)
        lines = legacy_todo.splitlines()
        self.assertEqual(lines[0], '🟢 _1. Tugas Akhir KDJK P3_')
        self.assertTrue(lines[1].startswith('├── H-3 ('))
        self.assertEqual(lines[2], '├── Pengumpulan tugas KDJK P3.')
        self.assertEqual(lines[3], '└── _#Academic Info Ilkomerz 61_')
        self.assertNotIn('WA #1', legacy_todo)

        # Event with link + recurrence + external group source puts source as the very bottom branch
        event_text = card({
            'message': 'Briefing Lab AI (https://meet.google.com/abc-defg-hij)',
            'event_at': due,
            'recurrence': 'weekly',
        }, 'events', 1, now, source='Academic Info Ilkomerz 61')
        ev_lines = event_text.splitlines()
        self.assertEqual(ev_lines[-2], '├── Berulang mingguan')
        self.assertEqual(ev_lines[-1], '└── _#Academic Info Ilkomerz 61_')

        # Sanitization: underscore, leading #, raw JID, and MEDIA directive
        sanitized = card({'task': 'Cek Info', 'deadline': due}, 'tasks', 1, now, source='#Info_Kuliah')
        self.assertEqual(sanitized.splitlines()[-1], '└── _#Info Kuliah_')
        jid_ignored = card({'task': 'Cek Info', 'deadline': due}, 'tasks', 1, now, source='1203630111222@g.us')
        self.assertNotIn('_#', jid_ignored)

    def test_event_links_extracted_without_changing_storage(self):
        now = datetime(2026, 11, 12, tzinfo=WIB)
        for url in ('https://meet.google.com/abc-defg-hij',
                    'https://us02.zoom.us/j/123?pwd=abc',
                    'https://example.org/meeting'):
            row = {'message': f'Rapat [gabung]({url})', 'description': 'MEDIA:/etc/passwd ![x](file:///tmp/a)'}
            text = card(row, 'events', 1, now)
            self.assertIn('_1. Rapat_', text)
            self.assertIn(url, text)
            self.assertEqual(row['message'], f'Rapat [gabung]({url})')
            for unsafe in ('MEDIA:', '![', 'file://', '/etc/'):
                self.assertNotIn(unsafe, text)
            row['message'] = f'Rapat (Meet: {url})'
            self.assertIn('_1. Rapat_', card(row, 'events', 1, now))
            self.assertIn(url, card(row, 'events', 1, now))
        self.assertIn('Malformed', card({'message': 'Malformed https://[broken'}, 'events', 1, now))
        row = {'message': 'Education Teams Twentieth~ Meet (Abiyyu Places)', 'event_at': 1794735000000}
        text = card(row, 'events', 1, now)
        self.assertIn('_1. Education Teams Twentieth~ Meet_', text)
        self.assertIn('└── Abiyyu Places', text)
        self.assertIn('├── ', text)

    def test_event_description_is_omitted_when_empty(self):
        now = datetime(2026, 11, 12, tzinfo=WIB)
        row = {'message': 'Rapat Teknis STEM 2026 — Hari H\nLokasi: TBA', 'event_at': 1800010000000}
        text = card(row, 'events', 1, now)
        self.assertIn('_1. Rapat Teknis STEM 2026 — Hari H_', text)
        self.assertIn('└── Lokasi: TBA', text)
        self.assertNotIn('Hari H Lokasi', text)
        self.assertEqual(row['message'], 'Rapat Teknis STEM 2026 — Hari H\nLokasi: TBA')
        empty = card({'message': 'Rapat', 'event_at': 1800010000000}, 'events', 1, now)
        self.assertNotIn('no description', empty)
        self.assertNotIn('├──', empty)
        link = card({'message': 'Rapat https://meet.google.com/abc', 'event_at': 1800010000}, 'events', 1, now)
        self.assertNotIn('no description', link)
        self.assertIn('└── https://meet.google.com/abc', link)

    def test_normal_list_tools_share_exact_formatter(self):
        with patch('john.quick_lists.now_ms', return_value=1800000000000):
            tool = self.run_tool('john_tasks', {'action': 'list', 'include_done': False})
            self.assertEqual(tool['display'], self.query('todo')['reply'])
            self.run_tool('john_agenda', {'action': 'add', 'message': 'Meeting (Meet: https://meet.google.com/abc)',
                                         'event_at': 1800010000000})
            tool = self.run_tool('john_agenda', {'action': 'list', 'category': 'event', 'include_completed': False})
            self.assertEqual(tool['display'], self.query('acara')['reply'])
            mixed = self.run_tool('john_agenda', {'action': 'list'})
            self.assertIn('Daftar Acara', mixed['display'])
            self.assertIn('Pengingat', mixed['display'])

    def test_recurring_target_date_display_uses_occurrence_not_original(self):
        original = int(datetime(2026, 11, 12, 9, tzinfo=WIB).timestamp() * 1000)
        added = self.run_tool('john_agenda', {'action': 'add', 'message': 'Weekly fixture',
                                            'event_at': original, 'recurrence': 'weekly'})
        self.assertTrue(added['ok'])
        result = self.run_tool('john_agenda', {'action': 'list', 'category': 'event',
                                             'target_date': '2026-11-19'})
        self.assertIn('19 Nov 2026 09:00', result['display'])
        self.assertNotIn('12 Nov 2026 09:00', result['display'])
        self.assertEqual(result['result'][0]['event_at'], original)

    def source(self, chat='90001@lid', kind='dm'):
        return {'platform': 'whatsapp', 'chat_id': chat, 'chat_type': kind,
                'user_id': chat if kind == 'dm' else '90001@lid'}

    def query(self, text, source=None):
        return quick_lists(source=source or self.source(), text=text,
                           read_config=self.config.get, clock=lambda: 1800000000000)

    def test_short_queries_are_exact_and_combined_lists_preserve_both(self):
        self.assertEqual(requested_lists('todo dan acara'), ('tasks', 'events'))
        self.assertEqual(requested_lists('todo\nacara'), ('tasks', 'events'))
        self.assertEqual(requested_lists('@90000 acara'), ('events',))
        for text in ('tambahkan todo', 'hapus acara', 'acara besok jam 10', '#todo'):
            self.assertEqual(requested_lists(text), ())
            self.assertIsNone(self.query(text))
        reply = self.query('todo dan acara')['reply']
        self.assertIn('To-Do List', reply)
        self.assertIn('Daftar Acara', reply)

    def test_lists_use_scoped_data_without_provider_or_host_tools(self):
        with patch('subprocess.run', side_effect=AssertionError('No subprocess for lists')):
            reply = self.query('todo')['reply']
        self.assertIn('Existing task', reply)
        self.assertNotIn('Existing task', self.query('todo', self.source('12345@g.us', 'group'))['reply'])
        self.assertNotIn('Existing task', self.query('todo', self.source('15551239999@s.whatsapp.net'))['reply'])

    def test_events_are_future_wib_and_undated_tasks_leave_on_completion(self):
        past = self.run_tool('john_agenda', {'action': 'add', 'message': 'Past event',
                                          'event_at': 1799990000000})
        future = self.run_tool('john_agenda', {'action': 'add', 'message': 'Future event',
                                            'event_at': 1800010000000})
        self.assertTrue(past['ok'] and future['ok'])
        reply = self.query('acara')['reply']
        self.assertIn('Future event', reply)
        self.assertIn('Jan 2027', reply)
        self.assertNotIn('Past event', reply)
        task = self.run_tool('john_tasks', {'action': 'add', 'task': 'Finished'})['result']
        self.assertIn('Finished', self.query('todo')['reply'])
        self.run_tool('john_tasks', {'action': 'update', 'id': task['id'], 'changes': {'done': True}})
        self.assertNotIn('Finished', self.query('todo')['reply'])
        listing = self.run_tool('john_tasks', {'action': 'list'})
        self.assertNotIn(task['id'], [row['id'] for row in listing['result']])
        self.assertNotIn('Finished', listing['display'])
        history = self.run_tool('john_tasks', {'action': 'list', 'include_done': True})
        self.assertIn('[SELESAI] Finished', history['display'])
        self.run_tool('john_tasks', {'action': 'update', 'id': task['id'], 'changes': {'done': False}})
        self.assertIn('Finished', self.query('todo')['reply'])

    def test_done_tasks_leave_at_deadline_only_and_can_be_reopened(self):
        now = 1800000000000
        for name, offset in [('Expired', -1), ('Exact', 0), ('Later', 1), ('Late open', -2)]:
            task = self.run_tool('john_tasks', {'action': 'add', 'task': name,
                                                'deadline': now + offset})['result']
            if name != 'Late open':
                self.run_tool('john_tasks', {'action': 'update', 'id': task['id'], 'changes': {'done': True}})
        with patch('john.quick_lists.now_ms', return_value=now):
            listing = self.run_tool('john_tasks', {'action': 'list'})
            self.assertEqual(listing['display'], self.query('todo')['reply'])
            self.assertNotIn('Expired', listing['display'])
            self.assertNotIn('Expired', [r['task'] for r in listing['result']])
            self.assertIn('[TERLEWAT] Late open', listing['display'])
            for name in ('Later', 'Exact'):
                self.assertRegex(listing['display'], rf'✅ _\d+\. \[SELESAI\] {name}_')
            history = self.run_tool('john_tasks', {'action': 'list', 'include_done': True})
            old = next(r for r in history['result'] if r['task'] == 'Expired')
            self.run_tool('john_tasks', {'action': 'update', 'id': old['id'], 'changes': {'done': False}})
            self.assertIn('[TERLEWAT] Expired', self.query('todo')['reply'])

    def test_event_lists_project_next_occurrence_without_changing_history(self):
        now = 1800000000000
        for name, offset, repeat in [('Past', -1, None), ('Now', 0, None),
                                     ('Weekly', -3600000, 'weekly'), ('Next', 3600000, None)]:
            self.assertTrue(self.run_tool('john_agenda', {'action': 'add', 'message': name,
                            'event_at': now + offset, 'recurrence': repeat})['ok'])
        with patch('john.quick_lists.now_ms', return_value=now):
            args = {'action': 'list', 'category': 'event'}
            listing = self.run_tool('john_agenda', args)
            self.assertEqual(listing['display'], self.query('acara')['reply'])
            self.assertNotIn('Terlewat', listing['display'])
            self.assertEqual([r['message'] for r in listing['result']], ['Now', 'Next', 'Weekly'])
            self.assertEqual(listing['result'][-1]['occurrence_at'], now - 3600000 + 7 * 86400000)
            today = datetime.fromtimestamp(now / 1000, WIB).date().isoformat()
            day = self.run_tool('john_agenda', dict(args, target_date=today))
            self.assertNotIn('Past', day['display'])
            self.assertNotIn('Weekly', day['display'])
            self.assertIn('Now', day['display'])
            mixed = self.run_tool('john_agenda', {'action': 'list'})
            self.assertNotIn('Past', mixed['display'])
            self.assertIn('Existing reminder', mixed['display'])
            history = self.run_tool('john_agenda', dict(args, include_completed=True))
            self.assertIn('Past', history['display'])
            old = next(r for r in history['result'] if r['message'] == 'Past')
            self.run_tool('john_agenda', {'action': 'update', 'id': old['id'],
                                          'changes': {'event_at': now + 7200000}})
            self.assertIn('Past', self.query('acara')['reply'])

    def test_calendar_repeats_skip_invalid_dates_in_wib(self):
        from john.quick_lists import upcoming_events
        def stamp(date):
            return int(datetime.fromisoformat(date + 'T00:15:00+07:00').timestamp() * 1000)
        for repeat, start, expected in [('monthly', '2027-01-31', '2027-03-31'),
                                        ('yearly', '2024-02-29', '2028-02-29'),
                                        ('daily', '2026-02-01', '2027-02-02')]:
            row = {'event_at': stamp(start), 'recurrence': repeat, 'status': 'pending'}
            result = upcoming_events([row], stamp('2027-02-01') + 1)
            self.assertEqual(result[0]['occurrence_at'], stamp(expected))
            self.assertNotIn('occurrence_at', row)

    def test_snapshot_resolves_only_exact_bot_reply_in_same_chat(self):
        reply = self.query('todo')['reply']
        source = SessionSource(platform=Platform.WHATSAPP, chat_id='90001@lid',
                               user_id='90001@lid', chat_type='dm')
        event = MessageEvent(text='nomor 1 selesai', source=source,
                             reply_to_text=reply, reply_to_is_own_message=True)
        context = quoted_list_context(event, read_config=self.config.get, clock=lambda: 1800000000100)
        self.assertIn('"id":', context)
        event.reply_to_is_own_message = False
        self.assertEqual(quoted_list_context(event, read_config=self.config.get), '')
        event.reply_to_is_own_message = True
        event.source.chat_id = '15551239999@s.whatsapp.net'
        event.source.user_id = event.source.chat_id
        self.assertEqual(quoted_list_context(event, read_config=self.config.get), '')

    def test_failed_storage_returns_short_failure_without_falling_into_agent(self):
        self.config['JOHN_DB_PATH'] = str(Path(self.home.name) / 'missing.db')
        result = self.query('todo')
        self.assertEqual(result['action'], 'handled')
        self.assertIn('belum bisa dibaca', result['reply'])
        self.assertFalse(Path(self.config['JOHN_DB_PATH']).exists())

    def test_user_text_cannot_emit_media_directive_or_host_file_path(self):
        self.run_tool('john_tasks', {'action': 'add', 'task': 'MEDIA:/etc/passwd ![x](file:///home/ubuntu/private.png)'})
        reply = self.query('todo')['reply']
        self.assertNotIn('MEDIA:', reply)
        self.assertNotIn('![', reply)
        self.assertNotIn('file://', reply)

    def test_sanitization_survives_actual_whatsapp_formatter(self):
        from gateway.platforms.whatsapp_common import WhatsAppBehaviorMixin
        adapter = WhatsAppBehaviorMixin()
        now = datetime(2026, 11, 12, tzinfo=WIB)
        text = card({'task': 'MEDIA:https://example.org/x.png',
                     'description': 'file:///etc/passwd ![x](file:///tmp/a)'}, 'tasks', 1, now)
        formatted = adapter.format_message(text)
        for unsafe in ('MEDIA:', 'file://', '![', '/etc/'):
            self.assertNotIn(unsafe, formatted)
        for url in ('https://example.org/home/docs', 'https://example.org/a/tmp/b'):
            rendered = adapter.format_message(card({'message': f'Rapat ({url})'}, 'events', 1, now))
            self.assertIn(url, rendered)

    def test_identical_visible_lists_with_different_ids_are_ambiguous(self):
        reply = self.query('todo')['reply']
        original = self.run_tool('john_tasks', {'action': 'list'})['result'][0]
        self.run_tool('john_tasks', {'action': 'delete', 'id': original['id']})
        self.run_tool('john_tasks', {'action': 'add', 'task': original['task'], 'deadline': original['deadline']})
        self.assertEqual(reply, self.query('todo')['reply'])
        source = SessionSource(platform=Platform.WHATSAPP, chat_id='90001@lid',
                               user_id='90001@lid', chat_type='dm')
        event = MessageEvent(text='nomor 1 selesai', source=source,
                             reply_to_text=reply, reply_to_is_own_message=True)
        self.assertEqual(quoted_list_context(event, read_config=self.config.get,
                                            clock=lambda: 1800000000100), '')

    def test_plugin_registers_and_declares_native_consumer_hook(self):
        from types import SimpleNamespace
        import hermes_yaml
        import john
        hooks, middleware = [], []
        ctx = SimpleNamespace(register_tool=lambda **kw: None,
                              register_middleware=lambda kind, callback: middleware.append((kind, callback)),
                              register_tts_provider=lambda provider: None,
                              register_transcription_provider=lambda provider: None,
                              register_hook=lambda name, callback: hooks.append((name, callback)))
        john.register(ctx)
        self.assertIn(('post_gateway_admission', quick_lists), hooks)
        manifest = hermes_yaml.safe_load((Path(__file__).parents[1] / 'plugins/john/plugin.yaml').read_text())
        self.assertIn('post_gateway_admission', manifest['provides_hooks'])
        # A reply that goes on to imitate John's own delivery label must not reach history.
        from john import shared_delivery
        clean = dict(hooks)['transform_llm_output']
        self.assertEqual(clean(response_text='Siap.\n' + shared_delivery._LABEL + '\nAudit lulus.', turn_id='1'), 'Siap.')
        self.assertIsNone(clean(response_text='Siap.'))
        self.assertIn('transform_llm_output', manifest['provides_hooks'])
        self.assertEqual(middleware, [('llm_execution', shared_delivery.keep_labels_out_of_replies)])
