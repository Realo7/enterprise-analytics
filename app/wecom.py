"""Opt-in reminders for internal WeCom apps. No credentials in browser settings."""
import calendar
import hashlib
import json
import os
import re
import secrets
import time
from datetime import timedelta
from typing import Literal
from urllib.parse import urlencode

import httpx
from fastapi import Cookie, Depends, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field, SecretStr

from app.daily import now
from app.database import connect
from app.security import verify_password
from app.team_reports import create_snapshot

SCHEMA = """
CREATE TABLE IF NOT EXISTS wecom_settings(
 tenant TEXT, uid TEXT, mode TEXT, at TEXT, valid_until REAL, binding TEXT,
 PRIMARY KEY(tenant,uid));
CREATE TABLE IF NOT EXISTS wecom_jobs(
 tenant TEXT, uid TEXT, day TEXT, status TEXT, attempts INTEGER, updated REAL,
 summary TEXT, PRIMARY KEY(tenant,uid,day));
CREATE TABLE IF NOT EXISTS wecom_states(
 state TEXT PRIMARY KEY, tenant TEXT, nonce TEXT, expires REAL);
"""


class Settings(BaseModel):
    mode: Literal['off','preview','live']
    at: str = Field(pattern=r'^([01]\d|2[0-3]):[0-5]\d$')
    days: Literal[30,60] = 30
    password: SecretStr = SecretStr('')


class Callback(BaseModel):
    state: str = Field(pattern=r'^[a-f0-9]{48}$')
    code: str = Field(min_length=1,max_length=512)


def configuration(tenant):
    try:
        cfg = json.loads(os.environ.get('ANALYTICS_WECOM_JSON','{}'))[tenant]
        if (not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',tenant)
            or not re.fullmatch(r'https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?', cfg['origin'])
            or not re.fullmatch(r'[A-Za-z0-9_-]+',cfg['corp'])
            or not cfg['secret'] or int(cfg['agent'])<=0 or not cfg['owners']):
            return None
        users = list(cfg['owners'].values())
        if len(set(users))!=len(users) or any(not re.fullmatch(r'[A-Za-z0-9_.@-]{1,64}',u)
                                              or u.lower()=='@all' for u in users):
            return None
        return cfg
    except (KeyError,TypeError,ValueError,AttributeError):
        return None


def binding(cfg, uid):
    if not cfg or uid not in cfg['owners']:
        return None
    return hashlib.sha256(json.dumps([cfg['corp'],cfg['agent'],cfg['origin'],cfg['owners'][uid]]).encode()).hexdigest()


def enabled():
    return os.getenv('ANALYTICS_WECOM_SEND')=='1'


def provider(cfg, *, code=None, recipient=None, content=None):
    # A rejected request can retry. An ambiguous POST outcome needs manual verification.
    with httpx.Client(base_url='https://qyapi.weixin.qq.com/cgi-bin/', timeout=6,
                      trust_env=False,follow_redirects=False) as client:
        response=client.get('gettoken',params=dict(corpid=cfg['corp'],corpsecret=cfg['secret']))
        response.raise_for_status()
        token=response.json()['access_token']
        params=dict(access_token=token)
        if code is not None:
            response=client.get('auth/getuserinfo',params=dict(**params,code=code))
            response.raise_for_status()
            result=response.json()
            return result.get('UserId') if result.get('errcode')==0 else None
        payload=dict(touser=recipient,msgtype='text',agentid=int(cfg['agent']),
                     text=dict(content=content),enable_duplicate_check=1,duplicate_check_interval=1800)
        try:
            result=client.post('message/send',params=params,json=payload).raise_for_status().json()
            if result.get('errcode')==0:
                return 'rejected' if result.get('invaliduser') or result.get('unlicenseduser') else 'sent'
            return 'retry' if result.get('errcode') in (-1,40014,42001,45009) else 'rejected'
        except (httpx.HTTPError,ValueError,AttributeError):
            return 'unknown'


def bundle(db, tenant, day):
    kinds=[('daily','日报')]
    if day.weekday()==6:
        kinds.append(('weekly','周报'))
    if day.day==calendar.monthrange(day.year,day.month)[1]:
        kinds.append(('monthly','月报'))
    lines=[]
    for kind, label in kinds:
        try:
            report=create_snapshot(db,tenant,kind,day)
        except HTTPException as exc:
            if exc.status_code!=422:
                raise
            continue
        period=report['current']
        lines.append(f"{label} · 正式覆盖 {period['submitted']}/{period['expected']} 人次")
    return day.isoformat()+' 经营简报\n'+'\n'.join(lines) if lines else ''


def reserve(root, tenant, uid, moment):
    day=moment.date()
    key=(tenant,uid,day.isoformat())
    stamp=moment.timestamp()
    with connect(root) as db:
        db.execute('BEGIN IMMEDIATE')
        setting=db.execute("""SELECT w.* FROM wecom_settings w JOIN users u
            ON u.tenant_id=w.tenant AND u.id=w.uid WHERE w.tenant=? AND w.uid=?
            AND u.role='owner' AND u.active=1""",key[:2]).fetchone()
        if not setting or setting['mode']=='off' or moment.strftime('%H:%M')<setting['at']:
            return
        job=db.execute('SELECT * FROM wecom_jobs WHERE tenant=? AND uid=? AND day=?',key).fetchone()
        if job and (job['status']!='retry' or job['attempts']>=3 or stamp-job['updated']<120):
            return
        summary=bundle(db,tenant,day)
        cfg=configuration(tenant)
        seen=db.execute('SELECT 1 FROM daily_views WHERE tenant=? AND uid=? AND day=?',key).fetchone()
        if seen:
            status='seen'
        elif not summary:
            return
        elif setting['mode']=='preview':
            status='preview'
        elif not enabled() or not cfg or not binding(cfg,uid) or setting['binding']!=binding(cfg,uid):
            status='unconfigured'
        elif setting['valid_until']<=stamp:
            status='expired'
        else:
            status='sending'
        attempts=(job['attempts'] if job else 0)+int(status=='sending')
        db.execute('INSERT OR REPLACE INTO wecom_jobs VALUES(?,?,?,?,?,?,?)',
                   (*key,status,attempts,stamp,summary))
    if status=='sending':
        return key,cfg,summary+'\n查看报表 '+cfg['origin']+'/wecom/open/'+tenant,attempts


def run_reminders(root, moment=None):
    moment=moment or now()
    with connect(root) as db:
        db.execute("UPDATE wecom_jobs SET status='unknown' WHERE status='sending' AND updated<?",
                   (moment.timestamp()-600,))
        tasks=db.execute("SELECT tenant,uid FROM wecom_settings WHERE mode!='off' AND at<=?",
                         (moment.strftime('%H:%M'),)).fetchall()
    for tenant,uid in tasks:
        claim=reserve(root,tenant,uid,moment)
        if not claim:
            continue
        key,cfg,text,attempts=claim
        try:
            status=provider(cfg,recipient=cfg['owners'][uid],content=text)
        except (httpx.HTTPError,KeyError,TypeError,ValueError):
            status='retry'
        if status=='retry' and attempts>=3:
            status='failed'
        with connect(root) as db:
            db.execute("""UPDATE wecom_jobs SET status=? WHERE tenant=? AND uid=? AND day=?
                          AND status='sending'""",(status,*key))


def install_wecom(api,root,member,sessions):
    with connect(root) as db:
        db.executescript(SCHEMA)

    def owner(user=Depends(member)):
        if user['role']!='owner':
            raise HTTPException(403,'仅老板可管理本人的企业微信提醒')
        return user['tenant_id'],user['id']

    @api.get('/api/v1/wecom')
    def settings(account=Depends(owner)):
        cfg=configuration(account[0])
        with connect(root) as db:
            row=db.execute('SELECT * FROM wecom_settings WHERE tenant=? AND uid=?',account).fetchone()
            jobs=db.execute("""SELECT day,status,attempts,summary FROM wecom_jobs WHERE tenant=? AND uid=?
                               ORDER BY day DESC LIMIT 10""",account).fetchall()
        return dict(mode=row['mode'] if row else 'off',at=row['at'] if row else '18:30',
                    configured=bool(binding(cfg,account[1])),send_enabled=enabled(),
                    valid_until=row['valid_until'] if row else 0,jobs=[dict(j) for j in jobs])

    @api.put('/api/v1/wecom')
    def save(body:Settings,account=Depends(owner)):
        identity=binding(configuration(account[0]),account[1])
        expires=0
        with connect(root) as db:
            if body.mode=='live':
                if not identity or not enabled():
                    raise HTTPException(409,'未配置应用、本人绑定或服务端发送开关')
                row=db.execute("SELECT password_hash FROM users WHERE tenant_id=? AND id=? AND active=1 AND role='owner'",
                               account).fetchone()
                if not row or not verify_password(body.password.get_secret_value(),row[0]):
                    raise HTTPException(403,'请使用当前老板账号密码复验')
                expires=(now()+timedelta(days=body.days)).timestamp()
            db.execute('INSERT OR REPLACE INTO wecom_settings VALUES(?,?,?,?,?,?)',
                       (*account,body.mode,body.at,expires,identity))
        return settings(account)

    @api.get('/wecom/open/{tenant}')
    def oauth(tenant:str):
        cfg=configuration(tenant)
        if not cfg:
            raise HTTPException(404,'企业微信尚未配置')
        state,nonce=secrets.token_hex(24),secrets.token_urlsafe(32)
        with connect(root) as db:
            db.execute('DELETE FROM wecom_states WHERE expires<=?',(time.time(),))
            db.execute('INSERT INTO wecom_states VALUES(?,?,?,?)',
                       (state,tenant,hashlib.sha256(nonce.encode()).hexdigest(),time.time()+300))
        params=dict(appid=cfg['corp'],redirect_uri=cfg['origin']+'/wecom/callback',
                    response_type='code',scope='snsapi_base',state=state)
        response=RedirectResponse('https://open.weixin.qq.com/connect/oauth2/authorize?'+urlencode(params)+'#wechat_redirect')
        response.set_cookie('__Host-wecom',nonce,max_age=300,secure=True,httponly=True,samesite='lax')
        return response

    @api.post('/api/v1/wecom/exchange')
    def exchange(body:Callback,nonce:str=Cookie(default='',alias='__Host-wecom')):
        with connect(root) as db:
            db.execute('BEGIN IMMEDIATE')
            record=db.execute('SELECT * FROM wecom_states WHERE state=? AND expires>?',
                              (body.state,time.time())).fetchone()
            if not record or not secrets.compare_digest(record['nonce'],hashlib.sha256(nonce.encode()).hexdigest()):
                raise HTTPException(403,'身份确认请求无效或已过期')
            db.execute('DELETE FROM wecom_states WHERE state=?',(body.state,))
        tenant=record['tenant']
        cfg=configuration(tenant)
        if not cfg or not enabled():
            raise HTTPException(403,'企业应用未配置')
        try:
            external=provider(cfg,code=body.code)
        except (httpx.HTTPError,ValueError,KeyError,TypeError,AttributeError):
            raise HTTPException(503,'企业微信身份服务不可用') from None
        uid=next((k for k,v in cfg['owners'].items() if v==external),None)
        with connect(root) as db:
            account=db.execute("""SELECT w.* FROM wecom_settings w JOIN users u
                ON w.tenant=u.tenant_id AND w.uid=u.id WHERE w.tenant=? AND w.uid=?
                AND u.active=1 AND u.role='owner' AND w.mode='live' AND w.valid_until>?""",
                (tenant,uid,time.time())).fetchone()
        if not account or account['binding']!=binding(cfg,uid):
            raise HTTPException(403,'请用本人账号登录并重新验证企业微信绑定')
        token=secrets.token_urlsafe(32)
        ttl=min(3600,int(account['valid_until']-time.time()))
        sessions[token]={'user_id':uid,'expires':time.time()+ttl}
        return dict(token=token,expires_in=ttl)
