from app.daily import now
from app.database import connect
from test_app import auth,client,upload


def test_employee_and_lead_submit_only_their_own_mapping(client, tmp_path, monkeypatch):
    owner=auth(client,'owner')
    staff=auth(client,'employee')
    lead=auth(client,'coworker')
    other=auth(client,'other')
    group=client.post('/api/v1/daily/teams',headers=owner,json={'name':'Sales','kind':'sales'}).json()
    for name,rank in [('employee','employee'),('coworker','leader')]:
        assert client.post('/api/v1/daily/members',headers=owner,json={
            'team':group['id'],'username':name,'rank':rank,'since':now().date().isoformat()}).status_code==200
    assert client.get('/api/v1/daily',headers=lead).json()['rank']=='leader'
    monkeypatch.setenv('DEEPSEEK_API_KEY','test-only')
    monkeypatch.setenv('DEEPSEEK_MODEL','test-model')
    def suggest(self,structure,*,authorized):
        assert authorized and list(structure)==['fields']
        return {'mappings':[{'column':3,'target':'received_amount','needs_confirmation':True}]}
    monkeypatch.setattr('app.deepseek.DeepSeekProvider.suggest',suggest)
    path='/api/v1/mapping-proposals'
    for author,peer,name in [(staff,lead,'employee'),(lead,staff,'coworker')]:
        batch=upload(client,author).json()['id']
        base='/api/v1/imports/'+batch
        for who,status in [(author,200),(peer,404),(other,404)]:
            assert client.post(base+'/ai-mapping',headers=who,json={'send_field_names':True}).status_code==status
        body={'notes':'review','mappings':[{'column':1,'target':'employee_name'},
              {'column':2,'target':'business_date'},{'column':3,'target':'received_amount'}]}
        def send(headers):
            return client.post(base+'/mapping-proposals',headers=headers,json=body)
        assert send(peer).status_code==404
        proposal=send(author).json()
        assert proposal['id']==send(author).json()['id']
        assert proposal['status']=='pending'
        assert all(x['batch_id']!=batch for x in client.get(path,headers=peer).json()['items'])
        assert not client.get(path,headers=other).json()['items']
        item=client.get(path,headers=owner).json()['items'][0]
        assert item['filename']=='sales.csv' and item['author_name']==name
        for who,status in [(author,403),(other,404),(owner,200)]:
            assert client.post(path+'/'+item['id']+'/approve',headers=who,
                               json={'content_hash':item['content_hash']}).status_code==status
        assert client.get(path,headers=author).json()['items'][0]['status']=='approved'
    with connect(tmp_path) as db:
        assert db.execute('SELECT COUNT(*) FROM mapping_proposals').fetchone()[0]==2
        assert db.execute('SELECT COUNT(*) FROM committed_batches').fetchone()[0]==0
