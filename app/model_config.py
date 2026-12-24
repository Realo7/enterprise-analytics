"""Tenant-scoped DeepSeek credentials, protected by Windows current-user DPAPI."""
import ctypes
import os
import re
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, SecretStr

from app.database import connect

_scope=ContextVar('tenant_model_scope',default=None)


@contextmanager
def tenant_model_scope(root,tenant_id):
    token=_scope.set((root,tenant_id))
    try: yield
    finally: _scope.reset(token)


def protect(value,tenant_id,*,decrypt=False):
    if os.name!='nt':
        raise RuntimeError('网页密钥安全存储目前仅支持Windows，其他系统请使用服务器环境变量')
    from ctypes import wintypes
    class Blob(ctypes.Structure):
        _fields_=[('cbData',wintypes.DWORD),('pbData',ctypes.POINTER(ctypes.c_ubyte))]
    data=ctypes.create_string_buffer(value)
    entropy_data=ctypes.create_string_buffer(('enterprise-analytics/deepseek/'+tenant_id).encode())
    source=Blob(len(value),ctypes.cast(data,ctypes.POINTER(ctypes.c_ubyte)))
    entropy=Blob(len(entropy_data.raw)-1,ctypes.cast(entropy_data,ctypes.POINTER(ctypes.c_ubyte)))
    output=Blob()
    crypt=ctypes.WinDLL('crypt32',use_last_error=True)
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.LocalFree.argtypes=[ctypes.c_void_p];kernel.LocalFree.restype=ctypes.c_void_p
    if decrypt:
        fn=crypt.CryptUnprotectData
        fn.argtypes=[ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)]
        description=None
    else:
        fn=crypt.CryptProtectData
        fn.argtypes=[ctypes.POINTER(Blob),wintypes.LPCWSTR,ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)]
        description='Enterprise Analytics DeepSeek'
    fn.restype=wintypes.BOOL
    if not fn(ctypes.byref(source),description,ctypes.byref(entropy),None,None,1,ctypes.byref(output)):
        raise RuntimeError('密钥加密或解密失败，请使用保存时的Windows账户重新配置')
    try: return ctypes.string_at(output.pbData,output.cbData)
    finally: kernel.LocalFree(ctypes.cast(output.pbData,ctypes.c_void_p))


def scoped_credentials():
    scope=_scope.get()
    if scope is None: return None
    root,tenant_id=scope
    with connect(root) as db:
        row=db.execute('SELECT * FROM tenant_model_settings WHERE tenant_id=?',(tenant_id,)).fetchone()
    if row is None: return None
    if not row['enabled']: raise ValueError('本企业已停用DeepSeek')
    return {'api_key':protect(bytes(row['encrypted_key']),tenant_id,decrypt=True).decode(), 'model':row['model']}


class ModelUpdate(BaseModel):
    model_config=ConfigDict(extra='forbid')
    api_key: SecretStr | None = None
    model: str = 'deepseek-flash'


def install_model_config(api,root,member):
    from fastapi.exceptions import RequestValidationError
    from fastapi.exception_handlers import request_validation_exception_handler
    from fastapi.responses import JSONResponse
    @api.exception_handler(RequestValidationError)
    async def redact_settings_errors(request,exc):
        if request.url.path == '/api/v1/daily/members':
            return JSONResponse(status_code=422,content={'detail':'请核对账号、组别、职责及生效日期'})
        if request.url.path.startswith('/api/v1/settings/deepseek'):
            return JSONResponse(status_code=422,content={'detail':[{'loc':[part if part in ('body','api_key','model') or isinstance(part,int) else 'unknown_field' for part in error['loc']],
                                                                  'msg':error['msg'],'type':error['type']} for error in exc.errors()]})
        return await request_validation_exception_handler(request,exc)
    with connect(root) as db:
        db.executescript('''CREATE TABLE IF NOT EXISTS tenant_model_settings(
            tenant_id TEXT PRIMARY KEY,encrypted_key BLOB,model TEXT NOT NULL,
            key_suffix TEXT NOT NULL,enabled INTEGER NOT NULL,updated_at TEXT NOT NULL,updated_by TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS model_settings_audit(
            id INTEGER PRIMARY KEY AUTOINCREMENT,tenant_id TEXT NOT NULL,user_id TEXT NOT NULL,
            action TEXT NOT NULL,created_at TEXT NOT NULL);''')
    def owner(user):
        if user['role']!='owner': raise HTTPException(403,'仅老板可查看和配置DeepSeek')
    def status(user):
        with connect(root) as db:
            row=db.execute('SELECT model,key_suffix,enabled,updated_at FROM tenant_model_settings WHERE tenant_id=?',(user['tenant_id'],)).fetchone()
        if row:
            return {'source':'enterprise' if row['enabled'] else 'disabled','configured':bool(row['enabled']),
                    'masked_key':'••••••••'+row['key_suffix'] if row['enabled'] else '',
                    'model':row['model'] or 'deepseek-flash','updated_at':row['updated_at'], 'storage':'windows-dpapi'}
        from app.settings import load_local_model_settings
        load_local_model_settings()
        configured=bool(os.environ.get('DEEPSEEK_API_KEY') and os.environ.get('DEEPSEEK_MODEL'))
        return {'source':'server' if configured else 'none','configured':configured,'masked_key':'服务器已配置（不可查看）' if configured else '',
                'model':os.environ.get('DEEPSEEK_MODEL') or 'deepseek-flash','updated_at':None,'storage':'windows-dpapi'}
    def audit(db,user,action,now):
        db.execute('INSERT INTO model_settings_audit(tenant_id,user_id,action,created_at) VALUES(?,?,?,?)',(user['tenant_id'],user['id'],action,now))
    @api.get('/api/v1/settings/deepseek')
    def get_settings(user=Depends(member)):
        owner(user);return status(user)
    @api.put('/api/v1/settings/deepseek')
    def save_settings(body:ModelUpdate,user=Depends(member)):
        owner(user)
        key=body.api_key.get_secret_value().strip() if body.api_key else ''
        if body.model.lower().startswith('sk-') or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}',body.model):
            raise HTTPException(422,'模型ID格式不正确，请使用DeepSeek支持的模型ID')
        if key and not re.fullmatch(r'sk-[A-Za-z0-9_-]{10,250}',key):
            raise HTTPException(422,'API Key格式不正确，请填写完整的sk-开头密钥')
        with connect(root) as db:
            db.execute('BEGIN IMMEDIATE')
            previous=db.execute('SELECT * FROM tenant_model_settings WHERE tenant_id=?',(user['tenant_id'],)).fetchone()
            if not key and (not previous or not previous['encrypted_key']):
                raise HTTPException(422,'请先填写本企业的API Key')
            try: encrypted=protect(key.encode(),user['tenant_id']) if key else previous['encrypted_key']
            except RuntimeError:
                raise HTTPException(503,'无法安全保存密钥，请在当前Windows账户下重试；其他系统可使用环境变量配置') from None
            suffix=key[-4:] if key else previous['key_suffix']
            now=datetime.now(timezone.utc).isoformat()
            db.execute('INSERT INTO tenant_model_settings VALUES(?,?,?,?,?,?,?) ON CONFLICT(tenant_id) DO UPDATE SET encrypted_key=excluded.encrypted_key,model=excluded.model,key_suffix=excluded.key_suffix,enabled=1,updated_at=excluded.updated_at,updated_by=excluded.updated_by',
                       (user['tenant_id'],encrypted,body.model,suffix,1,now,user['id']))
            audit(db,user,'saved',now)
        return status(user)
    @api.delete('/api/v1/settings/deepseek')
    def remove_settings(user=Depends(member)):
        owner(user);now=datetime.now(timezone.utc).isoformat()
        with connect(root) as db:
            db.execute('INSERT INTO tenant_model_settings VALUES(?,NULL,?,?,0,?,?) ON CONFLICT(tenant_id) DO UPDATE SET encrypted_key=NULL,model=excluded.model,key_suffix=excluded.key_suffix,enabled=0,updated_at=excluded.updated_at,updated_by=excluded.updated_by',
                       (user['tenant_id'],'deepseek-flash','',now,user['id']))
            audit(db,user,'removed_and_disabled',now)
        return status(user)
    @api.post('/api/v1/settings/deepseek/test')
    def test_settings(user=Depends(member)):
        owner(user)
        from app.deepseek import DeepSeekProvider,provider_http_client
        import httpx
        try:
            with tenant_model_scope(root,user['tenant_id']): provider=DeepSeekProvider.from_env()
            with provider_http_client(timeout=30) as client:
                response=client.post('https://api.deepseek.com/chat/completions',headers={'Authorization':f'Bearer {provider.api_key}'},json={
                    'model':provider.model,'messages':[{'role':'user','content':'Reply only OK.'}],'max_tokens':8,'stream':False})
                response.raise_for_status()
                if not isinstance(response.json().get('choices'),list) or not response.json()['choices']: raise ValueError()
        except httpx.HTTPStatusError as exc:
            code=exc.response.status_code
            reason='密钥无效或已失效' if code==401 else '余额或权限不足' if code in (402,403) else '请求频率受限，请稍后重试' if code==429 else '模型ID不可用或DeepSeek服务异常'
            raise HTTPException(502,reason) from None
        except Exception:
            raise HTTPException(503,'连接测试失败，请检查密钥、模型ID、网络连接和是否已停用') from None
        with connect(root) as db: audit(db,user,'connection_test_passed',datetime.now(timezone.utc).isoformat())
        return {'ok':True,'model':provider.model,'message':'连接成功，已验证一次模型请求；未发送客户数据'}
