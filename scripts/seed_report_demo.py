"""Create an isolated fictional demonstration enterprise via the running API."""
import argparse
import json
import secrets
import time
from pathlib import Path
from uuid import uuid4

import httpx

from app.database import connect
from app.security import hash_password


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--port',type=int,default=8000)
    args=parser.parse_args()
    if not 8000 <= args.port <= 8010:
        raise ValueError('Use the local product port')
    credentials=Path('.local/report-demo-account.json')
    with connect(Path('.local/data')) as db:
        if db.execute('SELECT 1 FROM users WHERE username=?',('reports-demo',)).fetchone():
            account=json.loads(credentials.read_text('utf-8'))
        else:
            account={'username':'reports-demo','password':secrets.token_urlsafe(14)}
            db.execute('INSERT INTO tenants VALUES(?,?)',('reports-demo','经营报告演示企业（虚构）'))
            db.execute('INSERT INTO users VALUES(?,?,?,?,?,1)',('reports-demo','reports-demo',account['username'],hash_password(account['password']),'owner'))
            credentials.write_text(json.dumps(account),encoding='utf-8')
    url=f'http://127.0.0.1:{args.port}'
    with httpx.Client(base_url=url,trust_env=False,timeout=60) as client:
        login=client.post('/api/v1/auth/login',json=account);login.raise_for_status()
        client.headers['Authorization']='Bearer '+login.json()['token']
        previous=client.get('/api/v1/reports').json()['items']
        if previous:
            print(json.dumps({'status':'existing','report_id':previous[0]['id'],'credentials_file':str(credentials)},ensure_ascii=False))
            return
        csv='订单号,业务员,日期,实收,成交额\nY1,A,2025-11-08,1200,1500\nP1,A,2026-10-08,1000,1200\nN1,A,2026-11-08,900,1100\nN2,B,2026-11-18,600,900'
        upload=client.post('/api/v1/imports/preview',files={'file':('fictional.csv',csv.encode())});upload.raise_for_status()
        batch=upload.json()['id']
        proposal=client.post(f'/api/v1/imports/{batch}/mapping-proposals',json={'mappings':[{'column':f['column'],'target':f['target']} for f in upload.json()['preview']['fields']], 'notes':'虚构演示订单，金额元，日期为业务发生日。','amount_unit':'元'})
        proposal.raise_for_status();proposal=proposal.json()
        client.post(f'/api/v1/mapping-proposals/{proposal["id"]}/approve',json={'content_hash':proposal['content_hash']}).raise_for_status()
        client.post(f'/api/v1/imports/{batch}/commit',json={'proposal_id':proposal['id'],'content_hash':proposal['content_hash'],'business_key_fields':['business_id']}).raise_for_status()
        report=client.post('/api/v1/reports',json={'request_id':str(uuid4()),'start':'2026-11-01','end':'2026-11-30','kind':'monthly','use_ai':True,'consent_aggregates':True})
        report.raise_for_status();id_=report.json()['id']
        for _ in range(60):
            result=client.get(f'/api/v1/reports/{id_}').json()
            if result['status']!='generating':
                print(json.dumps({'status':result['status'],'engine':result['engine'],'credentials_file':str(credentials),'report_id':id_},ensure_ascii=False))
                return
            time.sleep(1)
        raise RuntimeError('Report is still generating')


if __name__=='__main__':
    main()
