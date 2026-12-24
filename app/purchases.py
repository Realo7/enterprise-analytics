"""Purchase dashboard totals use detail amounts, grouped by business date."""
import json
from decimal import Decimal
from app.analytics import business_date, period


def purchase_summary(rows, start, end):
    first,last=period(start,end)
    dates, suppliers, materials, units = {}, {}, {}, set()
    total=Decimal(0)
    count=0
    for batch in rows:
        for entry in json.loads(batch['records']):
            v=entry['values']
            day=business_date(v.get('business_date'))
            if (first and (not day or day<first)) or (last and (not day or day>last)):
                continue
            if v.get('purchase_amount') in ('',None):
                continue
            value=Decimal(v['purchase_amount'])
            total+=value
            count+=1
            for group,key in ((dates,day.isoformat() if day else '未填日期'),
                              (suppliers,v.get('supplier') or '未填供应商'),
                              (materials,v.get('material_name') or '未填商品')):
                group[key]=group.get(key,Decimal(0))+value
            if v.get('unit'):
                units.add(v['unit'])
    def series(group):
        return [{'name':key,'amount':format(amount,'.2f')} for key,amount in sorted(group.items())]
    return {'total':format(total,'.2f'),'count':count,'dates':series(dates),'suppliers':series(suppliers),
            'materials':series(materials),'units':len(units)}
