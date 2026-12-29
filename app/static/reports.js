const reportButton = element('button','经营报告'); reportButton.id='navReports'; reportButton.hidden=currentUser?.role!=='owner';
document.querySelector('nav').append(reportButton);
const reportPanel = element('section'); reportPanel.id='reportPanel'; reportPanel.hidden=true;
$('workspace').append(reportPanel);
reportPanel.append(element('h2','经营报告'));
const teamReportPanel=element('section');teamReportPanel.id='teamReportPanel';
reportPanel.append(teamReportPanel,element('h3','其他入库表格报告'),
  element('p','以下统计排除已转团队日报的批次，自动周月报设置仅适用于本区域。','muted'));
const controls = element('div', undefined, 'periodFilter');
const reportStart = document.createElement('input'); reportStart.type='date';
const reportEnd = document.createElement('input'); reportEnd.type='date';
const reportDataset = document.createElement('input'); reportDataset.value='default';
const reportKind = document.createElement('select');
for (const [value,title] of [['monthly','月报'],['weekly','周报'],['daily','每日事实'],['custom','自选周期']]) {
  const option=element('option',title); option.value=value; reportKind.append(option);
}
const useAI = document.createElement('input'); useAI.type='checkbox'; useAI.checked=true;
const aiLabel=element('label','使用DeepSeek分析汇总事实'); aiLabel.append(useAI);
for (const [title,input] of [['类型',reportKind],['开始日期',reportStart],['结束日期',reportEnd],['数据集',reportDataset]]) {
  const label=element('label',title); label.append(input); controls.append(label);
}
function localDate(date) {
  return `${date.getFullYear()}-${String(date.getMonth()+1).padStart(2,'0')}-${String(date.getDate()).padStart(2,'0')}`;
}
function defaultPeriod() {
  const today=new Date(); let start, end;
  if (reportKind.value==='monthly') { start=new Date(today.getFullYear(),today.getMonth()-1,1); end=new Date(today.getFullYear(),today.getMonth(),0); }
  else if (reportKind.value==='weekly') { end=new Date(today); end.setDate(today.getDate()-((today.getDay()+6)%7)-1); start=new Date(end); start.setDate(end.getDate()-6); }
  else { start=new Date(today); start.setDate(today.getDate()-1); end=new Date(start); }
  reportStart.value=localDate(start); reportEnd.value=localDate(end);
  useAI.disabled=reportKind.value==='daily';
}
defaultPeriod(); reportKind.onchange=defaultPeriod;
const generateReport = element('button','生成报告','primary');
const reloadReports = element('button','刷新历史');
controls.append(aiLabel,generateReport,reloadReports); reportPanel.append(controls);
const quotaInfo=element('p',undefined,'muted'); const reportHistory=element('div'); const reportOutput=element('div');
reportPanel.append(quotaInfo,reportHistory,reportOutput);

async function showReport(id) {
  const ownerId=currentUser?.id;
  const data=await request(`/reports/${id}`);
  if (!token || ownerId!==currentUser?.id) return data;
  reportOutput.replaceChildren();
  if (!data.result) { reportOutput.append(element('p', data.error || '正在生成报告，请稍候…')); return data; }
  reportOutput.append(element('h2',`${data.result.period.start} — ${data.result.period.end}`));
  const engine=data.engine.startsWith('deepseek/') ? 'DeepSeek分析与已校验事实' : (data.engine==='rules_fallback' ? '事实模板（DeepSeek暂不可用）' : '事实模板');
  reportOutput.append(element('p',`${engine} · ${data.result.comparison}`, 'muted'));
  if (data.error) reportOutput.append(element('p',data.error,'notice'));
  for (const block of data.result.blocks) {
    reportOutput.append(element('h3',block.title));
    for (const item of block.items) reportOutput.append(element('p',item.text));
  }
  const details=document.createElement('details'); details.append(element('summary','数字来源与口径版本'));
  const pre=element('pre',JSON.stringify({facts:data.result.facts,batches:data.result.source_batches,revision:data.result.data_revision,previous_period:data.result.previous_period,year_previous_period:data.result.year_previous_period},null,2));
  details.append(pre); reportOutput.append(details);
  return data;
}
async function loadReportHistory() {
  const ownerId=currentUser?.id;
  const data=await request('/reports');
  if (!token || ownerId!==currentUser?.id) return;
  quotaInfo.textContent=`本月手动经营报告剩余${data.quota.remaining}/${data.quota.limit}次，每日事实独立生成。`;
  reportHistory.replaceChildren();
  for (const item of data.items) {
    const button=element('button',`${new Date(item.created_at).toLocaleString()} · ${item.status==='ready'?'已完成':item.status==='failed'?'失败':'生成中'}`);
    button.onclick=()=>showReport(item.id).catch(e=>message(e.message));
    reportHistory.append(button);
  }
}
reportButton.onclick=async()=>{
  if (currentUser?.role!=='owner') return message('仅老板可查看经营报告');
  view('reportPanel'); reviewPanel.hidden=true;
  try { await Promise.all([loadReportHistory(),loadTeamHistory()]); } catch(e) { message(e.message); }
};
reloadReports.onclick=()=>loadReportHistory().catch(e=>message(e.message));
const scheduleButton=element('button','设置自动周报/月报'); controls.append(scheduleButton);
scheduleButton.onclick=async()=>{
  try {
    const current=await request('/report-schedule');
    const enabled=confirm(current.enabled ? '当前已开启自动周月报。确定继续保持开启，取消则关闭。' : '开启后，本地服务运行期间自动生成上一完整周和上一完整月的报告。是否开启？');
    const ai=enabled && useAI.checked;
    if(ai && !confirm('允许自动周月报将汇总事实发送至DeepSeek？')) return;
    await request('/report-schedule',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({enabled,dataset:reportDataset.value,use_ai:ai,consent_aggregates:ai})});
    message(enabled ? '自动周月报已开启，每分钟检查，本地服务需保持运行。' : '自动周月报已关闭。');
  }catch(e){message(e.message);}
};
generateReport.onclick=async()=>{
  const ai=useAI.checked && reportKind.value!=='daily';
  if (ai && !confirm('将本周期汇总指标与前期对比发送至DeepSeek进行分析。是否继续？')) return;
  generateReport.disabled=true;
  const ownerId=currentUser?.id;
  try {
    const result=await request('/reports',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({request_id:crypto.randomUUID(),start:reportStart.value,end:reportEnd.value,dataset:reportDataset.value,kind:reportKind.value,use_ai:ai,consent_aggregates:ai})});
    for(let attempt=0;attempt<60;attempt++) {
      if(!token || currentUser?.id!==ownerId) break;
      const report=await showReport(result.id);
      if(report.status!=='generating') break;
      await new Promise(resolve=>setTimeout(resolve,1000));
    }
    if(token && currentUser?.id===ownerId) await loadReportHistory();
  } catch(e) { message(e.message); }
  finally { generateReport.disabled=false; }
};
$('logout').addEventListener('click',()=>{reportButton.hidden=true;reportOutput.replaceChildren();reportHistory.replaceChildren();});
