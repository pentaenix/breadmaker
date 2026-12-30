"""Public application assets only. No account, locale or document data."""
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
        assets[filename] = (raw, gzip.compress(raw, compresslevel=4, mtime=0))
        url = f'/static/{filename}?v={APP_VERSION}'
        tag = (f'<script src="{url}"></script>' if script else f'<link rel="stylesheet" href="{url}">')
        source = source.replace(groups[0], tag + '\n', 1)
    return source, assets


class EditorStaticFiles(StaticFiles):
    async def get_response(self, path, scope):
        if scope['method'] not in ('GET', 'HEAD') or path not in ('editor-startup.js', 'editor-startup.css'):
            return await super().get_response(path, scope)
        from starlette.concurrency import run_in_threadpool
        _, assets = await run_in_threadpool(shell)
        if path not in assets:
            return await super().get_response(path, scope)
        raw, compressed = assets[path]
        headers = {'Vary': 'Accept-Encoding'}
        accepted = Headers(scope=scope).get('accept-encoding', '').lower().split(',')
        if 'gzip' in (token.strip() for token in accepted):
            headers['Content-Encoding'] = 'gzip'
            raw = compressed
        mime = 'application/javascript' if path.endswith('.js') else 'text/css'
        return Response(raw, media_type=mime, headers=headers)
