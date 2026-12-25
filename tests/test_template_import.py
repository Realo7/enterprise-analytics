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
