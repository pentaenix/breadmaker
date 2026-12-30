"""Measure browser navigation to an editable hosted manuscript, using disposable data."""
import argparse
import json
from pathlib import Path
from random import Random
from statistics import median
from string import ascii_lowercase
from tempfile import TemporaryDirectory
import time

from tests.test_v10548_browser import hosted_browser


def measure(home, paragraphs, latency, repeats):
    with hosted_browser(home) as (base, page):
        headers = {'Origin': base}
        # Vary words deterministically so compression cannot collapse the whole
        # manuscript to one repeated line. No manuscript or dictionary required.
        rng = Random(112)
        vocabulary = [''.join(rng.choices(ascii_lowercase, k=rng.randint(3, 8)))
                      for _ in range(8000)]
        raw = '\n'.join(' '.join(rng.choices(vocabulary, k=100))
                        for _ in range(paragraphs)).encode()
        progress = page.request.post(
            base + '/api/import/new-project?resumable=true&project_name=Synthetic',
            multipart={'file': {'name': 'Synthetic.txt', 'mimeType': 'text/plain', 'buffer': raw}},
            headers=headers).json()
        job = progress['job_id']
        while not progress['ready']:
            progress = page.request.post(
                base + f'/api/import/jobs/{job}/step?batch={progress["next_batch"]}',
                headers=headers).json()
        pid = page.request.post(base + f'/api/import/jobs/{job}/finish',
                                headers=headers).json()['project']['id']
        # Require initial activation, then reopen that same project.
        assert page.request.post(base + '/api/projects', headers=headers,
                                 data={'name': 'Other synthetic project'}).ok
        cdp = page.context.new_cdp_session(page)
        cdp.send('Network.enable')
        cdp.send('Network.emulateNetworkConditions', {
            'offline': False, 'latency': latency, 'downloadThroughput': 2500000,
            'uploadThroughput': 1250000})
        errors = []
        page.on('pageerror', lambda exc: errors.append(str(exc)))
        runs = []
        for trial in range(repeats + 1):
            start = time.monotonic()
            response = page.goto(base + '/p/' + pid, wait_until='domcontentloaded', timeout=60000)
            assert response.ok
            page.wait_for_function("""() => document.documentElement.dataset.breadmakerBootReady==='true'
                && document.querySelector('#editor .manuscript-block')?.isContentEditable""",
                timeout=60000)
            elapsed = round(1000 * (time.monotonic() - start))
            metrics = page.evaluate("""() => {
                const blocks = [...document.querySelectorAll('#editor .manuscript-block')];
                const entries = performance.getEntriesByType('resource');
                return {requests: entries.length, bytes: entries.reduce((s,e)=>s+e.transferSize,0),
                        paragraphs: blocks.length, words: blocks.reduce((n,b)=>n+b.textContent.trim().split(/\\s+/).length,0)};
            }""")
            assert not errors, errors
            assert metrics['paragraphs'] == paragraphs and metrics['words'] == paragraphs * 100, metrics
            runs.append(dict(ms=elapsed, **metrics))
        return dict(version=Path('VERSION').read_text().strip(), latency_ms=latency,
                    cold=runs[0], repeat_median_ms=median(row['ms'] for row in runs[1:]),
                    repeat=runs[1:])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--paragraphs', type=int, default=2500)
    parser.add_argument('--latency', type=int, default=80, help='Added network latency in ms at 20 Mbps')
    parser.add_argument('--repeats', type=int, default=3)
    args = parser.parse_args()
    if args.repeats < 1 or args.paragraphs < 1 or args.latency < 0:
        parser.error('Use positive counts and nonnegative latency')
    with TemporaryDirectory() as directory:
        print(json.dumps(measure(Path(directory), args.paragraphs, args.latency, args.repeats)))
