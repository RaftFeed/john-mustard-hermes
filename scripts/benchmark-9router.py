"""Bounded chat-pool latency probe. Uses only stdlib; never prints credentials."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import time
import urllib.error
import urllib.request

PROMPT = 'Jawab dalam bahasa Indonesia, tepat satu kalimat singkat: apa manfaat membuat daftar tugas harian?'


def safe_error(value):
    value = re.sub(r'[\w.+-]+@[\w.-]+', '[account]', str(value))
    value = re.sub(r'(?i)(?:bearer\s+|sk-)[A-Za-z0-9_.-]+', '[redacted]', value)
    return value[:240]


def probe(base, key, model, timeout, round_number):
    started = time.monotonic()
    row = {'model': model, 'round': round_number, 'status': 'error', 'ttft_s': None,
           'total_s': None, 'header_s': None, 'chars': 0, 'effective_model': None}
    body = {'model': model, 'messages': [{'role': 'user', 'content': PROMPT}],
            'stream': True, 'max_tokens': 256}
    request = urllib.request.Request(base + '/v1/chat/completions', data=json.dumps(body).encode(),
                                    headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
    output, finish, event_error = [], None, None

    def consume(data):
        nonlocal finish, event_error
        if data.get('error'):
            event_error = safe_error(data['error'])
        if data.get('model'):
            row['effective_model'] = data['model']
        if data.get('usage'):
            row['usage'] = data['usage']
        for choice in data.get('choices', []):
            text = (choice.get('delta') or choice.get('message') or {}).get('content')
            if isinstance(text, str) and text:
                if row['ttft_s'] is None:
                    row['ttft_s'] = round(time.monotonic() - started, 3)
                output.append(text)
            finish = choice.get('finish_reason') or finish

    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            row['http_status'] = response.status
            row['header_s'] = round(time.monotonic() - started, 3)
            if 'text/event-stream' in response.headers.get('Content-Type', ''):
                for raw in response:
                    if time.monotonic() - started > timeout:
                        raise TimeoutError('request deadline exceeded')
                    line = raw.decode('utf-8', errors='replace').strip()
                    if not line.startswith('data:'):
                        continue
                    payload = line[5:].strip()
                    if payload == '[DONE]':
                        break
                    consume(json.loads(payload))
            else:
                consume(json.loads(response.read(2_000_000)))
        row['chars'] = len(''.join(output))
        row['finish_reason'] = finish
        row['status'] = 'ok' if output and not event_error else 'error'
        if finish in {'length', 'max_tokens'}:
            row['status'] = 'truncated'
        if event_error:
            row['error'] = event_error
        elif not output:
            row['error'] = 'No visible answer returned within output budget.'
    except urllib.error.HTTPError as error:
        row['http_status'] = error.code
        row['error'] = safe_error(error.read(3000).decode(errors='replace'))
    except (TimeoutError, OSError) as error:
        row['status'] = 'timeout' if isinstance(error, TimeoutError) or 'timed out' in str(error) else 'error'
        row['error'] = safe_error(type(error).__name__ + ': ' + str(error))
    except (ValueError, KeyError) as error:
        row['error'] = type(error).__name__
    row['total_s'] = round(time.monotonic() - started, 3)
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', default='http://127.0.0.1:20128')
    parser.add_argument('--timeout', type=int, default=30)
    parser.add_argument('--concurrency', type=int, default=2)
    parser.add_argument('--rounds', type=int, choices=range(1, 6), default=2)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    key = os.environ['NINEROUTER_KEY']
    request = urllib.request.Request(args.base.rstrip('/') + '/v1/models', headers={'Authorization': 'Bearer ' + key})
    with urllib.request.urlopen(request, timeout=10) as response:
        models = sorted({row['id'] for row in json.load(response)['data']})
    report = {'started_utc': datetime.now(timezone.utc).isoformat(), 'prompt': PROMPT,
              'max_output_tokens': 256, 'timeout_s': args.timeout, 'concurrency': args.concurrency, 'rounds': args.rounds,
              'routing': 'normal authenticated model pool; no forced account and no config mutation',
              'models': models, 'results': []}
    output = Path(args.output)
    for round_number in range(1, args.rounds + 1):
        selected = models if round_number == 1 else sorted({row['model'] for row in report['results'] if row['status'] == 'ok'})
        with ThreadPoolExecutor(max_workers=max(1, min(args.concurrency, 4))) as pool:
            futures = [pool.submit(probe, args.base.rstrip('/'), key, model, args.timeout, round_number) for model in selected]
            for future in as_completed(futures):
                row = future.result()
                report['results'].append(row)
                output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
                print(json.dumps({key: row.get(key) for key in ('model', 'round', 'status', 'ttft_s', 'total_s', 'http_status')}, ensure_ascii=False), flush=True)
    report['completed_utc'] = datetime.now(timezone.utc).isoformat()
    output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')


if __name__ == '__main__':
    main()
