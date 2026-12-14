from __future__ import annotations

"""Authorized hosted readable downloads, without a local Workspace dependency."""

import tempfile
from pathlib import Path
from urllib.parse import quote
from anyio import CapacityLimiter, to_thread
from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from backend.environment import runtime
from hosted.http_api import _pid, _uid, _error
from hosted.packages import HostedProjectPackageService
from hosted.firestore.contracts import DocumentConflict
from hosted.readable_source import write_hosted_readable_archive

router=APIRouter()
_capacity=CapacityLimiter(1)


def _readable_zip(projects,pid,uid):
    # Normal hosted export enforces membership and the encrypted-mode embargo.
    # Fence the entire snapshot, then render without further provider reads.
    # Native conversion intentionally cannot represent some hosted history.
    before=projects.domain.project_generation(pid,uid)
    payload=HostedProjectPackageService(projects).export_bytes(pid,uid)
    if projects.domain.project_generation(pid,uid)!=before:
        raise DocumentConflict('HOSTED_READABLE_CONCURRENT_MUTATION')
    with tempfile.TemporaryDirectory(prefix='breadmaker-hosted-readable-') as td:
        package=Path(td)/'snapshot.breadmaker';out=Path(td)/'readable.zip';package.write_bytes(payload)
        del payload
        stem=write_hosted_readable_archive(package,out)
        return stem,out.open('rb')


class _ReadableZIPResponse(StreamingResponse):
    def __init__(self, stem, archive, borrower):
        self.archive=archive
        self.borrower=borrower
        super().__init__(iter(lambda: archive.read(256*1024), b''),media_type='application/zip',headers={
            'Content-Disposition':"attachment; filename*=UTF-8''"+quote(stem+'-readable.zip'),
            'Cache-Control':'private, no-store'})

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.archive.close()
            _capacity.release_on_behalf_of(self.borrower)


@router.get('/api/export/zip')
async def hosted_export_readable_zip(request:Request):
    return await stream_readable_download(runtime.projects,_pid(request),_uid())


async def stream_readable_download(projects, pid, uid):
    # Cloud Run charges the temporary archive to instance memory until the
    # file is closed. Keep the single slot through delivery and disconnection.
    borrower=object()
    await _capacity.acquire_on_behalf_of(borrower)
    try:
        stem,archive=await to_thread.run_sync(_readable_zip,projects,pid,uid)
    except BaseException as exc:
        _capacity.release_on_behalf_of(borrower)
        if isinstance(exc,Exception):
            raise _error(exc)
        raise
    return _ReadableZIPResponse(stem,archive,borrower)
