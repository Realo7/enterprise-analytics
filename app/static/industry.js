const industryButton=element('button','AI行业分析');industryButton.id='navIndustry';industryButton.hidden=true;
document.querySelector('nav').append(industryButton);
const industryPanel=element('section');industryPanel.id='industryPanel';industryPanel.hidden=true;$('workspace').append(industryPanel);
industryPanel.append(element('h2','让DeepSeek设计行业分析方案'),element('p','选择已上传的表格，说明业务用途。AI建议新字段和最多六个指标；核对名称、单位、公式和待确认事项后再分析。当前按源表全部数据行计算，请先移除合计、备注行，避免重复统计。'));
const industrySource=document.createElement('select');industrySource.id='industrySource';
const industryContext=document.createElement('textarea');industryContext.id='industryContext';industryContext.placeholder='例如：这是维修门店工单，金额为元，工时为小时；希望了解客单价、返修率及不同服务类型表现。勿填写个人信息或商业秘密。';
const industryConsent=document.createElement('input');industryConsent.type='checkbox';industryConsent.id='industryConsent';
const consentLabel=element('label','允许将表头、非空/数字/日期数量及上面的业务说明发送给DeepSeek。不发送明细值；请先检查表头和说明是否含敏感信息。');consentLabel.append(industryConsent);
const industryGenerate=element('button','让DS设计分析方案','primary');industryGenerate.id='industryGenerate';
const industrySaved=element('div');const industryEditor=element('div');industryEditor.id='industryEditor';const industryResult=element('div');industryResult.id='industryResult';
industryPanel.append(element('label','源表格'),industrySource,industryContext,consentLabel,industryGenerate,industrySaved,industryEditor,industryResult);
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
    for(const plan of plans.items){const button=element('button',`${plan.plan.industry} · ${plan.status==='approved'?'已确认':'草稿'} · ${new Date(plan.created_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'})}`);button.onclick=()=>editIndustry(plan);industrySaved.append(button);}
  }catch(e){message(e.message);}
}
industryButton.onclick=loadIndustry;
const industryFromUpload=element('button','让DS设计新字段和指标');industryFromUpload.id='industryFromUpload';industryFromUpload.hidden=true;industryFromUpload.onclick=loadIndustry;$('resultPanel').append(industryFromUpload);
industryGenerate.onclick=async()=>{
  if(!industrySource.value)return message('请先上传并预览表格');
  if(!industryConsent.checked)return message('请先确认发送范围');
  const owner=currentUser?.id;industryGenerate.disabled=true;message('DS正在设计分析方案，通常需要几十秒……');
  try{
    const draft=await request(`/imports/${industrySource.value}/industry-plans`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({context:industryContext.value,consent_structure:true})});
    if(owner!==currentUser?.id || !token)return;
    editIndustry(draft);message('方案草稿已生成，请核对字段、指标公式、单位和待确认项。');
  }catch(e){message(e.message);}finally{industryGenerate.disabled=false;}
};
function inputValue(value,max=100){const input=document.createElement('input');input.value=value??'';input.maxLength=max;return input;}
function choice(options,value){const select=document.createElement('select');for(const [key,label] of options)select.append(new Option(label,key));select.value=value??'';return select;}
const industryOperations=[['count','记录数'],['distinct_count','非空去重计数'],['sum','合计'],['avg','均值'],['min','最小值'],['max','最大值'],['ratio','两列合计之比'],['difference','两列合计之差']];
function editIndustry(draft){
  industryDraft=draft;industryEditor.replaceChildren();industryResult.replaceChildren();
  const plan=draft.plan,approved=draft.status==='approved';
  const name=inputValue(plan.industry);const dateOptions=[['','不按日期筛选'],...plan.fields.map(f=>[f.id,f.label])];
  const date=choice(dateOptions,plan.date_field);industryEditor.append(element('h3',approved?'已确认口径':'核对分析方案'),element('label','行业/方案名称'),name,element('label','业务日期字段'),date);
  const fieldRows=[];const fieldTable=document.createElement('table');fieldTable.append(tableRow(['源列','分析字段名称','类型','原表单位（未知请留空并在确认说明中补充）']));
  for(const f of plan.fields){
    const label=inputValue(f.label,60),kind=choice([['number','数值'],['date','日期'],['category','分类'],['text','文本']],f.kind),unit=inputValue(f.unit,30);
    const original=draft.source_fields?.find(source=>source.column===f.column)?.source_name || '';
    const row=tableRow([`第${f.column}列 · ${original}`]);for(const control of [label,kind,unit]){const td=document.createElement('td');td.append(control);row.append(td);}fieldTable.append(row);fieldRows.push({f,label,kind,unit});
  }
  const fieldWrap=element('div',undefined,'tableWrap');fieldWrap.append(fieldTable);industryEditor.append(fieldWrap,element('h3','指标与计算方式'));
  const options=[['','不使用'],...plan.fields.map(f=>[f.id,f.label])],metricRows=[];
  for(const m of plan.metrics){
    const card=element('article',undefined,'industryMetricEditor');const label=inputValue(m.label,60),op=choice(industryOperations,m.operation),num=choice(options,m.numerator),den=choice(options,m.denominator),group=choice(options,m.group_by),unit=inputValue(m.unit,30);
    const description=document.createElement('textarea');description.value=m.description;description.maxLength=500;
    for(const [title,control] of [['指标名称',label],['计算方式',op],['计算字段/分子',num],['第二字段/分母',den],['按哪个字段分组',group],['结果单位（百分比填%）',unit],['计算口径与限制',description]]){const wrap=element('label',title);wrap.append(control);card.append(wrap);}
    const synchronize=()=>{num.disabled=approved || op.value==='count';den.disabled=approved || !['ratio','difference'].includes(op.value);if(op.value==='count')num.value='';if(!['ratio','difference'].includes(op.value))den.value='';};op.onchange=synchronize;synchronize();
    industryEditor.append(card);metricRows.push({m,label,op,num,den,group,unit,description});
  }
  industryEditor.append(element('p','比率按同一批有效行的两列合计相除，单位为%时乘100；差值按同一批有效行合计相减。平均值的结果单位设为%时，均值乘100（适用于0/1标记或比例小数）。空值/非数字不补零。分组指标只展示组内结果，不自动计算跨组总值。本版本不自动换算计量单位。','notice'));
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
        const edited={...plan,industry:name.value,date_field:date.value || null,fields:fieldRows.map(({f,label,kind,unit})=>({...f,label:label.value,kind:kind.value,unit:unit.value})),metrics:metricRows.map(({m,label,op,num,den,group,unit,description})=>({...m,label:label.value,operation:op.value,numerator:num.value || null,denominator:den.value || null,group_by:group.value || null,unit:unit.value,description:description.value}))};
        const owner=currentUser?.id;const saved=await request(`/industry-plans/${draft.id}/approve`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({plan:edited,expected_hash:draft.content_hash,confirmation_notes:notes.value})});
        if(owner!==currentUser?.id || !token)return;
        editIndustry(saved);await runIndustry(saved,draft.batch_id);
      }catch(e){message(e.message);approve.disabled=false;}
    };industryEditor.append(notes,acknowledgment,approve);
  }
  if(approved){const run=element('button','按此方案分析上方选中的表格','primary');run.onclick=()=>runIndustry(draft,industrySource.value);industryEditor.append(run);}
}
async function runIndustry(draft,batchId){
  try{
    const owner=currentUser?.id;const result=await request(`/industry-plans/${draft.id}/runs`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({batch_id:batchId})});
    if(owner!==currentUser?.id || !token)return;
    industryResult.replaceChildren(element('h3',`已分析${result.row_count}行 · 数据集 ${result.dataset}`));
    for(const metric of result.metrics)industryResult.append(element('p',`${metric.label}：${metric.grouped?'按组展示（无跨组总计）':metric.value===null?'无有效结果':metric.value+metric.unit} · 有效${metric.valid_rows}行 / 缺失或无效${metric.invalid_rows}行`));
    const open=element('button','打开该方案的数据大屏','primary');open.onclick=()=>{datasetInput.value=result.dataset;$('dashboardStart').value='';$('dashboardEnd').value='';refreshDashboard();};industryResult.append(open);
    message('分析完成，结果来自程序计算；可进入大屏查看。新批次是独立分析，不会自动追加旧批次。');
  }catch(e){message(e.message);}
}
document.addEventListener('sessionReset',()=>{industryButton.hidden=true;industryDraft=null;industryEditor.replaceChildren();industryResult.replaceChildren();industrySaved.replaceChildren();industryContext.value='';industryConsent.checked=false;industrySource.replaceChildren();});
