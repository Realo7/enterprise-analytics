"""Immutable tenant reports derived exclusively from official team releases."""
import calendar
import json
import secrets
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel

from app.daily import FIELDS, digest, now, roster, summarize
from app.database import connect

SCHEMA = """
CREATE TABLE IF NOT EXISTS team_reports(
 id TEXT PRIMARY KEY, tenant TEXT NOT NULL, kind TEXT NOT NULL, day TEXT NOT NULL,
 rev INTEGER NOT NULL, stamp TEXT NOT NULL, fingerprint TEXT NOT NULL, body TEXT NOT NULL,
 UNIQUE(tenant,kind,day,rev));
CREATE INDEX IF NOT EXISTS team_history ON team_reports(tenant, stamp DESC);
CREATE INDEX IF NOT EXISTS release_days ON daily_releases(tenant, day, team, rev);
"""


class Request(BaseModel):
    kind: Literal['daily','weekly','monthly']
    day: date


def periods(kind, day):
    """Compare the elapsed portion of calendar periods, including the selected date."""
    one = timedelta(days=1)
    last_year = day.replace(year=day.year-1, day=min(day.day, calendar.monthrange(day.year-1,day.month)[1]))
    if kind == 'weekly':
        first = day - timedelta(days=day.weekday())
        return [(first, day), (first-7*one,day-7*one), (first-364*one,day-364*one)]
    if kind == 'monthly':
        first = day.replace(day=1)
        previous = first-one
        full = day.day == calendar.monthrange(day.year,day.month)[1]
        def span(anchor):
            last = calendar.monthrange(anchor.year, anchor.month)[1]
            return anchor.replace(day=1), anchor.replace(day=last if full else min(day.day,last))
        return [(first,day), span(previous), span(last_year)]
    return [(day,day),(day-one,day-one),(last_year,last_year)]


def totals(kind, entries, end):
    if kind == 'sales':
        return summarize(kind,[row for _,row in entries])
    if kind == 'line':
        grouped = {}
        for _,row in entries:
            key = tuple(row['data'][k] for k in ('material','spec','unit'))
            grouped.setdefault(key,[]).append(row)
        return [dict(**summarize(kind,rows)[0],dimensions=list(key)) for key,rows in grouped.items()]
    # Only closing-day stock is a balance. An earlier snapshot is never silently carried forward.
    buckets = {}
    for day, row in entries:
        data = row['data']
        key = tuple(data[k] for k in ('material','spec','unit'))
        values = buckets.setdefault(key,dict(done=Decimal(0),pending=Decimal(0),stock=None))
        for field in ('done','pending'):
            values[field] += Decimal(data['values'][field])
        if day == end:
            values['stock'] = (values['stock'] or Decimal(0)) + Decimal(data['values']['stock'])
    return [dict(label=' / '.join(key), dimensions=list(key), values={k:format(v,'f') if v is not None else None
                                               for k,v in values.items()}) for key,values in buckets.items()]


def aggregate(db, tenant, first, last):
    teams = db.execute('SELECT * FROM daily_teams WHERE tenant=? AND created<=? ORDER BY name,id',
                       (tenant,last.isoformat())).fetchall()
    releases = db.execute("""SELECT team,day,rev,payload FROM daily_releases r
        WHERE tenant=? AND day BETWEEN ? AND ? AND rev=(SELECT MAX(n.rev) FROM daily_releases n
        WHERE n.tenant=r.tenant AND n.team=r.team AND n.day=r.day)""",
        (tenant,first.isoformat(),last.isoformat()))
    releases = {(r['team'],r['day']): r for r in releases}
    groups = []
    all_entries = {k:[] for k in FIELDS}
    days = [first+timedelta(days=i) for i in range((last-first).days+1)]
    members = {}
    for day in days:
        for person in roster(db, tenant, day.isoformat()):
            if person['rank']=='employee':
                members.setdefault((person['team'],day),set()).add(person['uid'])
    for team in teams:
        tid, kind = team['id'], team['kind']
        weekdays = json.loads(team['weekdays'])
        sources, missing, entries = [], [], []
        expected = submitted = 0
        for day in days:
            key = day.isoformat()
            if key < team['created']:
                continue
            release = releases.get((tid,key))
            required = members.get((tid,day),set()) if day.weekday() in weekdays else set()
            rows = json.loads(release['payload']) if release else []
            sent = [r for r in rows if r['state']=='sent']
            absent = required.difference(r['uid'] for r in sent)
            expected += len(required)
            submitted += len(required)-len(absent)
            if absent:
                missing.append(dict(day=key, count=len(absent), released=bool(release)))
            if release:
                sources.append(dict(day=key, rev=release['rev'], count=len(sent)))
                entries.extend((day, r) for r in sent)
        if not sources and not expected:
            continue
        all_entries[kind].extend(entries)
        groups.append(dict(id=tid,name=team['name'],kind=kind,expected=expected,submitted=submitted,
                           sources=sources,missing=missing,totals=totals(kind,entries,last)))
    return dict(start=first.isoformat(),end=last.isoformat(),groups=groups,
                expected=sum(g['expected'] for g in groups),submitted=sum(g['submitted'] for g in groups),
                totals={k:totals(k,v,last) for k,v in all_entries.items()})


def compare(current, previous, yearly):
    results = []
    def values(period,kind):
        return {tuple(b.get('dimensions', [])): b['values'] for b in period['totals'][kind]}
    for kind in FIELDS:
        prior, year = values(previous,kind), values(yearly,kind)
        for dims, metrics in values(current,kind).items():
            label = ' / '.join(dims)
            for field, value in metrics.items():
                result = dict(kind=kind,label=label,field=field,value=value)
                for name, data in [('previous',prior),('year',year)]:
                    base = data.get(dims,{}).get(field)
                    result[name] = base
                    result[name+'_pct'] = None
                    if value is not None and base is not None and Decimal(base):
                        result[name+'_pct'] = format((Decimal(value)-Decimal(base))*100/abs(Decimal(base)),'.2f')
                results.append(result)
    return results


def create_snapshot(db, tenant, kind, day):
    if day.year<1901 or day>now().date():
        raise HTTPException(422,'请选择有效的历史日期或今天')
    current, previous, yearly = [aggregate(db,tenant,a,b) for a,b in periods(kind,day)]
    if not current['groups']:
        raise HTTPException(422,'该期间无应报人员或正式组报')
    data = dict(current=current,previous=previous,yearly=yearly,
                comparison=compare(current,previous,yearly),version='team-1')
    checksum = digest(data)
    old = db.execute("""SELECT * FROM team_reports WHERE tenant=? AND kind=? AND day=?
                        ORDER BY rev DESC LIMIT 1""",(tenant,kind,day.isoformat())).fetchone()
    if old and old['fingerprint']==checksum:
        return unpack(old)
    id_ = secrets.token_hex(16)
    rev = old['rev']+1 if old else 1
    db.execute('INSERT INTO team_reports VALUES(?,?,?,?,?,?,?,?)',
               (id_,tenant,kind,day.isoformat(),rev,now().isoformat(),checksum,json.dumps(data,ensure_ascii=False)))
    return unpack(db.execute('SELECT * FROM team_reports WHERE tenant=? AND id=?',(tenant,id_)).fetchone())


def unpack(row):
    return dict(id=row['id'],kind=row['kind'],day=row['day'],rev=row['rev'],stamp=row['stamp'],
                fields=FIELDS,**json.loads(row['body']))


def install_team_reports(api,root,member):
    with connect(root) as db:
        db.executescript(SCHEMA)

    def owner(user=Depends(member)):
        if user['role']!='owner':
            raise HTTPException(403,'仅老板可查看团队报表')
        return user['tenant_id']

    @api.post('/api/v1/team-reports')
    def generate(body: Request,tenant=Depends(owner)):
        with connect(root) as db:
            db.execute('BEGIN IMMEDIATE')
            return create_snapshot(db,tenant,body.kind,body.day)

    @api.get('/api/v1/team-reports')
    def history(offset: int=Query(0,ge=0),tenant=Depends(owner)):
        with connect(root) as db:
            rows=db.execute("""SELECT id,kind,day,rev,stamp FROM team_reports WHERE tenant=?
                               ORDER BY stamp DESC,rowid DESC LIMIT 21 OFFSET ?""",(tenant,offset)).fetchall()
            return dict(items=[dict(r) for r in rows[:20]],more=len(rows)>20)

    @api.get('/api/v1/team-reports/{id_}')
    def load(id_:str,tenant=Depends(owner)):
        with connect(root) as db:
            row=db.execute('SELECT * FROM team_reports WHERE tenant=? AND id=?',(tenant,id_)).fetchone()
            if not row:
                raise HTTPException(404,'报表不存在')
            return unpack(row)


    @api.get('/api/v1/team-reports/{id_}/analysis')
    def explain(id_:str,tenant=Depends(owner)):
        from app.attribution import analyze
        return analyze(root,tenant,load(id_,tenant))

    @api.post('/api/v1/team-reports/{id_}/analysis')
    def prioritize(id_:str,consent_aggregates: bool=False,tenant=Depends(owner)):
        from app.attribution import prioritize_actions
        if not consent_aggregates:
            raise HTTPException(422,'请确认发送去标识的汇总指标')
        return prioritize_actions(root,tenant,explain(id_,tenant))
