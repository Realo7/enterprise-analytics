import json
from datetime import datetime,timedelta
from urllib.parse import urlparse,parse_qs

from app import wecom
from app.database import connect
from test_app import client,auth

URL='/api/v1/wecom'
WHEN=datetime.fromisoformat('2025-08-31T19:00:00+08:00')


def seed(root):
    with connect(root) as db:
        db.execute("INSERT INTO daily_teams VALUES('s','a','Sales','sales','18:00','[0,1,2,3,4,5,6]','2024-01-01')")
        db.execute("INSERT INTO daily_members VALUES('a','employee','2024-01-01','s','employee')")


def setup_live(client,monkeypatch):
    owner=auth(client,'owner')
    cfg={'a':dict(origin='https://demo.invalid',corp='corp',agent=1,secret='mock',owners={'owner':'wx1'})}
    monkeypatch.setenv('ANALYTICS_WECOM_JSON',json.dumps(cfg))
    monkeypatch.setenv('ANALYTICS_WECOM_SEND','1')
    data=dict(mode='live',at='18:30',days=60)
    assert client.put(URL,json=data,headers=owner).status_code==403
    data['password']='test-password-only'
    client.put(URL,json=data,headers=owner).raise_for_status()
    return owner


def test_preview_and_permissions(client,tmp_path,monkeypatch):
    monkeypatch.delenv('ANALYTICS_WECOM_SEND',raising=False)
    seed(tmp_path)
    owner=auth(client,'owner')
    assert client.get(URL,headers=auth(client,'employee')).status_code==403
    assert client.put(URL,headers=owner,json=dict(mode='live',at='18:30')).status_code==409
    client.put(URL,headers=owner,json=dict(mode='preview',at='18:30')).raise_for_status()
    wecom.run_reminders(tmp_path,WHEN-timedelta(hours=1))
    assert not client.get(URL,headers=owner).json()['jobs']
    wecom.run_reminders(tmp_path,WHEN)
    job=client.get(URL,headers=owner).json()['jobs'][0]
    assert job['status']=='preview'
    assert all(name in job['summary'] for name in ('日报','周报','月报'))
    assert not client.get(URL,headers=auth(client,'other')).json()['jobs']


def test_send_once_and_recheck_seen(client,tmp_path,monkeypatch):
    seed(tmp_path)
    attempts=[]
    def fake(cfg,recipient,content):
        attempts.append((recipient,content))
        return 'retry' if len(attempts)==1 else 'sent'
    monkeypatch.setattr(wecom,'provider',fake)
    owner=setup_live(client,monkeypatch)
    wecom.run_reminders(tmp_path,WHEN)
    assert len(attempts)==1 and attempts[0][0]=='wx1'
    with connect(tmp_path) as db:
        db.execute("INSERT INTO daily_views VALUES('a','owner','2025-08-31','x','t')")
    wecom.run_reminders(tmp_path,WHEN+timedelta(minutes=3))
    assert len(attempts)==1 and client.get(URL,headers=owner).json()['jobs'][0]['status']=='seen'
    for i in range(2):
        wecom.run_reminders(tmp_path,WHEN+timedelta(days=1,minutes=3*i))
    assert len(attempts)==2
    assert client.get(URL,headers=owner).json()['jobs'][0]['status']=='sent'


def test_oauth_handoff(client,tmp_path,monkeypatch):
    monkeypatch.setattr(wecom,'provider',lambda cfg,code:'wx1')
    owner=setup_live(client,monkeypatch)
    def start():
        r=client.get('/wecom/open/a',follow_redirects=False)
        state=parse_qs(urlparse(r.headers['location']).query)['state'][0]
        return dict(code='mock',state=state),{'Cookie':'__Host-wecom='+r.cookies['__Host-wecom']}
    body,headers=start()
    assert client.post(URL+'/exchange',json=body).status_code==403
    login=client.post(URL+'/exchange',json=body,headers=headers)
    assert login.status_code==200
    assert client.get('/api/v1/me',headers={'Authorization':'Bearer '+login.json()['token']}).json()['id']=='owner'
    assert client.post(URL+'/exchange',json=body,headers=headers).status_code==403
    body,headers=start()
    client.put(URL,headers=owner,json=dict(mode='off',at='18:30')).raise_for_status()
    assert client.post(URL+'/exchange',json=body,headers=headers).status_code==403
