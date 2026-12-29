const workflowControls = document.createElement('div');
const notes = document.createElement('textarea'); notes.placeholder = '说明金额含义、日期含义和保留字段，提交老板确认'; notes.rows = 3; notes.maxLength = 2000;
const amountUnit = document.createElement('select');
for (const title of ['元','万元']) { const option=document.createElement('option'); option.value=title; option.textContent=title; amountUnit.append(option); }
const unitLabel=document.createElement('label'); unitLabel.textContent='原表金额单位（确认后入库统一为元）'; unitLabel.append(amountUnit);
const proposeButton = document.createElement('button'); proposeButton.textContent = '提交字段映射审批';
const aiButton = document.createElement('button'); aiButton.textContent = '用DeepSeek建议字段（发送字段名）';
const mappingStatus=document.createElement('p');
mappingStatus.setAttribute('role','status');
mappingStatus.className='mappingStatus';
const mappingActions=document.createElement('div');
proposeButton.className='primary';
workflowControls.className='mappingControls';
mappingActions.className='mappingActions';
mappingActions.append(aiButton,proposeButton);
workflowControls.append(mappingStatus,notes,unitLabel,mappingActions);
$('resultPanel').insertBefore(workflowControls,$('samples').previousElementSibling);
let mappingVersion=0,recommendation=null;
const recommendationInfo=document.createElement('div');
const includeExtra=document.createElement('input');includeExtra.type='checkbox';
workflowControls.insertBefore(recommendationInfo,notes);
const supported=new Set(['calls','orders','inputs','output','done','pending','stock','order_amount','received_amount','purchase_amount','loss_rate','inbound_quantity','outbound_quantity','loss_quantity']);
function planSummary(plan){
  return plan.metrics.map(m=>{
    const ref=plan.fields.find(f=>f.id===(m.numerator||m.group_by));
    return ref?ref.label+' → '+m.label+(m.group_by?'（分类对比）':'') :m.label;
  }).join('、');
}
function showRecommendation(){
  recommendationInfo.replaceChildren();
  if(!recommendation)return;
  const {plan}=recommendation;
  const controls=[...$('fields').querySelectorAll('select')];
  const standard=controls.filter(el=>supported.has(el.value));
  const label=document.createElement('label');
  label.append('行业建议 · '+plan.industry+'　');
  const used=controls.filter(el=>el.value).map(el=>'f'+el.dataset.column);
  const conflict=plan.metrics.some(m=>used.includes(m.group_by)||used.includes(m.numerator));
  if(!standard.length&&plan.metrics.length>1&&!conflict){
    label.append(includeExtra,' 同时审批 '+planSummary(plan)+'。仅汇总单位一致的明细。');
  }else{
    label.append(standard.length?'按标准字段生成大屏 · '+standard.map(el=>fieldLabels[el.value]).join('、'):'生成记录数与批次图');
  }
  recommendationInfo.append(label);
}
async function loadRecommendation(version){
  const query=currentPreparation?'?'+new URLSearchParams({preparation_id:currentPreparation}):'';
  try{
    const data=await request('/imports/'+currentImport+'/recommendation'+query);
    if(version!==mappingVersion)return;
    recommendation=data;
    const date=data.plan.fields.find(f=>f.id===data.plan.date_field);
    const controls=[...$('fields').querySelectorAll('select')];
    const input=controls.find(el=>Number(el.dataset.column)===date?.column);
    if(input&&!input.value&&!controls.some(el=>el.value==='business_date')){
      input.value='business_date';input.closest('tr').lastElementChild.textContent='本地建议';
    }
    showRecommendation();
  }catch{if(version===mappingVersion)recommendationInfo.textContent='行业建议暂不可用，可继续标准映射。';}
}
function purchaseDefaults(fields){
  if(!fields.some(f=>/进货单价|采购单价|采购金额|进货金额/.test(f.source_name)))return {};
  const aliases={'商品名称':'material_name','物料名称':'material_name','规格型号':'specification','单位':'unit',
    '数量':'inbound_quantity','进货数量':'inbound_quantity','入库数量':'inbound_quantity','进货单价':'purchase_price',
    '采购单价':'purchase_price','金额':'purchase_amount','采购金额':'purchase_amount','进货金额':'purchase_amount',
    '库位':'location','仓库':'warehouse','业务日期':'business_date','日期':'business_date','供应商':'supplier','单号':'business_id','经办人':'employee_name'};
  const map={};
  for(const f of fields){
    const key=aliases[f.source_name.replace(/^单据_/,'').replace(/[（(]元[）)]/g,'').trim()];
    if(key&&!Object.values(map).includes(key))map[f.column]=key;
  }
  return map;
}
let purchaseMap={};
const uploadDay=document.createElement('input');
uploadDay.type='date';uploadDay.id='uploadDay';
function todayCN(){return new Date(Date.now()+8*3600000).toISOString().slice(0,10);}
uploadDay.value=uploadDay.max=todayCN();
const dayLabel=document.createElement('label');
dayLabel.append('日报日期（缺失时使用）',uploadDay);
$('uploadPanel').querySelector('.options').append(dayLabel);
document.addEventListener('sessionStarted',()=>{uploadDay.value=uploadDay.max=todayCN();});
Object.assign(fieldLabels,{calls:'通话次数',orders:'成交单数',inputs:'投入量',output:'生产量',done:'已完成任务',pending:'未完成任务',stock:'期末库存'});
const uploadUnit=amountUnit.cloneNode(true);
const reuseTemplate=document.createElement('input');
reuseTemplate.type='checkbox';reuseTemplate.checked=true;
const autoLabel=document.createElement('label');
autoLabel.append(reuseTemplate,' 与已审批模板一致时直接入库');
const uploadLabel=document.createElement('label');
uploadLabel.append('本次金额单位 ',uploadUnit);
$('uploadPanel').querySelector('.options').append(uploadLabel);
autoLabel.className='reuseOption';$('preview').before(autoLabel);
reuseTemplate.onchange=()=>{
  $('preview').textContent=reuseTemplate.checked?'上传并匹配模板':'预览并用 DeepSeek 建议字段';
};
document.addEventListener('sessionReset',()=>{
  uploadUnit.selectedIndex=0;uploadDay.value=uploadDay.max=todayCN();reuseTemplate.checked=true;reuseTemplate.onchange();
});
function startMapping(data){
  mappingVersion++;includeExtra.disabled=false;recommendation=null;recommendationInfo.replaceChildren();includeExtra.checked=true;
  notes.value='';amountUnit.value=data.uploadUnit||'元';
  purchaseMap=purchaseDefaults(data.preview.fields);
  const blocked=!!data.preview.document_candidate&&!currentPreparation;
  aiButton.disabled=proposeButton.disabled=blocked;
  proposeButton.textContent=currentUser.role==='owner'?'提交字段映射审批':'提交老板审批';
  aiButton.textContent='让 DeepSeek 建议字段';
  notes.placeholder='补充说明（选填），例如回款按到账日统计';
  notes.disabled=amountUnit.disabled=false;
  mappingStatus.textContent=blocked?'这张表含单据结构，请联系老板先在单据识别中确认明细。':'核对字段与金额单位后提交审批。未使用的列不会入库。';
  aiButton.hidden=false;
  if(data.filename)$('summary').textContent=data.filename+' · '+$('summary').textContent;
  for(const select of $('fields').querySelectorAll('select')){
    if(purchaseMap[select.dataset.column])select.value=purchaseMap[select.dataset.column];
    const status=select.closest('tr').lastElementChild;
    status.textContent=select.value?'预匹配':'未匹配';
    select.onchange=()=>{showRecommendation();status.textContent=select.value?'手动调整':'不使用';};
  }
}
function lockMapping(lock){
  for(const control of [includeExtra,aiButton,proposeButton,amountUnit,notes,...$('fields').querySelectorAll('select')])control.disabled=lock;
}
function clearMapping(){
  mappingVersion++;currentImport=null;currentPreparation=null;
  $('resultPanel').hidden=true;notes.value='';mappingStatus.textContent='';
}
document.addEventListener('sessionReset',()=>{clearMapping();reviewPanel.replaceChildren();reviewPanel.hidden=true;});
for(const id of ['file','sheet','header'])$(id).addEventListener('input',clearMapping);
$('dropzone').addEventListener('drop',clearMapping);
proposeButton.onclick=async()=>{
  const version=mappingVersion;
  const mappings=[...$('fields').querySelectorAll('select')].map(el=>({column:Number(el.dataset.column),target:el.value||null}));
  const targets=mappings.map(m=>m.target).filter(Boolean);

  const recordCountOnly=!targets.some(target=>supported.has(target));
  const extra=recordCountOnly&&includeExtra.isConnected&&includeExtra.checked&&recommendation?.plan.metrics.length>1;
  if(recordCountOnly && !extra && !confirm('本表没有已确认的金额、数量或损耗指标。是否先提交审批，生成基础记录数与批次图表？未映射字段仅保留在原文件中，可在AI行业分析中另行确认业务指标。'))return;
  if(new Set(targets).size!==targets.length){mappingStatus.textContent='多个表头对应同一个标准字段，请调整后再提交。';return;}
  lockMapping(true);mappingStatus.textContent='正在提交审批…';
  try{
    await request(`/imports/${currentImport}/mapping-proposals`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({
      recommendation:(!recordCountOnly||extra)?recommendation?.hash:undefined,mappings,notes:notes.value.trim()||'无补充说明',amount_unit:amountUnit.value,fallback_day:uploadDay.value||todayCN(),preparation_id:currentPreparation,record_count_only:recordCountOnly
    })});
    if(version!==mappingVersion)return;
    proposeButton.textContent='等待老板审批';
    mappingStatus.textContent='已提交给老板，尚未入库。';
    const link=document.createElement('button');link.textContent='查看审批进度';link.onclick=()=>reviewButton.click();mappingStatus.append(link);
    message('已提交字段映射审批。');
  }catch(e){if(version===mappingVersion){lockMapping(false);mappingStatus.textContent=e.message;}}
};
async function suggestMapping(){
  const version=mappingVersion;
  const pending=loadRecommendation(version);
  lockMapping(true);mappingStatus.textContent='DeepSeek 正在识别字段，请稍候…';
  try{
    const result=await request(`/imports/${currentImport}/ai-mapping`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({send_field_names:true,preparation_id:currentPreparation})});
    if(version!==mappingVersion)return;
    const controls=[...$('fields').querySelectorAll('select')];
    const suggested=new Map(result.mappings.map(m=>[m.column,m.target]));
    const reserved=new Set(Object.values(purchaseMap));
    const used=new Set();
    let count=0;
    for(const el of controls){
      const col=Number(el.dataset.column),ai=suggested.get(col),fixed=purchaseMap[col];
      const value=fixed||ai||el.value;
      if(reserved.has('purchase_amount')&&['order_amount','received_amount'].includes(value)){
        el.value='';el.closest('tr').lastElementChild.textContent='采购单不计销售';continue;
      }
      el.value=value&&!used.has(value)&&(fixed||!reserved.has(value))?value:'';
      if(el.value){used.add(el.value);count++;}
      el.closest('tr').lastElementChild.textContent=!el.value?'不使用':ai===el.value&&!result.local_columns?.includes(col)?'AI 建议':'预匹配';
    }
    aiButton.hidden=true;
    mappingStatus.textContent=(result.local_columns?.length?`本地规则补齐 ${result.local_columns.length} 列。`:'')+`已匹配 ${count} / ${controls.length} 列，核对后点击提交即可。`;
  }catch(e){
    if(version===mappingVersion)aiButton.hidden=false;
    if(version===mappingVersion)mappingStatus.textContent=e.message+'。已保留本地表头预匹配，可核对后提交。';
  }finally{
    await pending;
    if(version===mappingVersion){showRecommendation();lockMapping(false);}
  }
}
aiButton.onclick=suggestMapping;
const reviewButton = document.createElement('button'); reviewButton.textContent = '字段审批';
document.querySelector('nav').append(reviewButton);
const reviewPanel = document.createElement('section'); reviewPanel.hidden = true;reviewPanel.id='mappingReviews';
document.querySelector('nav').addEventListener('click',e=>{
  if(e.target.closest('button')!==reviewButton)reviewPanel.hidden=true;
},true);
document.addEventListener('sessionStarted',()=>{
  reuseTemplate.onchange();
  $('uploadPanel').querySelector('.badge').textContent='优先匹配企业模板';
  $('preview').nextElementSibling.textContent='每次最多 5,000 行、100 列。首次上传或未匹配时，仅向 DeepSeek 发送列号和表头。业务含义变化时请取消勾选，重新送审。';
});
$('workspace').append(reviewPanel);
reviewButton.onclick = async () => {
  if (!token) return message('请先登录');
  const session=token;view('historyPanel');$('historyPanel').hidden=true; reviewPanel.hidden = false; reviewPanel.replaceChildren();
  try {
    const data = await request('/mapping-proposals');
    if(session!==token||reviewPanel.hidden)return;
    const heading=document.createElement('h2');
    heading.textContent=(currentUser.role==='owner'?'字段审批':'我的字段申请')+' · 待审批 '+data.items.filter(i=>i.status==='pending').length;
    reviewPanel.append(heading);
    if (!data.items.length) reviewPanel.textContent = '暂无待查看的字段映射';
    for (const item of data.items) {
      const article = document.createElement('article');
      const heading=document.createElement('h3');
      heading.textContent=item.filename+' · '+item.author_name+' · '+new Date(item.created_at).toLocaleString();
      article.append(heading);
      const text = document.createElement('p');
      text.textContent = `${item.status === 'approved' ? '已确认' : '待老板确认'} · ${item.body.notes} · 原表金额单位 ${item.body.amount_unit || '历史未声明'}`;
      article.append(text);
      if(item.body.fallback_day)article.append(element('p','缺失日期的日报使用 '+item.body.fallback_day,'muted'));
      if(item.body.template_id)text.textContent='已按企业模板自动入库 · 原表金额单位 '+item.body.amount_unit;
      if(item.body.industry)article.append(element('p','行业建议 · '+item.body.industry,'notice'));
      if(item.body.extra_plan)article.append(element('p','一并审批并复用 · '+planSummary(item.body.extra_plan),'notice'));
      else if(item.body.record_count_only)article.append(element('p','基础大屏仅统计已确认的记录数，未定义的金额和业务指标不计算。','notice'));
      for (const mapping of item.body.mappings) {
        const p = document.createElement('p'); const field = item.body.source_fields.find(f => f.column === mapping.column);
        p.textContent = `${field?.source_name || mapping.column} → ${fieldLabels[mapping.target] || (item.body.extra_plan?.metrics.some(m=>[m.group_by,m.numerator].includes('f'+mapping.column))?'行业指标':'不使用')}`; article.append(p);
      }
      reviewPanel.append(article);
      if(item.status==='returned'){
        text.textContent='已退回，请重新选择文件并提交。';
        continue;
      }
      const summary=item.body.document_summary;
      if(summary){
        article.append(element('p',`单据第 ${summary.start}–${summary.end} 行，共 ${summary.rows} 条明细，明细金额 ${summary.totals.detail_amount??'—'}。 ${summary.warnings.join(' ')}`,'notice'));
      }
      if(item.committed_id){
        article.append(element('p',item.committed_id===item.id?'已入库':'本文件已按其他版本入库'));
        continue;
      }
      if(currentUser?.role==='owner'){
        const approve=element('button',item.status==='pending'?'审批通过并生成大屏':'入库并生成大屏','primary');
        const hint=element('p','按当前映射追加到默认数据集，审批后自动打开大屏。','muted');
        approve.onclick=async()=>{
          approve.disabled=true;
          try{
            const r=await request('/mapping-proposals/'+item.id+'/approve',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({content_hash:item.content_hash,publish:true})});
            if(session!==token)return;
            hint.textContent=importMessage(r);
            if(r.daily)dashboardDay.value=r.daily.days.at(-1);
            if(reviewPanel.hidden)return;
            datasetInput.value=r.dataset;materialSelect.value='';
            $('dashboardStart').value=$('dashboardEnd').value='';
            reviewPanel.hidden=true;message(hint.textContent);await refreshDashboard();
          }catch(e){hint.textContent=e.message;approve.disabled=false;}
        };
        article.append(approve,hint);
        if(item.status==='pending'){
          const reject=element('button','退回重填');
          reject.onclick=async()=>{
            if(!confirm('退回后，提交人可以重新选择字段并提交。'))return;
            try{
              await request('/mapping-proposals/'+item.id+'/return',{method:'POST'});
              if(session===token)await reviewButton.onclick();
            }catch(e){hint.textContent=e.message;}
          };
          article.append(reject);
        }
      }
      if (item.status === 'approved' && currentUser.role==='owner') {
        const dataset = document.createElement('input'); dataset.value='default'; dataset.placeholder='数据集名称'; dataset.maxLength=60;
        const mode=document.createElement('select');
        for (const [value,label] of [['append','追加数据'],['snapshot','整表替换当前数据集（老板）']]) { const option=document.createElement('option'); option.value=value; option.textContent=label; mode.append(option); }
        const excluded = document.createElement('input'); excluded.placeholder = '排除合计/备注的原始行号，逗号分隔';
        const commit = document.createElement('button'); commit.textContent = '按已确认映射入库本批次';
        commit.onclick = async () => {
          try {
            const excludedRows = excluded.value.trim() ? excluded.value.split(/[,，]/).map(s => Number(s.trim())) : [];
            if (excludedRows.some(n => !Number.isInteger(n) || n < 1)) throw new Error('请输入有效原始行号');
            const keyText = prompt('业务键字段用逗号分隔，例如 订单编号。请使用能唯一标识业务的字段。留空按独立记录追加。', '');
            if (keyText === null) return;
            const keyNames = {...Object.fromEntries(Object.entries(fieldLabels).map(([key,label])=>[label,key])), '单据编号':'business_id', '订单编号':'business_id','订单/业务编号':'business_id','员工姓名':'employee_name','业务日期':'business_date','成交金额':'order_amount','实收金额':'received_amount'};
            const businessKeyFields = (keyText || '').split(/[,，]/).map(s => keyNames[s.trim()] || s.trim()).filter(Boolean);
            const body={proposal_id: item.id, content_hash: item.content_hash, excluded_rows: excludedRows, business_key_fields: businessKeyFields, dataset:dataset.value,mode:mode.value};
            const preview=await request(`/imports/${item.batch_id}/commit`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...body,dry_run:true})});
            if (preview.duplicate) return message(`该批次此前已入库${preview.row_count}行。`);
            if (!confirm(`本次新增${preview.row_count}行，跳过${preview.skipped_duplicates}行，替换${preview.replaced_batches}个有效批次。确认提交？`)) return;
            const result = await request(`/imports/${item.batch_id}/commit`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({...body,expected_revision:preview.expected_revision}) });
            message(`已入库${result.row_count}行，跳过重复${result.skipped_duplicates || 0}行${result.duplicate ? '（此前已提交，本次未重复入库）' : ''}`);
          } catch (e) { message(e.message); }
        };
        const advanced=element('details');advanced.append(element('summary','高级入库选项'),dataset,mode,excluded,commit);article.append(advanced);
      }
    }
  } catch (e) { message(e.message); }
};
for (const id of ['navUpload', 'navHistory', 'navDashboard', 'logout']) $(id).addEventListener('click', () => { reviewPanel.hidden = true; });
