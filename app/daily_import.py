"""Project approved detail rows into the same revision stream as manual daily submissions."""
import json
from datetime import date
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException
from pydantic import ValidationError

from app.daily import Entry, now, require, roster, validate_entry


def aggregate(kind, rows):
    def total(key):
        try:
            values = [Decimal(str(r[key])) for r in rows]
            require(all(n.is_finite() and 0 <= n <= 10**12 for n in values), 422, '日报数值应为有效非负数')
            if key in ('calls', 'orders', 'done', 'pending'):
                require(all(n == int(n) for n in values), 422, '次数和单数必须为整数')
                return sum(map(int, values))
            return sum(values)
        except (KeyError, InvalidOperation):
            raise HTTPException(422, '日报指标缺失或无效，请核对映射和数值') from None

    if kind == 'sales':
        calls = total('calls') if 'calls' in rows[0] else len(rows)
        amount = total('order_amount')
        orders = total('orders') if 'orders' in rows[0] else sum(Decimal(r['order_amount']) > 0 for r in rows)
        return {'values': dict(calls=calls, orders=orders, amount=amount, paid=total('received_amount'))}
    keys = {'material':'material_name', 'spec':'specification', 'unit':'unit'}
    if kind == 'store':
        keys['location'] = 'location'
    attrs = {key: rows[0].get(field) for key, field in keys.items()}
    require(all(attrs.values()) and all(all(r.get(field) == attrs[key] for key, field in keys.items())
            for r in rows), 422, '同一天每人仅支持同一物料、规格、单位和库位，请核对表格')
    if kind == 'line':
        return {**attrs, 'values':dict(inputs=total('inputs'), output=total('output'), loss=total('loss_quantity'))}
    require(len(rows) == 1, 422, '每人每天只能提交一条库位期末结存，不能累加库存')
    return {**attrs, 'values':dict(done=total('done'), pending=total('pending'), stock=total('stock'))}


def submit_import(db, actor, proposal, records, options, config):
    tenant, author = actor['tenant_id'], proposal['author_id']
    keys = {m['target'] for m in config['mappings']}
    if 'purchase_amount' in keys or not records:
        return None
    if {'order_amount','received_amount'} <= keys and ('call_duration' in keys or {'calls','orders'} <= keys):
        kind = 'sales'
    elif {'inputs','output','loss_quantity'} <= keys:
        kind = 'line'
    elif {'done','pending','stock'} <= keys:
        kind = 'store'
    else:
        require(not keys.intersection({'inputs','output','done','pending','stock','calls','orders'}),
                422, '日报字段不全，请补齐本业务所需指标')
        return None
    user = db.execute('SELECT * FROM users WHERE id=? AND tenant_id=? AND active=1',(author,tenant)).fetchone()
    require(user, 409, '提交账号已失效')
    fallback = config.get('fallback_day') or now().date().isoformat()
    days = {}
    for record in records:
        v = record['values']
        days.setdefault(v.get('business_date') or fallback, []).append(v)
    linked = []
    for day, items in days.items():
        members = roster(db, tenant, day)
        mine = next((m for m in members if m['uid']==author and m['rank']!='off'), None)
        people = {m['username']:m for m in members if m['rank']=='employee'}
        if not mine and user['role'] != 'owner':
            continue
        grouped = {}
        if mine and mine['rank']=='employee':
            names = {v.get('employee_name') for v in items if v.get('employee_name')}
            require(len(names)<=1 and all(n not in people or people[n]['uid']==author for n in names),
                    422,'员工只能上传本人的明细，请核对员工名')
            grouped[author] = (mine, items)
        else:
            if user['role']=='owner' and not any(v.get('employee_name') in people for v in items):
                continue
            if user['role']!='owner':
                require(any(p['uid']==author and p['team']==mine['team'] and p['rank']=='leader'
                            for p in roster(db,tenant,now().date().isoformat())),403,'当前已无该组上报权限')
            for v in items:
                person = people.get(v.get('employee_name'))
                require(person and (user['role']=='owner' or person['team']==mine['team']),
                        422,'代报时员工名须与有权代报的员工账号一致')
                grouped.setdefault(person['uid'],(person,[]))[1].append(v)
        require(date.fromisoformat(day)<=now().date(),422,'不能生成未来日期的日报')
        require(options.mode=='append' and options.dataset=='default' and not options.business_key_fields,
                422,'团队日报请使用默认数据集追加入库')
        for uid,(member, rows) in grouped.items():
            team = db.execute('SELECT * FROM daily_teams WHERE tenant=? AND id=? AND created<=?',
                              (tenant,member['team'],day)).fetchone()
            require(team and team['kind']==kind,422,'表格业务与员工所属小组不符')
            require(date.fromisoformat(day).weekday() in json.loads(team['weekdays']),422,'该日不在小组工作日内')
            prior = db.execute('''SELECT rev,state FROM daily_entries WHERE tenant=? AND team=? AND day=?
                AND uid=? ORDER BY rev DESC LIMIT 1''',(tenant,team['id'],day,uid)).fetchone()
            require(not prior or prior['state']=='returned',409,
                    f'{day} 已有日报，请在团队日报中提交更正，或由组长退回后重传')
            try:
                entry = Entry(team=team['id'],day=day,rev=prior['rev'] if prior else 0,
                              note='表格导入',**aggregate(kind,rows))
            except ValidationError:
                raise HTTPException(422,'日报字段格式不正确，请核对物料、规格或数值') from None
            data = validate_entry(db,entry,{'tenant_id':tenant,'id':uid},team)
            db.execute('INSERT INTO daily_entries VALUES(?,?,?,?,?,?,?,?,?,?)',
                       (tenant,team['id'],day,uid,entry.rev+1,'sent',json.dumps(data),'',now().isoformat(),author))
            db.execute('INSERT INTO daily_imports VALUES(?,?,?,?,?,?)',
                       (tenant,proposal['batch_id'],day,uid,team['id'],entry.rev+1))
            linked.append(day)
    if not linked:
        require(kind=='sales' and 'call_duration' in keys,422,'请先在组织管理分配对应的日报小组和员工账号')
        return None
    require(set(linked)==set(days),422,'部分业务日期没有对应的员工分组，请检查生效日期')
    return {'count':len(linked),'days':sorted(days),'kind':kind}
