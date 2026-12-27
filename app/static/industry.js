const industryButton=element('button','AI行业分析');industryButton.id='navIndustry';industryButton.hidden=true;
document.querySelector('nav').append(industryButton);
const industryPanel=element('section');industryPanel.id='industryPanel';industryPanel.hidden=true;$('workspace').append(industryPanel);
industryPanel.append(element('h2','让DeepSeek设计行业分析方案'),element('p','选择已上传的表格，说明业务用途。AI建议新字段和最多六个指标；核对名称、单位、公式和待确认事项后再分析。请先在「单据与清洗」确认解析版本；正式入库将使用该版本的明细和公共信息。'));
const industrySource=document.createElement('select');industrySource.id='industrySource';
const industryContext=document.createElement('textarea');industryContext.id='industryContext';industryContext.placeholder='例如：这是维修门店工单，金额为元，工时为小时；希望了解客单价、返修率及不同服务类型表现。勿填写个人信息或商业秘密。';
const industryConsent=document.createElement('input');industryConsent.type='checkbox';industryConsent.id='industryConsent';
const consentLabel=element('label','允许将表头、非空/数字/日期数量及上面的业务说明发送给DeepSeek。不发送明细值；请先检查表头和说明是否含敏感信息。');consentLabel.append(industryConsent);
const localGenerate=element('button','本地识别行业与指标（不联网）');
localGenerate.id='localGenerate';
const industryGenerate=element('button','让DS设计分析方案','primary');industryGenerate.id='industryGenerate';
const industryMode=choice([['append','追加到当前数据集'],['snapshot','快照替换当前有效数据']], 'append');industryMode.id='industryCommitMode';
const industryExclusions=inputValue('',10000);industryExclusions.id='industryCommitExclusions';industryExclusions.placeholder='本次额外排除原始行号，逗号分隔';
const industrySaved=element('div');const industryEditor=element('div');industryEditor.id='industryEditor';const industryResult=element('div');industryResult.id='industryResult';
industryPanel.append(element('label','源表格'),industrySource,localGenerate,industryContext,consentLabel,industryGenerate,element('label','正式入库方式'),industryMode,industryExclusions,industrySaved,industryEditor,industryResult);
let industryDraft=null;
async function loadIndustry(){
  document.body.classList.remove('screenMode');view('industryPanel');
  if(typeof reviewPanel!=='undefined')reviewPanel.hidden=true;
  try{
    const owner=currentUser?.id;const [imports,plans]=await Promise.all([request('/imports'),request('/industry-plans')]);
    if(owner!==currentUser?.id || !token)return;
    industrySource.replaceChildren(...imports.items.map(i=>new Option(`${i.filename} · ${new Date(i.created_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'})}`,i.id)));
    if(currentImport && imports.items.some(i=>i.id===currentImport))industrySource.value=currentImport;
    industrySaved.replaceChildren(element('h3','已保存的方案'));
    for(const plan of plans.items){const button=element('button',`${plan.plan.industry} · ${plan.status==='approved'?'已确认':'草稿'} · v${plan.version || 1} · ${new Date(plan.created_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'})}`);button.onclick=()=>editIndustry(plan);industrySaved.append(button);}
  }catch(e){message(e.message);}
}
industryButton.onclick=loadIndustry;
const industryFromUpload=element('button','让DS设计新字段和指标');industryFromUpload.id='industryFromUpload';industryFromUpload.hidden=true;industryFromUpload.onclick=loadIndustry;$('resultPanel').append(industryFromUpload);
industryGenerate.onclick=()=>generatePlan(false);
localGenerate.onclick=()=>generatePlan(true);
async function generatePlan(local){
  const batch=industrySource.value,session=token;
  if(!industrySource.value)return message('请先上传并预览表格');
  if(!local&&!industryConsent.checked)return message('请先确认发送范围');
  if(!local)try{
  const reviews=await request(`/document-reviews?${new URLSearchParams({batch_id:industrySource.value})}`);
  if(!reviews.items.some(item=>item.status==='approved')){message('请先确认源文件解析，再设计指标。');await loadDocuments(industrySource.value);return;}
  }catch(e){message(e.message);return;}
  if(session!==token||batch!==industrySource.value)return;
  const owner=currentUser?.id;localGenerate.disabled=industryGenerate.disabled=true;message(local?'正在本地识别…':'DS正在设计分析方案，通常需要几十秒……');
  try{
    const draft=local?await request(`/imports/${batch}/local-industry-plans`,{method:'POST'}):await request(`/imports/${batch}/industry-plans`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({context:industryContext.value,consent_structure:true})});
    if(owner!==currentUser?.id||!token||session!==token||batch!==industrySource.value)return;
    editIndustry(draft);message('方案草稿已生成，请核对字段、指标公式、单位和待确认项。');
  }catch(e){message(e.message);}finally{localGenerate.disabled=industryGenerate.disabled=false;}
};
function inputValue(value,max=100){const input=document.createElement('input');input.value=value??'';input.maxLength=max;return input;}
function choice(options,value){const select=document.createElement('select');for(const [key,label] of options)select.append(new Option(label,key));select.value=value??'';return select;}
const industryOperations=[['count','记录数'],['distinct_count','非空去重计数'],['sum','合计'],['avg','均值'],['min','最小值'],['max','最大值'],['ratio','两列合计之比'],['difference','两列合计之差']];
function editIndustry(draft){
  industryDraft=draft;industryEditor.replaceChildren();industryResult.replaceChildren();
  const plan=draft.plan,approved=draft.status==='approved';
  const name=inputValue(plan.industry);const dateOptions=[['','不按日期筛选'],...plan.fields.map(f=>[f.id,f.label])];
  const date=choice(dateOptions,plan.date_field);industryEditor.append(element('h3',approved?'已确认口径':'核对分析方案'),element('label','行业/方案名称'),name,element('label','业务日期字段'),date);
  const fieldRows=[];const fieldTable=document.createElement('table');fieldTable.append(tableRow(['源列','分析字段名称','类型','目标计量单位','原始计量单位','乘以换算倍数']));
  for(const f of plan.fields){
    const label=inputValue(f.label,60),kind=choice([['number','数值'],['date','日期'],['category','分类'],['text','文本']],f.kind),unit=inputValue(f.unit,30);
    const original=draft.source_fields?.find(source=>source.column===f.column)?.source_name || '';
    const sourceUnit=inputValue(f.source_unit || '',30),scale=choice([['1','1（不换算）'],['0.01','0.01'],['100','100'],['1000','1000'],['10000','10000']],f.scale || '1');
    const row=tableRow([`第${f.column}列 · ${original}`]);for(const control of [label,kind,unit,sourceUnit,scale]){const td=document.createElement('td');td.append(control);row.append(td);}fieldTable.append(row);fieldRows.push({f,label,kind,unit,sourceUnit,scale});
  }
  const missing=choice([['reject','发现缺失/异常则阻止入库'],['skip_row','明确跳过存在异常的整行']],plan.missing_policy || 'reject');
  const businessKeys=choice(plan.fields.map(f=>[f.id,f.label]),'');businessKeys.multiple=true;businessKeys.size=Math.min(5,plan.fields.length);for(const option of businessKeys.options)option.selected=(plan.business_key_fields || []).includes(option.value);
  industryEditor.append(element('label','缺失和异常值处理'),missing,element('label','业务唯一键（按住Ctrl可多选，如单号＋商品编码；不选则不做跨文件记录去重）'),businessKeys);
  const fieldWrap=element('div',undefined,'tableWrap');fieldWrap.append(fieldTable);industryEditor.append(fieldWrap,element('h3','指标与计算方式'));
  const options=[['','不使用'],...plan.fields.map(f=>[f.id,f.label])],metricRows=[];
  for(const m of plan.metrics){
    const card=element('article',undefined,'industryMetricEditor');const label=inputValue(m.label,60),op=choice(industryOperations,m.operation),num=choice(options,m.numerator),den=choice(options,m.denominator),group=choice(options,m.group_by),unit=inputValue(m.unit,30);
    const description=document.createElement('textarea');description.value=m.description;description.maxLength=500;
    for(const [title,control] of [['指标名称',label],['计算方式',op],['计算字段/分子',num],['第二字段/分母',den],['按哪个字段分组',group],['结果单位（百分比填%）',unit],['计算口径与限制',description]]){const wrap=element('label',title);wrap.append(control);card.append(wrap);}
    const synchronize=()=>{num.disabled=approved || op.value==='count';den.disabled=approved || !['ratio','difference'].includes(op.value);if(op.value==='count')num.value='';if(!['ratio','difference'].includes(op.value))den.value='';};op.onchange=synchronize;synchronize();
    const chartHint=element('p',undefined,'notice');
    const suggestChart=()=>{
      const by=fieldRows.find(row=>row.f.id===group.value);
      chartHint.textContent='推荐图表 · '+(by?(by.kind.value==='date'?'日期趋势折线图':'分类对比条形图'):date.value?'指标卡与每日趋势':'指标卡')+'，实际展示取决于有效数据。';
    };
    group.onchange=suggestChart;date.addEventListener('change',suggestChart);
    fieldRows.forEach(row=>row.kind.addEventListener('change',suggestChart));
    suggestChart();card.append(chartHint);
    industryEditor.append(card);metricRows.push({m,label,op,num,den,group,unit,description});
  }
  industryEditor.append(element('p','比率按同一批有效行的两列合计相除，单位为%时乘100；差值按同一批有效行合计相减。平均值的结果单位设为%时，均值乘100（适用于0/1标记或比例小数）。空值/非数字不补零。分组指标只展示组内结果，不自动计算跨组总值。单位仅按上方明确确认的倍数换算；混合计量单位的数量不能直接汇总。','notice'));
  if(plan.questions.length){const list=document.createElement('ul');for(const q of plan.questions)list.append(element('li',q));industryEditor.append(element('h3','待核对事项（请逐项在确认说明中回答）'),list);}
  if(approved){
    for(const control of industryEditor.querySelectorAll('input,select,textarea'))control.disabled=true;
    industryEditor.append(element('p',`确认说明：${draft.approval?.notes || ''}`));
  }else{
    const notes=document.createElement('textarea');notes.id='industryConfirmation';notes.placeholder='说明业务日期、单位、每行含义、指标用途，并回答上面的待确认问题（至少5个字）。';notes.maxLength=3000;
    const acknowledged=document.createElement('input');acknowledged.type='checkbox';acknowledged.id='industryAcknowledged';
    const acknowledgment=element('label','我已核对源列、数值类型、单位及每项计算公式，已在说明中处理待确认事项。');acknowledgment.append(acknowledged);
    const approve=element('button','确认口径并分析本批次','primary');approve.id='industryApprove';
    approve.onclick=async()=>{
      if(!acknowledged.checked)return message('请核对方案并勾选确认');
      approve.disabled=true;
      try{
        const edited={...plan,industry:name.value,date_field:date.value || null,missing_policy:missing.value,business_key_fields:[...businessKeys.selectedOptions].map(option=>option.value),fields:fieldRows.map(({f,label,kind,unit,sourceUnit,scale})=>({...f,label:label.value,kind:kind.value,unit:unit.value,source_unit:sourceUnit.value,scale:scale.value})),metrics:metricRows.map(({m,label,op,num,den,group,unit,description})=>({...m,label:label.value,operation:op.value,numerator:num.value || null,denominator:den.value || null,group_by:group.value || null,unit:unit.value,description:description.value}))};
        const owner=currentUser?.id;const saved=await request(`/industry-plans/${draft.id}/approve`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({plan:edited,expected_hash:draft.content_hash,confirmation_notes:notes.value})});
        if(owner!==currentUser?.id || !token)return;
        editIndustry(saved);await runIndustry(saved,draft.batch_id);
      }catch(e){message(e.message);approve.disabled=false;}
    };industryEditor.append(notes,acknowledgment,approve);
  }
  if(approved){
    const run=element('button','按此口径预览正式入库','primary');run.id='industryCommit';run.onclick=()=>runIndustry(draft,industrySource.value);
    const exportButton=element('button','导出口径确认单');exportButton.onclick=()=>downloadAgreement(draft);
    const next=element('button','复制为新口径版本');next.onclick=async()=>{try{const owner=currentUser?.id;const reviews=await request(`/document-reviews?${new URLSearchParams({batch_id:industrySource.value})}`);const prepared=reviews.items.find(item=>item.status==='approved');const created=await request(`/industry-plans/${draft.id}/versions`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({review_id:prepared?.id || null})});const list=await request('/industry-plans');if(owner!==currentUser?.id || !token)return;editIndustry(list.items.find(item=>item.id===created.id));message('已创建新草稿；旧口径及历史数据保持原版本。');}catch(e){message(e.message);}};
    const history=element('button','查看正式入库记录');history.onclick=async()=>{try{const owner=currentUser?.id;const data=await request(`/industry-data/history?${new URLSearchParams({dataset:draft.dataset})}`);if(owner!==currentUser?.id || !token)return;industryResult.replaceChildren(element('h3','正式入库记录'));for(const item of data.items)industryResult.append(element('p',`${item.active?'当前有效':'历史保留'} · ${item.mode} · ${item.batch_id.slice(0,8)} · 口径${item.plan_hash.slice(0,8)} · ${new Date(item.created_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'})}`));}catch(e){message(e.message);}};
    industryEditor.append(run,exportButton,next,history);
  }
}
async function downloadAgreement(draft){
  try{const owner=currentUser?.id;const response=await fetch(`/api/v1/industry-plans/${draft.id}/agreement`,{headers:{Authorization:`Bearer ${token}`}});if(!response.ok)throw new Error('确认单下载失败，请重新登录后再试');const blob=await response.blob();if(owner!==currentUser?.id || !token)return;const url=URL.createObjectURL(blob);const link=document.createElement('a');link.href=url;link.download=`指标口径确认单_v${draft.version || 1}_${draft.id.slice(0,8)}.html`;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}catch(e){message(e.message);}
}
async function runIndustry(draft,batchId){
  try{
    const owner=currentUser?.id;const reviews=await request(`/document-reviews?${new URLSearchParams({batch_id:batchId})}`);const review=reviews.items.find(item=>item.status==='approved');
    if(!review){message('请先在单据与清洗中确认本批次解析范围。');await loadDocuments(batchId);return;}
    const body={batch_id:batchId,review_id:review.id,review_hash:review.content_hash,mode:industryMode.value,excluded_rows:industryExclusions.value.split(/[,，]/).map(item=>item.trim()).filter(Boolean).map(Number)};
    const preview=await request(`/industry-plans/${draft.id}/commits`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...body,dry_run:true})});
    if(owner!==currentUser?.id || !token)return;
    if(preview.blocked){industryResult.replaceChildren(element('h3','存在问题，尚未入库'));for(const issue of preview.issues)industryResult.append(element('p',`${issue.row?'第'+issue.row+'行 ':''}${issue.field || ''} ${issue.reason}`));return;}
    if(!preview.duplicate && !confirm(`正式入库${preview.row_count}行，跳过重复${preview.skipped_duplicates}行，跳过异常${preview.quality.skipped_invalid_rows}行，替换${preview.replaced_batches}个当前有效批次。确认执行？`))return;
    const saved=await request(`/industry-plans/${draft.id}/commits`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...body,expected_revision:preview.expected_revision})});
    if(owner!==currentUser?.id || !token)return;const result=saved.result;
    industryResult.replaceChildren(element('h3',`当前有效${result.row_count}行 · 数据集 ${result.dataset}`));
    for(const metric of result.metrics)industryResult.append(element('p',`${metric.label}：${metric.grouped?'按组展示':metric.value===null?'无有效结果':metric.value+metric.unit} · 有效${metric.valid_rows}行 / 无效${metric.invalid_rows}行`));
    const open=element('button','打开该方案的数据大屏','primary');open.onclick=()=>{datasetInput.value=result.dataset;$('dashboardStart').value='';$('dashboardEnd').value='';refreshDashboard();};industryResult.append(open);
    message(saved.duplicate?'本次数据已存在，未重复增加。':'正式入库完成，原文件、解析口径、指标口径及清洗结果均已记录。');
  }catch(e){message(e.message);}
}
document.addEventListener('sessionReset',()=>{industryButton.hidden=true;industryDraft=null;industryEditor.replaceChildren();industryResult.replaceChildren();industrySaved.replaceChildren();industryContext.value='';industryConsent.checked=false;industrySource.replaceChildren();industryExclusions.value='';industryMode.value='append';});

industrySource.addEventListener('change',()=>{industryExclusions.value='';});
