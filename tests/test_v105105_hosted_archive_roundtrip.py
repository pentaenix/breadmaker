"""Large hosted archives retain canonical history through bounded preparation."""
import gzip
import io
import json
import zipfile

import anyio
import pytest

from hosted.hosted_archive_json import iter_entities, write_entities
from hosted.native_package import prepare_project_package
from hosted.package_import import PackageImport, _json
from hosted.package_import_snapshot import encode_snapshot


PID = 'a' * 32


def _package(project):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('manifest.json', json.dumps({'format': 'breadmaker-hosted-project',
            'format_version': 3, 'source_project_id': PID, 'title': 'Archive'}))
        if isinstance(project, bytes):
            archive.writestr('project.json', project)
        else:
            with archive.open('project.json', 'w') as target:
                write_entities(target, project)
    return buf.getvalue()


def test_compact_large_history_and_small_plan_use_the_same_canonical_wire_bytes():
    snapshot = {'blocks': [{'id': 'b_frozen', 'content_html': '<p>' + ('é' * 70000) + '</p>',
                            'text_content': 'é' * 70000}]}
    payload = _package({'review_snapshot': [{
        'ids': {'project_id': PID, 'review_id': 'review_one', 'snapshot_id': 'round_one'},
        'data': {'snapshot': snapshot},
    }]})
    ordinary = prepare_project_package(payload, PID)
    compact = prepare_project_package(payload, PID, compact=True)
    service = PackageImport.__new__(PackageImport)
    context = {'project_id': PID, 'stamp': '2026-12-06T00:00:00Z'}
    baseline = service._batches(ordinary, context)
    packed = service._batches(compact, context)
    assert _json(baseline) == _json(packed)
    binding = {'job_id': 'job', 'actor': 'actor', 'project_id': PID, 'source_sha256': 'source',
               'operation': 'operation'}
    raw = _json({'v': 1, **binding, 'index': 0, 'first_batch': 0, 'batches': baseline})
    assert encode_snapshot(binding, 0, 0, packed) == (gzip.compress(raw, mtime=0), len(raw))


@pytest.mark.parametrize('tail', [b' trailing', b'{}', b'\0'])
def test_reader_rejects_trailing_data_after_complete_envelope(tail):
    with zipfile.ZipFile(io.BytesIO(_package(b'{"entities":{}}'+tail))) as archive:
        with pytest.raises(ValueError, match='HOSTED_PACKAGE_INVALID'):
            list(iter_entities(archive))


def test_reader_retains_whitespace_unicode_and_bounds_each_record(monkeypatch):
    from hosted import hosted_archive_json
    monkeypatch.setattr(hosted_archive_json, '_READ_SIZE', 8)
    value = 'é,]}:"' * 64
    raw = json.dumps({'entities': {'example': [{'text': value}]}},
                     ensure_ascii=False, indent=2).encode()
    with zipfile.ZipFile(io.BytesIO(_package(raw))) as archive:
        assert list(iter_entities(archive)) == [('example', {'text': value})]
        monkeypatch.setattr(hosted_archive_json, 'MAX_OTHER_ENTRY_BYTES', 80)
        with pytest.raises(ValueError, match='HOSTED_PACKAGE_EXPANDED_TOO_LARGE'):
            list(iter_entities(archive))


def test_readable_response_streams_without_a_content_length_and_closes_file():
    from hosted.readable_export import _ReadableZIPResponse, _capacity

    async def serve():
        borrower, messages = object(), []
        await _capacity.acquire_on_behalf_of(borrower)
        archive = io.BytesIO(b'a' * (256 * 1024 + 9))
        response = _ReadableZIPResponse('Archive', archive, borrower)

        async def send(message):
            messages.append(message)

        await response({'type': 'http', 'asgi': {'spec_version': '2.4'}}, None, send)
        assert b'content-length' not in dict(messages[0]['headers'])
        assert [len(message['body']) for message in messages[1:]] == [256 * 1024, 9, 0]
        assert archive.closed and _capacity.borrowed_tokens == 0

    anyio.run(serve)

