"""Normalize model suggestions; never approve or persist records."""
import json
from typing import get_args

from app.fields import FieldName
from app.imports import ALIASES

SALES = {
    '员工名': 'employee_name', '客户名': 'customer_name', '客户姓名': 'customer_name',
    '通话时长': 'call_duration', '是否继续跟进': 'follow_up',
    '成交金额': 'order_amount', '回款金额': 'received_amount',
}


def normalize_suggestions(content, fields):
    allowed = set(get_args(FieldName))
    labels = {f['column']: f['source_name'].strip() for f in fields}
    known = {i: SALES[label] for i, label in labels.items() if label in SALES}
    is_sales = 'call_duration' in known.values() and bool(
        {'order_amount', 'received_amount'} & set(known.values()))
    if not is_sales:
        known = {}
    raw = content.strip()
    if raw.startswith('```') and raw.endswith('```'):
        raw = raw[3:-3].strip().removeprefix('json').strip()
    try:
        obj = json.loads(raw)
    except (ValueError, RecursionError):
        obj = None
    items = obj.get('mappings') if isinstance(obj, dict) else obj
    if not isinstance(items, list) or not items:
        if is_sales and len(known) == len(fields) == len(set(known.values())):
            return [dict(column=i, target=v, needs_confirmation=True) for i, v in known.items()], list(known)
        raise ValueError('invalid_mapping')
    if len(items) > 100:
        raise ValueError('invalid_mapping')
    suggestions = {}
    for item in items:
        if not isinstance(item, dict):
            raise ValueError('invalid_mapping')
        col = item.get('column')
        if isinstance(col, str) and col.isascii() and col.isdigit() and len(col) <= 3:
            col = int(col)
        if type(col) is not int or col not in labels or col in suggestions:
            raise ValueError('invalid_mapping')
        target = item.get('target')
        if isinstance(target, str):
            target = ALIASES.get(target.strip(), target.strip())
        if target is not None and (not isinstance(target, str) or target not in allowed):
            target = False
        elif 'target' not in item:
            target = False
        suggestions[col] = target
    if not known and all(v is False for v in suggestions.values()):
        raise ValueError('invalid_mapping')
    reserved = set(known.values())
    used, local, rows = set(), [], []
    for col in labels:
        if col not in suggestions and col not in known:
            continue
        ai = suggestions.get(col) or None
        value = known.get(col, ai)
        if value in used or (col not in known and value in reserved):
            value = None
        if value:
            used.add(value)
            if value != ai:
                local.append(col)
        rows.append(dict(column=col, target=value, needs_confirmation=True))
    return rows, local
