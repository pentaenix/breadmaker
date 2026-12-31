from __future__ import annotations

"""Hosted-only HTTP surface for the Firestore/GCS runtime.

Local API modules intentionally remain untouched.  When BREADMAKER_RUNTIME is hosted,
``backend.core`` installs this router instead of the SQLite/project-directory product
routers.  Every canonical mutation below resolves the authenticated project member and
writes through ``HostedDomainStore`` or the specialized hosted project/asset ports.
"""

import gzip
import json
import hashlib
from io import BytesIO
import re
from contextlib import asynccontextmanager, nullcontext
from contextvars import copy_context
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore
from time import perf_counter
from typing import Any, Mapping
from urllib.parse import quote, urlparse

from fastapi import APIRouter, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool
from anyio import CapacityLimiter, to_thread

from auth.identity import AuthorizationError
from auth.sessions import AuthenticationError
from backend.environment import APP_VERSION, LOCALES, STATIC, runtime, _HOSTED_LIMITS
from backend.configuration import _canvas_config_raw, _feature_flags_raw, _metro_view_config_raw
from hosted.firestore.contracts import DocumentAlreadyExists, DocumentConflict, DocumentNotFound, HostedAuthorizationError, HostedValidationError, ProjectUnavailable
from runtime.ui_state_revision import is_targets_key, value_revision, valid_revision
from hosted.firestore.ids import require_opaque_id, require_project_id, require_user_id
from hosted.packages import HostedProjectPackageService
from hosted.idempotency import bind_operations, operation_for, request_scope_key, stable_entity_id
from hosted.action_journal import bind_action
from security.http_request import canonical_request_path

platform_router=APIRouter()
product_router=APIRouter()
_read_cache_capacity=CapacityLimiter(1)
_bundled_book_capacity=BoundedSemaphore(2)
_package_import_capacity=CapacityLimiter(2)
_package_import_control_capacity=CapacityLimiter(2)

_PROJECT_PATH_RE=re.compile(r'^/api/(?:membership/)?projects/([0-9a-f]{32})(?:/|$)')
_SHELL_PROJECT_RE=re.compile(r'^/p/[0-9a-f]{32}(?:/(?:canvas|maps|tasks|reviews))?/?$')
_SHELL_PATHS={'/','/canvas','/maps','/tasks','/reviews'}
_PUBLIC_API={'/api/runtime','/api/health','/api/auth/session','/api/auth/logout','/api/auth/csrf','/api/auth/client-config','/api/auth/session/exchange','/api/features','/api/metro-view-config','/api/locales'}


def _projects():
    return runtime.projects


def _domain():
    domain=getattr(runtime.projects,'domain',None)
    if domain is None:raise RuntimeError('HOSTED_DOMAIN_STORE_REQUIRED')
    return domain


def _documents():
    value=getattr(runtime.projects,'documents',None)
    if value is None:raise RuntimeError('HOSTED_DOCUMENT_STORE_REQUIRED')
    return value


def _uid() -> str:
    return require_user_id(runtime.identity.active_profile_id())


def _pid(request: Request | None = None) -> str:
    current=runtime.context.current()
    if current is not None and current.project_id:return require_project_id(current.project_id)
    if request is not None:
        explicit=str(request.headers.get('x-breadmaker-project') or request.query_params.get('project_id') or '')
        if explicit:return require_project_id(explicit)
    target=runtime.projects.profile_project_target(_uid())
    if not target:raise HTTPException(404,detail='PROJECT_CONTEXT_REQUIRED')
    return require_project_id(target)


def _json_public(value: Any) -> Any:
    if isinstance(value,dict):return {str(k):_json_public(v) for k,v in value.items() if not str(k).startswith('_bm_')}
    if isinstance(value,list):return [_json_public(v) for v in value]
    return value


def _login_redirect(request: Request) -> RedirectResponse:
    path=canonical_request_path(request)
    target=path if path in _SHELL_PATHS or path in {'/membership','/membership/downloads'} or _SHELL_PROJECT_RE.fullmatch(path) else '/'
    if request.url.query:target+='?'+request.url.query
    return RedirectResponse(f'/auth/login?return_to={quote(target,safe="/")}',status_code=303,
                            headers={'Cache-Control':'private, no-store','Referrer-Policy':'no-referrer'})


def _error(exc: Exception) -> HTTPException:
    code=str(exc) or type(exc).__name__
    if isinstance(exc,(DocumentNotFound,ProjectUnavailable)):return HTTPException(404,detail='PROJECT_NOT_FOUND' if isinstance(exc,ProjectUnavailable) else code)
    if isinstance(exc,(HostedAuthorizationError,AuthorizationError)):return HTTPException(403,detail='PROJECT_PERMISSION_DENIED')
    if isinstance(exc,(DocumentConflict,DocumentAlreadyExists)):return HTTPException(409,detail=code)
    if isinstance(exc,(HostedValidationError,ValueError)):return HTTPException(400,detail=code)
    if isinstance(exc,FileNotFoundError):return HTTPException(404,detail='ASSET_NOT_FOUND')
    return HTTPException(500,detail='HOSTED_OPERATION_FAILED')


@asynccontextmanager
async def _provider_binding(provider,*args,**kwargs):
    # Cloud providers resolve blocking authority in bounded workers, then bind
    # task-local state. In-memory developer providers keep their existing path.
    asynchronous=getattr(provider,'bind_async',None)
    if asynchronous is not None:
        async with asynchronous(*args,**kwargs) as value:yield value
    else:
        with provider.bind(*args,**kwargs) as value:yield value


async def hosted_request_boundary(request: Request, call_next):
    path=canonical_request_path(request)
    # Already-public legal copy, never identity/config/project data. This exact
    # owner validates method, raw path and query before any cookie binding.
    from hosted.signup_notice import PATH as signup_notice_path, dispatch as signup_notice
    if (path == signup_notice_path
            and runtime.sessions.metadata().get('auth_mode') == 'identity_platform'):
        return await signup_notice(request)
    # Exact-path machine owner, NOT a public-API/session/CSRF exception. It must
    # validate Google's signature + pinned service-account identity before I/O.
    from hosted.narration.maintenance_identity import PATH as narration_gc_path
    if path==narration_gc_path:
        from hosted.narration.maintenance_http import dispatch
        return await dispatch(request,getattr(runtime,'narration',None))
    # These installed application files are already anonymously readable. Do
    # not perform synchronous provider/Firestore session reads for every CSS/JS
    # file: they serialize concurrent startup downloads on the ASGI event loop.
    # Private assets remain under /api/assets and MUST use the full boundary.
    if request.method.upper() in {'GET','HEAD'} and (
            path.startswith('/static/') or re.fullmatch(r'/locales/[A-Za-z0-9_-]+\.json',path)):
        return await call_next(request)
    app_state = getattr(request.scope.get('app'), 'state', None)
    membership = getattr(app_state, 'membership', None)
    if request.method.upper() in {'GET','HEAD'} and path=='/api/runtime':
        return JSONResponse({
            'mode':runtime.mode,'capabilities':runtime.capabilities.public(),'metadata':{
                **runtime.capabilities.metadata(),
                **({'cloud_membership': True} if membership and membership.test_account_id is None else {}),
            },
            'auth':runtime.sessions.metadata(),'project_header':'X-Breadmaker-Project','actor_header':None if runtime.sessions.requires_authentication else 'X-Breadmaker-User',
        },headers={'Cache-Control':'no-store'})
    package_import_path=(path=='/api/projects/import' or path.startswith('/api/projects/import/jobs/'))
    mutating=path.startswith('/api/') and request.method.upper() not in {'GET','HEAD','OPTIONS'}
    if mutating:
        origin=str(request.headers.get('origin') or '').strip()
        if runtime.sessions.requires_authentication and not origin:
            return JSONResponse({'detail':'Breadmaker hosted authenticated changes require an Origin header.'},status_code=403)
        if origin:
            configured=str(__import__('os').environ.get('BREADMAKER_PUBLIC_ORIGIN') or '').strip().rstrip('/')
            expected=urlparse(configured) if configured else urlparse(str(request.base_url).rstrip('/'))
            supplied=urlparse(origin)
            if (supplied.scheme.lower(),supplied.netloc.lower())!=(expected.scheme.lower(),expected.netloc.lower()):
                return JSONResponse({'detail':'Breadmaker hosted requests must come from the same origin.'},status_code=403)
    token=request.cookies.get(runtime.sessions.cookie_name)
    try:
        async with _provider_binding(runtime.sessions,token):
            principal=runtime.sessions.current()
            if path.startswith('/api/') and path not in _PUBLIC_API and runtime.sessions.requires_authentication and principal is None:
                return JSONResponse({'detail':'AUTHENTICATION_REQUIRED'},status_code=401,headers={'Cache-Control':'private, no-store'})
            if membership is not None and principal is not None and membership.applies_to(principal.user_id):
                from hosted.subscriptions.web_access import access_required
                if access_required(path,request.method,_PUBLIC_API):
                    if not await run_in_threadpool(membership.permits_editing,principal.user_id):
                        if path.startswith('/api/'):
                            return JSONResponse({'detail':'CLOUD_MEMBERSHIP_REQUIRED'},status_code=402,
                                                headers={'Cache-Control':'private, no-store'})
                        return RedirectResponse('/membership',status_code=303,
                                                headers={'Cache-Control':'private, no-store'})
            project_id=''
            match=_PROJECT_PATH_RE.match(path)
            if match:project_id=match.group(1)
            if not project_id and not package_import_path and path.startswith('/api/') and path not in _PUBLIC_API and path not in {'/api/workspace','/api/profile','/api/profiles','/api/projects','/api/projects/import','/api/data/export','/api/identity/current','/api/account/usage-consent','/api/account/activity-pulse'}:
                project_id=str(request.headers.get('x-breadmaker-project') or request.query_params.get('project_id') or '')
                if not project_id:
                    try:project_id=str(await run_in_threadpool(lambda:runtime.projects.profile_project_target(runtime.identity.active_profile_id())) or '')
                    except Exception:project_id=''
            user_id=''
            if not runtime.sessions.requires_authentication or runtime.sessions.current() is not None:
                user_id=await run_in_threadpool(runtime.identity.request_user_id,None)
            request.state.breadmaker_project_id=project_id or None
            request.state.breadmaker_user_id=user_id or None
            # A retry key is scoped to this authenticated actor + target URL. It
            # generates stable Firestore transaction IDs; no in-process reply cache.
            # Duplicate headers are rejected rather than arbitrarily choosing one.
            idempotency_headers=[value for name,value in request.scope.get('headers',[])
                if bytes(name).lower()==b'idempotency-key']
            scope_key=None
            if mutating and idempotency_headers:
                if len(idempotency_headers)!=1 or not user_id:
                    return JSONResponse({'detail':'HOSTED_IDEMPOTENCY_KEY_INVALID'},status_code=400)
                try:
                    raw_key=bytes(idempotency_headers[0]).decode('ascii')
                    scope_key=request_scope_key(raw_key,actor=user_id,method=request.method,path=path+("?"+request.url.query if request.url.query else ""))
                except (UnicodeError,ValueError):
                    return JSONResponse({'detail':'HOSTED_IDEMPOTENCY_KEY_INVALID'},status_code=400)
            cm=_provider_binding(runtime.context,project_id,user_id=user_id or None) if project_id else nullcontext(None)
            action_headers=request.headers.getlist('x-breadmaker-action')
            if package_import_path and action_headers:
                return JSONResponse({'detail':'HOSTED_IMPORT_ACTION_CONTEXT_FORBIDDEN'},status_code=400)
            if len(action_headers)>1:
                return JSONResponse({'detail':'HOSTED_ACTION_HEADER_INVALID'},status_code=400)
            action_token=action_headers[0] if action_headers and mutating and not path.startswith('/api/undo/') else None
            async with cm:
                with bind_operations(scope_key), bind_action(action_token,project_id,user_id):
                    response=await call_next(request)
                    if runtime.sessions.requires_authentication and path.startswith('/api/'):
                        response.headers['Cache-Control']='private, no-store'
                    return response
    except AuthenticationError:
        if request.method.upper() in {'GET','HEAD'} and (path in _SHELL_PATHS or path in {'/membership','/membership/downloads'} or _SHELL_PROJECT_RE.fullmatch(path)):
            response=_login_redirect(request)
        elif request.method.upper() in {'GET','HEAD'} and path=='/auth/login':
            # An invalid cookie must not trap the public login page behind a 401.
            # Clear it before retrying the same local login URL (not return_to).
            target='/auth/login'+('?' + request.url.query if request.url.query else '')
            response=RedirectResponse(target,status_code=303,
                                      headers={'Cache-Control':'private, no-store','Referrer-Policy':'no-referrer'})
        else:
            response=JSONResponse({'detail':'AUTHENTICATION_REQUIRED'},status_code=401,
                                  headers={'Cache-Control':'private, no-store'})
        if token:
            response.delete_cookie(runtime.sessions.cookie_name,path='/',
                                   secure=getattr(runtime.sessions,'cookie_secure',False),httponly=True,samesite='lax')
        return response
    except (AuthorizationError,ProjectUnavailable,HostedAuthorizationError):
        return JSONResponse({'detail':'PROJECT_NOT_FOUND'},status_code=404,headers={'Cache-Control':'private, no-store'})
    except HostedValidationError as exc:
        return JSONResponse({'detail':str(exc)},status_code=400)
    except DocumentNotFound:
        return JSONResponse({'detail':'UNDO_TOKEN_NOT_FOUND'},status_code=404)
    except DocumentConflict as exc:
        return JSONResponse({'detail':str(exc)},status_code=409)


def install_request_boundary(app: FastAPI) -> None:
    app.middleware('http')(hosted_request_boundary)


# ---------------------------------------------------------------------------
# Shell / platform
# ---------------------------------------------------------------------------

@platform_router.get('/',response_class=HTMLResponse)
@platform_router.get('/canvas',response_class=HTMLResponse)
@platform_router.get('/maps',response_class=HTMLResponse)
@platform_router.get('/tasks',response_class=HTMLResponse)
@platform_router.get('/reviews',response_class=HTMLResponse)
@platform_router.get('/p/{project_id}',response_class=HTMLResponse)
@platform_router.get('/p/{project_id}/canvas',response_class=HTMLResponse)
@platform_router.get('/p/{project_id}/maps',response_class=HTMLResponse)
@platform_router.get('/p/{project_id}/tasks',response_class=HTMLResponse)
@platform_router.get('/p/{project_id}/reviews',response_class=HTMLResponse)
def hosted_shell(request: Request, project_id: str=''):
    if runtime.sessions.requires_authentication and runtime.sessions.current() is None:
        return _login_redirect(request)
    if project_id:
        try:runtime.identity.current_actor(require_project_id(project_id),require_membership=True)
        except (AuthorizationError,ProjectUnavailable,HostedAuthorizationError,HostedValidationError,ValueError):
            # Missing, deleted and non-member project pages have the same safe
            # destination. GET only navigates; creation remains an authenticated POST.
            return RedirectResponse('/?new_project=1',status_code=303,
                                    headers={'Cache-Control':'private, no-store','Referrer-Policy':'no-referrer'})
    from hosted.shell_assets import shell_response
    return shell_response(request.headers)


@platform_router.get('/api/health')
def hosted_health():
    return {'ok':True,'runtime':runtime.mode,'persistence':'firestore_gcs','version':APP_VERSION}


@platform_router.get('/api/locales')
def hosted_locales():
    items=[]
    if LOCALES.exists():
        for path in sorted(LOCALES.glob('*.json')):
            try:payload=json.loads(path.read_text(encoding='utf-8'))
            except (OSError,json.JSONDecodeError):continue
            code=str(payload.get('code') or path.stem).strip()
            english=str(payload.get('english_name') or code).strip()
            native=str(payload.get('native_name') or english).strip()
            direction=str(payload.get('direction') or 'ltr').strip().lower()
            if direction not in {'ltr','rtl'}:direction='ltr'
            items.append({'code':code,'english_name':english,'native_name':native,'direction':direction,'schema_version':int(payload.get('schema_version') or 1)})
    return {'locales':items,'default':'en'}


@platform_router.get('/locales/{locale_code}.json')
def hosted_locale_file(locale_code:str,request:Request):
    code=re.sub(r'[^A-Za-z0-9_-]','',str(locale_code or ''))
    path=LOCALES/f'{code}.json'
    if not code or not path.is_file():raise HTTPException(404,detail='Locale not found')
    if 'range' in request.headers:
        return FileResponse(path,media_type='application/json',headers={'Cache-Control':'no-store, max-age=0'})
    from hosted.shell_assets import locale_response
    return locale_response(path,request.headers)


@platform_router.get('/api/auth/session')
def hosted_auth_session():
    principal=runtime.sessions.current()
    if principal is None:
        return JSONResponse({'authenticated':False},headers={'Cache-Control':'no-store','Referrer-Policy':'no-referrer'})
    return JSONResponse({
        'authenticated':True,'auth_method':principal.auth_method,'authenticated_at':principal.authenticated_at,
        'session_id':principal.session_id,'user':runtime.identity.current_profile(principal.user_id),
    },headers={'Cache-Control':'no-store','Referrer-Policy':'no-referrer'})


@platform_router.post('/api/auth/logout')
def hosted_auth_logout(request:Request):
    token=request.cookies.get(runtime.sessions.cookie_name)
    runtime.sessions.revoke(token)
    response=JSONResponse({'ok':True},headers={'Cache-Control':'no-store','Referrer-Policy':'no-referrer'})
    response.delete_cookie(runtime.sessions.cookie_name,path='/',secure=runtime.sessions.cookie_secure,samesite='lax')
    return response


@platform_router.post('/api/lease')
def hosted_editor_lease():
    # Cloud concurrency is protected by Firestore generation CAS, not a process-local
    # single-tab lock. Keep the legacy bootstrap endpoint as an explicit no-op contract.
    return {'ok':True,'mode':'hosted_multiwriter','exclusive':False}


@platform_router.post('/api/lease/release')
def hosted_editor_lease_release():
    return {'ok':True,'mode':'hosted_multiwriter','exclusive':False}


@platform_router.get('/api/workspace')
def hosted_workspace():
    uid=_uid()
    # Keep actor checks in the original request and isolate each independent
    # provider read in its own context. No account state survives the request.
    with ThreadPoolExecutor(max_workers=2) as pool:
        project_list=pool.submit(copy_context().run,runtime.projects.list,uid)
        trash_list=pool.submit(copy_context().run,runtime.projects.list_trash,uid)
        target=runtime.projects.profile_project_target(uid)
        actor=runtime.identity.current_actor(target,require_membership=False) if target else runtime.identity.current_actor(require_membership=False)
        projects=project_list.result()
        trash=trash_list.result()
    return {
        'projects':[_json_public(row) for row in projects],
        'active_project_id':target,'root':None,'actor':actor.public(),
        'runtime':runtime.mode,'capabilities':runtime.capabilities.public(),'recovery':None,'recovery_candidates':[],'trash':trash,
    }


@platform_router.get('/api/identity/current')
def hosted_identity_current():return runtime.identity.current_actor(require_membership=False).public()

@platform_router.get('/api/profile')
def hosted_profile():return runtime.identity.current_profile()

@platform_router.get('/api/profiles')
def hosted_profiles():return {'profiles':runtime.identity.profiles(),'active_profile_id':runtime.identity.active_profile_id()}

@platform_router.put('/api/profile')
async def hosted_profile_update(request:Request):
    body=await request.json();return runtime.identity.update_profile(str(body.get('display_name') or body.get('name') or 'Writer'))

@platform_router.get('/api/profiles/{user_id}/avatar')
def hosted_avatar(user_id:str):
    try:data=runtime.identity.avatar_bytes(user_id)
    except Exception as exc:raise _error(exc)
    if data is None:raise HTTPException(404,detail='AVATAR_NOT_FOUND')
    return Response(data,media_type='image/webp',headers={'Cache-Control':'private, no-store'})

@platform_router.post('/api/profile/avatar')
async def hosted_avatar_save(file:UploadFile=File(...)):
    return runtime.identity.save_avatar(await _bounded_upload(file,max_bytes=5*1024*1024))

@platform_router.delete('/api/profile/avatar')
def hosted_avatar_delete():return runtime.identity.remove_avatar()


@platform_router.post('/api/projects')
async def hosted_project_create(request:Request):
    body=await request.json()
    try:
        op=operation_for('project_create')
        return {'project':runtime.projects.create(str(body.get('name') or body.get('title') or 'Untitled Book'),activate=True,idempotency_operation=op),'reload':True}
    except Exception as exc:raise _error(exc)

@platform_router.post('/api/projects/{project_id}/activate')
def hosted_project_activate(project_id:str):
    try:
        project=runtime.projects.activate(project_id)
        actor=runtime.identity.current_actor(project_id,require_membership=True)
        return {'project':project,'actor':actor.public(),'reload':True}
    except Exception as exc:raise _error(exc)

@platform_router.patch('/api/projects/{project_id}')
async def hosted_project_rename(project_id:str,request:Request):
    body=await request.json()
    try:return runtime.projects.rename(project_id,str(body.get('name') or body.get('title') or 'Untitled'))
    except Exception as exc:raise _error(exc)

@platform_router.delete('/api/projects/{project_id}')
def hosted_project_delete(project_id:str):
    try:return {'project':runtime.projects.delete(project_id),'reload':True}
    except Exception as exc:raise _error(exc)

@platform_router.get('/api/projects/{project_id}/members')
def hosted_project_members(project_id:str):
    try:return {'members':runtime.projects.members(project_id)}
    except Exception as exc:raise _error(exc)

@platform_router.post('/api/projects/{project_id}/members')
async def hosted_project_add_member(project_id:str,request:Request):
    body=await request.json()
    try:return runtime.projects.add_member(project_id,str(body.get('user_id') or ''),str(body.get('role') or 'editor'))
    except Exception as exc:raise _error(exc)

@platform_router.delete('/api/projects/{project_id}/members/{user_id}')
def hosted_project_remove_member(project_id:str,user_id:str):
    try:runtime.projects.remove_member(project_id,user_id);return {'ok':True}
    except Exception as exc:raise _error(exc)

@platform_router.post('/api/trash/{trash_id}/restore')
def hosted_restore_project(trash_id:str):
    try:return {'project':runtime.projects.restore_from_trash(trash_id),'reload':True}
    except Exception as exc:raise _error(exc)

@platform_router.get('/api/projects/{project_id}/export')
def hosted_project_export(project_id:str):
    try:
        payload=HostedProjectPackageService(runtime.projects).export_local_bytes(require_project_id(project_id),_uid())
    except Exception as exc:raise _error(exc)
    return Response(payload,media_type='application/zip',headers={'Content-Disposition':'attachment; filename=project.breadmaker','Cache-Control':'private, no-store'})

async def _package_import_call(function, *args, _control=False, **kwargs):
    # AnyIO copies request identity/context and bounds simultaneous expensive
    # package requests. Threads complete only this request's finite work.
    context=copy_context()
    # Status/cancel/atomic finish remain reachable while both expensive import
    # slots are occupied, including requests whose proxy response timed out.
    # They still use a separate bounded lane and fresh server-side authority.
    limiter=_package_import_control_capacity if _control else _package_import_capacity
    from hosted.import_admission import run_worker
    return await to_thread.run_sync(lambda:context.run(run_worker,function,*args,**kwargs),limiter=limiter)


@platform_router.post('/api/projects/import')
async def hosted_project_import(file:UploadFile=File(...),name:str='',resumable:bool=False,preparation_version:int=1):
    try:
        if resumable and preparation_version != 3:
            # An open pre-update tab assumes begin returns staging. Do not let
            # it repeatedly advance preparation then fail on its next /step.
            # Refreshed clients retain their source-bound idempotency key.
            raise HTTPException(409,detail={'code':'HOSTED_IMPORT_CLIENT_REFRESH_REQUIRED',
                'message':'Refresh this page, then select the same file to continue this import safely.'})
        budget=min(64*1024*1024,_HOSTED_LIMITS.project_package_bytes if _HOSTED_LIMITS else 64*1024*1024)
        payload=await _read_project_upload(file,max_bytes=budget)
        uid=_uid();operation=operation_for('project_import')
        if resumable:
            if operation is None:raise HostedValidationError('HOSTED_IMPORT_IDEMPOTENCY_KEY_REQUIRED')
            from hosted.package_import import PackageImport
            return await _package_import_call(PackageImport(runtime.projects).begin,payload,uid,
                                               name_override=name or None,operation=operation,durable=True)
        project=await _package_import_call(HostedProjectPackageService(runtime.projects).import_bytes,
                    payload,uid,name_override=name or None,operation=operation)
        return {'project':project,'reload':True}
    except HTTPException:raise
    except Exception as exc:raise _error(exc)


@platform_router.get('/api/projects/import/jobs/{job_id}')
async def hosted_package_import_status(job_id:str):
    from hosted.package_import import PackageImport
    try:return await _package_import_call(PackageImport(runtime.projects).status,_uid(),job_id,_control=True)
    except Exception as exc:raise _error(exc)


@platform_router.post('/api/projects/import/jobs/{job_id}/step')
async def hosted_package_import_step(job_id:str,batch:int):
    from hosted.package_import import PackageImport
    try:return await _package_import_call(PackageImport(runtime.projects).step,_uid(),job_id,batch)
    except Exception as exc:raise _error(exc)


@platform_router.post('/api/projects/import/jobs/{job_id}/prepare')
async def hosted_package_import_prepare(job_id:str):
    from hosted.package_import import PackageImport
    try:return await _package_import_call(PackageImport(runtime.projects).prepare,_uid(),job_id)
    except Exception as exc:raise _error(exc)


@platform_router.post('/api/projects/import/jobs/{job_id}/finish')
async def hosted_package_import_finish(job_id:str):
    from hosted.package_import import PackageImport
    try:return await _package_import_call(PackageImport(runtime.projects).finish,_uid(),job_id,_control=True)
    except Exception as exc:raise _error(exc)


@platform_router.post('/api/projects/import/jobs/{job_id}/cancel')
async def hosted_package_import_cancel(job_id:str):
    from hosted.package_import import PackageImport
    try:return await _package_import_call(PackageImport(runtime.projects).cancel,_uid(),job_id,_control=True)
    except Exception as exc:raise _error(exc)


@platform_router.get('/api/data/export')
def hosted_data_export():
    target=runtime.projects.profile_project_target(_uid())
    if not target:raise HTTPException(404,detail='PROJECT_CONTEXT_REQUIRED')
    payload=HostedProjectPackageService(runtime.projects).export_local_bytes(target,_uid())
    return Response(payload,media_type='application/zip',headers={'Content-Disposition':'attachment; filename=project.breadmaker','Cache-Control':'private, no-store'})

@platform_router.get('/api/project/metadata')
def hosted_project_metadata(request:Request):
    pid=_pid(request);project=runtime.projects.get(pid);return {'project':project,'generation':project.get('generation'),'runtime':runtime.mode}

@platform_router.get('/api/project/health')
def hosted_project_health(request:Request):
    pid=_pid(request);runtime.projects.get(pid)
    return {'ok':True,'database':{'ok':True,'kind':'firestore','sqlite':False},'objects':{'ok':True,'kind':'gcs'},'project_id':pid}

@platform_router.post('/api/assets')
async def hosted_asset_upload(file:UploadFile=File(...)):
    raw=await _bounded_upload(file,max_bytes=12*1024*1024);name=str(file.filename or '').lower();ext='.'+name.rsplit('.',1)[1] if '.' in name else ''
    try:
        stored=runtime.assets.put_blob(raw,ext)
        return {**stored.__dict__,'path':stored.api_path,'reused':not stored.created,'hash':stored.digest}
    except Exception as exc:raise _error(exc)

@platform_router.get('/api/assets/{asset_path:path}')
def hosted_asset_read(asset_path:str):
    try:data=runtime.assets.read_blob(asset_path)
    except Exception as exc:raise _error(exc)
    ext=asset_path.rsplit('.',1)[-1].lower();media={'png':'image/png','jpg':'image/jpeg','webp':'image/webp'}.get(ext,'application/octet-stream')
    return Response(data,media_type=media,headers={'Cache-Control':'private, max-age=31536000, immutable'})


@platform_router.get('/api/integrity/deep')
def hosted_integrity_deep(request:Request):
    pid=_pid(request);project=runtime.projects.get(pid)
    problems=[]
    for asset in _domain().list('project_asset',{'project_id':pid},user_id=_uid()):
        meta=runtime.projects.objects.stat(str(asset.get('object_name') or ''))
        if meta is None or int(meta.generation)!=int(asset.get('object_generation') or -1) or str(meta.sha256)!=str(asset.get('sha256') or ''):
            problems.append({'kind':'asset_pointer','asset_id':asset.get('id')})
    return {'ok':not problems,'database':{'ok':True,'kind':'firestore'},'objects':{'ok':not problems,'kind':'gcs','problems':problems},'disk':None,'project_id':pid,'generation':project.get('generation')}


# ---------------------------------------------------------------------------
# Generic entity helpers
# ---------------------------------------------------------------------------

async def _body(request:Request) -> dict[str,Any]:
    try:value=await request.json()
    except Exception:raise HTTPException(400,detail='HOSTED_JSON_INVALID')
    if not isinstance(value,dict):raise HTTPException(400,detail='HOSTED_JSON_OBJECT_REQUIRED')
    return value


async def _bounded_upload(file:UploadFile, *, max_bytes:int) -> bytes:
    """Read at most the allowed bytes even when bypassing outer ASGI middleware.

    File handlers are also called directly by conformance fixtures. Multipart
    Content-Length cannot be trusted as an enforcement boundary, and Cloud Run
    memory is not a durable upload staging mechanism.
    """
    buffer=BytesIO();size=0
    while True:
        chunk=await file.read(min(1024*1024,max_bytes-size+1))
        if not chunk:break
        size+=len(chunk)
        if size>max_bytes:raise HTTPException(413,detail='HOSTED_UPLOAD_TOO_LARGE')
        buffer.write(chunk)
    return buffer.getvalue()


async def _read_project_upload(file:UploadFile, *, max_bytes:int) -> bytes:
    try:
        return await _bounded_upload(file,max_bytes=max_bytes)
    finally:
        # The parsed multipart copy occupies the instance's memory filesystem.
        # Validation only needs the bounded byte buffer.
        await file.close()


def _create(entity:str,parents:Mapping[str,str],payload:Mapping[str,Any],entity_id:str|None=None):
    try:
        from hosted.population import current_plan
        plan=current_plan()
        if plan is not None:
            if entity_id is not None:raise ValueError('HOSTED_POPULATE_ID_RESERVED')
            if entity=='map_line':payload={**_MAP_LINE_DEFAULTS,**payload}
            return plan.create(entity,parents,payload)
        op=operation_for('entity_create:'+entity)
        if op is not None and entity_id is None:
            from hosted.domain_store import _ID_FIELDS
            entity_id=stable_entity_id(_ID_FIELDS[entity][1],op)
        return _json_public(_domain().create(entity,parents,payload,user_id=_uid(),entity_id=entity_id,operation=op))
    except Exception as exc:raise _error(exc)

def _list(entity:str,parents:Mapping[str,str],**filters):
    try:return _json_public(_domain().list(entity,parents,user_id=_uid(),**filters))
    except Exception as exc:raise _error(exc)

def _get(entity:str,ids:Mapping[str,str]):
    try:return _json_public(_domain().get(entity,ids,user_id=_uid()))
    except Exception as exc:raise _error(exc)

def _update(entity:str,ids:Mapping[str,str],patch:Mapping[str,Any]):
    from hosted.population import current_plan
    if current_plan() is not None:raise HTTPException(409,detail='HOSTED_POPULATE_CREATE_ONLY')
    try:return _json_public(_domain().update(entity,ids,patch,user_id=_uid(),expected_generation=patch.get('generation') if isinstance(patch,dict) else None,operation=operation_for('entity_update:'+entity)))
    except Exception as exc:raise _error(exc)

def _delete(entity:str,ids:Mapping[str,str]):
    from hosted.population import current_plan
    if current_plan() is not None:raise HTTPException(409,detail='HOSTED_POPULATE_CREATE_ONLY')
    try:_domain().delete(entity,ids,user_id=_uid());return {'ok':True}
    except Exception as exc:raise _error(exc)


def _project_snapshot(pid:str, *, manuscript_only:bool=False, navigation_only:bool=False, manifest_only:bool=False) -> dict[str,Any]:
    uid=_uid();domain=_domain();parents={'project_id':pid}
    begin_generation=int(runtime.projects.get(pid).get('generation') or 0)
    if navigation_only:
        # Each task retains the original authenticated request context and its
        # own current membership check/transaction. Never share transactions
        # across threads or cache authorization across requests. The final
        # generation fence still rejects mixed-revision results.
        entities=('document_tab','chapter','scene','markup_label','icon_marker','canvas','story_map','review')
        with ThreadPoolExecutor(max_workers=4) as pool:
            pending={entity:pool.submit(copy_context().run,domain.list,entity,parents,user_id=uid) for entity in entities}
            nav=pool.submit(copy_context().run,domain.manuscript_navigation,pid,user_id=uid)
            member=pool.submit(copy_context().run,runtime.projects.member_state,pid,user_id=uid)
            values={entity:future.result() for entity,future in pending.items()}
            navigation=nav.result();bookmark=member.result()
        tabs=values['document_tab'];chapters=values['chapter'];scenes=values['scene']
    elif manuscript_only:
        # These independently authorized metadata reads have no dependency on
        # each other. Keep request context and the final revision fence intact.
        with ThreadPoolExecutor(max_workers=3) as pool:
            pending={entity:pool.submit(copy_context().run,domain.list,entity,parents,user_id=uid)
                for entity in ('document_tab','chapter','scene')}
            tabs,chapters,scenes=(pending[entity].result() for entity in ('document_tab','chapter','scene'))
        navigation={}
    else:
        tabs=domain.list('document_tab',parents,user_id=uid)
        chapters=domain.list('chapter',parents,user_id=uid)
        scenes=domain.list('scene',parents,user_id=uid)
        navigation={}
    cache_refresh=set()
    blocks=[] if navigation_only or manifest_only else domain.list('manuscript_block',parents,user_id=uid,
        **({'cache_refresh_chapters':cache_refresh} if manuscript_only else {}))
    if manuscript_only:
        final_project=runtime.projects.get(pid)
        if int(final_project.get('generation') or 0)!=begin_generation:
            raise DocumentConflict('HOSTED_SNAPSHOT_GENERATION_CHANGED')
        # Full Text needs only manuscript entities. Keep each authorized read,
        # immutable payload verification, and the original generation fence.
        return {'project':final_project,'tabs':tabs,'documents':tabs,
            'chapters':[{**chapter,'revision':str(begin_generation)} for chapter in chapters],
            'scenes':scenes,'blocks':blocks,'scene_gaps':[],
            'cache_refresh_chapters':sorted(cache_refresh)}
    labels=values['markup_label'] if navigation_only else domain.list('markup_label',parents,user_id=uid)
    icon_markers=values['icon_marker'] if navigation_only else domain.list('icon_marker',parents,user_id=uid)
    canvases=values['canvas'] if navigation_only else domain.list('canvas',parents,user_id=uid)
    maps=values['story_map'] if navigation_only else domain.list('story_map',parents,user_id=uid)
    reviews=values['review'] if navigation_only else domain.list('review',parents,user_id=uid)
    reviews=_reviews_with_participants(pid,reviews)
    if not navigation_only:bookmark=runtime.projects.member_state(pid,user_id=uid)
    chapter_outlines=navigation.get('chapter_outlines') if navigation_only else [{k:row.get(k) for k in ('id','chapter_id','position','semantic_style','text_content')} for row in blocks if str(row.get('semantic_style') or '') in {'heading2','heading3','heading4'}]
    final_project=runtime.projects.get(pid)
    if int(final_project.get('generation') or 0)!=begin_generation:
        raise DocumentConflict('HOSTED_SNAPSHOT_GENERATION_CHANGED')
    # The browser must carry the same project revision used by atomic chapter
    # replacement. Missing revisions previously became an invalid empty string.
    chapters=[{**chapter,'revision':str(begin_generation)} for chapter in chapters]
    return {
        'project':final_project,'tabs':tabs,'documents':tabs,'chapters':chapters,'chapter_outlines':chapter_outlines,
        'canvases':canvases,'scenes':scenes,'scene_gaps':[],'bookmark':bookmark,'labels':labels,'icon_markers':icon_markers,
        'maps':maps,'reviews':reviews,'features':_feature_flags_raw()['features'],'metro_view_config':_metro_view_config_raw(),
        'canvas_config':_canvas_config_raw(),'blocks':blocks,'manuscript_navigation':navigation,
    }


@product_router.get('/api/bootstrap')
def hosted_bootstrap(request:Request):
    try:return _project_snapshot(_pid(request),navigation_only=request.query_params.get('navigation_only')=='true')
    except Exception as exc:raise _error(exc)

def _accepts_manuscript_gzip(request):
    # Limit this to explicit editor fetches. No credentials, reflected input,
    # account responses, errors or mutation results share this compression path.
    from hosted.shell_assets import accepts_gzip
    return request.headers.get('x-breadmaker-client') and accepts_gzip(request.headers)


def _manuscript_response(response):
    # Called only after authorization, revision and uncompressed size checks.
    # Keep the JSON schema unchanged, including images and rich text.
    response.headers['Vary'] = 'Accept-Encoding, X-Breadmaker-Client'
    if len(response.body) >= 4096:
        compressed = gzip.compress(response.body, compresslevel=2, mtime=0)
        if len(compressed) < len(response.body):
            response.body = compressed
            response.headers['Content-Encoding'] = 'gzip'
            response.headers['Content-Length'] = str(len(compressed))
    return response


@product_router.get('/api/book')
def hosted_book(request:Request):
    def tag(pid,tab,generation):
        material=json.dumps([pid,tab,int(generation)],separators=(',',':')).encode()
        return '"bm-'+hashlib.sha256(material).hexdigest()+'"'
    try:
        started=perf_counter();timings={}
        pid=_pid(request);tab=str(request.query_params.get('tab_id') or '')
        conditional=request.headers.get('if-none-match')
        if conditional:
            # This explicitly checks CURRENT membership before considering 304.
            # Reuse means the SAME revision; never rebase old text to a newer one.
            generation=_domain().project_generation(pid,_uid())
            if conditional==tag(pid,tab,generation):
                return Response(status_code=304,headers={'Cache-Control':'private, no-store','ETag':conditional})
        manifest=request.query_params.get('manifest')=='true'
        bundled=request.query_params.get('bundled')=='true'
        data=_project_snapshot(pid,manuscript_only=True,manifest_only=manifest or bundled)
        timings['manifest']=perf_counter()-started
        # Small books use a full snapshot instead of a manifest. Their tab
        # boundary must be identical, including when the new tab is empty.
        if tab:
            if not any(str(row['id'])==tab for row in data['tabs']):
                raise DocumentNotFound('DOCUMENT_NOT_FOUND')
            data['chapters']=[row for row in data['chapters'] if str(row.get('tab_id'))==tab]
            chapter_ids={row['id'] for row in data['chapters']}
            data['blocks']=[row for row in data['blocks'] if row.get('chapter_id') in chapter_ids]
            data['cache_refresh_chapters']=[cid for cid in data['cache_refresh_chapters'] if cid in chapter_ids]
        if bundled:
            phase=perf_counter()
            blocks=None
            if _bundled_book_capacity.acquire(blocking=False):
                try:blocks=_domain().bundled_manuscript(pid,[row['id'] for row in data['chapters']],user_id=_uid())
                finally:_bundled_book_capacity.release()
            timings['bundles']=perf_counter()-phase;phase=perf_counter()
            # Authorize AGAIN after object reads, including revocation/deletion.
            if _domain().project_generation(pid,_uid())!=int(data['project']['generation']):
                raise DocumentConflict('HOSTED_SNAPSHOT_GENERATION_CHANGED')
            timings['authority']=perf_counter()-phase
            data['bundled']=blocks is not None
            if blocks is not None:
                order={row['id']:index for index,row in enumerate(data['chapters'])}
                data['blocks']=sorted(blocks,key=lambda row:(order[row['chapter_id']],int(row.get('position') or 0),str(row.get('created_at') or ''),str(row.get('id') or '')))
        from hosted.editing_packs import annotation_view
        data['annotations']=annotation_view(_domain(),pid,_uid(),tab=tab)
        if _domain().project_generation(pid,_uid())!=int(data['project']['generation']):
            raise DocumentConflict('HOSTED_SNAPSHOT_GENERATION_CHANGED')
        data['read_tag']=tag(pid,tab,data['project']['generation'])
        phase=perf_counter()
        response=JSONResponse(data,headers={'Cache-Control':'private, no-store','ETag':data['read_tag']})
        if bundled and len(response.body)>8*1024*1024:
            data.update(blocks=[],bundled=False)
            response=JSONResponse(data,headers={'Cache-Control':'private, no-store','ETag':data['read_tag']})
        if data['blocks'] and _accepts_manuscript_gzip(request):
            response=_manuscript_response(response)
        if bundled:
            timings['encode']=perf_counter()-phase
            response.headers['Server-Timing']=', '.join(f'{name};dur={seconds*1000:.1f}' for name,seconds in timings.items())
        return response
    except Exception as exc:raise _error(exc)

# Tabs/documents
@product_router.post('/api/documents')
async def hosted_document_create(request:Request):return _create('document_tab',{'project_id':_pid(request)},await _body(request))
@product_router.patch('/api/documents/{did}')
async def hosted_document_update(did:str,request:Request):return _update('document_tab',{'project_id':_pid(request),'tab_id':did},await _body(request))
@product_router.delete('/api/documents/{did}')
def hosted_document_delete(did:str,request:Request):return _delete('document_tab',{'project_id':_pid(request),'tab_id':did})

# Chapters / manuscript blocks
@product_router.post('/api/chapters')
async def hosted_chapter_create(request:Request):return _create('chapter',{'project_id':_pid(request)},await _body(request))
@product_router.get('/api/chapters/{cid}')
def hosted_chapter_get(cid:str,request:Request):
    pid=_pid(request)
    page={}
    if 'block_offset' in request.query_params:
        try:
            offset=int(request.query_params['block_offset'])
            if offset<0:raise ValueError()
        except ValueError:raise HTTPException(400,detail='HOSTED_MANUSCRIPT_PAGE_INVALID')
        page={'page_offset':offset,'page_size':128,'adaptive_page':request.query_params.get('adaptive')=='true'}
    generation=_domain().project_generation(pid,_uid())
    tag='"bm-chapter-'+hashlib.sha256(json.dumps([pid,cid,generation],separators=(',',':')).encode()).hexdigest()+'"'
    if request.headers.get('if-none-match')==tag:
        # The generation check above authorizes the CURRENT actor. A 304 proves
        # identical project revision, never rebases cached text after an edit.
        return Response(status_code=304,headers={'Cache-Control':'private, no-store','ETag':tag})
    cache_refresh=set()
    page_info={}
    def read_blocks():
        use_bundle = (page.get('adaptive_page') and page['page_offset'] == 0
                      and request.query_params.get('bundled') == 'true'
                      and _bundled_book_capacity.acquire(blocking=False))
        try:
            return _list('manuscript_block',{'project_id':pid},field='chapter_id',value=cid,
                         cache_refresh_chapters=cache_refresh,page_info=page_info,
                         bundle_chapter=bool(use_bundle),**page)
        finally:
            if use_bundle:
                _bundled_book_capacity.release()

    from hosted.editing_packs import annotation_view
    # Independent authorized reads need not serialize their provider latency.
    # Each worker receives its own request context; both generation fences and
    # the existing bounded block hydration stay intact. No stale UI publication.
    with ThreadPoolExecutor(max_workers=3) as pool:
        chapter_read=pool.submit(copy_context().run,_get,'chapter',{'project_id':pid,'chapter_id':cid})
        block_read=pool.submit(copy_context().run,read_blocks)
        annotation_read=pool.submit(copy_context().run,annotation_view,_domain(),pid,_uid(),chapter=cid)
        chapter,blocks,annotations=chapter_read.result(),block_read.result(),annotation_read.result()
    if _domain().project_generation(pid,_uid())!=generation:
        raise HTTPException(409,detail='HOSTED_SNAPSHOT_GENERATION_CHANGED')
    revision=str(generation)
    data={'chapter':{**chapter,'revision':revision},'blocks':blocks,'revision':revision,'annotations':annotations,
        'read_tag':tag,
        'cache_refresh_needed':bool(cache_refresh),
        'next_block_offset':page_info.get('next_block_offset'),
        'block_count':page_info.get('block_count',len(blocks))}
    if page_info.get('bundled') or _accepts_manuscript_gzip(request):
        response=JSONResponse(data,headers={'Cache-Control':'private, no-store'})
        if page_info.get('bundled') and len(response.body)>8*1024*1024:
            data.update(blocks=blocks[:128],next_block_offset=128)
            response=JSONResponse(data,headers={'Cache-Control':'private, no-store'})
        if _accepts_manuscript_gzip(request):
            return _manuscript_response(response)
    return data

@product_router.post('/api/chapters/{cid}/read-cache')
async def hosted_chapter_read_cache(cid:str,request:Request):
    from hosted.manuscript_read_cache import refresh_chapter_read_cache
    try:
        async with _read_cache_capacity:
            return await run_in_threadpool(refresh_chapter_read_cache,_domain(),
                project_id=_pid(request),chapter_id=cid,user_id=_uid())
    except Exception as exc:raise _error(exc)
@product_router.patch('/api/chapters/{cid}')
@product_router.patch('/api/chapters/{cid}/title')
async def hosted_chapter_update(cid:str,request:Request):
    pid=_pid(request);patch=dict(await _body(request))
    raw=patch.pop('expected_revision',None)
    try:
        revision=_domain().project_generation(pid,_uid()) if raw is None else int(raw)
        if revision<1:raise ValueError('invalid revision')
        return _json_public(_domain().update('chapter',{'project_id':pid,'chapter_id':cid},patch,
            user_id=_uid(),expected_generation=patch.get('generation'),
            operation=operation_for('chapter_update'),expected_project_revision=revision))
    except Exception as exc:raise _error(exc)
@product_router.delete('/api/chapters/{cid}')
def hosted_chapter_delete(cid:str,request:Request):return _delete('chapter',{'project_id':_pid(request),'chapter_id':cid})
@product_router.put('/api/chapters/{cid}/blocks')
async def hosted_chapter_blocks(cid:str,request:Request):
    from hosted.chapter_mutations import replace_chapter_blocks
    body=await _body(request)
    rows=body.get('blocks')
    if not isinstance(rows,list):raise HTTPException(400,detail='HOSTED_CHAPTER_BLOCKS_REQUIRED')
    try:
        return await run_in_threadpool(replace_chapter_blocks,_domain(),project_id=_pid(request),chapter_id=cid,user_id=_uid(),
            blocks=rows,expected_revision=body.get('expected_revision'),operation=operation_for('chapter_replace'))
    except Exception as exc:raise _error(exc)

# Scenes
@product_router.post('/api/scenes')
async def hosted_scene_create(request:Request):return _create('scene',{'project_id':_pid(request)},await _body(request))
@product_router.patch('/api/scenes/{sid}')
async def hosted_scene_update(sid:str,request:Request):return _update('scene',{'project_id':_pid(request),'scene_id':sid},await _body(request))
@product_router.delete('/api/scenes/{sid}')
def hosted_scene_delete(sid:str,request:Request):return _delete('scene',{'project_id':_pid(request),'scene_id':sid})
@product_router.get('/api/scenes/{sid}/manuscript')
def hosted_scene_manuscript(sid:str,request:Request):
    from hosted.editing_packs import annotation_view
    pid=_pid(request);domain=_domain();uid=_uid()
    try:
        generation=domain.project_generation(pid,uid)
        scene=domain.get('scene',{'project_id':pid,'scene_id':sid},user_id=uid)
        blocks=domain.list('manuscript_block',{'project_id':pid},user_id=uid,field='scene_id',value=sid)
        chapters=domain.list('chapter',{'project_id':pid},user_id=uid,field='tab_id',value=scene.get('tab_id'))
        order={str(row['id']):index for index,row in enumerate(sorted(chapters,key=lambda row:(int(row.get('position') or 0),str(row['id']))))}
        blocks.sort(key=lambda row:(order.get(str(row.get('chapter_id')),len(order)),int(row.get('position') or 0),str(row['id'])))
        block_ids={str(row['id']) for row in blocks};chapter_ids={str(row['chapter_id']) for row in blocks}
        annotations=[row for row in annotation_view(domain,pid,uid,tab=scene.get('tab_id'))
            if str(row.get('block_id')) in block_ids or not row.get('block_id') and str(row.get('chapter_id')) in chapter_ids]
        if domain.project_generation(pid,uid)!=generation:
            raise DocumentConflict('HOSTED_SNAPSHOT_GENERATION_CHANGED')
        return {'scene':scene,'blocks':blocks,'annotations':annotations,
            'chapter_revisions':{cid:str(generation) for cid in chapter_ids}}
    except Exception as exc:raise _error(exc)

@product_router.put('/api/scenes/{sid}/blocks')
async def hosted_scene_blocks(sid:str,request:Request):
    from hosted.scene_mutations import save_scene_blocks
    body=await _body(request)
    try:
        return await run_in_threadpool(save_scene_blocks,_domain(),project_id=_pid(request),
            scene_id=sid,user_id=_uid(),blocks=body.get('blocks'),
            expected_revisions=body.get('expected_revisions'),operation=operation_for('scene_save'))
    except Exception as exc:raise _error(exc)

# Labels / annotations
@product_router.get('/api/annotations')
def hosted_annotations(request:Request):
    from hosted.editing_packs import annotation_view
    rows=annotation_view(_domain(),_pid(request),_uid())
    for field in ('label_id','status','block_id','chapter_id'):
        if field in request.query_params:rows=[row for row in rows if str(row.get(field))==request.query_params[field]]
    return {'annotations':rows}
@product_router.post('/api/annotations/batch')
async def hosted_annotations_batch(request:Request):
    pid=_pid(request);body=await _body(request)
    rows=body.get('annotations') if isinstance(body.get('annotations'),list) else body.get('items') if isinstance(body.get('items'),list) else []
    # Native selection batches carry marker/type fields beside the selected ranges.
    common={key:body[key] for key in ('annotation_type','label_id','body') if key in body}
    if common.get('label_id') is not None:
        _get('markup_label',{'project_id':pid,'label_id':str(common['label_id'])})
    payloads=[{'status':'open',**row,**common} for row in rows if isinstance(row,dict)]
    try:
        created=_domain().create_batch_atomic('annotation',{'project_id':pid},payloads,user_id=_uid(),operation=operation_for('annotation_batch'))
    except Exception as exc:raise _error(exc)
    return {'annotations':_json_public(created),'ids':[row.get('id') for row in created]}
@product_router.patch('/api/annotations/{aid}')
async def hosted_annotation_update(aid:str,request:Request):return _update('annotation',{'project_id':_pid(request),'annotation_id':aid},await _body(request))
@product_router.post('/api/labels')
async def hosted_label_create(request:Request):return _create('markup_label',{'project_id':_pid(request)},await _body(request))

# Comments

def _notes_call(request,method,*args):
    from hosted.notes import HostedNotes
    try:return getattr(HostedNotes(_domain(),_pid(request),_uid()),method)(*args)
    except HTTPException:raise
    except Exception as exc:raise _error(exc)

@product_router.get('/api/comments')
def hosted_comments(request:Request):
    return {'threads':_notes_call(request,'list',request.query_params.get('status','open'),request.query_params.get('q',''))}
@product_router.post('/api/comments')
async def hosted_comment_create(request:Request):return _notes_call(request,'create',await _body(request))
@product_router.patch('/api/comments/{tid}')
async def hosted_comment_update(tid:str,request:Request):return _notes_call(request,'update',tid,await _body(request))
@product_router.delete('/api/comments/{tid}')
def hosted_comment_delete(tid:str,request:Request):return _notes_call(request,'delete',tid)
@product_router.post('/api/comments/{tid}/messages')
async def hosted_comment_message(tid:str,request:Request):return _notes_call(request,'reply',tid,await _body(request))

# Per-member bookmark / UI state

@product_router.get('/api/bookmark')
def hosted_bookmark_get(request:Request):
    pid=_pid(request);row=runtime.projects.member_state(pid,user_id=_uid());return row or {'bookmark':None}
@product_router.put('/api/bookmark')
async def hosted_bookmark_put(request:Request):
    pid=_pid(request);return runtime.projects.put_member_state(pid,await _body(request),user_id=_uid())
@product_router.delete('/api/bookmark')
def hosted_bookmark_delete(request:Request):
    pid=_pid(request);runtime.projects.delete_member_state(pid,user_id=_uid());return {'ok':True}
@product_router.get('/api/ui-state')
def hosted_ui_state_batch(request:Request,keys:str=''):
    pid=_pid(request);uid=_uid();selected=[]
    for raw in str(keys or '').split(','):
        key=raw.strip()
        if not key:continue
        try:key=require_opaque_id(key,label='key')
        except Exception:continue
        selected.append(key)
    return {'values':runtime.projects.member_states(pid,selected,user_id=uid)}

@product_router.get('/api/ui-state/{key}')
def hosted_ui_state_get(key:str,request:Request):
    key=require_opaque_id(key,label='key');result=runtime.projects.member_state(_pid(request),key=key,user_id=_uid()) or {'key':key,'value':None}
    if is_targets_key(key):result={**result,'revision':value_revision(result.get('value'))}
    return result
@product_router.put('/api/ui-state/{key}')
async def hosted_ui_state_put(key:str,request:Request):
    key=require_opaque_id(key,label='key');uid=_uid()
    # Optional negative precondition for the long-lived narration settings UI.
    # The session remains identity; this header can only RESTRICT a write.
    if key=='narration-preferences' and 'x-breadmaker-narration-account' in request.headers:
        claimed=request.headers.getlist('x-breadmaker-narration-account')
        if len(claimed)!=1 or claimed[0]!=uid:raise HTTPException(409,'NARRATION_ACCOUNT_CONTEXT_CHANGED')
    if key=='targets-v1' and 'x-breadmaker-targets-account' in request.headers:
        claimed=request.headers.getlist('x-breadmaker-targets-account')
        if len(claimed)!=1 or claimed[0]!=uid:raise HTTPException(409,'TARGETS_ACCOUNT_CONTEXT_CHANGED')
    payload=await _body(request)
    revision=payload.pop('expected_revision',None) if is_targets_key(key) else None
    if is_targets_key(key) and not valid_revision(revision):raise HTTPException(428,'TARGETS_REVISION_REQUIRED')
    return await run_in_threadpool(runtime.projects.put_member_state,_pid(request),payload,key=key,user_id=uid,**({'expected_value_revision':revision} if is_targets_key(key) else {}))

# Tasks
@product_router.get('/api/tasks')
def hosted_tasks(request:Request):return {'tasks':_list('task',{'project_id':_pid(request)})}
@product_router.post('/api/tasks')
async def hosted_task_create(request:Request):return _create('task',{'project_id':_pid(request)},await _body(request))
@product_router.patch('/api/tasks/{tid}')
async def hosted_task_update(tid:str,request:Request):return _update('task',{'project_id':_pid(request),'task_id':tid},await _body(request))
@product_router.delete('/api/tasks/{tid}')
def hosted_task_delete(tid:str,request:Request):return _delete('task',{'project_id':_pid(request),'task_id':tid})
@product_router.get('/api/tasks/{tid}/milestones')
def hosted_milestones(tid:str,request:Request):return {'milestones':_list('task_milestone',{'project_id':_pid(request),'task_id':tid})}
@product_router.post('/api/tasks/{tid}/milestones')
async def hosted_milestone_create(tid:str,request:Request):return _create('task_milestone',{'project_id':_pid(request),'task_id':tid},await _body(request))

# Canvases
@product_router.post('/api/canvases')
async def hosted_canvas_create(request:Request):return await run_in_threadpool(_create,'canvas',{'project_id':_pid(request)},await _body(request))
@product_router.get('/api/canvases/{cid}')
def hosted_canvas_get(cid:str,request:Request):
    pid=_pid(request);return {'canvas':_get('canvas',{'project_id':pid,'canvas_id':cid}),'nodes':_list('canvas_node',{'project_id':pid,'canvas_id':cid}),'edges':_list('canvas_edge',{'project_id':pid,'canvas_id':cid})}
@product_router.patch('/api/canvases/{cid}')
async def hosted_canvas_update(cid:str,request:Request):return _update('canvas',{'project_id':_pid(request),'canvas_id':cid},await _body(request))
@product_router.delete('/api/canvases/{cid}')
def hosted_canvas_delete(cid:str,request:Request):return _delete('canvas',{'project_id':_pid(request),'canvas_id':cid})
@product_router.post('/api/canvases/{cid}/nodes')
async def hosted_canvas_node(cid:str,request:Request):return await run_in_threadpool(_create,'canvas_node',{'project_id':_pid(request),'canvas_id':cid},await _body(request))
@product_router.post('/api/canvases/{cid}/edges')
async def hosted_canvas_edge(cid:str,request:Request):return await run_in_threadpool(_create,'canvas_edge',{'project_id':_pid(request),'canvas_id':cid},await _body(request))

# Story maps
_MAP_DEFAULTS={'orientation':'horizontal','layout_mode':'scaled','label_mode':'minimal','ruler':'chapters','background':'#f3f3f1','description':''}
_MAP_LINE_DEFAULTS={'description':'','color':'#4f7d8a','visible':True,'provenance':'manual','layout_locked':False,'lane_offset':0,
    'planned_start':0.0,'planned_end':1.0,'schematic_start':0.0,'schematic_end':1.0}
@product_router.get('/api/maps')
def hosted_maps(request:Request):return {'maps':_list('story_map',{'project_id':_pid(request)})}
@product_router.post('/api/maps')
async def hosted_map_create(request:Request):return await run_in_threadpool(_create,'story_map',{'project_id':_pid(request)},{**_MAP_DEFAULTS,**await _body(request)})
@product_router.get('/api/maps/{mid}')
def hosted_map_get(mid:str,request:Request):
    pid=_pid(request);mapping=_get('story_map',{'project_id':pid,'map_id':mid})
    lines=[]
    for index,row in enumerate(_list('map_line',{'project_id':pid,'map_id':mid})):
        items=_list('map_item',{'project_id':pid,'map_id':mid,'line_id':str(row['id'])})
        lines.append({**_MAP_LINE_DEFAULTS,'position':index,**row,'items':items})
    return {'map':{**_MAP_DEFAULTS,**mapping},'lines':lines,'junctions':_list('map_junction',{'project_id':pid,'map_id':mid})}
@product_router.patch('/api/maps/{mid}')
async def hosted_map_update(mid:str,request:Request):return _update('story_map',{'project_id':_pid(request),'map_id':mid},await _body(request))
@product_router.delete('/api/maps/{mid}')
def hosted_map_delete(mid:str,request:Request):return _delete('story_map',{'project_id':_pid(request),'map_id':mid})
@product_router.post('/api/maps/{mid}/lines')
async def hosted_map_line(mid:str,request:Request):return await run_in_threadpool(_create,'map_line',{'project_id':_pid(request),'map_id':mid},{**_MAP_LINE_DEFAULTS,**await _body(request)})
@product_router.post('/api/map-lines/{lid}/items')
async def hosted_map_item(lid:str,request:Request):
    body=await _body(request);mid=str(body.get('map_id') or '');return _create('map_item',{'project_id':_pid(request),'map_id':mid,'line_id':lid},body)
@product_router.post('/api/maps/{mid}/junctions')
async def hosted_map_junction(mid:str,request:Request):return _create('map_junction',{'project_id':_pid(request),'map_id':mid},await _body(request))

# Reviews / questionnaires
@product_router.get('/api/reviews')
def hosted_reviews(request:Request):
    pid=_pid(request);return {'reviews':_reviews_with_participants(pid,_list('review',{'project_id':pid}))}


def _reviews_with_participants(pid,reviews):
    # Match the writer-side local shape in both bootstrap and list reads, using
    # the same authorization as the existing per-Review participant endpoint.
    rows=[{**review,'participants':_list('review_participant',{'project_id':pid,'review_id':review['id']})} for review in reviews]
    from hosted.review_history_ui import enrich_review_summaries
    return enrich_review_summaries(pid,rows,_list)
@product_router.post('/api/reviews')
async def hosted_review_create(request:Request):return _create('review',{'project_id':_pid(request)},await _body(request))
@product_router.get('/api/reviews/{rid}')
def hosted_review_get(rid:str,request:Request):
    pid=_pid(request);review=_reviews_with_participants(pid,[_get('review',{'project_id':pid,'review_id':rid})])[0]
    return {'review':review,'participants':review['participants']}
@product_router.patch('/api/reviews/{rid}')
async def hosted_review_update(rid:str,request:Request):return _update('review',{'project_id':_pid(request),'review_id':rid},await _body(request))
@product_router.delete('/api/reviews/{rid}')
def hosted_review_delete(rid:str,request:Request):return _delete('review',{'project_id':_pid(request),'review_id':rid})
@product_router.post('/api/reviews/{rid}/participants')
async def hosted_review_participant(rid:str,request:Request):return _create('review_participant',{'project_id':_pid(request),'review_id':rid},await _body(request))
@product_router.get('/api/questionnaires')
def hosted_questionnaires(request:Request):return {'questionnaires':_list('questionnaire',{'project_id':_pid(request)})}
@product_router.post('/api/questionnaires')
async def hosted_questionnaire_create(request:Request):return _create('questionnaire',{'project_id':_pid(request)},await _body(request))

# Checkpoints / revisions
def _checkpoint_ui(request):
    from hosted.checkpoint_ui import HostedCheckpointUI
    return HostedCheckpointUI(_domain(),_pid(request),_uid(),_project_snapshot)

@product_router.get('/api/checkpoints')
def hosted_checkpoints(request:Request):
    try:return {'checkpoints':_checkpoint_ui(request).list(request.query_params)}
    except HTTPException:raise
    except Exception as exc:raise _error(exc)
@product_router.post('/api/checkpoints')
async def hosted_checkpoint_create(request:Request):
    body=await _body(request)
    service=_checkpoint_ui(request)
    try:
        row=_create('checkpoint',{'project_id':_pid(request)},service.create_payload(body))
        return service.get(row['id'])['checkpoint']
    except HTTPException:raise
    except Exception as exc:raise _error(exc)
@product_router.get('/api/checkpoints/{cid}')
def hosted_checkpoint_get(cid:str,request:Request):
    try:return _checkpoint_ui(request).get(cid)
    except HTTPException:raise
    except Exception as exc:raise _error(exc)
@product_router.get('/api/history/v2')
def hosted_history_list():return {'revisions':runtime.history.list_revisions()}
@product_router.post('/api/autocommit')
async def hosted_autocommit(request:Request):
    body=await _body(request) if await request.body() else {}
    reason=str(body.get('reason') or request.query_params.get('label') or 'autocommit')[:240]
    return await run_in_threadpool(_commit_history_snapshot,_pid(request),reason)

def _commit_history_snapshot(pid:str,reason:str):
    from hosted.storage.publication import history_capture_token
    try:
        context={'features':_feature_flags_raw()['features'], 'metro_view_config':_metro_view_config_raw(), 'canvas_config':_canvas_config_raw()}
        capture=runtime.history.capture_state(context) if hasattr(runtime.history,'capture_state') else None
        if capture and capture['revision'] is not None:
            return {**capture['revision'], 'unchanged':True}
        snapshot=_project_snapshot(pid)
    except Exception as exc:raise _error(exc)
    actual_context={key:snapshot.get(key) for key in context}
    if capture and history_capture_token(snapshot['project']['generation'],snapshot.get('bookmark'),actual_context)!=capture['token']:
        raise HTTPException(409,detail='HOSTED_HISTORY_CAPTURE_CHANGED')
    envelope=json.dumps({'snapshot':snapshot},sort_keys=True,separators=(',',':')).encode('utf-8')
    import gzip
    if not hasattr(runtime.history,'create_revision'):raise HTTPException(501,detail='HOSTED_HISTORY_WRITE_UNAVAILABLE')
    try:
        return runtime.history.create_revision(gzip.compress(envelope,mtime=0),{'reason':reason},expected_project_generation=int(snapshot['project']['generation']),capture_state=capture,capture_context=context)
    except Exception as exc:raise _error(exc)

# Local-destination backup surfaces are intentionally capability-disabled in M5.
@product_router.api_route('/api/backup-destinations{rest:path}',methods=['GET','POST','PUT','PATCH','DELETE'])
@product_router.api_route('/api/backups{rest:path}',methods=['GET','POST','PUT','PATCH','DELETE'])
def hosted_local_backup_unavailable(rest:str=''):
    raise HTTPException(409,detail='HOSTED_BACKUP_UNAVAILABLE_UNTIL_M9')



# Unported multi-record editor features must never fall back to a best-effort
# sequence of CRUD calls. They are explicitly unavailable in hosted mode until
# a single-commit operation contract is implemented (M8B audit boundary).
@product_router.post('/api/scenes/{scene_id}/remove-blocks')
@product_router.post('/api/map-lines/{line_id}/populate')
def hosted_unported_bulk_mutation():
    raise HTTPException(409,detail='HOSTED_ATOMIC_BULK_OPERATION_UNAVAILABLE')
