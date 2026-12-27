from concurrent.futures import ThreadPoolExecutor
from datetime import date,timedelta
from test_app import auth,client


def test_daily_chain(client):
    owner=auth(client,'owner')
    employee=auth(client,'employee')
    other=auth(client,'other')
    peer=auth(client,'coworker')
    url='/api/v1/daily'
    def post(h,path,code=200,**body):
        response=client.post(url+'/'+path,headers=h,json=body)
        assert response.status_code==code,response.text
        return response.json()
    def get(h):
        return client.get(url,headers=h).json()
    day=get(owner)['today']
    team=post(owner,'teams',name='A',kind='sales')['id']
    b=post(owner,'teams',name='B',kind='sales')['id']
    post(other,'members',403,team=team,since=day,username='employee',rank='employee')
    for name in ['employee','coworker']:
        post(owner,'members',team=team,since=day,username=name,rank='employee')
    post(owner,'members',team=team,since=day,username='lead',rank='leader',password='test-password-only')
    lead=auth(client,'lead')
    assert len(get(lead)['groups'])==1 and len(get(employee)['groups'][0]['rows'])==1
    assert not get(other)['groups']
    post(lead,'release',403,team=b,day=day,rev=0,fingerprint='x')
    post(employee,'teams',403,name='C',kind='sales')
    csv='通话次数,成交单数,成交金额（元）,回款金额（元）\n5,1,900,600'
    result=client.post(url+'/preview',params={'team':team,'day':day},headers=employee,
                       files={'file':('test.csv',csv.encode())})
    assert result.status_code==200,result.text
    assert result.json()['paid']=='600'
    def send(h,v,rev=0,code=200):
        return post(h,'submit',code,team=team,day=day,rev=rev,values=dict(calls=5,orders=1,amount=900,paid=v))
    send(employee,600)
    send(employee,600,0,409)
    first=get(lead)['groups'][0]
    assert first['totals'][0]['values']['paid']=='600'
    args=dict(team=team,day=day,rev=0,fingerprint=first['fingerprint'])
    post(employee,'release',403,**args)
    with ThreadPoolExecutor(2) as pool:
        replies=list(pool.map(lambda _:post(lead,'release',**args),range(2)))
    assert sum(r['duplicate'] for r in replies)==1
    send(peer,400)
    view=get(owner)
    assert view['official']['sales'][0]['values']['paid']=='600'
    assert view['live']['sales'][0]['values']['paid']=='1000'
    post(lead,'release',409,**args)
    row=next(r for r in view['groups'][0]['rows'] if r['name']=='coworker')
    dashboard = url + '/dashboard'
    params = {'day': day, 'team': team, 'person': row['uid']}
    scoped = client.get(dashboard, headers=owner, params=params).json()
    assert scoped['live']['sales'][0]['values']['paid'] == '400'
    assert scoped['official']['sales'] == []
    assert len(scoped['groups'][0]['rows']) == 1
    assert client.get(dashboard, headers=other, params=params).json()['groups'] == []
    assert client.get(dashboard, headers=lead).status_code == 403
    assert client.get(dashboard, headers=employee).status_code == 403
    post(lead,'return',team=team,day=day,uid=row['uid'],rev=1,note='correct')
    assert get(peer)['groups'][0]['rows'][0]['reason']=='correct'
    send(peer,200,2)
    post(lead,'release',team=team,day=day,rev=1,fingerprint=get(lead)['groups'][0]['fingerprint'])
    view=get(owner)
    assert view['official']['sales'][0]['values']['paid']=='800'
    post(owner,'seen',day=day,fingerprint=view['fingerprint'])
    post(employee,'seen',403,day=day,fingerprint=view['fingerprint'])
    post(owner,'members',409,team=b,since=day,username='employee',rank='employee')
    post(owner,'members',team=b,since=str(date.fromisoformat(day)+timedelta(days=1)),username='employee',rank='employee')
    assert get(employee)['groups'][0]['id']==team


def test_lines_inventory_and_previous(client,monkeypatch):
    from app import daily
    owner=auth(client,'owner')
    users=[auth(client,x) for x in ('employee','coworker')]
    today=daily.now()
    def post(h,path,code=200,**body):
        res=client.post('/api/v1/daily/'+path,headers=h,json=body)
        assert res.status_code==code,res.text
        return res.json()
    def view():
        return client.get('/api/v1/daily',headers=owner).json()
    for i,h in enumerate(users):
        tid=post(owner,'teams',name=str(i),kind='line')['id']
        post(owner,'members',team=tid,since=str(today.date()),username=['employee','coworker'][i],rank='employee')
        post(h,'submit',day=str(today.date()),team=tid,rev=0,material='A',unit='kg',spec='S',
             values=dict(inputs=[100,900][i],output=90,loss=[5,9][i]))
    assert view()['live']['line'][0]['values']['rate']=='1.40'
    tomorrow=today+timedelta(days=1)
    monkeypatch.setattr(daily,'now',lambda:tomorrow)
    assert not view()['live']['line']
    assert view()['groups'][0]['rows'][0]['previous']['day']==str(today.date())
    tid=post(owner,'teams',name='store',kind='store')['id']
    for i,h in enumerate(users):
        post(owner,'members',team=tid,since=str(tomorrow.date()),username=['employee','coworker'][i],rank='employee')
        post(h,'submit',409 if i else 200,day=str(tomorrow.date()),team=tid,rev=0,material='A',unit='kg',spec='S',
             location='A1',values=dict(done=4,pending=1,stock=65))
    assert view()['live']['store'][0]['values']['stock']=='65'


def test_dashboard_layout_scope_and_version(client):
    owner = auth(client, 'owner')
    url = '/api/v1/dashboard/layout'
    body = dict(profile='daily_sales', version=0, cards=[dict(metric='paid', title='回款', width=2)])
    assert client.put(url, headers=owner, json=body).status_code == 200
    assert client.put(url, headers=owner, json=body).status_code == 409
    assert client.put(url, headers=owner, json={**body, 'profile': 'daily_line'}).status_code == 422
    assert client.get(url, headers=owner).json()['version'] == 0
    assert client.get(url+'?profile=daily_sales', headers=auth(client,'other')).json()['version'] == 0
    assert client.get('/api/v1/daily/dashboard', headers=owner).json()['layouts']['sales']['cards'] == body['cards']
