"""Authenticated membership and downloads pages for an explicitly composed sandbox."""
from datetime import datetime
from html import escape
from uuid import uuid4

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from hosted.firestore.ids import require_project_id
from .contracts import BillingConflict, opaque, require_current_principal

_NO_STORE = {'Cache-Control': 'private, no-store', 'Referrer-Policy': 'no-referrer'}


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

    def button(actor, action, label, *, submit_on_return=False):
        auto = ' data-checkout-return' if submit_on_return else ''
        return (f'<form action="/api/membership/{action}" method="post"{auto}>'
                f'<input type="hidden" name="account" value="{escape(actor.user_id)}">'
                f'<input type="hidden" name="session" value="{escape(actor.session_id)}">'
                f'<input type="hidden" name="operation" value="{uuid4().hex}">'
                f'<button>{escape(label)}</button></form>')

    def page(title, body, *, status_code=200):
        return HTMLResponse(f'<!doctype html><html lang="en"><meta charset="utf-8">'
                            f'<meta name="viewport" content="width=device-width, initial-scale=1">'
                            f'<title>{escape(title)}</title><link rel="stylesheet" href="/static/membership.css">'
                            f'<main><h1>{escape(title)}</h1>{body}</main></html>', headers=_NO_STORE,
                            status_code=status_code)

    @router.get('/membership')
    def overview(request: Request):
        if runtime.sessions.current() is None:
            return _login_redirect(request)
        actor = principal()
        state = membership.snapshot(actor.user_id)
        paid_until = state.get('paid_until')
        status = 'Active' if state['status'] == 'active' else 'Inactive'
        if state['status'] == 'checking':
            status = 'Checking payment'
        renewal = 'Renewal canceled' if state.get('cancellation_confirmed') else None
        if state.get('cancellation_result') == 'checking':
            renewal = 'Checking cancellation'
        price = state['plan']['amount_minor']
        body = f'<p>Stripe sandbox · No real charges</p><p>US${price // 100}.{price % 100:02d} per month</p>'
        body += f'<p>Membership: {status}</p>'
        if paid_until:
            end = datetime.fromisoformat(paid_until)
            body += f'<p>Current paid period ends <time datetime="{escape(paid_until)}">{end:%d %b %Y at %H:%M} UTC</time>.</p>'
        if renewal:
            body += f'<p>{renewal}</p>'
        if state.get('payment_collection') == 'pending':
            body += '<p>There is an outstanding payment.</p>'
        if state.get('dispute_status') == 'open':
            body += '<p>A card dispute is holding the access covered by that payment.</p>'
        if state.get('dispute_status') == 'lost':
            body += '<p>A disputed payment was reversed.</p>'
        if request.query_params.get('cancel') == 'confirm' and state.get('can_cancel'):
            body += ('<h2>Cancel membership?</h2><p>You can use Breadmaker Cloud until your paid period expires. '
                     'You can download your projects afterward.</p>'
                     + button(actor,'cancel','Confirm cancellation') + '<p><a href="/membership">Keep membership</a></p>')
        else:
            if state.get('can_checkout'):
                body += button(actor,'checkout','Subscribe')
            if state.get('can_resume'):
                body += button(actor,'resume','Continue to checkout')
            if state.get('can_manage'):
                body += button(actor,'portal','Payment methods and invoices')
            if state.get('can_cancel'):
                body += '<p><a href="/membership?cancel=confirm">Cancel subscription</a></p>'
            checkout_return = request.query_params.get('checkout') == 'return' and state['status'] == 'checking'
            body += button(actor, 'refresh', 'Check payment status', submit_on_return=checkout_return)
            if checkout_return:
                body += '<script src="/static/membership-return.js" defer></script>'
        if state['status'] == 'active':
            body += '<p><a href="/">Open the editor</a></p>'
        return page('Breadmaker Cloud membership', body + '<p><a href="/membership/downloads">Download my projects</a></p>')

    @router.get('/api/membership/status')
    def status():
        return JSONResponse(membership.snapshot(principal().user_id), headers=_NO_STORE)

    @router.get('/membership/operator')
    def operator_dashboard():
        if principal().user_id != operator_id:
            raise HTTPException(404, 'NOT_FOUND')
        metrics = membership.dashboard_snapshot()
        rows = (
            ('Active memberships', metrics['active_memberships']),
            ('Confirmed cancellations', metrics['confirmed_cancellations']),
            ('Pending operations', metrics['pending_operations']),
            ('Accounts with an outstanding payment', metrics['outstanding_accounts']),
            ('Paid invoices', metrics['paid_invoices']),
            ('Recorded recurring subtotal', f"US${metrics['paid_recurring_subtotal_minor'] // 100}.{metrics['paid_recurring_subtotal_minor'] % 100:02d}"),
        )
        body = '<p>Stripe sandbox · Test figures</p><table><tbody>'
        for label, value in rows:
            body += f'<tr><th scope="row">{escape(label)}</th><td>{escape(str(value))}</td></tr>'
        return page('Membership dashboard', body + '</tbody></table>')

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
            return page('Membership update pending', '<p>Open membership to check its current status.</p>'
                        '<p><a href="/membership">Back to membership</a></p>')
        except RuntimeError:
            return page('Could not confirm the update', '<p>Check payment status before trying again.</p>'
                        '<p><a href="/membership">Back to membership</a></p>')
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
            title = escape(str(project.get('name') or project.get('title') or 'Untitled project'))
            path = f'/api/membership/projects/{pid}'
            links.append(f'<li><strong>{title}</strong><br><a href="{path}/native">Breadmaker Project</a>'
                         f' · <a href="{path}/readable">Readable ZIP</a></li>')
        body = '<p>Import a compatible Breadmaker Project into the free desktop editor. The Readable ZIP also includes document copies.</p>'
        body += f'<ul>{"".join(links)}</ul>' if links else '<p>No projects available to download.</p>'
        return page('Download my projects', body + '<p><a href="/membership">Membership</a></p>')

    @router.get('/api/membership/projects/{project_id}/native')
    def native(project_id: str):
        uid = principal().user_id
        pid = owned_project(project_id)
        try:
            content = HostedProjectPackageService(runtime.projects).export_local_bytes(pid, uid)
        except LocalPortabilityError:
            return page('Download your documents',
                        '<p>This project has Cloud features that the desktop project format cannot preserve. '
                        'The Readable ZIP includes Word and text copies you can open or import locally.</p>'
                        f'<p><a href="/api/membership/projects/{pid}/readable">Download Readable ZIP</a></p>'
                        '<p><a href="/membership/downloads">Back to my projects</a></p>', status_code=409)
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
