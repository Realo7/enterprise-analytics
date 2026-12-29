let token = null;
const $ = id => document.getElementById(id);
let selectedFile = null;
let currentImport = null;
let currentPreparation = null;
let currentUser = null;
const fieldLabels = { business_id: '订单/业务编号', employee_name: '员工姓名', business_date: '业务日期', order_amount: '成交金额', received_amount: '实收金额', customer_name:'客户姓名', call_duration:'通话时长', follow_up:'是否继续跟进', manufacturer:'生产厂家', material_name:'物料名称', specification:'规格型号', department:'生产部门', inbound_quantity:'入库数量', outbound_quantity:'出库数量', loss_quantity:'损耗数量', loss_rate:'损耗率（小数或%）' };
Object.assign(fieldLabels,{purchase_amount:'采购金额',purchase_price:'采购单价',supplier:'供应商',warehouse:'仓库',location:'库位',unit:'计量单位'});
async function request(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(`/api/v1${path}`, { ...options, headers });
  const data = await response.json();
  if (!response.ok) {
    if (response.status === 401 && token) reset();
    throw new Error(typeof data.detail === 'string' ? data.detail : Array.isArray(data.detail) ? data.detail.map(item=>item.msg).slice(0,4).join('；') : (data.detail?.message || '参数无效或服务返回错误'));
  }
  return data;
}
function importMessage(r){
  return (r.reused_template?'已按企业模板入库 ':'已入库 ')+r.row_count+' 条'+
    (r.daily?'，已生成 '+r.daily.count+' 份日报，等待组长上报。':'，仅计入表格统计，未生成团队日报。');
}
let messageTimer;
function message(text) {
  clearTimeout(messageTimer);
  const status=$('status');
  status.textContent=text;
  if(!text||!token)return;
  const close=document.createElement('button');
  close.type='button';close.textContent='×';close.setAttribute('aria-label','关闭提示');
  close.onclick=()=>message('');
  status.append(close);
  messageTimer=setTimeout(()=>{if(!status.matches(':hover,:focus-within'))message('');},Math.max(6500,text.length*180));
}
function reset() {
  view('uploadPanel');
  message('');$('file').value='';
  token = null; currentUser = null; currentPreparation=null; selectedFile = null; $('password').value = ''; $('file').value = '';
  if ($('navReports')) $('navReports').hidden = true;
  if ($('navIndustry')) $('navIndustry').hidden = true;
  document.body.classList.remove('screenMode');
  document.dispatchEvent(new Event('sessionReset'));
  if ($('reportPanel')) $('reportPanel').hidden = true;
  if (typeof notes !== 'undefined') notes.value = '';
  if (typeof reportOutput !== 'undefined') reportOutput.replaceChildren();
  if (typeof reportHistory !== 'undefined') reportHistory.replaceChildren();
  if (typeof quotaInfo !== 'undefined') quotaInfo.textContent = '';
  $('dashboardPanel').querySelector('.empty').replaceChildren();
  $('fileName').textContent = '拖放表格到此处'; $('fields').replaceChildren();
  $('samples').replaceChildren(); $('history').replaceChildren(); $('resultPanel').hidden = true;
  $('workspace').hidden = true; $('loginPanel').hidden = false; $('logout').hidden = true;
  $('navDashboard').hidden = true; $('identity').textContent = '未登录';
}
function tableRow(values) {
  const tr = document.createElement('tr');
  for (const v of values) { const td = document.createElement('td'); td.textContent = v ?? ''; tr.append(td); }
  return tr;
}
function render(data) {
  currentImport = data.id; currentPreparation=data.preparation_id || null;
  const p = data.preview;
  $('resultPanel').hidden = false;
  $('summary').textContent = `${p.sheet} · 表头第${p.header_row}行 · ${p.row_count}行数据${data.duplicate ? ' · 已存在相同预览记录' : ''}`;
  $('warnings').textContent = p.warnings.join('\n')+(p.document_candidate && !currentPreparation?'\n该表包含单据结构，请点击「识别单据、核对范围与清洗」后继续。':'');
  if(typeof proposeButton!=='undefined')proposeButton.disabled=!!p.document_candidate && !currentPreparation;
  $('fields').replaceChildren(...p.fields.map(f => {
    const tr = tableRow([f.column, f.source_name]);
    const td = document.createElement('td'); const select = document.createElement('select');
    select.dataset.column = f.column;
    for (const [value, text] of [['', '不使用'], ...Object.entries(fieldLabels)]) {
      const option = document.createElement('option'); option.value = value; option.textContent = text; select.append(option);
    }
    select.value = f.target || ''; td.append(select); tr.append(td,document.createElement('td')); return tr;
  }));
  const table = document.createElement('table');
  table.append(tableRow(['原始行号', ...p.fields.map(f => f.source_name)]));
  p.sample_rows.forEach(r => table.append(tableRow([r.source_row, ...r.values])));
  $('samples').replaceChildren(table);
  startMapping(data);
}
function applyUser(me) {
    currentUser = me; $('identity').textContent = `${me.username} · ${me.role === 'owner' ? '老板' : '员工'}`;
    $('loginPanel').hidden = true; $('workspace').hidden = false; $('logout').hidden = false;
    $('navDashboard').hidden = me.role !== 'owner';
    if ($('navReports')) $('navReports').hidden = me.role !== 'owner';
    if ($('navIndustry')) $('navIndustry').hidden = me.role !== 'owner';
    if ($('navDocuments')) $('navDocuments').hidden = me.role !== 'owner';
    if ($('documentFromUpload')) $('documentFromUpload').hidden = me.role !== 'owner';
    if ($('navModelSettings')) $('navModelSettings').hidden = me.role !== 'owner';
    if ($('industryFromUpload')) $('industryFromUpload').hidden = me.role !== 'owner';
    document.dispatchEvent(new Event("sessionStarted"));
}
$('loginForm').addEventListener('submit', async event => {
  event.preventDefault();
  try {
    const result = await request('/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username: $('username').value, password: $('password').value }) });
    token = result.token; $('password').value = '';
    applyUser(await request('/me'));
    message('');
  } catch (e) { message(e.message); }
});
$('logout').onclick = async () => { try { await request('/auth/logout', { method: 'POST' }); } finally { reset(); message('已退出'); } };
$('file').onchange = () => { selectedFile = $('file').files[0]; $('fileName').textContent = selectedFile?.name || '拖放表格到此处'; };
$('dropzone').ondragover = e => e.preventDefault();
$('dropzone').ondrop = e => { e.preventDefault(); selectedFile = e.dataTransfer.files[0]; $('fileName').textContent = selectedFile?.name || '拖放表格到此处'; };
$('preview').onclick = async () => {
  if (!selectedFile) return message('请先选择文件');
  const form = new FormData(); form.append('file', selectedFile);
  const params = new URLSearchParams();
  if ($('sheet').value.trim()) params.set('sheet', $('sheet').value.trim());
  if ($('header').value) params.set('header_row', $('header').value);
  $('preview').disabled = true; message('正在识别，请稍候…');
  const session=token,file=selectedFile,version=mappingVersion;
  const reuse=reuseTemplate.checked,unit=uploadUnit.value,fallback=uploadDay.value||todayCN();
  params.set('fallback_day',fallback);
  uploadDay.disabled=reuseTemplate.disabled=uploadUnit.disabled=true;
  $('resultPanel').hidden=true;
  try {
    const result=await request(`/imports/preview?${params}`,{method:'POST',body:form});
    if(session!==token||file!==selectedFile||$('uploadPanel').hidden||version!==mappingVersion)return;
    if(result.preview.document_candidate){
      const doc=await request('/imports/'+result.id+'/document-reviews',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
      if(session!==token||file!==selectedFile||$('uploadPanel').hidden||version!==mappingVersion)return;
      if(doc.body.quality.blocking.length){
        render({...result,filename:file.name});
        mappingStatus.textContent='明细校验失败，请核对原表或由老板处理单据。';
        return;
      }
      result.preparation_id=doc.id;
      Object.assign(result.preview,{fields:doc.body.fields,sample_rows:doc.body.sample_rows.slice(0,20),
        row_count:doc.body.row_count,warnings:['已自动提取单据明细，审批时一并确认范围。',...doc.body.quality.warnings]});
    }
    result.uploadUnit=unit;
    if(reuse){
      message('正在匹配已审批模板并校验数据…');
      let applied;
      try{
        applied=await request('/imports/'+result.id+'/apply-template',{method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({amount_unit:unit,fallback_day:fallback,preparation_id:result.preparation_id||null})});
      }catch(error){
        if(session!==token||file!==selectedFile||version!==mappingVersion||$('uploadPanel').hidden)return;
        render({...result,filename:file.name});
        mappingStatus.textContent=error.message+'。请核对文件和入库记录，必要时重新送审。';
        message(mappingStatus.textContent);return;
      }
      if(session!==token||file!==selectedFile||version!==mappingVersion||$('uploadPanel').hidden)return;
      if(applied.status==='committed'||applied.status==='duplicate'){
        clearMapping();
        message(applied.message||importMessage(applied));
        if(applied.daily)dashboardDay.value=applied.daily.days.at(-1);
        if(currentUser.role==='owner'&&applied.status==='committed'){
          datasetInput.value=applied.dataset;materialSelect.value='';
          $('dashboardStart').value=$('dashboardEnd').value='';
          await refreshDashboard();
        }
        return;
      }
      if(applied.status==='review'){
        render({...result,filename:file.name});
        mappingStatus.textContent=applied.message;message(applied.message);return;
      }
    }
    render({...result,filename:file.name});
    message('预览完成，请核对字段与原始数据。');
    if(!aiButton.disabled){
      $('resultPanel').scrollIntoView({block:'start'});
      await suggestMapping();
    }
  } catch(e){if(session===token)message(e.message);}
  finally{$('preview').disabled=uploadDay.disabled=reuseTemplate.disabled=uploadUnit.disabled=false;}
};
function view(name) { ['uploadPanel', 'historyPanel', 'dashboardPanel', 'reportPanel', 'industryPanel', 'modelSettingsPanel', 'documentPanel','dailyPanel'].forEach(id => { if ($(id)) $(id).hidden = id !== name; }); $('resultPanel').hidden = true; }
$('navUpload').onclick = () => view('uploadPanel');
$('navHistory').onclick = async () => {
  view('historyPanel');
  try {
    const data = await request('/imports');
    $('history').replaceChildren();
    if (!data.items.length) $('history').textContent = '暂无预览记录';
    for (const item of data.items) {
      const button = document.createElement('button'); button.textContent = `${item.filename} · ${new Date(item.created_at).toLocaleString()}`;
      button.onclick = async () => {
        const session=token,version=++mappingVersion;
        try {
          const detail=await request(`/imports/${item.id}`);
          if(session===token&&version===mappingVersion&&!$('historyPanel').hidden)render(detail);
        } catch(e){if(session===token)message(e.message);}
      };
      const p = document.createElement('p'); p.append(button); $('history').append(p);
    }
  } catch (e) { message(e.message); }
};
$('navDashboard').onclick = async () => { try { const data = await request('/dashboard/summary'); view('dashboardPanel'); const m = data.metrics; $('dashboardPanel').querySelector('.empty').innerHTML = `<div class="metricCards"><div><b>${m.committed_batches}</b><small>已入库批次</small></div><div><b>${m.records}</b><small>已入库记录</small></div><div><b>${m.employees}</b><small>员工数</small></div><div><b>${m.received_amount}</b><small>实收金额</small></div><div><b>${m.order_amount}</b><small>成交金额</small></div></div><p class="muted">数据版本：${data.data_revision}；当前为批次汇总，不跨批次去重。</p>`; } catch (e) { message(e.message); } };
