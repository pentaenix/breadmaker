"""Authenticated membership and downloads pages for an explicitly composed sandbox."""
from datetime import datetime
from functools import lru_cache
from html import escape
import json
from uuid import uuid4

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from backend.environment import APP_VERSION, LOCALES
from hosted.firestore.ids import require_project_id
from .contracts import BillingConflict, opaque, require_current_principal

_NO_STORE = {'Cache-Control': 'private, no-store', 'Referrer-Policy': 'no-referrer'}
_LANGUAGES = (
    ('en', 'English'), ('es', 'Español'), ('fr', 'Français'), ('it', 'Italiano'),
    ('ja', '日本語'), ('pt-BR', 'Português'), ('zh-CN', '简体中文'),
)


@lru_cache(maxsize=1)
def _english():
    return json.loads((LOCALES / 'en.json').read_text(encoding='utf-8'))['strings']


def _label(key, tag, attributes=''):
    key = f'membership.{key}'
    return f'<{tag}{attributes} data-membership-label="{key}">{escape(_english()[key])}</{tag}>'


def _link(path, key, *, primary=False):
    style = 'identity-primary' if primary else 'membership-link'
    return _label(key, 'a', f' class="{style}" href="{escape(path)}"')


def _price(amount):
    return f'US${amount // 100}.{amount % 100:02d}'


def router_for(runtime, membership, *, origin, operator_id):
    from hosted.http_api import _error, _login_redirect
    from hosted.packages import HostedProjectPackageService
    from hosted.local_portability import LocalPortabilityError
    from hosted.readable_export import stream_readable_download

    router = APIRouter()

    def principal():
        actor = runtime.sessions.current()
        if actor is None:
            raise HTTPException(401, 'AUTHENTICATION_REQUIRED')
        if not membership.applies_to(actor.user_id):
            raise HTTPException(404, 'NOT_FOUND')
        return actor

    def button(actor, action, *, label=None, primary=False, submit_on_return=False):
        auto = ' data-checkout-return' if submit_on_return else ''
        style = 'identity-primary' if primary else 'identity-link membership-link'
        return (f'<form action="/api/membership/{action}" method="post"{auto}>'
                f'<input type="hidden" name="account" value="{escape(actor.user_id)}">'
                f'<input type="hidden" name="session" value="{escape(actor.session_id)}">'
                f'<input type="hidden" name="operation" value="{uuid4().hex}">'
                + _label(label or action, 'button', f' class="{style}" type="submit"') + '</form>')

    def page(title, body, *, status_code=200):
        version = escape(APP_VERSION)
        uid = principal().user_id
        identity = runtime.accounts.primary_identity_for_user(uid)
        if identity and identity.email_verified and identity.email:
            account = identity.email
        else:
            account = runtime.identity.current_profile(uid)['display_name']
        languages = ''.join(
            f'<button type="button" lang="{code}" value="{code}" aria-current="{str(code == "en").lower()}">'
            f'{name}</button>'
            for code, name in _LANGUAGES
        )
        return HTMLResponse(
            '<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{escape(_english()[f"membership.{title}"])} · Breadmaker</title>'
            f'<link rel="icon" type="image/svg+xml" href="/static/breadmaker_logo.svg?v={version}">'
            f'<link rel="stylesheet" href="/static/css/account/identity-platform.css?v={version}">'
            f'<link rel="stylesheet" href="/static/membership.css?v={version}&amp;ui=4">'
            f'<script src="/static/membership-theme.js?v={version}"></script>'
            f'<script src="/static/js/core/i18n.js?v={version}" defer></script>'
            f'<script src="/static/js/features/account/membership.js?v={version}&amp;ui=4" defer></script>'
            '</head><body><div class="identity-login membership-shell"><header class="identity-header">'
            '<a class="identity-brand" href="https://breadmaker.studio">'
            '<span class="identity-logo" aria-hidden="true"></span><strong>Breadmaker</strong></a>'
            '<div class="identity-header-actions"><details id="membershipLanguage" class="identity-language">'
            '<summary aria-label="Language" title="Language"><svg viewBox="0 0 24 24" aria-hidden="true">'
            '<circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/>'
            '<path d="M3 12h18M5 7h14M5 17h14"/></svg></summary>'
            f'<div class="identity-language-menu">{languages}</div></details>'
            '<button id="membershipTheme" type="button" class="identity-icon" aria-label="Theme" title="Theme">'
            '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="7"/>'
            '<path d="M12 5a7 7 0 0 0 0 14z" fill="currentColor" stroke="none" opacity=".3"/></svg></button>'
            f'<bdi class="membership-account">{escape(account)}</bdi>'
            '<button type="button" id="membershipLogout" class="identity-link" data-membership-label="profile.logout">'
            f'{escape(_english()["profile.logout"])}</button></div></header><main class="identity-center"><section class="identity-card membership-card" '
            'aria-labelledby="membership-title">'
            + _label('test_mode', 'p', ' class="membership-test"')
            + _label(title, 'h1', ' id="membership-title"')
            + _label('language_error', 'p', ' id="membershipLanguageError" class="identity-message error" role="alert" hidden')
            + _label('logout_failed', 'p', ' id="membershipLogoutError" class="identity-message error" role="alert" hidden')
            + body +
            '</section></main></div></body></html>',
            headers=_NO_STORE, status_code=status_code,
        )

    @router.get('/membership')
    def overview(request: Request):
        if runtime.sessions.current() is None:
            return _login_redirect(request)
        actor = principal()
        state = membership.snapshot(actor.user_id)
        paid_until = state.get('paid_until')
        active = state['status'] == 'active'
        checking = state['status'] == 'checking'
        status = state['status'] if active or checking else 'inactive'
        confirming = request.query_params.get('cancel') == 'confirm' and state.get('can_cancel')
        renewal = 'renewal_canceled' if active and state.get('cancellation_confirmed') else None
        if state.get('cancellation_result') == 'checking':
            renewal = 'checking_cancellation'
        price = state['plan']['amount_minor']
        status_style = 'membership-status is-active' if active else 'membership-status'
        body = ''
        if state.get('can_checkout') or state.get('can_resume'):
            benefits = ''.join(_label(key, 'li') for key in ('summary', 'storage', 'history'))
            body = f'<ul class="membership-benefits">{benefits}</ul>'
        body += (
            '<div class="membership-plan">'
            f'<p class="membership-price"><strong data-membership-cents="{price}">{_price(price)}</strong> '
            + _label('per_month', 'span') + '</p>'
            + _label(status, 'p', f' class="{status_style}"') + '</div>'
        )
        if paid_until:
            end = datetime.fromisoformat(paid_until)
            date_label = 'paid_until'
            if state.get('cancellation_confirmed'):
                date_label = 'access_end'
            elif not confirming and not renewal and state.get('cancel_at_period_end') is False:
                date_label = 'renewal_date'
            body += ('<p class="membership-date">' + _label(date_label, 'span')
                     + f' <time datetime="{escape(paid_until)}">{end:%d %b %Y at %H:%M} UTC</time></p>')
        if renewal:
            body += _label(renewal, 'p')
        if state.get('payment_collection') == 'pending':
            body += _label('outstanding_payment', 'p')
        if state.get('dispute_status') == 'open':
            body += _label('dispute_open', 'p')
        if state.get('dispute_status') == 'lost':
            body += _label('dispute_lost', 'p')
        if confirming:
            body += ('<div class="membership-actions">' + _label('cancel_title', 'h2')
                     + _label('cancel_effect', 'p')
                     + button(actor, 'cancel', label='cancel_confirm', primary=True)
                     + _link('/membership', 'cancel_keep') + '</div>')
        else:
            body += '<div class="membership-actions">'
            if active:
                body += _link('/', 'open_editor', primary=True)
            if state.get('can_checkout'):
                body += button(actor, 'checkout', label='subscribe', primary=True)
                body += _label('checkout_help', 'p', ' class="membership-lead"')
            if state.get('can_resume'):
                body += button(actor, 'resume', primary=True)
            if state.get('can_manage'):
                body += button(actor, 'portal')
            if state.get('can_cancel'):
                body += _link('/membership?cancel=confirm', 'cancel')
            checkout_return = request.query_params.get('checkout') == 'return' and checking
            if checking or state.get('payment_collection') == 'pending':
                body += button(actor, 'refresh', submit_on_return=checkout_return)
            elif renewal == 'checking_cancellation':
                body += button(actor, 'refresh', label='check_cancellation')
            body += '</div>'
            if checkout_return:
                body += '<script src="/static/membership-return.js" defer></script>'
        body += (
            '<div class="membership-downloads">' + _label('projects', 'h2')
            + _label('projects_help', 'p') + _link('/membership/downloads', 'downloads') + '</div>'
        )
        return page('title', body)

    @router.get('/api/membership/status')
    def status():
        return JSONResponse(membership.snapshot(principal().user_id), headers=_NO_STORE)

    @router.get('/membership/operator')
    def operator_dashboard():
        if principal().user_id != operator_id:
            raise HTTPException(404, 'NOT_FOUND')
        metrics = membership.dashboard_snapshot()
        rows = (
            ('metric_active', metrics['active_memberships']),
            ('metric_canceled', metrics['confirmed_cancellations']),
            ('metric_pending', metrics['pending_operations']),
            ('metric_outstanding', metrics['outstanding_accounts']),
            ('metric_invoices', metrics['paid_invoices']),
        )
        body = _label('test_figures', 'p', ' class="membership-lead"') + '<table class="membership-metrics"><tbody>'
        for label, value in rows:
            body += '<tr>' + _label(label, 'th', ' scope="row"') + f'<td data-membership-number="{value}">{value}</td></tr>'
        subtotal = metrics['paid_recurring_subtotal_minor']
        body += ('<tr>' + _label('metric_subtotal', 'th', ' scope="row"')
                 + f'<td data-membership-cents="{subtotal}">{_price(subtotal)}</td></tr>')
        return page('dashboard', body + '</tbody></table>')

    @router.post('/api/membership/{action}')
    def command(request: Request, action: str, account: str = Form(), session: str = Form(),
                operation: str = Form()):
        if request.headers.getlist('origin') != [origin]:
            raise HTTPException(403, 'BILLING_ORIGIN_REJECTED')
        try:
            uid = require_current_principal(principal=principal(), expected_account_id=account,
                                            expected_session_id=session)
            opaque(operation)
            if action == 'checkout':
                target = membership.checkout(uid, operation)
            elif action == 'resume':
                target = membership.resume_checkout(uid)
            elif action == 'portal':
                target = membership.portal(uid, operation)
            elif action == 'cancel':
                membership.cancel(uid, operation)
                target = '/membership'
            elif action == 'refresh':
                membership.refresh(uid)
                target = '/membership'
            else:
                raise HTTPException(404, 'BILLING_ACTION_NOT_FOUND')
        except (BillingConflict, ValueError):
            return page('update_pending', _label('update_pending_help', 'p') + _link('/membership', 'back'))
        except RuntimeError:
            return page('update_unconfirmed', _label('update_unconfirmed_help', 'p') + _link('/membership', 'back'))
        return RedirectResponse(target, status_code=303, headers=_NO_STORE)

    @router.get('/membership/downloads')
    def downloads(request: Request):
        if runtime.sessions.current() is None:
            return _login_redirect(request)
        uid = principal().user_id
        links = []
        for project in runtime.projects.list(uid):
            pid = require_project_id(project['id'])
            actor = runtime.identity.current_actor(pid, require_membership=True)
            if actor.role != 'owner':
                continue
            name = project.get('name') or project.get('title')
            title = f'<strong>{escape(str(name))}</strong>' if name else _label('untitled', 'strong')
            path = f'/api/membership/projects/{pid}'
            links.append(f'<li>{title}<div class="membership-formats">'
                         + _link(f'{path}/native', 'native') + _link(f'{path}/readable', 'readable') + '</div></li>')
        body = _label('download_help', 'p', ' class="membership-lead"')
        body += f'<ul class="membership-projects">{"".join(links)}</ul>' if links else _label('empty', 'p')
        return page('downloads', body + '<p>' + _link('/membership', 'back') + '</p>')

    @router.get('/api/membership/projects/{project_id}/native')
    def native(project_id: str):
        uid = principal().user_id
        pid = owned_project(project_id)
        try:
            content = HostedProjectPackageService(runtime.projects).export_local_bytes(pid, uid)
        except LocalPortabilityError:
            body = (_label('documents_help', 'p')
                    + '<p>' + _link(f'/api/membership/projects/{pid}/readable', 'get_readable') + '</p>'
                    + '<p>' + _link('/membership/downloads', 'back_to_projects') + '</p>')
            return page('documents', body, status_code=409)
        except Exception as exc:
            raise _error(exc) from exc
        return Response(content, media_type='application/zip',
                        headers={**_NO_STORE, 'Content-Disposition': 'attachment; filename=project.breadmaker'})

    @router.get('/api/membership/projects/{project_id}/readable')
    async def readable(project_id: str):
        from starlette.concurrency import run_in_threadpool
        uid = principal().user_id
        pid = await run_in_threadpool(owned_project, project_id)
        return await stream_readable_download(runtime.projects, pid, uid)

    def owned_project(project_id):
        pid = require_project_id(project_id)
        if runtime.identity.current_actor(pid, require_membership=True).role != 'owner':
            raise HTTPException(404, 'PROJECT_NOT_FOUND')
        return pid

    return router
