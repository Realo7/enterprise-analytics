"""Reviewed, immutable spreadsheet preparation shared by mapping and industry analysis."""
import hashlib
import json
import re
import secrets
from datetime import datetime, timezone
from decimal import Decimal,ROUND_HALF_UP

from fastapi import Depends,HTTPException,Query
from pydantic import BaseModel,ConfigDict,Field

from app.analytics import business_date
from app.database import connect
from app.imports import preview_file,PreviewError
from app.sheet_math import number,resolve_formulas

HEADER_WORDS=('序号','类别','商品名称','品名','物料名称','货品名称','规格','规格型号','单位','数量','单价','进货单价','金额','备注','库位','日期','姓名','实收','工时')
PUBLIC_ALIASES={'单号':'单号','单据编号':'单号','单据号':'单号','入库单号':'单号','采购单号':'单号',
    '进货日期':'业务日期','入库日期':'业务日期','日期':'业务日期','供应商':'供应商','供货单位':'供应商','供货方':'供应商',
    '收货门店':'收货单位','收货单位':'收货单位','收货方':'收货单位','入库仓库':'仓库','仓库':'仓库',
    '经办人':'经办人','业务员':'经办人','付款方式':'付款方式','单据类型':'单据类型'}


def fingerprint(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def tidy(value):return re.sub(r'\s+','',str(value)).replace('（','(').replace('）',')')


class ParseSpec(BaseModel):
    model_config=ConfigDict(extra='forbid')
    header_start:int=Field(ge=1,le=5000)
    header_rows:int=Field(default=1,ge=1,le=4)
    detail_start:int|None=Field(default=None,ge=1,le=5000)
    detail_end:int|None=Field(default=None,ge=1,le=5000)
    excluded_rows:list[int]=Field(default_factory=list,max_length=5000)
    carry_columns:list[int]=Field(default_factory=list,max_length=100)
    column_names:list[str]=Field(default_factory=list,max_length=100)
    public_fields:dict[str,str]=Field(default_factory=dict,max_length=15)
    cell_overrides:dict[str,str]=Field(default_factory=dict,max_length=500)
    derive_missing_amount:bool=False


def header_score(row):
    return sum(any(tidy(value).split('(')[0]==word or tidy(value).endswith(word) for word in HEADER_WORDS) for value in row)


def auto_spec(grid,merges):
    candidates=[i for i,row in enumerate(grid[:30]) if any(str(v).strip() for v in row)]
    if not candidates:raise ValueError('工作表没有有效数据')
    start=max(candidates,key=lambda i:(header_score(grid[i]),sum(bool(str(v).strip()) for v in grid[i]),-i))+1
    # A vertically merged label indicates a multi-row header beginning above the leaf labels.
    for r1,r2,c1,c2 in merges:
        if r1<start<=r2 and r2-r1<4 and header_score(grid[r1-1])>=1:start=r1
    depth=1
    while depth<4 and start+depth<=len(grid):
        next_row=grid[start+depth-1]
        if header_score(next_row)>=2 and sum(number(v) is not None for v in next_row)<2:depth+=1
        else:break
    return ParseSpec(header_start=start,header_rows=depth)


def footer_kind(row):
    first=next((tidy(v) for v in row if str(v).strip()),'')
    if first.startswith(('应付','实付','应付款')):return 'payable'
    if first.startswith(('运费','运输费')):return 'freight'
    if first.startswith(('合计','总计','小计','商品金额合计','货款合计')):return 'subtotal'
    if first.startswith(('备注','说明','金额大写','数量分单位','供货方','收货方','验收','仓管','签字','制单','经办人')):return 'other'
    return None


def parse_document(grid,merges,spec):
    original=[list(row) for row in grid];working=[list(row) for row in grid]
    if spec.header_start+spec.header_rows-1>len(grid):raise ValueError('表头范围超出原表')
    if any(len(str(v))>300 for v in spec.cell_overrides.values()):raise ValueError('单元格修正内容过长')
    from app.sheet_math import coordinates
    for ref,value in spec.cell_overrides.items():
        r,c=coordinates(ref.upper())
        if r>=len(working) or c>=len(working[r]):raise ValueError('修正单元格超出原表')
        working[r][c]=value
    working,formula_info=resolve_formulas(working)
    width=max(len(row) for row in working)
    header_grid=[row+['']*(width-len(row)) for row in working]
    first=spec.header_start;last=first+spec.header_rows-1
    for r1,r2,c1,c2 in merges:
        if first<=r1<=last:
            for r in range(r1,min(r2,last)+1):
                for c in range(c1,c2+1):header_grid[r-1][c-1]=working[r1-1][c1-1]
    names=[]
    for c in range(width):
        labels=[]
        for r in range(first-1,last):
            label=str(header_grid[r][c]).strip()
            if label and label not in labels:labels.append(label)
        names.append(' / '.join(labels) or f'未命名列{c+1}')
    source_names=list(names)
    if spec.column_names:
        if len(spec.column_names)!=width or any(not n.strip() or len(n)>120 for n in spec.column_names):raise ValueError('列名称数量或长度不正确')
        names=[n.strip() for n in spec.column_names]
    public={};public_origins={}
    for r,row in enumerate(working[:first-1],1):
        for c,raw in enumerate(row,1):
            text=str(raw).strip();parts=re.split('[:：]',text,maxsplit=1)
            label=PUBLIC_ALIASES.get(tidy(parts[0]))
            if not label:continue
            value=parts[1].strip() if len(parts)>1 else str(row[c]).strip() if c<len(row) else ''
            if value:
                public[label]=value;public_origins[label]={'row':r,'column':c}
    for key,value in spec.public_fields.items():
        if key not in set(PUBLIC_ALIASES.values()) or len(value)>300:raise ValueError('公共信息字段或长度不正确')
        public[key]=value.strip()
    if public.get('业务日期'):
        day=business_date(public['业务日期'])
        if day:public['业务日期']=day.isoformat()
    public={key:public[key] for key in sorted(public)}
    if any(len(value)>300 for value in public.values()):raise ValueError('公共信息超过300字，请精简原表或明确修正公共字段')
    start=spec.detail_start or last+1
    if start<=last or start>len(grid):raise ValueError('明细开始行必须在表头之后且位于原表内')
    end=spec.detail_end
    natural_end=next((r for r in range(last,len(working)) if footer_kind(working[r])),len(working))
    if end is None:
        end=next((r for r in range(start-1,len(working)) if footer_kind(working[r])),len(working))
    if end<start or end>len(grid):raise ValueError('明细结束行不正确')
    if any(r<start or r>end for r in spec.excluded_rows):raise ValueError('排除行必须位于所选明细范围内')
    if any(c<1 or c>width for c in spec.carry_columns):raise ValueError('向下填充列超出范围')
    fields=[{'column':i+1,'source_name':name,'target':None} for i,name in enumerate(names)]
    for key in public:fields.append({'column':len(fields)+1,'source_name':'单据_'+key,'target':None})
    if len(fields)>100:raise ValueError('明细列与公共信息合计不能超过100列')
    records=[];excluded=[];carry={};blocking=[];warnings=[];derived=[]
    def find(words,exclude=()):
        return next((i for i,name in enumerate(names) if any(word in tidy(name) for word in words) and not any(word in tidy(name) for word in exclude)),None)
    amount_col=find(('金额',),('单价','大写'));qty_col=find(('数量',));price_col=find(('单价',));unit_col=find(('单位',))
    for r in range(start,end+1):
        values=[str(v).strip() for v in working[r-1]]+['']*(width-len(working[r-1]))
        reason='手动排除' if r in spec.excluded_rows else '结算或备注行' if footer_kind(values) else '空白行' if not any(values) else '重复表头' if header_score(values)>=max(2,header_score(source_names)-1) else None
        if reason:excluded.append({'row':r,'reason':reason});continue
        for c in spec.carry_columns:
            if values[c-1]:carry[c]=values[c-1]
            elif c in carry:values[c-1]=carry[c]
        if qty_col is not None and price_col is not None and amount_col is not None:
            qty,price,amount=number(values[qty_col]),number(values[price_col]),number(values[amount_col])
            try:expected=(qty*price).quantize(Decimal('.01'),rounding=ROUND_HALF_UP) if qty is not None and price is not None else None
            except ArithmeticError:
                expected=None;blocking.append({'row':r,'reason':'数量×单价超过可安全计算的数值范围'})
            if amount is None and expected is not None and spec.derive_missing_amount:
                values[amount_col]=format(expected,'.2f');amount=expected;derived.append({'row':r,'column':amount_col+1,'rule':'数量×单价'})
            if amount is None:blocking.append({'row':r,'reason':'明细金额缺失或非数值，请修正或明确勾选数量×单价补全'})
            elif expected is not None and abs(amount-expected)>=Decimal('.01'):blocking.append({'row':r,'reason':'数量×单价与原表金额不一致'})
        records.append({'source_row':r,'values':values+list(public.values())})
    if sum(sum(len(value) for value in row['values']) for row in records)>10000000:raise ValueError('规范化后数据过大，请缩小范围或减少向下填充列')
    if not records:blocking.append({'reason':'没有可确认的明细记录'})
    selected={r['source_row'] for r in records}
    for error in formula_info['formula_errors']:
        if error['row'] in selected and not any(d['row']==error['row'] and d['column']==error['column'] for d in derived):blocking.append(error)
    totals={};footer=[]
    for r,row in enumerate(working,1):
        if r<start or r in selected:continue
        kind=footer_kind(row)
        if not kind:continue
        footer.append({'row':r,'kind':kind})
        if kind in ('subtotal','freight','payable'):
            candidate=number(row[amount_col]) if amount_col is not None and amount_col<len(row) else None
            if candidate is None:candidate=next((number(v) for v in reversed(row) if number(v) is not None),None)
            if candidate is not None:totals[kind]=format(candidate,'.2f')
    amounts=[number(r['values'][amount_col]) for r in records] if amount_col is not None else []
    total=sum(amounts,Decimal(0)) if amounts and all(v is not None for v in amounts) else None
    filtered=bool(spec.excluded_rows) or start!=last+1 or end!=natural_end
    if filtered:warnings.append('本版本包含明细范围筛选，仅逐行校验数量×单价；不把筛选后金额当作整单应付金额对账')
    if total is not None:
        totals['detail_amount']=format(total,'.2f')
        if not filtered and 'subtotal' in totals and abs(total-Decimal(totals['subtotal']))>=Decimal('.01'):blocking.append({'reason':'明细金额合计与原表合计不一致'})
        if not filtered and 'freight' in totals:
            totals['calculated_payable']=format(total+Decimal(totals['freight']),'.2f')
            if 'payable' in totals and abs(total+Decimal(totals['freight'])-Decimal(totals['payable']))>=Decimal('.01'):blocking.append({'reason':'商品金额加运费与应付总额不一致'})
    for error in formula_info['formula_errors']:
        if any(row['row']==error['row'] and row['kind'] in ('subtotal','freight','payable') for row in footer):blocking.append({'row':error['row'],'reason':'结算区公式无法校验，请修正后再确认'})
    units={}
    if qty_col is not None and unit_col is not None:
        for row in records:
            quantity=number(row['values'][qty_col]);unit=row['values'][unit_col] or '未确认单位'
            if quantity is not None:units[unit]=units.get(unit,Decimal(0))+quantity
    if len(units)>1:warnings.append('数量存在多种计量单位，仅按原表单位分别展示，禁止跨单位相加')
    if not public and first>1:warnings.append('未自动识别单据公共信息，请人工补充单号、业务日期等字段')
    if any(spec.cell_overrides):warnings.append('本版本包含人工单元格修正，原文件保留不变')
    return {'spec':spec.model_dump(),'header_start':first,'header_rows':spec.header_rows,'detail_start':start,'detail_end':end,
            'source_names':source_names,'source_signature':fingerprint([source_names,spec.header_rows]),
            'fields':fields,'records':records,'public_fields':public,'public_origins':public_origins,'totals':totals,
            'quantity_by_unit':{k:format(v,'f') for k,v in units.items()},'excluded':excluded,'footer_rows':footer,
            'derived_cells':derived,'quality':{'blocking':blocking,'warnings':warnings,'full_document_reconciliation':not filtered,**formula_info},
            'row_count':len(records),'raw_preview':[{'source_row':i+1,'values':row} for i,row in enumerate(original[:30])]}


def approved_source(db,batch_id,tenant_id):
    row=db.execute("SELECT * FROM document_reviews WHERE batch_id=? AND tenant_id=? AND status='approved' ORDER BY created_at DESC,id DESC LIMIT 1",(batch_id,tenant_id)).fetchone()
    if row is None:return None
    body=json.loads(row['body'])
    return {'review_id':row['id'],'review_hash':row['content_hash'],'fields':body['fields'],'records':body['records'],
            'quality':body['quality'],'public_fields':body['public_fields'],'totals':body['totals'],'spec':body['spec']}


class Draft(BaseModel):
    model_config=ConfigDict(extra='forbid')
    spec:ParseSpec|None=None
    template_id:str|None=None


class Confirm(BaseModel):
    content_hash:str
    notes:str=Field(min_length=5,max_length=3000)


def install_documents(api,root,member):
    with connect(root) as db:
        db.executescript('''CREATE TABLE IF NOT EXISTS document_reviews(
            id TEXT PRIMARY KEY,tenant_id TEXT NOT NULL,batch_id TEXT NOT NULL,status TEXT NOT NULL,
            body TEXT NOT NULL,content_hash TEXT NOT NULL,created_by TEXT NOT NULL,approved_by TEXT,
            notes TEXT,created_at TEXT NOT NULL,confirmed_at TEXT,source_signature TEXT NOT NULL);''')
    def source(db,id_,user):
        row=db.execute('SELECT i.*,p.original FROM imports i JOIN batch_payloads p ON p.batch_id=i.id AND p.tenant_id=i.tenant_id WHERE i.id=? AND i.tenant_id=?',(id_,user['tenant_id'])).fetchone()
        if row is None or (user['role']!='owner' and row['uploader_id']!=user['id']):raise HTTPException(404,'文件不存在')
        preview=json.loads(row['preview'])
        data=preview_file(row['filename'],bytes(row['original']),preview['sheet'],preview['header_row'],capture_grid=True)
        return data['_grid'],data['_merges']
    def public(row):
        body=json.loads(row['body']);records=body.pop('records')
        return {'id':row['id'],'batch_id':row['batch_id'],'status':row['status'],'content_hash':row['content_hash'],'created_at':row['created_at'],
                'approved_by':row['approved_by'],'confirmed_at':row['confirmed_at'],'notes':row['notes'],'body':{**body,'sample_rows':records[:100]}}
    def get(db,id_,user):
        row=db.execute('SELECT * FROM document_reviews WHERE id=? AND tenant_id=?',(id_,user['tenant_id'])).fetchone()
        if row is None:raise HTTPException(404,'解析版本不存在')
        source(db,row['batch_id'],user)
        return row
    @api.get('/api/v1/imports/{id_}/prepared')
    def prepared_preview(id_:str,user=Depends(member)):
        from app.imports import ALIASES
        with connect(root) as db:
            source(db,id_,user)
            prepared=approved_source(db,id_,user['tenant_id'])
            if prepared is None:raise HTTPException(409,'请先确认单据解析口径')
            row=db.execute('SELECT preview FROM imports WHERE id=? AND tenant_id=?',(id_,user['tenant_id'])).fetchone()
            preview=json.loads(row['preview']);fields=[]
            aliases={**ALIASES,'单据_业务日期':'business_date','单据_单号':'business_id','单据_经办人':'employee_name'}
            for field in prepared['fields']:fields.append({**field,'target':aliases.get(field['source_name']),'needs_confirmation':True})
            return {'id':id_,'preparation_id':prepared['review_id'],'preview':{**preview,'fields':fields,'row_count':len(prepared['records']),'sample_rows':prepared['records'][:20],
                    'warnings':['正在使用老板已确认的单据解析版本，公共信息已关联每条明细；结算区不作为明细。']}}
    @api.get('/api/v1/document-reviews/{id_}/export')
    def export_details(id_:str,user=Depends(member)):
        if user['role']!='owner':raise HTTPException(403,'仅老板可导出确认后的标准明细')
        import csv,io
        from fastapi.responses import Response
        with connect(root) as db:row=get(db,id_,user)
        if row['status']!='approved':raise HTTPException(409,'请先确认解析版本')
        value=json.loads(row['body']);buffer=io.StringIO(newline='');writer=csv.writer(buffer)
        def safe(cell):
            text=str(cell)
            return "'"+text if text and text[0] in '=+-@\t\r' and number(text) is None else text
        writer.writerow(['原始行号',*[safe(field['source_name']) for field in value['fields']]])
        for record in value['records']:writer.writerow([record['source_row'],*[safe(cell) for cell in record['values']]])
        return Response(buffer.getvalue().encode('utf-8-sig'),media_type='text/csv',headers={'Content-Disposition':f'attachment; filename="prepared-details-{id_}.csv"'})
    @api.post('/api/v1/imports/{id_}/document-reviews')
    def draft(id_:str,body:Draft,user=Depends(member)):
        try:
            with connect(root) as db:
                grid,merges=source(db,id_,user);spec=body.spec or auto_spec(grid,merges)
                if body.template_id:
                    template=get(db,body.template_id,user)
                    if template['status']!='approved':raise HTTPException(409,'只能复用已确认的解析模板')
                    previous=json.loads(template['body']);detected=auto_spec(grid,merges)
                    reused={**previous['spec'],'header_start':detected.header_start,'detail_start':None,'detail_end':None,'excluded_rows':[], 'public_fields':{},'cell_overrides':{}}
                    spec=ParseSpec.model_validate(reused)
                    check=parse_document(grid,merges,spec)
                    if check['source_signature']!=previous['source_signature']:raise HTTPException(422,'表结构变化，不能直接套用原模板')
                result=parse_document(grid,merges,spec)
                id_review=secrets.token_hex(16);now=datetime.now(timezone.utc).isoformat()
                db.execute('INSERT INTO document_reviews VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(id_review,user['tenant_id'],id_,'draft',json.dumps(result,ensure_ascii=False),fingerprint(result),user['id'],None,None,now,None,result['source_signature']))
                return public(get(db,id_review,user))
        except (ValueError,PreviewError) as exc:raise HTTPException(422,str(exc)) from None
    @api.get('/api/v1/document-reviews')
    def list_reviews(batch_id:str|None=None,user=Depends(member)):
        query='SELECT * FROM document_reviews WHERE tenant_id=?';params=[user['tenant_id']]
        if batch_id:query+=' AND batch_id=?';params.append(batch_id)
        if user['role']!='owner':query+=' AND created_by=?';params.append(user['id'])
        with connect(root) as db:return {'items':[public(row) for row in db.execute(query+' ORDER BY created_at DESC,id DESC LIMIT 100',params)]}
    @api.post('/api/v1/document-reviews/{id_}/approve')
    def approve(id_:str,body:Confirm,user=Depends(member)):
        if user['role']!='owner':raise HTTPException(403,'仅老板可确认解析及清洗口径')
        with connect(root) as db:
            db.execute('BEGIN IMMEDIATE');row=get(db,id_,user)
            if row['status']!='draft' or row['content_hash']!=body.content_hash:raise HTTPException(409,'解析版本已变化或已确认')
            value=json.loads(row['body'])
            if value['quality']['blocking']:raise HTTPException(422,{'message':'存在阻断问题，请修正后重新预览','issues':value['quality']['blocking']})
            db.execute("UPDATE document_reviews SET status='approved',approved_by=?,notes=?,confirmed_at=? WHERE id=?",(user['id'],body.notes,datetime.now(timezone.utc).isoformat(),id_))
            return public(get(db,id_,user))
