"""Deterministic facts shared by dashboards and immutable report snapshots."""
import hashlib
import calendar
import json
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException

METRICS = {'records': '记录数', 'received_amount': '实收金额', 'order_amount': '成交金额'}


def business_date(value):
    if not value:
        return None
    text = str(value).strip().replace('/', '-').replace('年', '-').replace('月', '-').replace('日', '')
    try:
        return datetime.fromisoformat(text).date()
    except ValueError:
        try:
            return datetime.strptime(text.split(' ')[0], '%Y-%m-%d').date()
        except ValueError:
            return None


def period(start, end):
    try:
        first = date.fromisoformat(start) if start else None
        last = date.fromisoformat(end) if end else None
    except (ValueError, TypeError):
        raise HTTPException(422, '请输入有效的业务日期') from None
    if first and last and first > last:
        raise HTTPException(422, '开始日期不能晚于结束日期')
    if first and last and (last - first).days > 3660:
        raise HTTPException(422, '一次最多查询十年')
    return first, last


def initialize_analytics(db):
    db.executescript('''CREATE TABLE IF NOT EXISTS daily_imports(
        tenant TEXT, batch TEXT, day TEXT, uid TEXT, team TEXT, rev INTEGER,
        PRIMARY KEY(tenant,batch,day,uid));
        CREATE TABLE IF NOT EXISTS batch_policies(
        batch_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, dataset TEXT NOT NULL,
        mode TEXT NOT NULL, active INTEGER NOT NULL, options TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS operating_reports(
        id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, request_id TEXT NOT NULL,
        request_hash TEXT NOT NULL, status TEXT NOT NULL, engine TEXT NOT NULL,
        snapshot TEXT NOT NULL, result TEXT, error TEXT, created_at TEXT NOT NULL,
        quota_month TEXT NOT NULL, charged INTEGER NOT NULL,
        UNIQUE(tenant_id, request_id));
        CREATE TABLE IF NOT EXISTS report_schedules(
        tenant_id TEXT PRIMARY KEY, dataset TEXT NOT NULL, enabled INTEGER NOT NULL,
        use_ai INTEGER NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS dashboard_layouts(
        tenant_id TEXT NOT NULL, dataset TEXT NOT NULL, version INTEGER NOT NULL,
        layout TEXT NOT NULL, PRIMARY KEY(tenant_id,dataset));
        INSERT OR IGNORE INTO schema_versions VALUES(3);''')


def active_batches(db, tenant_id, dataset='default'):
    return db.execute('''SELECT c.* FROM committed_batches c
        LEFT JOIN batch_policies p ON p.batch_id=c.batch_id AND p.tenant_id=c.tenant_id
        WHERE c.tenant_id=? AND COALESCE(p.active,1)=1 AND COALESCE(p.dataset,'default')=?
        AND NOT EXISTS(SELECT 1 FROM daily_imports d WHERE d.tenant=c.tenant_id AND d.batch=c.batch_id)
        ORDER BY c.created_at,c.batch_id''', (tenant_id, dataset)).fetchall()


def summarize(rows, start=None, end=None, material=None, *, include_undated_employees=False):
    first, last = period(start, end)
    totals = {'records': 0, 'received_amount': Decimal(0), 'order_amount': Decimal(0)}
    counts = {'received_amount': 0, 'order_amount': 0}
    employees, batches, daily = set(), [], {}
    excluded_dates = 0
    invalid_values = 0
    calls = deals = deal_observations = 0
    undated_employees = {}
    revision = hashlib.sha256()
    for batch in rows:
        revision.update((batch['batch_id'] + batch['commit_hash']).encode())
        batch_count = 0
        for record in json.loads(batch['records']):
            values = record['values']
            if material and values.get('material_name') != material:
                continue
            day = business_date(values.get('business_date'))
            if day is None:
                excluded_dates += 1
                if first or last:
                    continue
            if day and ((first and day < first) or (last and day > last)):
                continue
            totals['records'] += 1
            employee_point = None
            if include_undated_employees and day is None:
                name = str(values.get('employee_name') or '').strip() or '未填写员工'
                employee_point = undated_employees.setdefault(name, {
                    'records': 0, 'received_amount': None, 'order_amount': None})
                employee_point['records'] += 1
            is_call = bool(str(values.get('call_duration') or '').strip())
            if is_call:
                calls += 1
            batch_count += 1
            if values.get('employee_name'):
                employees.add(values['employee_name'])
            if day:
                point = daily.setdefault(day.isoformat(), {'received_amount': None, 'order_amount': None, 'records': 0})
                point['records'] += 1
            for key in counts:
                if values.get(key) is None or values.get(key) == '':
                    continue
                try:
                    number = Decimal(str(values[key]))
                    if not number.is_finite():
                        raise InvalidOperation
                except InvalidOperation:
                    invalid_values += 1
                    continue
                totals[key] += number
                if employee_point is not None:
                    employee_point[key] = (employee_point[key] or Decimal(0)) + number
                if is_call and key == 'order_amount':
                    deal_observations += 1
                    if number > 0:
                        deals += 1
                counts[key] += 1
                if day:
                    point[key] = (point[key] or Decimal(0)) + number
        if batch_count:
            batches.append({'batch_id': batch['batch_id'], 'row_count': batch_count, 'created_at': batch['created_at'], 'proposal_id': batch['proposal_id']})
    metrics = {'records': totals['records'], 'employees': len(employees), 'committed_batches': len(batches)}
    if calls:
        metrics.update(call_count=calls, deal_count=deals if deal_observations else None)
    for key in counts:
        metrics[key] = format(totals[key], '.2f') if counts[key] else None
    series = [{'date': day, 'records': item['records'],
               **{key: format(item[key], '.2f') if item[key] is not None else None for key in counts}}
              for day, item in sorted(daily.items())]
    from app.production import production_summary
    production = production_summary(rows, first, last, material)
    result = {'metrics': metrics, 'batches': batches, 'trend': series, 'production': production,
            'data_revision': revision.hexdigest()[:16], 'quality': {'undated_records': excluded_dates, 'invalid_amounts': invalid_values,
            'amount_observations': counts}, 'period': {'start': start, 'end': end}, 'status': 'ready'}
    if include_undated_employees:
        result['undated_employees'] = [
            {'name': name, 'records': point['records'],
             **{key: format(point[key], '.2f') if point[key] is not None else None for key in counts}}
            for name, point in sorted(undated_employees.items())
        ]
    return result


def matches_profile(record, kind):
    production_keys = {'inbound_quantity', 'outbound_quantity', 'loss_quantity', 'loss_rate'}
    sales_keys = {'order_amount', 'received_amount'}
    if kind == 'generic':
        return not ({'purchase_amount'} | production_keys | sales_keys).intersection(record['values'])
    if 'purchase_amount' in record['values']:
        return kind=='purchase'
    if kind=='purchase':
        return False
    keys = production_keys if kind == 'production' else sales_keys
    return bool(keys.intersection(record['values']))


def comparisons(rows, profile, start, end, material, current):
    first, last = period(start, end)
    if not first or not last or first.year < 12:
        return {}
    def prior(day):
        return day.replace(year=day.year-1, day=min(day.day, calendar.monthrange(day.year-1, day.month)[1]))

    def metrics(lo, hi):
        if profile == 'purchase':
            from app.purchases import purchase_summary
            p = purchase_summary(rows, lo.isoformat(), hi.isoformat())
            return {'amount':p['total']} if p['count'] else {}
        data = summarize(rows, lo.isoformat(), hi.isoformat(), material)
        if not data['metrics']['records']:
            return {}
        return data['production']['metrics'] if profile=='production' else data['metrics']

    def compare(old):
        result = {}
        for key in ('records','received_amount','order_amount','avg_loss_rate','amount'):
            if current.get(key) is None or old.get(key) is None:
                continue
            value, base = Decimal(str(current[key])), Decimal(str(old[key]))
            if base:
                result[key] = format(100*(value-base)/abs(base), '.2f')
        return result

    return {'环比':compare(metrics(first-(last-first)-timedelta(days=1), first-timedelta(days=1))),
            '同比':compare(metrics(prior(first),prior(last)))}


def dashboard_facts(rows, start=None, end=None, material=None, profile='auto'):
    """Select a business view without mixing unrelated imported records."""
    decoded = [(dict(batch), json.loads(batch['records'])) for batch in rows]
    available = [kind for kind in ('sales', 'production','purchase','generic')
                 if any(matches_profile(record, kind) for _, records in decoded for record in records)]
    selected = profile
    if selected == 'auto':
        selected = next((kind for _, records in reversed(decoded)
                         for kind in ('purchase','production', 'sales')
                         if any(matches_profile(record, kind) for record in records)), 'generic')
    scoped = []
    for batch, records in decoded:
        selected_records = [record for record in records if matches_profile(record, selected)]
        if selected_records:
            batch['records'] = json.dumps(selected_records)
            scoped.append(batch)
    result = summarize(scoped, start, end, material if selected == 'production' else None,
                       include_undated_employees=selected == 'sales')
    if selected=='purchase':
        from app.purchases import purchase_summary
        result['purchase']=purchase_summary(scoped,start,end)
    if start and end and selected != 'generic':
        current = result['production']['metrics'] if selected == 'production' else result['metrics']
        if selected == 'purchase':
            current = {'amount':result['purchase']['total']} if result['purchase']['count'] else {}
        result['comparisons'] = comparisons(scoped, selected, start, end,
                                            material if selected == 'production' else None, current)
    if profile == 'auto' and selected != 'generic' and 'generic' in available:
        generic = []
        for batch, records in decoded:
            extra = [record for record in records if matches_profile(record, 'generic')]
            if extra:
                generic.append({**batch, 'records': json.dumps(extra)})
        result['generic_summary'] = summarize(generic, start, end)
    if profile == 'auto':
        result['other_businesses'] = [
            dashboard_facts(rows, start, end, None, kind)
            for kind in available if kind not in (selected, 'generic')
        ]
    result.update(profile=selected, available_profiles=available)
    return result


def fact_pack(rows, start, end, dataset):
    first, last = period(start, end)
    if not first or not last:
        raise HTTPException(422, '报告需要完整的开始日期和结束日期')
    if first.year < 2:
        raise HTTPException(422, '该日期范围无法计算历史对比')
    current = summarize(rows, start, end)
    days = (last - first).days + 1
    previous_end = first - timedelta(days=1)
    previous_start = previous_end - timedelta(days=days - 1)
    previous = summarize(rows, previous_start.isoformat(), previous_end.isoformat())
    def prior_year(day):
        return day.replace(year=day.year-1, day=min(day.day, calendar.monthrange(day.year-1, day.month)[1]))
    year_previous = summarize(rows, prior_year(first).isoformat(), prior_year(last).isoformat())
    facts = []
    metrics_to_render = dict(METRICS)
    if current['production']['available']:
        metrics_to_render = {'records': '生产单据数', 'avg_loss_rate': '平均单据损耗率'}
        for summary in (current, previous, year_previous):
            summary['metrics']['avg_loss_rate'] = summary['production']['metrics']['avg_loss_rate']
    for key, label in metrics_to_render.items():
        value, old = current['metrics'][key], previous['metrics'][key]
        if key == 'records':
            value, old = str(value), str(old) if previous['metrics']['records'] else None
        delta = format(Decimal(value) - Decimal(old), '.2f') if value is not None and old is not None else None
        change = format((Decimal(value) - Decimal(old)) / abs(Decimal(old)) * 100, '.2f') if delta is not None and Decimal(old) else None
        yearly = year_previous['metrics'][key]
        if key == 'records':
            yearly = str(yearly) if year_previous['metrics']['records'] else None
        year_delta = format(Decimal(value)-Decimal(yearly), '.2f') if value is not None and yearly is not None else None
        year_change = format((Decimal(value)-Decimal(yearly))/abs(Decimal(yearly))*100, '.2f') if year_delta is not None and Decimal(yearly) else None
        facts.append({'id': key, 'label': label, 'value': value, 'previous': old, 'delta': delta,
                      'change_pct': change, 'year_previous': yearly, 'year_delta': year_delta, 'year_change_pct': year_change,
                      'unit': '条' if key == 'records' else ('%' if key == 'avg_loss_rate' else '客户确认金额单位')})
    return {'dataset': dataset, 'current': current, 'previous_period': previous['period'], 'facts': facts,
            'year_previous_period': year_previous['period'], 'comparison': '前一等长周期及去年同期', 'metric_version': '1.1'}
