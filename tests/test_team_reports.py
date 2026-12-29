import json
from datetime import date, timedelta

from app.database import connect
from app.team_reports import periods, totals
from test_app import client, auth


def row(**values):
    return dict(uid='employee', state='sent', data=dict(material='',spec='',unit='',values=values))


def test_team_reports(client,tmp_path):
    root='/api/v1/team-reports'
    owner, staff, other = (auth(client,u) for u in ('owner','employee','other'))
    with connect(tmp_path) as db:
        db.execute("INSERT INTO daily_teams VALUES('s','a','Sales','sales','18:00','[0,1,2,3,4,5,6]','2024-01-01')")
        db.execute("INSERT INTO daily_members VALUES('a','employee','2024-01-01','s','employee')")

    def release(day, value, rev=1):
        with connect(tmp_path) as db:
            payload = [row(calls='3',orders='1',amount='100',paid=value)]
            db.execute("INSERT INTO daily_releases VALUES('a','s',?,?,'hash',?,'stamp','owner')",
                       (day,rev,json.dumps(payload)))

    def generate(kind='weekly', headers=owner,day='2025-01-08'):
        return client.post(root,headers=headers,json=dict(kind=kind,day=day))

    release('2025-01-01','40')
    release('2025-01-06','20')
    release('2025-01-08','60')
    assert generate(headers=staff).status_code==403
    assert generate(day='2999-01-01').status_code==422
    assert generate(headers=other).status_code==422
    first=generate().json()
    assert first['current']['submitted']==2 and first['current']['expected']==3
    assert first['current']['groups'][0]['missing']==[dict(day='2025-01-07',released=False,count=1)]
    assert first['current']['totals']['sales'][0]['values']['paid']=='80'
    assert next(x for x in first['comparison'] if x['field']=='paid')['previous_pct']=='100.00'
    assert first['id']==generate().json()['id']
    release('2025-01-08','70',2)
    updated=generate().json()
    assert updated['rev']==2 and updated['current']['totals']['sales'][0]['values']['paid']=='90'
    assert generate('daily').json()['current']['totals']['sales'][0]['values']['paid']=='70'
    assert generate('monthly').json()['current']['totals']['sales'][0]['values']['paid']=='130'
    assert len(client.get(root,headers=owner).json()['items'])==4
    assert not client.get(root,headers=other).json()['items']
    history = root+'/'+first['id']
    assert client.get(history,headers=owner).json()==first
    assert client.get(history,headers=other).status_code==404
    assert client.get(history,headers=staff).status_code==403


def test_elapsed_periods_and_balances():
    day=date(2024,2,29)
    prior=day-timedelta(days=1)
    assert periods('monthly',day)[1][1]==date(2024,1,31)
    assert periods('monthly',day)[2][1]==date(2023,2,28)
    assert periods('weekly',day)[1][1].weekday()==day.weekday()
    assert periods('monthly',prior)[1][1]==date(2024,1,28)
    stocks=[(prior,row(stock='80',done='2',pending='2')),(day,row(stock='65',done='3',pending='1'))]
    assert totals('store',stocks,day)[0]['values']['stock']=='65'
    assert totals('store',stocks,day)[0]['values']['done']=='5'
    assert totals('store',stocks[:1],day)[0]['values']['stock'] is None
    production=[(day,row(inputs='100',loss='5',output='95')),(prior,row(inputs='900',loss='9',output='891'))]
    assert totals('line',production,day)[0]['values']['rate']=='1.40'
