function element(tag, text, className) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (className) el.className = className;
  return el;
}
const datasetInput = document.createElement('input');
datasetInput.value = 'default'; datasetInput.maxLength = 60;
const datasetLabel = element('label', '数据集'); datasetLabel.append(datasetInput);
document.querySelector('.periodFilter').prepend(datasetLabel);

async function refreshDashboard() {
  const ownerId = currentUser?.id;
  try {
    const query = new URLSearchParams({dataset: datasetInput.value || 'default'});
    if ($('dashboardStart').value) query.set('start', $('dashboardStart').value);
    if ($('dashboardEnd').value) query.set('end', $('dashboardEnd').value);
    const data = await request(`/dashboard/summary?${query}`);
    const layout = await request(`/dashboard/layout?${new URLSearchParams({dataset:datasetInput.value || 'default'})}`);
    if (ownerId !== currentUser?.id || !token) return;
    const content = $('dashboardPanel').querySelector('.empty'); content.replaceChildren();
    const cards = element('div', undefined, 'metricCards');
    for (const {metric:key,title:label} of layout.cards) {
      const card = element('div'); card.append(element('b', data.metrics[key] ?? '暂无数据'), element('small', label)); cards.append(card);
    }
    content.append(cards, element('p', `数据版本 ${data.data_revision}`, 'muted'));
    if (data.quality.undated_records) content.append(element('p', `有${data.quality.undated_records}条记录缺少有效业务日期，请核对统计范围。`, 'notice'));
    const canvas = document.createElement('canvas'); canvas.width = 1000; canvas.height = 240; canvas.className = 'trendCanvas';
    canvas.setAttribute('aria-label','每日实收金额趋势，具体数字见下方表格'); content.append(element('h3','每日趋势'), canvas);
    const context = canvas.getContext('2d');
    const points = data.trend;
    if (points.length) {
      const max = Math.max(1, ...points.map(p => Math.abs(Number(p.received_amount))));
      context.strokeStyle = '#176f78'; context.lineWidth = 3; context.beginPath();
      points.forEach((point, i) => {
        const x = 35 + i * 920 / Math.max(1, points.length - 1);
        const y = 120 - Number(point.received_amount) / max * 90;
        if (i) context.lineTo(x,y); else context.moveTo(x,y);
        context.fillStyle = '#176f78'; context.fillRect(x-3,y-3,6,6);
      }); context.stroke();
      context.fillStyle='#687f94'; context.font='16px sans-serif';
      context.fillText(points[0].date,25,220); context.fillText(points[points.length-1].date,850,220);
    } else context.fillText('该周期暂无有效日期记录',35,80);
    const wrap = element('div', undefined, 'tableWrap'); const table = document.createElement('table');
    table.append(tableRow(['业务日期','记录数','实收金额','成交金额']));
    for (const point of points) table.append(tableRow([point.date,point.records,point.received_amount,point.order_amount]));
    wrap.append(table); content.append(wrap);
    view('dashboardPanel');
  } catch (e) { message(e.message); }
}
$('navDashboard').onclick = refreshDashboard;
$('refreshDashboard').onclick = refreshDashboard;
const layoutButton=element('button','设置指标顺序与名称'); document.querySelector('.periodFilter').append(layoutButton);
layoutButton.onclick=async()=>{
  try {
    const dataset=datasetInput.value || 'default';
    const current=await request(`/dashboard/layout?${new URLSearchParams({dataset})}`);
    const panel=element('div');
    const inputs=[];
    for(const card of current.cards) {
      const row=element('div'); const title=document.createElement('input'); title.value=card.title; title.maxLength=30;
      const position=document.createElement('input'); position.type='number'; position.min=1; position.max=5; position.value=inputs.length+1;
      row.append(element('span',card.metric),title,position); panel.append(row); inputs.push({card,title,position});
    }
    const save=element('button','保存布局'); save.onclick=async()=>{
      try {
        const positions=inputs.map(i=>Number(i.position.value));
        if(new Set(positions).size!==inputs.length || positions.some(n=>!Number.isInteger(n)||n<1||n>inputs.length)) throw new Error('请填写连续且不重复的顺序');
        const cards=inputs.sort((a,b)=>Number(a.position.value)-Number(b.position.value)).map(i=>({metric:i.card.metric,title:i.title.value}));
        await request('/dashboard/layout',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({dataset,version:current.version,cards})});
        await refreshDashboard();
      }catch(e){message(e.message);}
    }; panel.append(save); $('dashboardPanel').querySelector('.empty').replaceChildren(panel);
  }catch(e){message(e.message);}
};
