import hashlib
import json
import os
import secrets
from datetime import date, datetime, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.database import connect, initialize
from app.build import VERSION, source_identity
from app.imports import MAX_BYTES, PreviewError, preview_file
from app.security import verify_password


def create_app(data_root: Path | None = None):
    root = data_root or Path(os.environ.get('ANALYTICS_DATA_DIR', '.local/data')).resolve()
    initialize(root)
    api = FastAPI(title='经营数据平台 本地开发版', version=VERSION)
    build = source_identity()  # Freeze identity at startup, including source hash.
    bearer = HTTPBearer(auto_error=False)
    dev_reload = os.environ.get('ANALYTICS_DEV_RELOAD') == '1'
    sessions = {}
    if dev_reload:
        from app.dev_reload import DevelopmentSessions, install_reload_status
        sessions = DevelopmentSessions(root)
        install_reload_status(api)

    @api.middleware('http')
    async def headers(request, call_next):
        response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self'; frame-ancestors 'none'; object-src 'none'"
        return response

    def member(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
        token = credentials.credentials if credentials else ''
        session = sessions.get(token)
        now = datetime.now(timezone.utc).timestamp()
        if not session or session['expires'] <= now:
            sessions.pop(token, None)
            raise HTTPException(401, '请先登录或重新登录')
        with connect(root) as db:
            user = db.execute('SELECT id, tenant_id, username, role FROM users WHERE id=? AND active=1',
                              (session['user_id'],)).fetchone()
        if not user:
            raise HTTPException(401, '账户已停用')
        return dict(user)

    class Login(BaseModel):
        username: str = Field(min_length=1, max_length=100)
        password: str = Field(min_length=1, max_length=200)

    @api.get('/api/v1/health')
    def health():
        return {'status': 'ok', 'mode': 'local-development', **build, 'dev_reload': dev_reload}

    @api.post('/api/v1/auth/login')
    def login(body: Login):
        with connect(root) as db:
            row = db.execute('SELECT * FROM users WHERE username=? AND active=1', (body.username,)).fetchone()
        if not row or not verify_password(body.password, row['password_hash']):
            raise HTTPException(401, '账户或密码错误')
        token = secrets.token_urlsafe(32)
        sessions[token] = {'user_id': row['id'], 'expires': datetime.now(timezone.utc).timestamp() + 3600}
        return {'token': token, 'expires_in': 3600}

    @api.post('/api/v1/auth/logout')
    def logout(user=Depends(member), credentials=Depends(bearer)):
        sessions.pop(credentials.credentials, None)
        return {'ok': True}

    @api.get('/api/v1/me')
    def me(user=Depends(member)):
        return user

    @api.post('/api/v1/imports/preview')
    async def preview(file: UploadFile = File(...), sheet: str | None = Query(None),
                      header_row: int | None = Query(None, ge=1, le=5000), fallback_day: date | None = None, user=Depends(member)):
        data = await file.read(MAX_BYTES + 1)
        await file.close()
        filename = (file.filename or '未命名').replace('\\', '/').split('/')[-1][:200]
        try:
            result = preview_file(filename, data, sheet, header_row, capture_rows=True)
            full_records = result.pop('_records')
        except PreviewError as exc:
            raise HTTPException(422, str(exc)) from exc
        # Include selection in preview identity: changing header or sheet must reparse.
        digest = hashlib.sha256(data + json.dumps([sheet, header_row]).encode()).hexdigest()
        with connect(root) as db:
            for template in db.execute('SELECT body FROM field_templates WHERE tenant_id=? ORDER BY created_at DESC', (user['tenant_id'],)):
                config = json.loads(template['body'])
                signature = lambda fields: [(f['column'], f['source_name']) for f in fields]
                if signature(config['source_fields']) == signature(result['fields']):
                    targets = {m['column']: m['target'] for m in config['mappings']}
                    for field in result['fields']:
                        # New recognized fields remain visible when a legacy template ignored them.
                        field['target'] = targets.get(field['column']) or field['target']
                    result['warnings'].append('已匹配企业确认的字段模板，请核对本次业务含义。')
                    break
            previous = db.execute('SELECT id FROM imports WHERE tenant_id=? AND uploader_id=? AND sha256=?',
                                  (user['tenant_id'], user['id'], digest)).fetchone()
            if previous and fallback_day and db.execute(
                    'SELECT 1 FROM daily_imports WHERE tenant=? AND batch=?',
                    (user['tenant_id'], previous['id'])).fetchone() and not db.execute(
                    'SELECT 1 FROM daily_imports WHERE tenant=? AND batch=? AND day=?',
                    (user['tenant_id'], previous['id'], fallback_day.isoformat())).fetchone():
                digest = hashlib.sha256((digest + fallback_day.isoformat()).encode()).hexdigest()
                previous = db.execute('SELECT id FROM imports WHERE tenant_id=? AND uploader_id=? AND sha256=?',
                                      (user['tenant_id'], user['id'], digest)).fetchone()
            if previous:
                stored = db.execute('SELECT preview FROM imports WHERE id=?', (previous['id'],)).fetchone()
                committed = db.execute('SELECT 1 FROM committed_batches WHERE batch_id=?', (previous['id'],)).fetchone()
                if not committed:
                    db.execute('UPDATE imports SET preview=? WHERE id=?', (json.dumps(result,ensure_ascii=False),previous['id']))
                    db.execute('INSERT INTO batch_payloads VALUES(?,?,?,?,?) ON CONFLICT(batch_id) DO UPDATE SET records=excluded.records',
                               (previous['id'],user['tenant_id'],data,json.dumps(full_records,ensure_ascii=False),hashlib.sha256(data).hexdigest()))
                    return {'id':previous['id'],'duplicate':True,'preview':result}
                # A parser upgrade can create a new review version without changing committed history.
                stored_targets = [f.get('target') for f in json.loads(stored['preview'])['fields']]
                if stored_targets == [f['target'] for f in result['fields']]:
                    return {'id':previous['id'],'duplicate':True,'preview':json.loads(stored['preview'])}
                digest = hashlib.sha256((digest + 'production-parser-v1').encode()).hexdigest()
                upgraded = db.execute('SELECT id FROM imports WHERE tenant_id=? AND uploader_id=? AND sha256=?',
                                      (user['tenant_id'],user['id'],digest)).fetchone()
                if upgraded:
                    return {'id':upgraded['id'],'duplicate':True,'preview':result}
            id_ = secrets.token_hex(16)
            now = datetime.now(timezone.utc).isoformat()
            # Keep the bounded preview separate from the private full-file payload.
            db.execute('INSERT INTO imports VALUES(?,?,?,?,?,?,?)',
                       (id_, user['tenant_id'], user['id'], filename, digest, json.dumps(result, ensure_ascii=False), now))
            db.execute('INSERT INTO audit_logs VALUES(?,?,?,?,?,?)',
                       (secrets.token_hex(16), user['tenant_id'], user['id'], 'import.preview', id_, now))
            db.execute('INSERT INTO batch_payloads VALUES(?,?,?,?,?)',
                       (id_, user['tenant_id'], data, json.dumps(full_records, ensure_ascii=False), hashlib.sha256(data).hexdigest()))
        return {'id': id_, 'duplicate': False, 'preview': result}

    @api.get('/api/v1/imports')
    def imports(user=Depends(member)):
        query = 'SELECT id,filename,created_at,uploader_id FROM imports WHERE tenant_id=?'
        params = [user['tenant_id']]
        if user['role'] != 'owner':
            query += ' AND uploader_id=?'
            params.append(user['id'])
        with connect(root) as db:
            return {'items': [dict(r) for r in db.execute(query + ' ORDER BY created_at DESC LIMIT 100', params)]}

    @api.get('/api/v1/imports/{id_}')
    def detail(id_: str, user=Depends(member)):
        with connect(root) as db:
            row = db.execute('SELECT * FROM imports WHERE id=? AND tenant_id=?', (id_, user['tenant_id'])).fetchone()
        if not row or (user['role'] != 'owner' and row['uploader_id'] != user['id']):
            raise HTTPException(404, '记录不存在')
        return {'id': row['id'], 'filename': row['filename'], 'preview': json.loads(row['preview'])}

    @api.get('/api/v1/dashboard')
    def dashboard(user=Depends(member)):
        if user['role'] != 'owner':
            raise HTTPException(403, '仅老板可查看完整大屏')
        return {'status': 'not_configured', 'metrics': [], 'message': '需先确认指标口径，当前没有经营数据'}

    from app.workflow import install_workflow
    from app.model_config import install_model_config
    install_model_config(api, root, member)
    install_workflow(api, root, member)
    from app.daily import install_daily
    install_daily(api, root, member)
    from app.team_reports import install_team_reports
    install_team_reports(api, root, member)
    from app.documents import install_documents
    install_documents(api, root, member)
    from app.wecom import install_wecom
    install_wecom(api, root, member, sessions)
    from app.reports import install_reports
    install_reports(api, root, member)
    from app.dashboard import install_dashboard
    install_dashboard(api, root, member)
    from app.industry import install_industry
    install_industry(api, root, member)
    from app.industry_store import install_industry_store
    install_industry_store(api, root, member)
    static = Path(__file__).parent / 'static'
    api.mount('/static', StaticFiles(directory=static), name='static')

    @api.get('/wecom/callback')
    @api.get('/')
    def index():
        return FileResponse(static / 'index.html')

    return api


app = create_app()
