#!/usr/bin/env python3
"""A bounded TestHub smoke workload for an explicitly isolated fixture only.

Not a capacity benchmark. No retries, external routes, engine execution,
provider calls or arbitrary input paths are supported.
"""
from concurrent.futures import ThreadPoolExecutor
import argparse
import json
import math
import os
from pathlib import Path
import threading
import time
from urllib.parse import urlencode, urlsplit
from uuid import uuid4

import requests

MAX_REQUESTS = 300
RATES = (0.5, 1.0, 2.0)
STAGE_SECONDS = 30
SLOTS = 2


def validate_fixture(fixture):
    origin = urlsplit(fixture['base_url'])
    if (origin.scheme != 'http' or origin.hostname != '127.0.0.1' or not origin.port
            or origin.username or origin.password or origin.path not in ('', '/')
            or origin.query or origin.fragment):
        raise ValueError('Only the disposable literal-loopback HTTP origin is supported')
    if fixture.get('scope') != 'disposable-testhub-fixture' or type(fixture.get('project_id')) is not int:
        raise ValueError('A coordinator-created disposable project fixture is required')
    if fixture['project_id'] < 1 or not str(fixture.get('marker', '')).startswith('testhub-smoke-'):
        raise ValueError('Invalid synthetic project identity')
    if type(fixture.get('seeded_cases')) is not int or fixture['seeded_cases'] < 200:
        raise ValueError('Seed at least 200 synthetic cases')
    return origin.geturl().rstrip('/')


def _percentile(values, quantile):
    values = sorted(values)
    return values[max(0, math.ceil(len(values) * quantile) - 1)] if values else None


def run_smoke(fixture, access_token):
    base = validate_fixture(fixture)
    project = fixture['project_id']
    if not access_token:
        raise ValueError('Use a short-lived synthetic test token')
    started = time.monotonic()
    lock = threading.Lock()
    local = threading.local()
    rows = []
    requests_sent = 0

    def send(method, path, expected=200, data=None, check=None):
        nonlocal requests_sent
        if not path.startswith('/api/') or urlsplit(path).netloc or urlsplit(path).scheme:
            raise ValueError('Invalid fixture path')
        with lock:
            if requests_sent >= MAX_REQUESTS:
                raise RuntimeError('Hard request budget reached')
            requests_sent += 1
        if not hasattr(local, 'http'):
            local.http = requests.Session()
            local.http.trust_env = False
            local.http.headers['Authorization'] = 'Bearer ' + access_token
        before = time.monotonic()
        response = local.http.request(method, base + path, json=data, timeout=5, allow_redirects=False, stream=True)
        with response:
            body = response.raw.read(1024 * 1024 + 1, decode_content=True)
            if len(body) > 1024 * 1024:
                raise RuntimeError('Response exceeded smoke evidence budget')
            assert response.status_code == expected, f'HTTP {response.status_code}'
            result = json.loads(body) if body else None
            if check is not None:
                check(result)
        return result, round((time.monotonic() - before) * 1000, 3)

    def list_cases(body):
        assert body['count'] >= fixture['seeded_cases'] and body['results']
        for case in body['results']:
            ref = case['project']
            assert (ref['id'] if isinstance(ref, dict) else ref) == project

    def project_exists(body):
        assert any(row['id'] == project and row['name'] == fixture['marker'] for row in body['results'])

    def suites_exist(body):
        assert body['results'], 'No suites'

    def report_matches(body):
        assert body['total_cases'] >= fixture['seeded_cases'], 'Report count'

    paths = [
        ('cases', '/api/testcases/?' + urlencode({'project': project, 'page_size': 20}), list_cases),
        ('projects', '/api/projects/?' + urlencode({'search': fixture['marker']}), project_exists),
        ('suites', '/api/testsuites/?' + urlencode({'project': project}), suites_exist),
        ('report', '/api/reports/reports/dashboard/?' + urlencode({'project': project, 'days': 7}), report_matches),
    ]
    # Preflight belongs to setup, not the reported business latency series.
    for _, path, check in paths:
        send('GET', path, check=check)
    stages = []
    for scenario, choices in [('B-01', paths[:1]), ('M-01', paths)]:
        for rate in RATES:
            total = int(rate * STAGE_SECONDS)
            gate = threading.BoundedSemaphore(SLOTS)
            stage_rows = []
            t0 = time.monotonic()
            def request(index, due):
                name, path, check = choices[index % len(choices)]
                actual = time.monotonic()
                row = {'label': name, 'start_offset': round(actual - t0, 4),
                       'scheduling_delay_ms': round((actual - due) * 1000, 3)}
                try:
                    _, row['latency_ms'] = send('GET', path, check=check)
                    row['ok'] = True
                except Exception as error:
                    row.update(ok=False, error=type(error).__name__)
                finally:
                    stage_rows.append(row)
                    gate.release()
            with ThreadPoolExecutor(max_workers=SLOTS) as pool:
                for index in range(total):
                    due = t0 + index / rate
                    time.sleep(max(0, due - time.monotonic()))
                    if not gate.acquire(blocking=False):
                        stage_rows.append({'ok': False, 'dropped': True})
                    else:
                        pool.submit(request, index, due)
                time.sleep(max(0, t0 + STAGE_SECONDS - time.monotonic()))
            stage_rows.sort(key=lambda row: row.get('start_offset', float('inf')))
            latencies = [row['latency_ms'] for row in stage_rows if row.get('ok')]
            stage = {'id': scenario, 'target_http_rps': rate, 'window_seconds': STAGE_SECONDS,
                     'planned': total, 'started': sum(not row.get('dropped') for row in stage_rows),
                     'completed': len(latencies), 'dropped': sum(bool(row.get('dropped')) for row in stage_rows),
                     'errors': sum(not row['ok'] for row in stage_rows),
                     'p95_ms': _percentile(latencies, .95), 'max_ms': max(latencies, default=None),
                     'rows': stage_rows}
            stages.append(stage)
            if stage['errors'] or (stage['p95_ms'] is not None and stage['p95_ms'] > 2000):
                return {'status': 'stopped', 'stages': stages, 'requests_sent': requests_sent,
                        'reason': 'error, drop or slow-stage protection triggered'}
    # A separate sequential write chain; no execution dispatch and no shared data edits.
    writes = []
    for index in range(5):
        title = 'testhub-smoke-' + uuid4().hex
        send_at = time.monotonic()
        case, _ = send('POST', '/api/testcases/', 201, {'title': title, 'project_id': project,
                       'expected_result': 'synthetic', 'steps': 'synthetic'})
        case_id = case['id']
        for method, path, code, payload in [
            ('PATCH', f'/api/testcases/{case_id}/', 200, {'title': title + '-reviewed'}),
            ('GET', f'/api/testcases/{case_id}/', 200, None),
            ('DELETE', f'/api/testcases/{case_id}/', 204, None),
        ]:
            time.sleep(max(0, send_at + .5 - time.monotonic()))
            send_at = time.monotonic()
            data, _ = send(method, path, code, payload)
            if data is not None:
                assert data['title'] == title + '-reviewed'
        writes.append({'chain': index, 'completed_requests': 4, 'deleted': True})
        time.sleep(.5)
    return {'status': 'completed_within_smoke_scope', 'stages': stages, 'writes': writes,
            'requests_sent': requests_sent, 'seconds': round(time.monotonic() - started, 3),
            'production_sla_assessed': False, 'capacity_limit_assessed': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixture', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    fixture = json.loads(args.fixture.read_text(encoding='utf8'))
    result = run_smoke(fixture, os.environ.get('TESTHUB_SYNTHETIC_SMOKE_TOKEN', ''))
    with args.output.open('x', encoding='utf8') as stream:
        json.dump(result, stream, indent=2)
    return int(result['status'] != 'completed_within_smoke_scope')


if __name__ == '__main__':
    raise SystemExit(main())
