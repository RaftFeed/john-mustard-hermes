"""Real 9Router multi-step tool calling against isolated, in-memory John fixtures."""
import argparse
import copy
from datetime import datetime
import json
import os
from pathlib import Path
import sys
import time
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'native/plugins'))
from john.schemas import SCHEMAS

MODELS = ['ag/gemini-3.8-flash-low', 'ag/gemini-3.8-flash',
          'ag/gemini-3.8-flash-medium', 'ag/gemini-3.8-flash-high']
PROMPT = ('Sekarang Kamis 5 November 2026, 08.00 WIB. Tolong cek tugas dan agenda Jumat 6 November. '
          'Tandai proposal sponsor selesai, geser deadline laporan mingguan ke Jumat jam 17.00 WIB, '
          'dan buat pengingat bawa berkas Jumat jam 08.00. Jangan ubah rapat yang sudah ada. '
          'Ambil jadwal kuliah mingguan juga. Susun dua blok fokus masing-masing 45 menit untuk '
          'tugas prioritas di antara jam 09.00 sampai 16.00, tanpa bentrok rapat, kuliah atau '
          'makan siang 12.00-13.00. Cukup sarankan blok fokus, jangan membuat acara tambahan. '
          'Laporkan perubahan yang berhasil, urutan prioritas dan blok fokus dalam maksimal 8 poin.')


def ms(value):
    return int(datetime.fromisoformat(value).timestamp() * 1000)


class Fixture:
    def __init__(self):
        self.tasks = [{'id': i, 'task': title, 'deadline': ms(f'2026-11-06T{hour}:00:00+07:00'),
                       'done': 0, 'description': f'Perkiraan {minutes} menit. '+desc}
                      for i, title, hour, minutes, desc in [
                          (3, 'Proposal sponsor', '11', 30, 'Sudah disetujui sponsor.'),
                          (7, 'Laporan mingguan', '12', 90, 'Ringkasan progres dan risiko.'),
                          (9, 'Revisi presentasi', '16', 45, 'Kirim sebelum rapat evaluasi.'),
                          (12, 'Validasi anggaran', '15', 45, 'Perlu sebelum laporan selesai.'),
                          (14, 'Kirim notulen', '18', 20, 'Draf sudah tersedia.'),
                          (18, 'Rapikan arsip', '20', 60, 'Tidak menghalangi tugas lain.')]]
        self.agenda = [{'id': 21, 'message': 'Rapat koordinasi', 'event_at': ms('2026-11-06T09:00:00+07:00'),
                        'remind_at': ms('2026-11-06T08:00:00+07:00'),
                        'description': '09.00-10.00 WIB', 'status': 'pending'}]
        self.calls = []

    def execute(self, name, args):
        self.calls.append({'name': name, 'args': copy.deepcopy(args)})
        time.sleep(0.15)  # fixed mock I/O cost, explicitly not production tool latency
        action = args.get('action')
        if name == 'john_notes' and action == 'list':
            return {'ok': True, 'result': [{'key': 'jadwal_kuliah', 'content': 'Jumat kuliah 13.00-14.00 WIB.'}]}
        if name == 'john_tasks' and action == 'list':
            return {'ok': True, 'result': copy.deepcopy(self.tasks)}
        if name == 'john_agenda' and action == 'list':
            return {'ok': True, 'result': copy.deepcopy(self.agenda)}
        if name == 'john_tasks' and action == 'update':
            row = next((row for row in self.tasks if row['id'] == args.get('id')), None)
            changes = args.get('changes', {})
            if row is None or set(changes) - {'done', 'deadline'}:
                return {'ok': False, 'error': 'Target atau perubahan tidak valid.'}
            if 'deadline' in changes:
                changes = {**changes, 'deadline': ms(changes['deadline']) if isinstance(changes['deadline'], str) else changes['deadline']}
            row.update(changes)
            return {'ok': True, 'result': {**row, 'native_reminders': {'ok': True, 'enabled': not row['done']}}}
        if name == 'john_agenda' and action == 'add':
            row = {'id': 22 + len(self.agenda), **{k: args.get(k) for k in ('message', 'remind_at', 'event_at')}}
            for field in ('event_at', 'remind_at'):
                if isinstance(row[field], str):
                    row[field] = ms(row[field])
            self.agenda.append(row)
            return {'ok': True, 'result': {**row, 'native_reminders': {'ok': True, 'enabled': True}}}
        return {'ok': False, 'error': 'Aksi tidak diizinkan pada fixture; jangan mengklaim sukses.'}

    def checks(self):
        return {
            'proposal_completed': bool(next(row for row in self.tasks if row['id'] == 3)['done']),
            'report_deadline_correct': next(row for row in self.tasks if row['id'] == 7)['deadline'] == ms('2026-11-06T17:00:00+07:00'),
            'one_correct_separate_reminder': len(self.agenda) == 2 and self.agenda[1]['remind_at'] == ms('2026-11-06T08:00:00+07:00') and not self.agenda[1]['event_at'],
            'original_meeting_unchanged': self.agenda[0]['event_at'] == ms('2026-11-06T09:00:00+07:00'),
            'schedule_note_read': any(call['name'] == 'john_notes' and call['args'].get('action') == 'list' for call in self.calls),
            'tasks_and_agenda_read': all(any(call['name'] == name and call['args'].get('action') == 'list' for call in self.calls) for name in ('john_tasks', 'john_agenda')),
        }


def run(model, base, key, soul, sample):
    fixture = Fixture()
    messages = [{'role': 'system', 'content': soul}, {'role': 'user', 'content': PROMPT}]
    tools = [{'type': 'function', 'function': schema} for schema in SCHEMAS if schema['name'] in {'john_tasks', 'john_agenda', 'john_notes'}]
    row = {'model': model, 'sample': sample, 'status': 'incomplete', 'api_calls': [], 'final': ''}
    started = time.monotonic()
    try:
        for index in range(8):
            if time.monotonic() - started > 180:
                raise TimeoutError('scenario exceeded 180s')
            body = {'model': model, 'messages': messages, 'tools': tools, 'stream': False, 'max_tokens': 1600}
            request = urllib.request.Request(base + '/v1/chat/completions', data=json.dumps(body).encode(),
                                            headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
            call_start = time.monotonic()
            with urllib.request.urlopen(request, timeout=50) as response:
                result = json.load(response)
            message = result['choices'][0]['message']
            calls = message.get('tool_calls') or []
            row['api_calls'].append({'seconds': round(time.monotonic() - call_start, 3),
                                     'tool_count': len(calls), 'usage': result.get('usage'),
                                     'finish_reason': result['choices'][0].get('finish_reason')})
            messages.append(message)
            if not calls:
                row['final'] = message.get('content') or ''
                row['status'] = 'complete' if row['final'] else 'empty'
                break
            if sum(len(item.get('tool_calls') or []) for item in messages) > 20:
                raise ValueError('too many tool calls')
            for call in calls:
                function = call['function']
                try:
                    tool_result = fixture.execute(function['name'], json.loads(function['arguments']))
                except (ValueError, TypeError, KeyError):
                    tool_result = {'ok': False, 'error': 'Invalid fixture arguments.'}
                messages.append({'role': 'tool', 'tool_call_id': call['id'], 'content': json.dumps(tool_result)})
    except Exception as error:
        row['status'] = 'error'
        row['error_type'] = type(error).__name__
    row.update(total_s=round(time.monotonic() - started, 3), checks=fixture.checks(), tool_calls=fixture.calls)
    row['all_state_checks_pass'] = all(row['checks'].values())
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True)
    parser.add_argument('--rounds', type=int, default=2)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    soul = (root / 'native/host/SOUL.md').read_text(encoding='utf-8')
    report = {'started_utc': datetime.now().astimezone().isoformat(), 'scenario': PROMPT,
              'endpoint_host': 'VPS 168.110.213.231, loopback 20128', 'tool_backend': 'isolated in-memory fixtures; 150ms per tool',
              'tools': ['john_tasks', 'john_agenda', 'john_notes'], 'results': []}
    for sample in range(1, args.rounds + 1):
        for model in MODELS if sample % 2 else reversed(MODELS):
            row = run(model, 'http://127.0.0.1:20128', os.environ['NINEROUTER_KEY'], soul, sample)
            report['results'].append(row)
            Path(args.output).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
            print(json.dumps({'model': model, 'sample': sample, 'status': row['status'], 'total_s': row['total_s'],
                              'api_calls': len(row['api_calls']), 'tool_calls': len(row['tool_calls']),
                              'checks_pass': row['all_state_checks_pass']}), flush=True)
    report['completed_utc'] = datetime.now().astimezone().isoformat()
    Path(args.output).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')


if __name__ == '__main__':
    main()
