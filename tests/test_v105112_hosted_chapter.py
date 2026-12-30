"""Long chapters may reuse verified bundles, without changing default pagination."""
import pytest
from fastapi import HTTPException

from hosted.runtime_services import _DEV_USER_ID as OWNER
from tests.test_v10552 import request
from tests.test_v10554 import edit, imported


def chapter(http, pid, cid, offset=0):
    return http.hosted_chapter_get(cid, request(
        pid, '/api/chapters/' + cid, f'block_offset={offset}&adaptive=true&bundled=true'))


def test_complete_chapter_falls_back_to_paging_when_busy_or_edited(monkeypatch):
    import hosted.http_api as http
    one, _, _, pid, cid = imported(monkeypatch, count=600)
    monkeypatch.setattr(http, 'runtime', one)
    whole = chapter(http, pid, cid)
    assert whole['block_count'] == 600 and whole['next_block_offset'] is None
    assert [b['text_content'] for b in whole['blocks']] == [
        f'Synthetic paragraph {i}' for i in range(600)]
    with http._bundled_book_capacity, http._bundled_book_capacity:
        first = chapter(http, pid, cid)
        assert first['next_block_offset'] == 512
        last = chapter(http, pid, cid, first['next_block_offset'])
        assert last['next_block_offset'] is None
        assert first['blocks'] + last['blocks'] == whole['blocks']
    edit(one, pid, cid, 'New text', 'op_edit_long_chapter')
    changed = chapter(http, pid, cid)
    assert changed['revision'] != whole['revision']
    assert changed['blocks'][0]['text_content'] == 'New text'
    assert changed['next_block_offset'] == 128 and changed['cache_refresh_needed']


@pytest.mark.parametrize('revoke', [False, True])
def test_no_chapter_publication_on_revision_or_membership_change(monkeypatch, revoke):
    import hosted.http_api as http
    one, _, docs, pid, cid = imported(monkeypatch, count=600)
    monkeypatch.setattr(http, 'runtime', one)
    domain = one.projects.domain
    read = domain._bounded_bundled_blocks

    def race(rows):
        result = read(rows)
        if revoke:
            docs.run_transaction(lambda tx: tx.delete(('projects', pid, 'members', OWNER)))
        else:
            one.projects.rename(pid, 'Concurrent update')
        return result

    monkeypatch.setattr(domain, '_bounded_bundled_blocks', race)
    from hosted.firestore.contracts import ProjectUnavailable
    with pytest.raises(ProjectUnavailable if revoke else HTTPException) as error:
        chapter(http, pid, cid)
    if not revoke:
        assert error.value.status_code == 409
