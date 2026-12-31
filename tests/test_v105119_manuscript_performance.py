"""Optimizations must preserve the original chapter revision and storage rules."""
from conftest import assert_ok
from storage import mutations as storage_mutations


def test_only_changed_block_is_written(client, fresh_project):
    chapter = fresh_project['bootstrap']['chapters'][0]['id']
    url = f'/api/chapters/{chapter}/blocks'
    original = assert_ok(client.get(f'/api/chapters/{chapter}'))
    first = assert_ok(client.put(url, json={
        'expected_revision': original['revision'],
        'blocks': [{'id': original['blocks'][0]['id'], 'content_html': 'First', 'text_content': 'First'},
                   {'content_html': '<b>Second</b>', 'text_content': 'Second'}],
    }))
    # Distinguish unchanged row writes even on very fast test hardware.
    with storage_mutations.tx() as con:
        con.execute("UPDATE manuscript_blocks SET updated_at='2000-01-01T00:00:00Z' WHERE id=?", (first['ids'][1],))
    loaded = assert_ok(client.get(f'/api/chapters/{chapter}'))
    blocks = loaded['blocks']
    unchanged_html = blocks[1]['content_html']
    blocks[0]['content_html'] = blocks[0]['text_content'] = 'First changed'
    saved = assert_ok(client.put(url, json={'expected_revision': loaded['revision'], 'blocks': blocks}))
    current = assert_ok(client.get(f'/api/chapters/{chapter}'))
    assert current['revision'] == saved['revision'] != loaded['revision']
    assert current['blocks'][0]['text_content'] == 'First changed'
    assert current['blocks'][1]['content_html'] == unchanged_html
    assert current['blocks'][1]['updated_at'] == '2000-01-01T00:00:00Z'
    stale = client.put(url, json={'expected_revision': loaded['revision'], 'blocks': loaded['blocks']})
    assert stale.status_code == 409
