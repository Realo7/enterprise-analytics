"""Seed an isolated daily-report practice company without changing existing accounts."""
import os
import secrets
from pathlib import Path
from datetime import timedelta
from app.database import connect, initialize
from app.daily import SCHEMA, now
from app.security import hash_password


def seed(root):
    initialize(root)
    tenant='daily-practice-v09'
    accounts=[]
    since=(now().date()-timedelta(days=7)).isoformat()
    with connect(root) as db:
        db.executescript(SCHEMA)
        db.execute('BEGIN IMMEDIATE')
        if db.execute('SELECT 1 FROM tenants WHERE id=?',(tenant,)).fetchone():
            return []
        db.execute('INSERT INTO tenants VALUES(?,?)',(tenant,'日报演练企业'))
        def account(name,role,team=None):
            uid=secrets.token_hex(16)
            password=secrets.token_urlsafe(10)
            db.execute('INSERT INTO users VALUES(?,?,?,?,?,1)',(uid,tenant,name,hash_password(password),
                       'owner' if role=='owner' else 'employee'))
            if team:
                db.execute('INSERT INTO daily_members VALUES(?,?,?,?,?)',(tenant,uid,since,team,role))
            accounts.append((name,password,role))
        account('daily-boss','owner')
        for code,name,kind in [('s1','电销一组','sales'),('s2','电销二组','sales'),('s3','电销三组','sales'),
                               ('p1','1 号生产线','line'),('p2','2 号生产线','line'),('w1','仓储运输','store')]:
            team=secrets.token_hex(12)
            db.execute('INSERT INTO daily_teams VALUES(?,?,?,?,?,?,?)',(team,tenant,name,kind,'18:00','[0,1,2,3,4,5,6]',since))
            account('daily-'+code+'-lead','leader',team)
            for i in range(1,4):
                account('daily-'+code+'-'+str(i),'employee',team)
    return accounts


if __name__=='__main__':
    root=Path(os.environ.get('ANALYTICS_DATA_DIR','.local/data')).resolve()
    accounts=seed(root)
    target=root.parent/'daily-accounts.txt'
    if accounts:
        target.write_text('登录名\t密码\t职责\n'+'\n'.join('\t'.join(a) for a in accounts),encoding='utf-8-sig')
    print('Daily demo accounts:',len(accounts),'created. Credentials:',target.name)
