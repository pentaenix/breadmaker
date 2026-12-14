"""Separate paid Cloud editing from account management and owner downloads."""
import re


_DOWNLOAD = re.compile(r'/api/membership/projects/[0-9a-f]{32}/(?:native|readable)\Z')
_GET_WHILE_INACTIVE = frozenset({
    '/membership', '/membership/downloads', '/membership/operator', '/api/membership/status',
    '/api/auth/security', '/api/account/usage-consent',
})
_POST_WHILE_INACTIVE = frozenset({
    '/api/membership/checkout', '/api/membership/resume', '/api/membership/refresh',
    '/api/membership/portal', '/api/membership/cancel',
    '/api/auth/security/proof', '/api/auth/security/sync', '/api/auth/logout-everywhere',
    '/api/auth/security/sign-out-everywhere', '/api/auth/security/session/revoke',
    '/api/account/usage-consent',
})


def access_required(path, method, public_api):
    if path in public_api or path == '/auth/login' or path.startswith('/static/'):
        return False
    if method in {'GET', 'HEAD'} and (path in _GET_WHILE_INACTIVE or _DOWNLOAD.fullmatch(path)):
        return False
    if method == 'POST' and path in _POST_WHILE_INACTIVE:
        return False
    return not (method in {'GET', 'HEAD'} and path in {'/favicon.ico', '/robots.txt'})
