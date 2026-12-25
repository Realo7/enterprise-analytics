import pytest
from test_app import auth, client
from app.database import connect


def post(c, path, h, **body):
    r=c.post('/api/v1/'+path, headers=h, json=body)
    assert r.status_code==200, r.text
    return r.json()


def setup(c, kind):
    owner,staff,lead=[auth(c,u) for u in ('owner','employee','coworker')]
    day=c.get('/api/v1/daily',headers=owner).json()['today']
    team=post(c,'daily/teams',owner,name='Team',kind=kind)['id']
    for name,rank in [('employee','employee'),('coworker','leader')]:
        post(c,'daily/members',owner,username=name,team=team,since=day,rank=rank)
    return owner,staff,lead,team,day


def preview(c,h,csv):
    r=c.post('/api/v1/imports/preview',headers=h,files={'file':('daily.csv',csv.encode())})
    assert r.status_code==200,r.text
    return 'imports/'+r.json()['id']


def publish(c,staff,owner,csv,targets,day):
    path=preview(c,staff,csv)
    p=post(c,path+'/mapping-proposals',staff,notes='test',fallback_day=day,
           mappings=[dict(column=i,target=t) for i,t in enumerate(targets,1)])
    return post(c,'mapping-proposals/'+p['id']+'/approve',owner,publish=True,content_hash=p['content_hash'])


def test_detail_to_release_and_correction(client,tmp_path):
    owner,staff,lead,team,day=setup(client,'sales')
    header='员工名,通话时长,成交金额,回款金额\n'
    out=publish(client,staff,owner,header+'employee,2分钟,10,5\nemployee,1分钟,0,0',
                ['employee_name','call_duration','order_amount','received_amount'],day)
    assert out['daily']==dict(days=[day],count=1,kind='sales')
    def daily(h):
        return client.get('/api/v1/daily',headers=h).json()
    g=daily(lead)['groups'][0]
    assert g['totals'][0]['values']==dict(calls='2',orders='1',amount='10.00',paid='5.00')
    assert daily(owner)['official']['sales']==[]
    post(client,'daily/release',lead,team=team,day=day,rev=0,fingerprint=g['fingerprint'])
    path=preview(client,staff,header+'employee,2分钟,20,18')+'/apply-template'
    assert client.post('/api/v1/'+path,headers=staff,json={'amount_unit':'元'}).status_code==409
    post(client,'daily/return',lead,team=team,day=day,uid='employee',rev=1,note='核对')
    assert post(client,path,staff,amount_unit='元')['daily']['count']==1
    d=daily(owner)
    assert d['live']['sales'][0]['values']['paid']=='18.00'
    assert d['official']['sales'][0]['values']['paid']=='5.00'
    g=daily(lead)['groups'][0]
    assert g['release']['changed']
    post(client,'daily/release',lead,team=team,day=day,rev=1,fingerprint=g['fingerprint'])
    assert daily(owner)['official']['sales']==daily(owner)['live']['sales']
    assert client.get('/api/v1/dashboard/summary?profile=auto',headers=owner).json()['metrics']['records']==0
    with connect(tmp_path) as db:
        assert db.execute('select count(*) from daily_imports').fetchone()[0]==2


@pytest.mark.parametrize('kind,targets,line,key,expected',[
    ('line',['material_name','specification','unit','inputs','output','loss_quantity'],
     'A,S,kg,100,97,3','rate','3.00'),
    ('store',['material_name','specification','unit','location','done','pending','stock'],
     'A,S,kg,L,4,2,50','stock','50'),
])
def test_production_import(client,kind,targets,line,key,expected):
    owner,staff,lead,team,day=setup(client,kind)
    result=publish(client,staff,owner,','.join(targets)+'\n'+line,targets,day)
    assert result['daily']['kind']==kind
    assert client.get('/api/v1/daily',headers=lead).json()['groups'][0]['totals'][0]['values'][key]==expected
