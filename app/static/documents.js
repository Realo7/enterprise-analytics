const documentButton=element('button','单据与清洗');documentButton.id='navDocuments';documentButton.hidden=true;document.querySelector('nav').append(documentButton);
const documentPanel=element('section');documentPanel.id='documentPanel';documentPanel.hidden=true;$('workspace').append(documentPanel);
const documentSource=document.createElement('select');documentSource.id='documentSource';const documentTemplates=document.createElement('select');documentTemplates.id='documentTemplate';
const parseButton=element('button','识别单据结构','primary');parseButton.id='parseDocument';
const documentEditor=element('div');documentEditor.id='documentEditor';const documentHistory=element('div');let documentCurrent=null;
documentPanel.append(element('h2','单据解析与清洗确认'),element('p','分离单据信息、商品明细和结算区。先核对范围、合计及计量单位，确认后再进入指标设计或标准字段映射。'),element('label','源文件'),documentSource,element('label','复用已确认解析模板（不会复制旧单号、日期、排除行或修正值）'),documentTemplates,parseButton,documentHistory,documentEditor);
async function loadDocuments(batchId=currentImport){
  document.body.classList.remove('screenMode');view('documentPanel');if(typeof reviewPanel!=='undefined')reviewPanel.hidden=true;
  try{
    const owner=currentUser?.id;const [files,reviews]=await Promise.all([request('/imports'),request('/document-reviews')]);
    if(owner!==currentUser?.id || !token)return;
    documentSource.replaceChildren(...files.items.map(item=>new Option(item.filename+' · '+new Date(item.created_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'}),item.id)));
    if(batchId && files.items.some(item=>item.id===batchId))documentSource.value=batchId;
    documentTemplates.replaceChildren(new Option('自动识别，不套用模板',''));
    for(const item of reviews.items.filter(item=>item.status==='approved'))documentTemplates.append(new Option(`${item.id.slice(0,8)} · 表头${item.body.header_start}行 · ${item.body.row_count}条明细`,item.id));
    documentHistory.replaceChildren(element('h3','解析版本记录'));
    for(const item of reviews.items.filter(item=>item.batch_id===documentSource.value)){const button=element('button',`${item.status==='approved'?'已确认':'草稿'} · ${item.id.slice(0,8)} · ${item.body.row_count}条`);button.onclick=()=>showDocument(item);documentHistory.append(button);}
    documentEditor.replaceChildren();documentCurrent=null;
  }catch(e){message(e.message);}
}
documentButton.onclick=()=>loadDocuments();
const documentFromUpload=element('button','识别单据、核对范围与清洗');documentFromUpload.id='documentFromUpload';documentFromUpload.hidden=true;documentFromUpload.onclick=()=>loadDocuments(currentImport);$('resultPanel').append(documentFromUpload);
documentSource.onchange=()=>loadDocuments(documentSource.value);
parseButton.onclick=async()=>{
  if(!documentSource.value)return message('请先上传文件');
  parseButton.disabled=true;
  try{const owner=currentUser?.id;const review=await request(`/imports/${documentSource.value}/document-reviews`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({template_id:documentTemplates.value || null})});if(owner!==currentUser?.id || !token)return;showDocument(review);message('结构识别完成，请核对明细、结算和公共信息。');}
  catch(e){message(e.message);}finally{parseButton.disabled=false;}
};
function showDocument(review){
  documentCurrent=review;const body=review.body;documentEditor.replaceChildren();const approved=review.status==='approved';
  documentEditor.append(element('h3',`${approved?'已确认':'待确认'}解析版本 ${review.id.slice(0,8)}`),element('p',`明细${body.row_count}条 · 表头第${body.header_start}行起，共${body.header_rows}行 · 明细第${body.detail_start}至${body.detail_end}行`));
  const summary=element('div',undefined,'documentSummary');
  for(const [key,label] of [['detail_amount','明细金额'],['subtotal','原表商品合计'],['freight','运费'],['payable','原表应付'],['calculated_payable','校验应付']])if(body.totals[key]!==undefined)summary.append(element('p',`${label}：${body.totals[key]}`));
  summary.append(element('p','数量按原表单位统计：'+Object.entries(body.quantity_by_unit).map(([unit,value])=>value+unit).join('；')));documentEditor.append(summary);
  const problems=element('div',undefined,'notice');problems.textContent=[...body.quality.blocking.map(item=>`阻断：${item.row?'第'+item.row+'行 ':''}${item.reason}`),...body.quality.warnings,`受限公式已计算${body.quality.resolved_formulas}个，未成功${body.quality.formula_errors.length}个；不执行宏或外部链接。`].join('\n');documentEditor.append(problems);
  const range=element('div',undefined,'documentRange');const controls={};
  for(const [key,title,value] of [['header_start','表头起始行',body.spec.header_start],['header_rows','表头行数（1至4）',body.spec.header_rows],['detail_start','明细起始行（留空自动）',body.spec.detail_start],['detail_end','明细结束行（留空自动）',body.spec.detail_end]]){
    const input=document.createElement('input');input.type='number';input.min=1;input.max=5000;input.value=value??'';input.id='document_'+key;controls[key]=input;const label=element('label',title);label.append(input);range.append(label);
  }
  const exclusions=inputValue((body.spec.excluded_rows || []).join(','),10000);exclusions.id='documentExclusions';const excludeLabel=element('label','额外排除原始行号（逗号分隔）');excludeLabel.append(exclusions);range.append(excludeLabel);documentEditor.append(range);
  const publicRows=[];const publicTable=document.createElement('table');publicTable.append(tableRow(['单据公共信息','内容（关联到每条明细）']));
  for(const key of ['单号','业务日期','供应商','收货单位','仓库','经办人','付款方式','单据类型']){
    const value=inputValue(body.public_fields[key] || '',300);const row=tableRow([key]);const td=document.createElement('td');td.append(value);row.append(td);publicTable.append(row);publicRows.push({key,value,present:key in body.public_fields});
  }
  documentEditor.append(element('h3','公共信息'),publicTable,element('h3','明细列名与空白处理'));
  const names=[],carries=[];const columns=document.createElement('table');columns.append(tableRow(['列号','明细字段名称','对本列向下填充空白']));
  for(let index=0;index<body.source_names.length;index++){
    const name=inputValue(body.fields[index].source_name,120),carry=document.createElement('input');carry.type='checkbox';carry.checked=body.spec.carry_columns.includes(index+1);
    const row=tableRow([index+1]);for(const control of [name,carry]){const td=document.createElement('td');td.append(control);row.append(td);}columns.append(row);names.push(name);carries.push(carry);
  }
  const colWrap=element('div',undefined,'tableWrap');colWrap.append(columns);documentEditor.append(colWrap);
  const derive=document.createElement('input');derive.type='checkbox';derive.checked=body.spec.derive_missing_amount;const deriveLabel=element('label','明细金额缺失时，明确按数量×单价补全（四舍五入保留2位，记录补全位置和规则）');deriveLabel.append(derive);documentEditor.append(deriveLabel);
  const corrections=element('div');const correctionRows=[];
  const addCorrection=(ref='',value='')=>{const line=element('div',undefined,'documentCorrection');const coordinate=inputValue(ref,8),content=inputValue(value,300);coordinate.placeholder='如 H8';content.placeholder='修正后的值';line.append(coordinate,content);corrections.append(line);correctionRows.push({coordinate,content});};
  for(const [ref,value] of Object.entries(body.spec.cell_overrides))addCorrection(ref,value);
  const add=element('button','添加单元格修正');add.onclick=()=>addCorrection();documentEditor.append(element('h3','人工修正（原文件保持不变）'),corrections,add);
  const preview=element('button','按修改重新预览','primary');preview.id='reparseDocument';preview.onclick=async()=>{
    try{
      const spec={header_start:Number(controls.header_start.value),header_rows:Number(controls.header_rows.value),detail_start:controls.detail_start.value?Number(controls.detail_start.value):null,detail_end:controls.detail_end.value?Number(controls.detail_end.value):null,
        excluded_rows:exclusions.value.split(/[,，]/).map(item=>item.trim()).filter(Boolean).map(Number),carry_columns:carries.map((control,index)=>control.checked?index+1:null).filter(Boolean),column_names:names.map(control=>control.value),
        public_fields:Object.fromEntries(publicRows.filter(row=>row.present || row.value.value.trim()).map(row=>[row.key,row.value.value])),cell_overrides:Object.fromEntries(correctionRows.filter(row=>row.coordinate.value.trim()).map(row=>[row.coordinate.value.trim().toUpperCase(),row.content.value])),derive_missing_amount:derive.checked};
      const owner=currentUser?.id;const next=await request(`/imports/${review.batch_id}/document-reviews`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({spec})});if(owner!==currentUser?.id || !token)return;showDocument(next);message('已生成新的解析草稿，旧版本保留。');
    }catch(e){message(e.message);}
  };documentEditor.append(preview);
  const raw=document.createElement('details');raw.append(element('summary','查看原表前30行（含原始行号）'));const rawWrap=element('div',undefined,'tableWrap');const rawTable=document.createElement('table');for(const record of body.raw_preview)rawTable.append(tableRow([record.source_row,...record.values]));rawWrap.append(rawTable);raw.append(rawWrap);documentEditor.append(raw);
  const table=document.createElement('table');table.append(tableRow(['原始行号',...body.fields.map(field=>field.source_name)]));for(const record of body.sample_rows)table.append(tableRow([record.source_row,...record.values]));const tableWrap=element('div',undefined,'tableWrap');tableWrap.append(table);documentEditor.append(element('h3','标准明细预览（最多100行）'),tableWrap,element('p',`自动排除的结算/备注区：${body.footer_rows.map(item=>'第'+item.row+'行').join('、')}；范围内排除：${body.excluded.map(item=>'第'+item.row+'行 '+item.reason).join('、') || '无'}`));
  if(approved){
    for(const control of documentEditor.querySelectorAll('input,select,textarea,button'))control.disabled=true;
    documentEditor.append(element('p','确认说明：'+review.notes));
    const design=element('button','继续AI行业指标设计','primary');design.onclick=async()=>{currentImport=review.batch_id;await loadIndustry();industrySource.value=review.batch_id;};
    const mapping=element('button','使用标准明细进行字段映射');mapping.onclick=async()=>{try{const owner=currentUser?.id;const data=await request(`/imports/${review.batch_id}/prepared`);if(owner!==currentUser?.id || !token)return;view('uploadPanel');render(data);}catch(e){message(e.message);}};
    const exportButton=element('button','导出标准明细CSV');exportButton.onclick=async()=>{try{const owner=currentUser?.id;const response=await fetch(`/api/v1/document-reviews/${review.id}/export`,{headers:{Authorization:`Bearer ${token}`}});if(!response.ok)throw new Error('导出失败，请重新登录后再试');const blob=await response.blob();if(owner!==currentUser?.id || !token)return;const url=URL.createObjectURL(blob);const link=document.createElement('a');link.href=url;link.download='标准明细_'+review.id.slice(0,8)+'.csv';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}catch(e){message(e.message);}};documentEditor.append(design,mapping,exportButton);
  }else{
    const notes=document.createElement('textarea');notes.id='documentConfirmation';notes.placeholder='确认单号、日期、明细范围、金额校验和单位处理方式（至少5字）';notes.maxLength=3000;
    const confirm=element('button','确认解析与清洗口径','primary');confirm.id='approveDocument';confirm.disabled=body.quality.blocking.length>0;
    confirm.onclick=async()=>{try{const owner=currentUser?.id;const saved=await request(`/document-reviews/${review.id}/approve`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({content_hash:review.content_hash,notes:notes.value})});if(owner!==currentUser?.id || !token)return;showDocument(saved);message('解析口径已确认，原文件与当前明细版本已保留。');}catch(e){message(e.message);}};
    documentEditor.append(notes,confirm);
  }
}
document.addEventListener('sessionReset',()=>{documentButton.hidden=true;documentEditor.replaceChildren();documentHistory.replaceChildren();documentSource.replaceChildren();documentTemplates.replaceChildren();documentCurrent=null;});
