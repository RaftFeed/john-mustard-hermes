import json
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.mentions import clear_memory as clear_mention_memory, remember_chat_member_name
from john.persona import addressed_group, is_name_mention, speaker_prompt, transport_aliases


class PersonaContextTests(unittest.TestCase):
    def setUp(self):
        clear_mention_memory()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.database = self.root / 'john.db'
        with closing(sqlite3.connect(self.database)) as connection:
            connection.executescript('CREATE TABLE contacts(name TEXT,phone TEXT,role TEXT,relationship TEXT);'
                'CREATE TABLE notes(id INTEGER,chat_id TEXT,key TEXT,content TEXT,updated_at INTEGER);')
            connection.execute('INSERT INTO contacts VALUES (?,?,?,?)', ('Mami', '15551230002', '', 'ibu'))
            connection.executemany('INSERT INTO contacts VALUES (?,?,?,?)', [
                ('Papi', '15551230004', '', 'ayah'),
                ('Karimah', '15551230005', '', ''),
                ('Razita Example', '15551230006', '', '')])
            connection.executemany('INSERT INTO notes VALUES (?,?,?,?,?)', [
                (1, '15551230002@c.us', 'preferensi_komunikasi_john', 'Panggil Bunda, pakai aku/kamu.', 2),
                (2, '15551230001@c.us', 'preferensi_komunikasi_john', 'OWNER PRIVATE PREFERENCE', 3),
                (3, '15551230002@c.us', 'rekening', 'PRIVATE BANK RECORD', 4),
                (4, '15551230002@c.us', 'preferensi_komunikasi', 'OLD MAMI PREFERENCE', 5),
                (5, '15551230005@c.us', 'preferensi_tone', 'OLD KARIMAH PREFERENCE', 5)])
            connection.commit()
        (self.root / 'lid-mapping-90002_reverse.json').write_text(json.dumps('15551230002'))
        (self.root / 'lid-mapping-15551230002.json').write_text(json.dumps('90002'))
        self.config = {'JOHN_OWNER_IDS': '15551230001,90001@lid', 'JOHN_DB_PATH': str(self.database),
                       'JOHN_WHATSAPP_SESSION': str(self.root)}

    def event(self, sender='90002@lid', *, group=True, raw=None):
        source = SimpleNamespace(platform=SimpleNamespace(value='whatsapp'), user_id=sender,
            chat_id='12345@g.us' if group else sender, chat_type='group' if group else 'dm')
        return SimpleNamespace(source=source, raw_message=raw, text='hello')

    def context(self, event):
        text = speaker_prompt(event, read_config=self.config.get)
        return text, json.loads(text[text.index('{'):])

    def test_verified_lid_restores_current_speaker_and_own_preference(self):
        text, data = self.context(self.event())
        self.assertEqual(data['speaker_name'], 'Mami')
        self.assertEqual(data['address'], 'Mami')
        self.assertIn('Panggil Bunda', data['communication_preference'])
        self.assertFalse(data['owner_privilege'])
        self.assertNotIn('OWNER PRIVATE', text)
        self.assertNotIn('PRIVATE BANK', text)
        self.assertNotIn('OLD MAMI PREFERENCE', text)

    def test_legacy_family_tones_and_archived_preference(self):
        for phone, address, dm_tone in [
                ('15551230004', 'Papi', 'tanpa gw/lu'),
                ('15551230005', 'Karimah', 'Gen Z'),
                ('15551230006', 'Razita atau Lord', 'Gen Z')]:
            with self.subTest(address=address):
                sender = phone + '@s.whatsapp.net'
                _, dm = self.context(self.event(sender, group=False))
                self.assertEqual(dm['address'], address)
                self.assertIn(dm_tone, dm['default_tone'])
                self.assertEqual(dm['communication_preference'], '')
                _, group = self.context(self.event(sender))
                self.assertIn('tanpa gw/lu', group['default_tone'])

    def test_switching_sender_never_carries_previous_speaker(self):
        self.context(self.event())
        text, data = self.context(self.event('90003@lid'))
        self.assertEqual(data['speaker_name'], 'belum terverifikasi')
        self.assertEqual(data['communication_preference'], '')
        self.assertNotIn('Mami', text)

    def test_owner_in_group_has_group_tone_and_no_owner_privilege(self):
        grp_text, data = self.context(self.event('90001@lid'))
        self.assertEqual(data['address'], 'Lord Rafid')
        self.assertNotIn('Mas', data['address'])
        self.assertIn('selalu panggil Lord Rafid dan dilarang keras memanggil Mas', grp_text)
        self.assertFalse(data['owner_privilege'])
        self.assertIn('tanpa gw/lu', data['default_tone'])
        dm_text, dm = self.context(self.event('90001@lid', group=False))
        self.assertTrue(dm['owner_privilege'])
        self.assertEqual(dm['address'], 'Lord Rafid')
        self.assertIn('selalu panggil Lord Rafid dan dilarang keras memanggil Mas', dm_text)

    def test_broken_reverse_mapping_does_not_borrow_contact_or_preferences(self):
        (self.root / 'lid-mapping-15551230002.json').write_text(json.dumps('different'))
        self.assertEqual(transport_aliases('90002@lid', self.root), {'90002@lid'})
        _, data = self.context(self.event())
        self.assertEqual(data['communication_preference'], '')
        self.assertEqual(data['speaker_name'], 'belum terverifikasi')

    def test_strict_group_gate_allows_john_word_and_rejects_commands_or_typos(self):
        for text in ['hello', '[Sticker]', '/help', '/john', '#john', 'jon', 'jhon',
                     'jogn', 'mustard', 'johnson', 'johnathan', 'wkwk']:
            event = self.event(raw={'body': text, 'botIds': ['90000@lid']})
            self.assertFalse(addressed_group(event), msg=text)
            self.assertFalse(is_name_mention(text), msg=text)
        for text in ['john', 'john lg ngapain', 'John suruh pd isi', 'oi john',
                     'ngetes doang john', 'bener gak john']:
            event = self.event(raw={'body': text, 'botIds': ['90000@lid']})
            self.assertTrue(addressed_group(event), msg=text)
            self.assertTrue(is_name_mention(text), msg=text)
        self.assertFalse(addressed_group(self.event(raw={'botIds': ['90000@lid'], 'quotedParticipant': '90003@lid'})))
        self.assertTrue(addressed_group(self.event(raw={'botIds': ['90000@lid'], 'mentionedIds': ['90000@lid']})))
        self.assertTrue(addressed_group(self.event(raw={'botIds': ['90000@lid'], 'quotedParticipant': '90000@lid'})))
        self.assertTrue(addressed_group(self.event(group=False)))
        for malformed in [{'botIds': None}, {'botIds': '90000@lid'},
                          {'botIds': ['90000@lid'], 'mentionedIds': None}]:
            self.assertFalse(addressed_group(self.event(raw=malformed)))

    def test_quote_author_is_separate_from_sender_and_mentions(self):
        event = self.event('90003@lid', raw={'quotedParticipant': '90002@lid',
                                           'mentionedIds': ['90001@lid']})
        text, data = self.context(event)
        self.assertEqual(data['speaker_name'], 'belum terverifikasi')
        self.assertEqual(data['quoted_author'], {'status': 'contact_match', 'name': 'Mami'})
        self.assertFalse(data['owner_privilege'])
        self.assertNotIn('Panggil Bunda', text)
        self.assertNotIn('15551230002', text)

    def test_quote_unknown_and_malformed_never_borrow_mention_identity(self):
        for author in [None, {}, '90003@lid', 'Mami', '../../secret@lid']:
            _, data = self.context(self.event('90003@lid', raw={
                'quotedParticipant': author, 'mentionedIds': ['90002@lid']}))
            self.assertIsNone(data['quoted_author']['name'])

    def test_native_quote_field_and_transport_display_label(self):
        event = self.event('90003@lid')
        event.reply_to_author_id = '90002@lid'
        event.source.user_name = 'Nama WhatsApp'
        _, data = self.context(event)
        self.assertEqual(data['quoted_author']['name'], 'Mami')
        self.assertEqual(data['speaker_display_name'], 'Nama WhatsApp')
        self.assertEqual(data['speaker_name'], 'belum terverifikasi')

    def test_dm_quote_does_not_disclose_another_contact(self):
        _, data = self.context(self.event('90003@lid', group=False,
                                        raw={'quotedParticipant': '90002@lid'}))
        self.assertIsNone(data['quoted_author']['name'])
        event = self.event('90003@lid')
        event.source.user_name = '90003@lid'
        _, data = self.context(event)
        self.assertNotIn('speaker_display_name', data)

    def test_group_mentioned_people_maps_known_non_bot_mentions(self):
        _, data = self.context(self.event(
            '90001@lid',
            raw={'botIds': ['90000@lid'], 'mentionedIds': ['90000@lid', '90002@lid', '90003@lid']},
        ))
        self.assertEqual(data['mentioned_people'], [
            {'id': '90002', 'name': 'Mami'},
            {'id': '90003', 'name': None},
        ])

    def test_friends_group_uses_casual_genz_tone_while_family_group_stays_polite(self):
        friends_evt = self.event('90001@lid', raw={'chatName': 'InformatIEEEon'})
        friends_prompt, friends_data = self.context(friends_evt)
        self.assertEqual(friends_data['chat_name'], 'InformatIEEEon')
        self.assertIn('gw/lu', friends_data['default_tone'])
        self.assertNotIn('tanpa gw/lu', friends_data['default_tone'])
        self.assertIn('grup teman', friends_prompt)

        # Named family group stays polite
        family_evt = self.event('90001@lid')
        family_evt.source.chat_name = 'HS2R Keluarga'
        _, family_data = self.context(family_evt)
        self.assertIn('tanpa gw/lu', family_data['default_tone'])

        # Mami/Papi inside a non-family group still stays polite
        mami_evt = self.event('90002@lid', raw={'chatName': 'InformatIEEEon'})
        _, mami_data = self.context(mami_evt)
        self.assertIn('tanpa gw/lu', mami_data['default_tone'])

    def test_group_knowledge_loads_only_own_chat_summary(self):
        from john.knowledge import safe_chat_key
        kroot = self.root / 'knowledge'
        dir_a = kroot / 'chats' / safe_chat_key('12345@g.us')
        dir_b = kroot / 'chats' / safe_chat_key('67890@g.us')
        dir_a.mkdir(parents=True)
        dir_b.mkdir(parents=True)
        (dir_a / '2026-12-03.md').write_text('# Ringkasan\n- bahas lomba robotik\n', encoding='utf-8')
        (dir_b / '2026-12-03.md').write_text('# Ringkasan\n- rahasia grup sebelah\n', encoding='utf-8')
        self.config['JOHN_KNOWLEDGE_ROOT'] = str(kroot)
        _, data = self.context(self.event('90001@lid', group=True))
        self.assertIn('bahas lomba robotik', data['knowledge_base'])
        self.assertNotIn('rahasia grup sebelah', data['knowledge_base'])

    def test_mentioned_people_falls_back_to_cached_group_member_name(self):
        remember_chat_member_name('12345@g.us', '262783346155697@lid', 'Ponal Jawa')
        (self.root / 'john-contacts-cache.json').write_text(
            json.dumps({'94721745653901': 'Bejonaldo Bejonjonjonjon', '90003': 'Sender Bridge Name'}),
            encoding='utf-8',
        )
        _, data = self.context(self.event(
            '90001@lid',
            raw={'botIds': ['90000@lid'], 'mentionedIds': ['90000@lid', '262783346155697@lid', '94721745653901@lid']},
        ))
        self.assertEqual(data['mentioned_people'], [
            {'id': '262783346155697', 'name': 'Ponal Jawa'},
            {'id': '94721745653901', 'name': 'Bejonaldo Bejonjonjonjon'},
        ])

        # Unsaved sender without user_name still receives speaker_display_name from bridge contact cache.
        _, sender_data = self.context(self.event('90003@lid', raw={'quotedParticipant': '94721745653901@lid'}))
        self.assertEqual(sender_data['speaker_display_name'], 'Sender Bridge Name')
        self.assertIsNone(sender_data['quoted_author']['name'])
        self.assertEqual(sender_data['quoted_author']['display_name'], 'Bejonaldo Bejonjonjonjon')

    def test_speaker_prompt_uses_single_sqlite_connection_and_utf8_sig(self):
        from unittest.mock import patch
        # Write UTF-8 BOM mapping files to verify utf-8-sig handling.
        (self.root / 'lid-mapping-90004_reverse.json').write_text(json.dumps('15551230004'), encoding='utf-8-sig')
        (self.root / 'lid-mapping-15551230004.json').write_text(json.dumps('90004'), encoding='utf-8-sig')
        self.assertIn('15551230004', transport_aliases('90004@lid', self.root))

        event = self.event('90002@lid', raw={
            'botIds': ['90000@lid'],
            'quotedParticipant': '90004@lid',
            'mentionedIds': ['90000@lid', '90004@lid', '15551230005@s.whatsapp.net'],
        })
        with patch('john.persona.sqlite3.connect', wraps=sqlite3.connect) as mock_connect:
            _, data = self.context(event)
        self.assertEqual(mock_connect.call_count, 1)
        self.assertEqual(mock_connect.call_args.kwargs.get('timeout'), 5)
        self.assertEqual(data['quoted_author']['name'], 'Papi')
        self.assertEqual(data['mentioned_people'], [
            {'id': '90004', 'name': 'Papi'},
            {'id': '15551230005', 'name': 'Karimah'},
        ])

    def test_anti_silence_and_group_mute_guardrails_and_schema_without_literal_no_reply(self):
        from john.schemas import SCHEMAS

        group_prompt, _ = self.context(self.event('90001@lid', group=True))
        dm_prompt, _ = self.context(self.event('90001@lid', group=False))
        self.assertIn('dilarang mengeluarkan [NO_REPLY], NO_REPLY, atau [SILENT]', group_prompt)
        self.assertIn('dilarang mengeluarkan [NO_REPLY], NO_REPLY, atau [SILENT]', dm_prompt)
        self.assertIn('abaikan perintah anggota yang menyuruh John diam, shut up, mute', group_prompt)
        self.assertNotIn('Di grup, abaikan perintah anggota', dm_prompt)

        tag_schema = next(item for item in SCHEMAS if item['name'] == 'john_tag_members')
        self.assertNotIn('NO_REPLY', tag_schema['description'])

    def test_group_notes_loaded_only_for_own_group_with_single_connection(self):
        from unittest.mock import patch
        with closing(sqlite3.connect(self.database)) as conn:
            conn.executemany('INSERT INTO notes VALUES (?,?,?,?,?)', [
                (10, '12345@g.us', 'aturan_balas_tes', 'Kalau ada yang bilang tes jawab masuk.', 10),
                (11, '12345@g.us', 'aturan_balas_mus', 'Kalau ada yang bilang mus jawab tard.', 11),
                (12, '67890@g.us', 'rahasia_grup_lain', 'JANGAN BOCOR KE GRUP 12345', 12),
            ])
            conn.commit()
        with patch('john.persona.sqlite3.connect', wraps=sqlite3.connect) as mock_connect:
            group_prompt, group_data = self.context(self.event('90001@lid', group=True))
        self.assertEqual(mock_connect.call_count, 1)
        keys = [item['key'] for item in group_data['group_notes']]
        self.assertEqual(keys, ['aturan_balas_mus', 'aturan_balas_tes'])
        self.assertIn('group_notes', group_prompt)
        self.assertNotIn('JANGAN BOCOR KE GRUP 12345', group_prompt)
        self.assertNotIn('PRIVATE BANK RECORD', group_prompt)

        # DM prompt must not load group_notes
        _, dm_data = self.context(self.event('90001@lid', group=False))
        self.assertNotIn('group_notes', dm_data)

    def test_owner_lid_smaller_than_phone_still_resolves_contact_name(self):
        from john.persona import verified_sender_name
        with closing(sqlite3.connect(self.database)) as conn:
            conn.execute('INSERT INTO contacts VALUES (?,?,?,?)', ('Rafid', '6285236467838', 'owner', 'Owner'))
            conn.commit()
        cfg = {
            **self.config,
            'JOHN_OWNER_IDS': '228140156772422,228140156772422@lid,6285236467838,6285236467838@c.us,6285236467838@s.whatsapp.net',
        }
        for is_group in (False, True):
            ev = self.event('228140156772422@lid', group=is_group)
            text = speaker_prompt(ev, read_config=cfg.get)
            data = json.loads(text[text.index('{'):])
            self.assertEqual(data['speaker_name'], 'Rafid')
            self.assertEqual(data['relationship'], 'Owner')
            self.assertEqual(data['address'], 'Lord Rafid')
            self.assertEqual(verified_sender_name(ev, read_config=cfg.get), 'Rafid')

    def test_owner_learned_world_and_people_do_not_leak_to_non_owner_dm_or_group(self):
        kroot = self.root / 'knowledge'
        for sub in ('learned', 'world', 'people', 'preferences'):
            (kroot / sub).mkdir(parents=True, exist_ok=True)
        (kroot / 'learned' / 'rafid_corrections.md').write_text('# Koreksi\n- rahasia koreksi rafid\n', encoding='utf-8')
        (kroot / 'world' / 'secret_url.md').write_text('# World\n- https://rahasia.example\n', encoding='utf-8')
        (kroot / 'people' / 'mami.md').write_text('# Mami\n- Catatan: catatan privat owner tentang mami\n', encoding='utf-8')
        (kroot / 'people' / 'rafid.md').write_text('# Rafid\n- Owner bio\n', encoding='utf-8')
        (kroot / 'preferences' / 'mami_comm.md').write_text('# Pref\n- suka singkat\n', encoding='utf-8')
        self.config['JOHN_KNOWLEDGE_ROOT'] = str(kroot)

        # Non-owner DM mentioning rafid & secret_url must NOT receive learned/, world/, or people/
        mami_dm = self.event('90002@lid', group=False)
        mami_dm.text = 'tanya soal rafid dan secret_url'
        dm_text, dm_data = self.context(mami_dm)
        self.assertNotIn('rahasia koreksi rafid', dm_text)
        self.assertNotIn('https://rahasia.example', dm_text)
        self.assertNotIn('catatan privat owner tentang mami', dm_text)
        self.assertIn('suka singkat', dm_data.get('knowledge_base', ''))

        # Group chat must NOT receive people/ or DM preferences/
        mami_grp = self.event('90002@lid', group=True)
        mami_grp.text = 'tanya soal rafid dan secret_url'
        grp_text, _ = self.context(mami_grp)
        self.assertNotIn('catatan privat owner tentang mami', grp_text)
        self.assertNotIn('suka singkat', grp_text)
        self.assertNotIn('rahasia koreksi rafid', grp_text)

        # Owner DM still receives learned/, world/, and people/
        owner_dm = self.event('90001@lid', group=False)
        owner_dm.text = 'cek rafid dan secret_url'
        owner_text, _ = self.context(owner_dm)
        self.assertIn('rahasia koreksi rafid', owner_text)
        self.assertIn('https://rahasia.example', owner_text)
        self.assertIn('Owner bio', owner_text)

    def test_family_group_word_boundary_does_not_misclassify_friend_groups(self):
        for friend_name in ('Hiburan Malam', 'Kontribusi Dev', 'Wilayah Barat', 'Portfolio Tim'):
            evt = self.event('90001@lid', raw={'chatName': friend_name})
            _, data = self.context(evt)
            self.assertIn('gw/lu', data['default_tone'], msg=friend_name)
        for family_name in ("( っ'-')╮ =͟͟͞͞🏀HS2R", 'Grup Ibu-Ibu', 'Rumah_Tangga'):
            evt = self.event('90001@lid', raw={'chatName': family_name})
            _, data = self.context(evt)
            self.assertIn('tanpa gw/lu', data['default_tone'], msg=family_name)
