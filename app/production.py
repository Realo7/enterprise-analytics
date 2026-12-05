"""Production quantities stay separated by material and specification."""
import json
from decimal import Decimal, InvalidOperation


def number(value):
    try:
        result = Decimal(str(value))
        return result if result.is_finite() and result >= 0 else None
    except InvalidOperation:
        return None


def production_summary(rows, first, last, material=None):
    from app.analytics import business_date
    records, options, has_production = [], set(), False
    for batch in rows:
        for record in json.loads(batch['records']):
            value = record['values']
            if not any(key in value for key in ('inbound_quantity', 'outbound_quantity', 'loss_quantity', 'loss_rate')):
                continue
            has_production = True
            day = business_date(value.get('business_date'))
            if (first or last) and day is None:
                continue
            if day and ((first and day < first) or (last and day > last)):
                continue
            name = value.get('material_name') or '未声明物料'
            options.add(name)
            if material and material != name:
                continue
            records.append((value, day))
    groups = {'departments': {}, 'manufacturers': {}, 'materials': {}, 'days': {}}
    rates, skus, inconsistent = [], set(), 0
    totals = {key: Decimal(0) for key in ('inbound_quantity', 'outbound_quantity', 'loss_quantity')}
    counts = dict.fromkeys(totals, 0)
    for values, day in records:
        skus.add((values.get('material_name'), values.get('specification')))
        inbound, loss = number(values.get('inbound_quantity')), number(values.get('loss_quantity'))
        given_rate = number(values.get('loss_rate'))
        rate = loss / inbound if inbound and loss is not None and loss <= inbound else None
        if rate is None and inbound is None:
            rate = given_rate if given_rate is not None and given_rate <= 1 else None
        if rate is not None:
            rates.append(rate)
            if given_rate is not None and abs(rate-given_rate) > Decimal('.0001'):
                inconsistent += 1
        for key in totals:
            quantity = number(values.get(key))
            if quantity is not None:
                totals[key] += quantity
                counts[key] += 1
        for kind, label in [('departments', values.get('department')), ('manufacturers', values.get('manufacturer')),
                            ('materials', values.get('material_name')), ('days', day.isoformat() if day else None)]:
            if label:
                item = groups[kind].setdefault(label, {'count': 0, 'rates': []})
                item['count'] += 1
                if rate is not None:
                    item['rates'].append(rate)
    def average(items):
        return format(sum(items)/len(items)*100, '.2f') if items else None
    breakdown = {}
    for kind, mapping in groups.items():
        breakdown[kind] = [{'name': name, 'records': item['count'], 'avg_loss_rate': average(item['rates'])}
                           for name, item in sorted(mapping.items())]
    homogeneous = len(skus) == 1 and all(next(iter(skus)))
    metrics = {'avg_loss_rate': average(rates), 'records': len(records), 'materials': len(groups['materials']),
               'departments': len(groups['departments']), 'manufacturers': len(groups['manufacturers']),
               'rate_observations': len(rates)}
    for key in totals:
        metrics[key] = format(totals[key], '.2f') if homogeneous and counts[key] == len(records) else None
    return {'available': has_production, 'metrics': metrics, 'groups': breakdown, 'material_options': sorted(options),
            'homogeneous_quantities': bool(homogeneous), 'rate_observations': len(rates), 'inconsistent_rates': inconsistent,
            'rate_definition': '每条有效单据的损耗数量÷入库数量，取算术平均后转为百分数。',
            'quantity_note': '数量合计仅在单一物料和规格下展示，单位沿用原表口径。'}
