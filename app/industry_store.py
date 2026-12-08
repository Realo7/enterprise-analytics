"""Formal, version-bound industry datasets with deterministic cleaning and review exports."""
import html
import json
import secrets
from datetime import datetime,timezone,timedelta
from decimal import Decimal

from fastapi import Depends,HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel,ConfigDict,Field

from app.analytics import business_date
from app.database import connect
from app.documents import approved_source
from app.documents import tidy
from app.industry import IndustryPlan,calculate,digest
from app.sheet_math import number


def dataset_id(db,plan_id):
    row=db.execute('SELECT family_id FROM industry_plan_versions WHERE plan_id=?',(plan_id,)).fetchone()
    return 'ai-'+(row['family_id'] if row else plan_id)[:12]


def active(db,tenant_id,dataset):
    return db.execute('SELECT * FROM industry_commits WHERE tenant_id=? AND dataset=? AND active=1 ORDER BY created_at,id',(tenant_id,dataset)).fetchall()


def revision(rows):return digest([(r['id'],r['commit_hash']) for r in rows])[:20]


def clean_records(plan,rows):
    required=set(plan.business_key_fields)
    for metric in plan.metrics:required.update(ref for ref in (metric.numerator,metric.denominator) if ref)
    if plan.date_field:required.add(plan.date_field)
    output=[];issues=[];conversions=0
    for record in rows:
        values=list(record['values']);bad=[]
        for field in plan.fields:
            index=field.column-1
            while len(values)<=index:values.append('')
            raw=str(values[index]).strip();values[index]=raw
            if field.kind=='number':
                numeric=number(raw)
                if numeric is None:
                    if raw or field.id in required:bad.append({'row':record['source_row'],'field':field.label,'reason':'数值缺失或无法解析'})
                    values[index]=''
                else:
                    numeric*=Decimal(field.scale)
                    if numeric.adjusted()>18:bad.append({'row':record['source_row'],'field':field.label,'reason':'换算后数值超限'})
                    values[index]=format(numeric.normalize(),'f')
                    if field.scale!='1':conversions+=1
            elif field.kind=='date':
                date=business_date(raw)
                if date:values[index]=date.isoformat()
                elif raw or field.id in required:bad.append({'row':record['source_row'],'field':field.label,'reason':'日期缺失或无法识别'})
            if field.id in plan.business_key_fields and not values[index]:bad.append({'row':record['source_row'],'field':field.label,'reason':'业务键不能为空'})
        if bad:
            issues.extend(bad)
            if plan.missing_policy=='skip_row':continue
        output.append({'source_row':record['source_row'],'values':values})
    return output,{'issues':issues,'skipped_invalid_rows':len(rows)-len(output),'converted_cells':conversions,'missing_policy':plan.missing_policy}


def check_units(plan,fields,rows):
    unit_col=next((f['column']-1 for f in fields if tidy(f['source_name']).split('/')[-1].split('(')[0] in ('单位','计量单位')),None)
    quantity_cols={f['column'] for f in fields if '数量' in f['source_name'] and not f['source_name'].startswith('单据_')}
    if not quantity_cols:return []
    definitions={f.id:f for f in plan.fields};issues=[]
    for metric in plan.metrics:
        if metric.operation in ('count','distinct_count'):continue
        refs=[ref for ref in (metric.numerator,metric.denominator) if ref]
        if not any(definitions[ref].column in quantity_cols for ref in refs):continue
        if unit_col is None:
            if any(definitions[ref].column in quantity_cols and definitions[ref].unit.strip() in ('','未知','待确认','原单位','原表单位','数量单位') for ref in refs):
                issues.append({'reason':f'指标「{metric.label}」缺少可确认的计量单位，请先确认数量字段单位'})
            continue
        groups={}
        for row in rows:
            values=row['values'];group=values[definitions[metric.group_by].column-1] if metric.group_by else '全部'
            groups.setdefault(group,set()).add(values[unit_col])
        if any(len(units)>1 or '' in units for units in groups.values()):issues.append({'reason':f'指标「{metric.label}」混合或缺失计量单位，请按单位分组或先统一源数据单位'})
    return issues


def dataset_result(db,tenant_id,dataset,start=None,end=None):
    commits=active(db,tenant_id,dataset)
    if not commits:return None
    hashes={row['plan_hash'] for row in commits}
    if len(hashes)!=1:raise HTTPException(409,'数据集中存在不同口径版本，无法混合计算')
    plan_row=db.execute('SELECT * FROM industry_plans WHERE id=? AND tenant_id=?',(commits[-1]['plan_id'],tenant_id)).fetchone()
    plan=IndustryPlan.model_validate_json(plan_row['body'])
    records=[];sources=[]
    for row in commits:
        value=json.loads(row['body']);records.extend(value['records'])
        sources.append({'commit_id':row['id'],'batch_id':row['batch_id'],'review_id':row['review_id'],'review_hash':row['review_hash'],
                        'row_count':len(value['records']),'created_at':row['created_at'],'mode':row['mode'],'quality':value['quality']})
    result=calculate(plan,records,start,end,prepared=True)
    result.update({'industry':plan.industry,'plan_id':plan_row['id'],'plan_hash':plan_row['content_hash'],
                   'source_batch':commits[-1]['batch_id'],'source_batches':sources,'dataset':dataset,'data_revision':revision(commits),'formal':True,
                   'calculation_version':'industry-2'})
    return result


class Commit(BaseModel):
    model_config=ConfigDict(extra='forbid')
    batch_id:str
    review_id:str
    review_hash:str
    mode:str=Field(default='append',pattern='^(append|snapshot)$')
    excluded_rows:list[int]=Field(default_factory=list,max_length=5000)
    dry_run:bool=False
    expected_revision:str|None=None


class Clone(BaseModel):
    model_config=ConfigDict(extra='forbid')
    review_id:str|None=None


def install_industry_store(api,root,member):
    with connect(root) as db:
        db.executescript('''CREATE TABLE IF NOT EXISTS industry_commits(
            id TEXT PRIMARY KEY,tenant_id TEXT NOT NULL,dataset TEXT NOT NULL,plan_id TEXT NOT NULL,plan_hash TEXT NOT NULL,
            batch_id TEXT NOT NULL,review_id TEXT NOT NULL,review_hash TEXT NOT NULL,mode TEXT NOT NULL,active INTEGER NOT NULL,
            commit_hash TEXT NOT NULL,body TEXT NOT NULL,created_by TEXT NOT NULL,created_at TEXT NOT NULL);''')
    def owner(user):
        if user['role']!='owner':raise HTTPException(403,'仅老板可确认行业数据入库及导出口径')
    def get(db,id_,user):
        row=db.execute('SELECT * FROM industry_plans WHERE id=? AND tenant_id=?',(id_,user['tenant_id'])).fetchone()
        if row is None:raise HTTPException(404,'行业口径不存在')
        return row
    @api.post('/api/v1/industry-plans/{id_}/commits')
    def commit(id_:str,body:Commit,user=Depends(member)):
        owner(user)
        body.excluded_rows=sorted(set(body.excluded_rows))
        with connect(root) as db:
            db.execute('BEGIN IMMEDIATE');saved=get(db,id_,user)
            if saved['status']!='approved':raise HTTPException(409,'请先确认指标口径')
            review=db.execute("SELECT * FROM document_reviews WHERE id=? AND tenant_id=? AND batch_id=? AND status='approved'",(body.review_id,user['tenant_id'],body.batch_id)).fetchone()
            if review is None or review['content_hash']!=body.review_hash:raise HTTPException(409,'解析口径未确认或版本不匹配，请重新打开')
            prepared=json.loads(review['body'])
            signature=digest([(field['column'],field['source_name']) for field in prepared['fields']])
            if signature!=saved['source_signature']:raise HTTPException(422,'解析后的字段结构不同，请创建新的指标口径版本')
            plan=IndustryPlan.model_validate_json(saved['body']);dataset=dataset_id(db,id_)
            binding=db.execute('SELECT * FROM industry_plan_preparations WHERE plan_id=?',(id_,)).fetchone()
            if binding:
                sample=db.execute('SELECT body FROM document_reviews WHERE id=? AND tenant_id=?',(binding['review_id'],user['tenant_id'])).fetchone()
                if sample:
                    old_spec=json.loads(sample['body'])['spec']
                    if any(old_spec.get(key)!=prepared['spec'].get(key) for key in ('header_rows','carry_columns','derive_missing_amount')):
                        raise HTTPException(409,'解析规则已变化，请基于当前解析版本复制新的指标口径，不能静默套用旧规则')
            current=active(db,user['tenant_id'],dataset);before=revision(current)
            if body.mode=='append' and any(row['plan_hash']!=saved['content_hash'] for row in current):raise HTTPException(409,'口径版本已变更，请使用快照替换，不能与旧口径混算')
            source_rows=prepared['records'];valid_rows={row['source_row'] for row in source_rows}
            if not set(body.excluded_rows).issubset(valid_rows):raise HTTPException(422,'排除行不属于已确认的明细范围')
            source_rows=[row for row in source_rows if row['source_row'] not in body.excluded_rows]
            records,quality=clean_records(plan,source_rows)
            errors=(quality['issues'] if plan.missing_policy=='reject' else [])+check_units(plan,prepared['fields'],records)
            columns={field.id:field.column-1 for field in plan.fields}
            def key(record):return tuple(record['values'][columns[ref]] for ref in plan.business_key_fields)
            known={};duplicates=0
            if body.mode=='append' and plan.business_key_fields:
                for row in current:
                    for record in json.loads(row['body'])['records']:known[key(record)]=digest(record['values'])
            unique=[]
            for record in records:
                if not plan.business_key_fields:unique.append(record);continue
                business_key=key(record);content=digest(record['values'])
                if business_key in known:
                    if known[business_key]!=content:errors.append({'row':record['source_row'],'reason':'相同业务键内容发生变化，请核对后使用快照替换，不会静默覆盖'})
                    else:duplicates+=1
                else:known[business_key]=content;unique.append(record)
            quality.update({'excluded_source_rows':body.excluded_rows,'skipped_duplicates':duplicates,'business_key_fields':plan.business_key_fields,
                            'unit_scales':{field.id:{'source_unit':field.source_unit,'unit':field.unit,'scale':field.scale} for field in plan.fields if field.scale!='1'}})
            content={'plan_hash':saved['content_hash'],'review_hash':body.review_hash,'records':unique,'mode':body.mode,'quality':quality}
            commit_hash=digest(content)
            existing=db.execute('SELECT * FROM industry_commits WHERE tenant_id=? AND dataset=? AND batch_id=? AND active=1',(user['tenant_id'],dataset,body.batch_id)).fetchall()
            same=next((row for row in existing if row['review_hash']==body.review_hash and row['plan_hash']==saved['content_hash'] and json.loads(row['body'])['quality']['excluded_source_rows']==body.excluded_rows and row['mode']==body.mode),None)
            if body.mode=='snapshot' and same is not None and (len(current)!=1 or current[0]['id']!=same['id']):same=None
            summary={'dataset':dataset,'expected_revision':before,'row_count':len(unique),'skipped_duplicates':duplicates,'replaced_batches':len(current) if body.mode=='snapshot' else 0,
                     'quality':quality,'issues':errors,'blocked':bool(errors),'duplicate':same is not None}
            if same:summary.update({'row_count':len(json.loads(same['body'])['records']),'blocked':False,'issues':[]})
            already_present=body.mode=='append' and bool(records) and duplicates==len(records) and not errors
            if already_present:summary['duplicate']=True
            if body.dry_run:return summary
            if body.expected_revision!=before:raise HTTPException(409,'数据集已变化，请重新预览入库影响')
            if same or already_present:return {**summary,'result':dataset_result(db,user['tenant_id'],dataset)}
            if errors:raise HTTPException(422,{'message':'存在数据清洗或单位问题，未入库','issues':errors})
            if not unique:raise HTTPException(422,'没有可新增的有效记录；未替换或清空历史数据')
            if body.mode=='snapshot':db.execute('UPDATE industry_commits SET active=0 WHERE tenant_id=? AND dataset=? AND active=1',(user['tenant_id'],dataset))
            identifier=secrets.token_hex(16);now=datetime.now(timezone.utc).isoformat()
            content['preparation']={'spec':prepared['spec'],'public_fields':prepared['public_fields'],'totals':prepared['totals']}
            db.execute('INSERT INTO industry_commits VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(identifier,user['tenant_id'],dataset,id_,saved['content_hash'],body.batch_id,body.review_id,body.review_hash,body.mode,1,commit_hash,json.dumps(content,ensure_ascii=False),user['id'],now))
            db.execute('INSERT INTO audit_logs VALUES(?,?,?,?,?,?)',(secrets.token_hex(16),user['tenant_id'],user['id'],'industry.commit',identifier,now))
            return {**summary,'commit_id':identifier,'result':dataset_result(db,user['tenant_id'],dataset)}
    @api.get('/api/v1/industry-data/history')
    def history(dataset:str,user=Depends(member)):
        owner(user)
        with connect(root) as db:
            return {'items':[dict(row) for row in db.execute('SELECT id,dataset,plan_id,plan_hash,batch_id,review_id,mode,active,created_at FROM industry_commits WHERE tenant_id=? AND dataset=? ORDER BY created_at DESC,id DESC',(user['tenant_id'],dataset))]}
    @api.post('/api/v1/industry-plans/{id_}/versions')
    def clone(id_:str,body:Clone|None=None,user=Depends(member)):
        owner(user)
        with connect(root) as db:
            db.execute('BEGIN IMMEDIATE');row=get(db,id_,user)
            if row['status']!='approved':raise HTTPException(409,'只能从已确认口径创建新版本')
            replacement=None
            if body and body.review_id:
                replacement=db.execute("SELECT * FROM document_reviews WHERE id=? AND tenant_id=? AND status='approved'",(body.review_id,user['tenant_id'])).fetchone()
                if not replacement:raise HTTPException(404,'解析版本不存在或未确认')
                definitions=json.loads(replacement['body'])['fields']
                if digest([(field['column'],field['source_name']) for field in definitions])!=row['source_signature']:raise HTTPException(422,'字段结构不同，请重新设计行业方案')
            previous=db.execute('SELECT * FROM industry_plan_versions WHERE plan_id=?',(id_,)).fetchone();family=previous['family_id'] if previous else id_
            latest=db.execute('SELECT MAX(version) FROM industry_plan_versions WHERE family_id=?',(family,)).fetchone()[0] or 1
            if not previous:db.execute('INSERT INTO industry_plan_versions VALUES(?,?,NULL,1)',(id_,family))
            new_id=secrets.token_hex(16);now=datetime.now(timezone.utc).isoformat()
            db.execute('INSERT INTO industry_plans VALUES(?,?,?,?,?,?,?,?,?)',(new_id,user['tenant_id'],replacement['batch_id'] if replacement else row['batch_id'],row['source_signature'],'draft',row['body'],row['content_hash'],None,now))
            db.execute('INSERT INTO industry_plan_versions VALUES(?,?,?,?)',(new_id,family,id_,latest+1))
            binding=db.execute('SELECT * FROM industry_plan_preparations WHERE plan_id=?',(id_,)).fetchone()
            if replacement:db.execute('INSERT INTO industry_plan_preparations VALUES(?,?,?)',(new_id,replacement['id'],replacement['content_hash']))
            elif binding:db.execute('INSERT INTO industry_plan_preparations VALUES(?,?,?)',(new_id,binding['review_id'],binding['review_hash']))
            return {'id':new_id,'version':latest+1,'dataset':'ai-'+family[:12]}
    @api.get('/api/v1/industry-plans/{id_}/agreement')
    def agreement(id_:str,user=Depends(member)):
        owner(user)
        with connect(root) as db:
            row=get(db,id_,user)
            if row['status']!='approved':raise HTTPException(409,'请先确认口径再导出确认单')
            plan=IndustryPlan.model_validate_json(row['body']);approval=json.loads(row['approval'])
            version=db.execute('SELECT version FROM industry_plan_versions WHERE plan_id=?',(id_,)).fetchone()
            binding=db.execute('SELECT * FROM industry_plan_preparations WHERE plan_id=?',(id_,)).fetchone()
            preparation=None
            if binding:preparation=json.loads(db.execute('SELECT body FROM document_reviews WHERE id=? AND tenant_id=?',(binding['review_id'],user['tenant_id'])).fetchone()['body'])
        escape=lambda value:html.escape(str(value),quote=True)
        confirmed_local=datetime.fromisoformat(approval['confirmed_at']).astimezone(timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M:%S')
        labels={field.id:field.label for field in plan.fields}
        text=['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>数据指标口径确认单</title><h1>数据指标口径确认单</h1>',
              '<p>方案：'+escape(plan.industry)+' · 版本 '+str(version['version'] if version else 1)+'</p>',
              '<p>口径编号：'+escape(id_)+'<br>内容哈希：'+escape(row['content_hash'])+'</p>',
              '<p>确认用户：'+escape(approval['approved_by'])+'<br>确认时间（北京时间）：'+escape(confirmed_local)+'<br>确认说明：'+escape(approval['notes'])+'</p>',
              '<h2>字段与计量单位</h2><table border="1"><tr><th>来源列</th><th>字段</th><th>类型</th><th>原单位</th><th>目标单位</th><th>换算倍数</th></tr>']
        for field in plan.fields:text.append('<tr>'+''.join('<td>'+escape(value)+'</td>' for value in (field.column,field.label,field.kind,field.source_unit,field.unit,field.scale))+'</tr>')
        text.append('</table><h2>指标定义</h2>')
        formulas=calculate(plan,[])['metrics']
        for metric in formulas:text.append('<h3>'+escape(metric['label'])+'</h3><p>'+escape(metric['formula'])+'<br>单位：'+escape(metric['unit'])+'<br>分组字段：'+escape(labels.get(metric['group_by'],'无'))+'<br>'+escape(metric['description'])+'</p>')
        text.append('<h2>清洗及重复处理</h2><p>无效值策略：'+escape('阻止入库' if plan.missing_policy=='reject' else '跳过异常整行')+'<br>业务键：'+escape('、'.join(labels[key] for key in plan.business_key_fields) or '未设置；只保证同批次同版本不重复入库')+'</p>')
        if preparation:text.append('<h2>确认的解析范围</h2><p>解析版本：'+escape(binding['review_id'])+'<br>解析哈希：'+escape(binding['review_hash'])+'</p><pre>'+escape(json.dumps(preparation['spec'],ensure_ascii=False,indent=2))+'</pre>')
        text.append('<p>本单记录系统中的已确认配置及版本，不代表第三方电子签章或法律认证。原文件和历史版本保留。</p></html>')
        return HTMLResponse(''.join(text),headers={'Content-Disposition':f'attachment; filename="metric-agreement-{id_}.html"'})
