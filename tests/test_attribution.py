import json
from decimal import Decimal

from app import attribution
from app.database import connect
from test_app import client, auth


def test_frozen_contributions_and_private_ai(client, tmp_path, monkeypatch):
    owner,staff,other=(auth(client,u) for u in ('owner','employee','other'))
    root='/api/v1/team-reports'
    def release(team,day,calls,orders,amount,rev=1):
        row=dict(uid='private-id'+team,name='private-name',state='sent',
                 data=dict(material='',spec='',unit='',values=dict(calls=calls,orders=orders,amount=amount,paid=amount)))
        with connect(tmp_path) as db:
            db.execute("INSERT INTO daily_releases VALUES('a',?,?,?,'hash',?,'when','owner')",
                       (team,day,rev,json.dumps([row])))
    with connect(tmp_path) as db:
        for team in ['s','t','u']:
            db.execute("INSERT INTO daily_teams VALUES(?,'a',?,'sales','18:00','[0,1,2,3,4,5,6]','2024-01-01')",
                       (team,'secret-team-'+team))
    release('s','2025-01-01',100,10,1000)
    release('s','2025-01-08',80,4,200)
    release('t','2025-01-01',10,1,100)
    release('u','2025-01-08',10,1,30)
    def generate(kind):
        snapshot=client.post(root,headers=owner,json=dict(kind=kind,day='2025-01-08')).json()
        return root+'/'+snapshot['id']+'/analysis'
    url=generate('weekly')
    assert client.get(generate('daily'),headers=owner).status_code==422
    assert client.get(url,headers=other).status_code==404
    assert client.get(url,headers=staff).status_code==403
    local=client.get(url,headers=owner).json()
    assert local['source']=='local' and local['flags']
    bridge=local['breakdown']
    assert sum(Decimal(bridge[k]) for k in ('calls','conversion','ticket'))==Decimal(bridge['delta'])==-870
    for personal in (True,False):
        rows=[r for r in local['contributions'] if bool(r['name'])==personal]
        assert sum(Decimal(r['values']['amount']['delta']) for r in rows)==-870
        assert {r['scope'] for r in rows}=={'current','previous','both'}
    release('s','2025-01-08',90,7,950,2)
    assert client.get(url,headers=owner).json()==local
    assert client.get(generate('weekly'),headers=owner).json()!=local
    sent=[]
    def choose(facts):
        sent.append(json.dumps(facts))
        return ['conversion','paid']
    monkeypatch.setattr(attribution,'choose',choose)
    assert client.post(url,headers=owner).status_code==422 and not sent
    opts={'consent_aggregates':True}
    result=client.post(url,params=opts,headers=owner).json()
    assert result['source']=='deepseek' and result['actions'][0]['id']=='conversion'
    assert 'secret-team' not in sent[0] and 'private-' not in sent[0]
    monkeypatch.setattr(attribution,'choose',lambda facts:['made_up'])
    assert client.post(url,params=opts,headers=owner).json()==dict(local,source='fallback')


def test_loss_and_zero_denominator(client,tmp_path):
    owner=auth(client,'owner')
    with connect(tmp_path) as db:
        db.execute("INSERT INTO daily_teams VALUES('l','a','line team','line','18:00','[0,1,2,3,4,5,6]','2024-01-01')")
        for day,loss in [('2025-01-01',0),('2025-02-01',2)]:
            payload=[dict(state='sent',uid='x',data=dict(material='steel',spec='A',unit='kg',
                values=dict(output=100-loss,inputs=100,loss=loss)))]
            db.execute("INSERT INTO daily_releases VALUES('a','l',?,1,'hash',?,'stamp','owner')",
                       (day,json.dumps(payload)))
    root='/api/v1/team-reports'
    snapshot=client.post(root,headers=owner,json=dict(kind='monthly',day='2025-02-03')).json()
    result=client.get(root+'/'+snapshot['id']+'/analysis',headers=owner).json()
    assert result['actions'][0]['id']=='loss'
    assert '2.00' in result['observations'][0]
    assert result['breakdown'] is None
    assert attribution.breakdown(dict(conversion=None),dict(conversion=None)) is None
