"""Public application assets only. No account or document data."""
from __future__ import annotations

from functools import lru_cache
import gzip
import re

from fastapi.responses import Response
from starlette.datastructures import Headers
from starlette.staticfiles import StaticFiles

from backend.environment import APP_VERSION, STATIC


# Preserve strict i18n, the DOM boundary before Targets and the final startup
# shim. Only contiguous classic scripts and ordinary stylesheets can be grouped.
_GROUPS = {
    'js': re.compile(r'(?:<script src="/static/js/(?!core/i18n\.js)[\w/-]+\.js\?[^"]+"></script>\s*){5,}'),
    'css': re.compile(r'(?:<link rel="stylesheet" href="/static/(?:css/)?[\w/-]+\.css\?[^"]+">\s*){5,}'),
}


def accepts_gzip(headers):
    return any(item.strip() == 'gzip' for item in headers.get('accept-encoding', '').lower().split(','))


def _encoded(raw):
    return raw, gzip.compress(raw, compresslevel=4, mtime=0)


def _asset_response(payload, mime, request_headers):
    raw, compressed = payload
    headers = {'Vary': 'Accept-Encoding'}
    if accepts_gzip(request_headers):
        headers['Content-Encoding'] = 'gzip'
        raw = compressed
    return Response(raw, media_type=mime, headers=headers)


@lru_cache(maxsize=8)
def _locale(path):
    return _encoded(path.read_bytes())


def locale_response(path, request_headers):
    return _asset_response(_locale(path), 'application/json', request_headers)


def shell_response(request_headers):
    return _asset_response(shell()[0], 'text/html', request_headers)


@lru_cache(maxsize=1)
def shell():
    """One immutable application image per process, in index.html order."""
    source = (STATIC / 'index.html').read_text(encoding='utf-8')
    assets = {}
    root = STATIC.resolve()
    for kind, pattern in _GROUPS.items():
        groups = pattern.findall(source)
        if len(groups) != 1:
            continue
        parts = []
        for name in re.findall(r'="/static/([\w/-]+\.(?:js|css))\?', groups[0]):
            path = (root / name).resolve()
            if not path.is_relative_to(root):
                raise ValueError('INVALID_EDITOR_ASSET')
            parts.append(path.read_bytes())
        script = kind == 'js'
        raw = (b'\n;\n' if script else b'\n').join(parts)
        filename = f'editor-startup.{kind}'
        assets[filename] = _encoded(raw)
        url = f'/static/{filename}?v={APP_VERSION}'
        tag = (f'<script src="{url}"></script>' if script else f'<link rel="stylesheet" href="{url}">')
        source = source.replace(groups[0], tag + '\n', 1)
    return _encoded(source.encode('utf-8')), assets


class EditorStaticFiles(StaticFiles):
    async def get_response(self, path, scope):
        if scope['method'] not in ('GET', 'HEAD') or path not in ('editor-startup.js', 'editor-startup.css'):
            return await super().get_response(path, scope)
        from starlette.concurrency import run_in_threadpool
        _, assets = await run_in_threadpool(shell)
        if path not in assets:
            return await super().get_response(path, scope)
        mime = 'application/javascript' if path.endswith('.js') else 'text/css'
        return _asset_response(assets[path], mime, Headers(scope=scope))
