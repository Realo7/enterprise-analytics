"""Daily submissions and immutable team releases, with linked spreadsheet submissions."""
import hashlib
import json
import secrets
import sqlite3
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal

from fastapi import Depends, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.database import connect
from app.security import hash_password

CST = timezone(timedelta(hours=8))
FIELDS = {
    'sales': {'calls':'通话次数','orders':'成交单数','amount':'成交金额（元）','paid':'回款金额（元）'},
    'line': {'output':'生产量','inputs':'投入量','loss':'损耗量'},
    'store': {'done':'已完成任务','pending':'未完成任务','stock':'期末库存'},
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS daily_teams(
 id TEXT PRIMARY KEY, tenant TEXT, name TEXT, kind TEXT, cutoff TEXT, weekdays TEXT, created TEXT,
 UNIQUE(tenant,name));
CREATE TABLE IF NOT EXISTS daily_members(
 tenant TEXT, uid TEXT, since TEXT, team TEXT, rank TEXT, PRIMARY KEY(tenant,uid,since));
CREATE TABLE IF NOT EXISTS daily_entries(
 tenant TEXT, team TEXT, day TEXT, uid TEXT, rev INTEGER, state TEXT, payload TEXT,
 note TEXT, stamp TEXT, actor TEXT, PRIMARY KEY(tenant,team,day,uid,rev));
CREATE TABLE IF NOT EXISTS daily_releases(
 tenant TEXT, team TEXT, day TEXT, rev INTEGER, fingerprint TEXT, payload TEXT, stamp TEXT, actor TEXT,
 PRIMARY KEY(tenant,team,day,rev));
CREATE TABLE IF NOT EXISTS daily_views(
 tenant TEXT, uid TEXT, day TEXT, fingerprint TEXT, stamp TEXT, PRIMARY KEY(tenant,uid,day));
"""

def now():
    return datetime.now(CST)

def require(ok, code=403, msg='无权操作该组'):
    if not ok:
        raise HTTPException(code, msg)

class Form(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True, allow_inf_nan=False)

class Team(Form):
    name: str = Field(min_length=1,max_length=40)
    kind: Literal['sales','line','store']
    cutoff: str = Field(default='18:00',pattern=r'^([01]\d|2[0-3]):[0-5]\d$')
    weekdays: list[int] = Field(default_factory=lambda:list(range(7)),min_length=1,max_length=7)

class Assignment(Form):
    team: str
    rank: Literal['employee','leader','off']
    since: date
    username: str = Field(min_length=1,max_length=60)
    password: SecretStr = SecretStr('')

class Action(Form):
    team: str
    day: date
    rev: int = Field(ge=0)

class Entry(Action):
    values: dict[str,Decimal]
    material: str = Field(default='',max_length=60)
    spec: str = Field(default='',max_length=40)
    unit: str = Field(default='',max_length=16)
    location: str = Field(default='',max_length=40)
    note: str = Field(default='',max_length=400)

class Return(Action):
    uid: str
    note: str = Field(min_length=1,max_length=400)

class Release(Action):
    fingerprint: str

class Seen(Form):
    day: date
    fingerprint: str

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()

def roster(db,tenant,day):
    return [dict(r) for r in db.execute("""SELECT m.*,u.username FROM daily_members m
        JOIN users u ON u.id=m.uid AND u.tenant_id=m.tenant
        WHERE m.tenant=? AND m.since=(SELECT MAX(n.since) FROM daily_members n
        WHERE n.tenant=m.tenant AND n.uid=m.uid AND n.since<=?) ORDER BY u.username""",(tenant,day))]

def scope(db,user,day):
    tenant=user['tenant_id']
    people=roster(db,tenant,day)
    teams=[dict(r) for r in db.execute('SELECT * FROM daily_teams WHERE tenant=? AND created<=? ORDER BY name',(tenant,day))]
    if user['role']=='owner':
        return teams,people,'owner'
    mine=next((p for p in people if p['uid']==user['id']),None)
    if not mine or mine['rank']=='off':
        return [],[],'employee'
    if mine['rank']=='leader':
        require(any(p['uid']==user['id'] and p['team']==mine['team'] and p['rank']=='leader'
                    for p in roster(db,tenant,now().date().isoformat())))
    return [t for t in teams if t['id']==mine['team']],people,mine['rank']

def summarize(kind,rows):
    buckets={}
    for row in rows:
        if row['state']!='sent':
            continue
        data=row['data']
        key=tuple(data[k] for k in ('material','spec','unit'))
        totals=buckets.setdefault(key,dict.fromkeys(FIELDS[kind],Decimal(0)))
        for k,v in data['values'].items():
            totals[k]+=Decimal(v)
    result=[]
    for key,totals in buckets.items():
        values={k:format(v,'f') for k,v in totals.items()}
        if kind=='line':
            values['rate']=format(totals['loss']*100/totals['inputs'],'.2f') if totals['inputs'] else None
        result.append({'label':' / '.join(filter(None,key)), 'values':values})
    return result

def aggregate_modes(result):
    for mode in ('live', 'official'):
        result[mode] = {
            kind: summarize(kind, [
                row for group in result['groups'] if group['kind'] == kind
                for row in (group['rows'] if mode == 'live' else (group['release'] or {}).get('rows', []))
            ]) for kind in FIELDS
        }


def dashboard_scope(result, team, person):
    result['seen_fingerprint'] = result['fingerprint']
    groups = result['groups']
    result['teams'] = [{'id': g['id'], 'name': g['name']} for g in groups]
    selected = [g for g in groups if not team or g['id'] == team]
    result['members'] = [
        {'id': r['uid'], 'name': r['name'], 'team': g['name']}
        for g in selected for r in g['rows']
    ]
    if person:
        selected = [g for g in selected if any(r['uid'] == person for r in g['rows'])]
        for group in selected:
            for source in (group, group['release']):
                if source:
                    source['rows'] = [r for r in source['rows'] if r['uid'] == person]
                    source['totals'] = summarize(group['kind'], source['rows'])
    result['groups'] = selected
    if team or person:
        aggregate_modes(result)
    result.pop('accounts')
    result.pop('people')
    result['fingerprint'] = digest([team, person, groups, result['teams']])
    return result


def board(db,user,day):
    tenant=user['tenant_id']
    teams,people,rank=scope(db,user,day)
    groups=[]
    for team in teams:
        tid=team['id']
        args=(tenant,tid,day)
        rows=[]
        work=date.fromisoformat(day).weekday() in json.loads(team['weekdays'])
        for p in people:
            if p['team']!=tid or p['rank']!='employee' or (rank=='employee' and p['uid']!=user['id']):
                continue
            item={'uid':p['uid'],'name':p['username'],'rev':0,'state':'missing' if work else 'rest'}
            params=(*args,p['uid'])
            entry=db.execute('SELECT * FROM daily_entries WHERE tenant=? AND team=? AND day=? AND uid=? ORDER BY rev DESC LIMIT 1',params).fetchone()
            if entry:
                item.update(rev=entry['rev'],state=entry['state'],data=json.loads(entry['payload']),
                            reason=entry['note'],stamp=entry['stamp'],late=entry['stamp'][:16]>day+'T'+team['cutoff'])
            elif work:
                prev=db.execute("""SELECT day,payload FROM daily_entries e WHERE tenant=? AND team=? AND day<? AND uid=?
                    AND state='sent' AND rev=(SELECT MAX(rev) FROM daily_entries n WHERE n.tenant=e.tenant AND n.team=e.team
                    AND n.uid=e.uid AND n.day=e.day) ORDER BY day DESC LIMIT 1""",params).fetchone()
                if prev:
                    item['previous']={'day':prev['day'],'data':json.loads(prev['payload'])}
            rows.append(item)
        team.update(rows=rows,work=work,leaders=[p['username'] for p in people if p['team']==tid and p['rank']=='leader'])
        if rank!='employee':
            team.update(fingerprint=digest(rows),totals=summarize(team['kind'],rows),release=None)
            rel=db.execute('SELECT * FROM daily_releases WHERE tenant=? AND team=? AND day=? ORDER BY rev DESC LIMIT 1',args).fetchone()
            if rel:
                team['release']={'rev':rel['rev'],'stamp':rel['stamp'],'rows':json.loads(rel['payload']),
                                 'changed':rel['fingerprint']!=team['fingerprint']}
                team['release']['totals']=summarize(team['kind'],team['release']['rows'])
        groups.append(team)
    result={'day':day,'today':now().date().isoformat(),'rank':rank,'groups':groups,'fields':FIELDS}
    if rank=='owner':
        result['people']=people
        result['accounts']=[r[0] for r in db.execute("SELECT username FROM users WHERE tenant_id=? AND role='employee' AND active=1",(tenant,))]
        aggregate_modes(result)
        result['fingerprint']=digest(groups)
    return result

def validate_entry(db,body,user,g):
    kind=g['kind']
    require(body.values.keys()==FIELDS[kind].keys(),422,'请填写全部业务指标')
    for k,v in body.values.items():
        scale=0 if k in ('calls','orders','done','pending') else 2 if k in ('amount','paid') else 4
        require(v.is_finite() and 0<=v<=10**12 and v.as_tuple().exponent>=-scale,422,'数量或金额格式不正确')
    if kind!='sales':
        require(body.material and body.spec and body.unit,422,'请填写物料、规格和单位')
    else:
        body.material=body.spec=body.unit=body.location=''
    if kind=='line':
        require(body.values['loss']<=body.values['inputs'],422,'损耗不能超过投入量')
    if kind=='store':
        require(body.location,422,'请填写库位')
        key=(body.location,body.material,body.spec,body.unit)
        others=db.execute("""SELECT payload FROM daily_entries e WHERE tenant=? AND day=? AND uid<>? AND state='sent'
            AND rev=(SELECT MAX(rev) FROM daily_entries n WHERE n.tenant=e.tenant AND n.team=e.team AND n.day=e.day AND n.uid=e.uid)""",
            (user['tenant_id'],body.day.isoformat(),user['id']))
        for other in others:
            data=json.loads(other[0])
            require('stock' not in data['values'] or tuple(data[x] for x in ('location','material','spec','unit'))!=key,
                    409,'该库位和物料规格已有人填报，请由原填报人更正')
    data=body.model_dump(mode='json',exclude={'team','day','rev'})
    return data

def install_daily(api,root,member):
    with connect(root) as db:
        db.executescript(SCHEMA)

    @api.get('/api/v1/daily')
    def read(day: date | None=None,user=Depends(member)):
        with connect(root) as db:
            db.execute('BEGIN')
            return board(db,user,(day or now().date()).isoformat())

    @api.get('/api/v1/daily/dashboard')
    def daily_dashboard(day: date | None = None, team: str = '', person: str = '', user=Depends(member)):
        require(user['role'] == 'owner')
        with connect(root) as db:
            db.execute('BEGIN')
            from app.dashboard import read_layout
            result = dashboard_scope(board(db, user, (day or now().date()).isoformat()), team, person)
            result['layouts'] = {k: read_layout(db, user['tenant_id'], 'default', 'daily_' + k) for k in FIELDS}
            result['fingerprint'] = digest([result['fingerprint'], result['layouts']])
            return result

    @api.post('/api/v1/daily/teams')
    def create_team(body:Team,user=Depends(member)):
        require(user['role']=='owner')
        require(set(body.weekdays)<=set(range(7)),422,'工作日无效')
        tid=secrets.token_hex(12)
        with connect(root) as db:
            try:
                db.execute('INSERT INTO daily_teams VALUES(?,?,?,?,?,?,?)',(tid,user['tenant_id'],body.name,body.kind,
                           body.cutoff,json.dumps(body.weekdays),now().date().isoformat()))
            except sqlite3.IntegrityError:
                raise HTTPException(409,'组名已存在') from None
        return {'id':tid}

    @api.post('/api/v1/daily/members')
    def assign(body:Assignment,user=Depends(member)):
        require(user['role']=='owner')
        tenant=user['tenant_id']
        since=body.since.isoformat()
        require(body.since>=now().date(),422,'生效日期不能早于今天')
        with connect(root) as db:
            db.execute('BEGIN IMMEDIATE')
            require(db.execute('SELECT 1 FROM daily_teams WHERE tenant=? AND id=?',(tenant,body.team)).fetchone())
            account=db.execute('SELECT * FROM users WHERE username=?',(body.username,)).fetchone()
            if not account:
                require(body.rank!='off' and 8<=len(body.password)<=128,422,'新账号请设置 8 至 128 位密码')
                uid=secrets.token_hex(16)
                db.execute("INSERT INTO users VALUES(?,?,?,?,'employee',1)",(uid,tenant,body.username,hash_password(body.password.get_secret_value())))
            else:
                require(account['tenant_id']==tenant and account['role']=='employee' and account['active'],409,'账号不可用')
                require(not body.password,409,'已有账号请留空密码，避免误改')
                uid=account['id']
            require(not db.execute('SELECT 1 FROM daily_entries WHERE tenant=? AND uid=? AND day>=?',(tenant,uid,since)).fetchone(),
                    409,'当日已有日报，请选择次日生效')
            db.execute('INSERT OR REPLACE INTO daily_members VALUES(?,?,?,?,?)',(tenant,uid,since,body.team,body.rank))
        return {'ok':True}

    def target(db,body,user,allowed):
        db.execute('BEGIN IMMEDIATE')
        require(body.day<=now().date(),422,'不能提交未来日期')
        result=board(db,user,body.day.isoformat())
        group=next((g for g in result['groups'] if g['id']==body.team),None)
        require(group and result['rank'] in allowed)
        return group

    def write(db,body,user,person,state,payload,note):
        require(person['rev']==body.rev,409,'日报已变化，请刷新后重试')
        db.execute('INSERT INTO daily_entries VALUES(?,?,?,?,?,?,?,?,?,?)',(user['tenant_id'],body.team,
                   body.day.isoformat(),person['uid'],body.rev+1,state,json.dumps(payload),note,now().isoformat(),user['id']))
        return {'rev':body.rev+1}

    @api.post('/api/v1/daily/submit')
    def submit(body:Entry,user=Depends(member)):
        with connect(root) as db:
            g=target(db,body,user,('employee',))
            require(g['work'] and g['rows'],422,'当天不在应交名单内')
            data=validate_entry(db,body,user,g)
            return write(db,body,user,g['rows'][0],'sent',data,'')

    @api.post('/api/v1/daily/preview')
    async def preview(file:UploadFile,team:str,day:date,user=Depends(member)):
        from app.imports import MAX_BYTES, PreviewError, preview_file
        with connect(root) as db:
            groups,_,rank=scope(db,user,day.isoformat())
            require(rank=='employee' and groups and groups[0]['id']==team)
            kind=groups[0]['kind']
        raw=await file.read(MAX_BYTES+1)
        require(len(raw)<=MAX_BYTES,422,'日报文件不能超过 5 MB')
        try:
            result=preview_file(file.filename or '',raw,header_row=1,capture_rows=True)
        except PreviewError as exc:
            raise HTTPException(422,str(exc)) from None
        require(result['row_count']==1,422,'请上传一行表头和一行个人当日汇总数据')
        names={**FIELDS[kind],'note':'备注'}
        if kind!='sales':
            names.update(material='物料名称',spec='规格',unit='计量单位')
        if kind=='store':
            names['location']='库位'
        labels=[f['source_name'] for f in result['fields']]
        require(len(set(labels))==len(labels) and set(labels)<=set(names.values()) and
                set(names.values())-{'备注'}<=set(labels),422,'请按日报模板填写表头，每列只能出现一次')
        values=result['_records'][0]['values']
        return {k:str(values[labels.index(v)]).strip() if v in labels and labels.index(v)<len(values) else ''
                for k,v in names.items()}

    @api.post('/api/v1/daily/return')
    def send_back(body:Return,user=Depends(member)):
        with connect(root) as db:
            g=target(db,body,user,('leader','owner'))
            p=next((r for r in g['rows'] if r['uid']==body.uid),None)
            require(p and p['state']=='sent',409,'没有可退回的日报')
            return write(db,body,user,p,'returned',p['data'],body.note)

    @api.post('/api/v1/daily/release')
    def release(body:Release,user=Depends(member)):
        with connect(root) as db:
            g=target(db,body,user,('leader','owner'))
            require(g['fingerprint']==body.fingerprint,409,'组内数据已变化，请重新核对')
            require(g['totals'],422,'暂无有效日报')
            old=g['release']
            if g['kind']=='store':
                def positions(rows):
                    return {tuple(r['data'][k] for k in ('location','material','spec','unit'))
                            for r in rows if r['state']=='sent'}
                keys=positions(g['rows'])
                releases=db.execute("""SELECT payload FROM daily_releases a WHERE tenant=? AND day=? AND team<>?
                    AND rev=(SELECT MAX(rev) FROM daily_releases b WHERE b.tenant=a.tenant AND b.day=a.day AND b.team=a.team)""",
                    (user['tenant_id'],body.day.isoformat(),body.team))
                for previous in releases:
                    require(not keys.intersection(positions(json.loads(previous[0]))),409,'该库位库存已在另一组正式发布，请先核对原组报')
            if old and not old['changed']:
                return {'rev':old['rev'],'duplicate':True}
            require(body.rev==(old['rev'] if old else 0),409,'已有新版组报，请刷新')
            db.execute('INSERT INTO daily_releases VALUES(?,?,?,?,?,?,?,?)',(user['tenant_id'],body.team,body.day.isoformat(),
                body.rev+1,body.fingerprint,json.dumps(g['rows']),now().isoformat(),user['id']))
        return {'rev':body.rev+1,'duplicate':False}

    @api.post('/api/v1/daily/seen')
    def seen(body:Seen,user=Depends(member)):
        require(user['role']=='owner' and body.day==now().date())
        with connect(root) as db:
            db.execute('BEGIN IMMEDIATE')
            require(board(db,user,body.day.isoformat())['fingerprint']==body.fingerprint,409,'数据有更新')
            db.execute('INSERT OR REPLACE INTO daily_views VALUES(?,?,?,?,?)',(user['tenant_id'],user['id'],body.day.isoformat(),body.fingerprint,now().isoformat()))
        return {'ok':True}
