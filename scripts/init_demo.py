"""Create isolated fictional demo tenants. Does not overwrite existing users."""
import json
import os
import secrets
from pathlib import Path

from app.database import connect, initialize
from app.security import hash_password


def main():
    root = Path(os.environ.get('ANALYTICS_DATA_DIR', '.local/data')).resolve()
    initialize(root)
    accounts = []
    with connect(root) as db:
        for tenant, name, users in [
            ('demo-a', '示例电销公司', [('owner-a', 'owner'), ('employee-a', 'employee')]),
            ('demo-b', '示例生产公司', [('owner-b', 'owner')]),
        ]:
            db.execute('INSERT OR IGNORE INTO tenants VALUES(?,?)', (tenant, name))
            for username, role in users:
                if db.execute('SELECT 1 FROM users WHERE username=?', (username,)).fetchone():
                    continue
                password = secrets.token_urlsafe(16)
                db.execute('INSERT INTO users(id,tenant_id,username,password_hash,role) VALUES(?,?,?,?,?)',
                           (secrets.token_hex(16), tenant, username, hash_password(password), role))
                accounts.append({'username': username, 'password': password, 'role': role})
    if accounts:
        path = Path('.local/demo-accounts.json').resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(accounts, ensure_ascii=False, indent=2), 'utf-8')
        print(f'测试账户已生成，凭据保存在本机忽略文件：{path}')
    else:
        print('测试账户已存在，没有修改密码。')


if __name__ == '__main__':
    main()
