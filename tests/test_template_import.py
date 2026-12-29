from test_app import client, auth
from app.database import connect


def test_template_upload(client, tmp_path):
    staff, peer, owner, other = [auth(client, u) for u in ('employee','coworker','owner','other')]
    api = '/api/v1'
    def upload(who, text):
        r = client.post(api+'/imports/preview',headers=who,files={'file':('test.csv',text.encode())})
        r.raise_for_status()
        return api+'/imports/'+r.json()['id']
    def apply(path, who, unit='元', **args):
        return client.post(path+'/apply-template',headers=who,json={'amount_unit':unit,**args})
    first = upload(staff, '员工,成交额\nA,12')
    assert apply(first,staff).json()['status']=='unmatched'
    proposal={'mappings':[{'column':1,'target':'employee_name'},{'column':2,'target':'order_amount'}],'notes':'test'}
    p=client.post(first+'/mapping-proposals',headers=staff,json=proposal).json()
    client.post(api+'/mapping-proposals/'+p['id']+'/approve',headers=owner,
                json={'publish':True,'content_hash':p['content_hash']}).raise_for_status()
    path=upload(peer,'员工,成交额\nB,13')
    assert apply(path,staff).status_code==404
    assert apply(path,other).status_code==404
    assert apply(path,peer,mappings=[]).status_code==422
    assert apply(path,peer,'万元').json()['status']=='review'
    assert apply(path,peer).json()['status']=='committed'
    assert apply(path,peer).json()['status']=='duplicate'
    assert apply(upload(staff,'员工,成交额\nB,13'),staff).json()['status']=='duplicate'
    assert apply(upload(other,'员工,成交额\nB,13'),other).json()['status']=='unmatched'
    assert apply(upload(peer,'成交额,员工\n15,B'),peer).json()['status']=='unmatched'
    assert apply(upload(peer,'员工,成交额\nB,oops'),peer).status_code==422
    pending=upload(peer,'员工,成交额\nC,42')
    client.post(pending+'/mapping-proposals',headers=peer,json=proposal).raise_for_status()
    assert apply(pending,peer).json()['status']=='review'
    latest=client.get(api+'/dashboard/latest',headers=owner).json()
    assert latest['latest']==path.split('/')[-1]
    assert client.get(api+'/dashboard/latest',headers=peer).status_code==403
    summary=client.get(api+'/dashboard/summary?profile=auto',headers=owner).json()
    assert summary['metrics']['order_amount']=='25.00' and summary['latest']==latest['latest']
    with connect(tmp_path) as db:
        assert db.execute('select count(*) from field_templates').fetchone()[0]==1
        assert db.execute('select count(*) from committed_batches').fetchone()[0]==2
        assert db.execute("select count(*) from audit_logs where action='mapping.template_reused'").fetchone()[0]==1


def test_inline_recommendation(client):
    staff, peer, owner, other = [auth(client, u) for u in ('employee','coworker','owner','other')]
    api = '/api/v1'
    def upload(who, amount):
        data = f'维修日期,维修类型,收费（元）\n2026-01-01,设备,{amount}'.encode()
        r = client.post(api+'/imports/preview', headers=who, files={'file':('rep.csv',data)})
        return api+'/imports/'+r.json()['id']
    url = upload(staff, 99)
    assert client.get(url+'/recommendation', headers=other).status_code == 404
    rec = client.get(url+'/recommendation', headers=staff).json()
    assert rec['plan']['industry'] == '维修服务'
    body = dict(mappings=[dict(column=i,target='business_date' if i==1 else None) for i in (1,2,3)],
                notes='每行一笔',record_count_only=True,recommendation='0'*64)
    assert client.post(url+'/mapping-proposals',headers=staff,json=body).status_code == 409
    body['recommendation'] = rec['hash']
    proposal = client.post(url+'/mapping-proposals',headers=staff,json=body).json()
    client.post(api+'/mapping-proposals/'+proposal['id']+'/approve',headers=owner,
                json=dict(publish=True,content_hash=proposal['content_hash'])).raise_for_status()
    def apply(amount):
        return client.post(upload(peer,amount)+'/apply-template',headers=peer,json={'amount_unit':'元'})
    assert apply(25).json()['status']=='committed'
    assert apply('bad').status_code==422
    path = api+'/dashboard/summary?profile=auto'
    result = client.get(path,headers=owner).json()['recommendations'][0]
    assert float(result['metrics'][-1]['value']) == 124
    assert result['row_count'] == 2
    assert not client.get(path+'&start=2026-01-02',headers=owner).json()['recommendations']
    assert not client.get(path,headers=other).json()['recommendations']
