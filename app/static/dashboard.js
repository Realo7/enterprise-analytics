function element(tag, text, className) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (className) el.className = className;
  return el;
}
const datasetInput = document.createElement('input'); datasetInput.value='default'; datasetInput.maxLength=60;
const datasetLabel=element('label','数据集'); datasetLabel.append(datasetInput);
const materialSelect=document.createElement('select'); materialSelect.append(new Option('全部物料',''));
const materialLabel=element('label','物料范围'); materialLabel.append(materialSelect);
const toolbar=document.querySelector('#dashboardPanel .periodFilter'); toolbar.prepend(datasetLabel,materialLabel);
const fullButton=element('button','全屏展示'); const backButton=element('button','返回工作台');
const layoutButton=element('button','设置指标顺序与名称');
toolbar.append(layoutButton,fullButton,backButton);
fullButton.onclick=()=>document.documentElement.requestFullscreen().catch(e=>message(e.message));
backButton.onclick=()=>{document.body.classList.remove('screenMode'); if(document.fullscreenElement) document.exitFullscreen();};

function chartCanvas(container,title) {
  const panel=element('section',undefined,'screenChart'); panel.append(element('h3',title));
  const canvas=document.createElement('canvas'); canvas.width=900;canvas.height=330;
  canvas.setAttribute('aria-label',title);panel.append(canvas);container.append(panel);
  return canvas.getContext('2d');
}
function chartBase(ctx) {
  ctx.clearRect(0,0,900,330);ctx.font='19px Microsoft YaHei';ctx.fillStyle='#b0c6dc';
  ctx.strokeStyle='#203e57';ctx.lineWidth=1;
  for(let y=50;y<=250;y+=50){ctx.beginPath();ctx.moveTo(70,y);ctx.lineTo(860,y);ctx.stroke();}
}
function lineChart(ctx,points,valueKey,color) {
  chartBase(ctx);
  const valid=points.filter(p=>p[valueKey]!==null && Number.isFinite(Number(p[valueKey])));
  if(!valid.length){ctx.fillText('暂无有效数据',300,170);return;}
  const maximum=Math.max(1,...valid.map(p=>Math.abs(Number(p[valueKey]))));
  ctx.strokeStyle=color;ctx.lineWidth=3;ctx.beginPath();
  valid.forEach((p,i)=>{const x=80+i*760/Math.max(1,valid.length-1);const y=250-Number(p[valueKey])/maximum*190;if(i)ctx.lineTo(x,y);else ctx.moveTo(x,y);});ctx.stroke();
  ctx.fillStyle='#afc6df';ctx.fillText(maximum.toFixed(1),8,55);ctx.fillText('0',32,255);
  ctx.fillText(valid[0].date || valid[0].name,70,305);ctx.fillText(valid.at(-1).date || valid.at(-1).name,690,305);
}
function barChart(ctx,items,key,color) {
  chartBase(ctx);
  const values=[...items].sort((a,b)=>Number(b[key]||0)-Number(a[key]||0)).slice(0,7);
  if(!values.length){ctx.fillText('暂无分组数据',300,170);return;}
  const max=Math.max(1,...values.map(p=>Number(p[key]||0)));const width=740/values.length;
  values.forEach((p,i)=>{const h=Number(p[key]||0)/max*180;const x=85+i*width;ctx.fillStyle=color;ctx.fillRect(x,250-h,Math.min(60,width-15),h);ctx.fillStyle='#d8e8f7';ctx.fillText(String(p[key]??'—'),x,240-h);ctx.save();ctx.translate(x,282);ctx.rotate(-0.18);ctx.fillText(p.name.length>8?p.name.slice(0,8)+'…':p.name,0,0);ctx.restore();});
}
function donut(ctx,items) {
  ctx.clearRect(0,0,900,330);const ordered=[...items].sort((a,b)=>b.records-a.records);
  const values=ordered.length>6?[...ordered.slice(0,5),{name:'其他物料',records:ordered.slice(5).reduce((sum,p)=>sum+p.records,0)}]:ordered;
  const total=values.reduce((s,p)=>s+p.records,0); const colors=['#36d8ed','#458ef7','#9177f6','#20c4a1','#f5b356','#e97f95'];let angle=-Math.PI/2;
  values.forEach((p,i)=>{const next=angle+p.records/Math.max(total,1)*Math.PI*2;ctx.beginPath();ctx.arc(220,160,110,angle,next);ctx.arc(220,160,70,next,angle,true);ctx.closePath();ctx.fillStyle=colors[i];ctx.fill();angle=next;ctx.fillRect(435,35+i*43,12,12);ctx.font='19px Microsoft YaHei';ctx.fillStyle='#d5e7f7';ctx.fillText(p.name.slice(0,16),460,48+i*43);ctx.fillText(String(p.records),800,48+i*43);});
  ctx.fillStyle='#f1f8ff';ctx.font='36px Microsoft YaHei';ctx.fillText(String(total),185,165);ctx.font='17px Microsoft YaHei';ctx.fillText('展示单据',182,195);
}
async function refreshDashboard() {
  const ownerId=currentUser?.id;
  try {
    const query=new URLSearchParams({dataset:datasetInput.value || 'default'});
    if($('dashboardStart').value)query.set('start',$('dashboardStart').value);
    if($('dashboardEnd').value)query.set('end',$('dashboardEnd').value);
    if(materialSelect.value)query.set('material',materialSelect.value);
    const data=await request(`/dashboard/summary?${query}`);
    if(!token || ownerId!==currentUser?.id)return;
    const selected=materialSelect.value;materialSelect.replaceChildren(new Option('全部物料',''));
    for(const name of data.production.material_options)materialSelect.append(new Option(name,name));materialSelect.value=selected;
    document.body.classList.add('screenMode');view('dashboardPanel');
    const content=$('dashboardPanel').querySelector('.empty');content.className='empty screenContent';content.replaceChildren();
    const prod=data.production; const isProduction=prod.available;
    const layout=await request(`/dashboard/layout?${new URLSearchParams({dataset:datasetInput.value || 'default',profile:isProduction?'production':'sales'})}`);
    if(!token || ownerId!==currentUser?.id)return;
    layoutButton.dataset.profile=isProduction?'production':'sales';
    $('dashboardPanel').querySelector('h2').textContent=isProduction?'生产运营数据中心':'经营运营数据中心';
    content.append(element('p',`${data.period.start || '全部日期'} 至 ${data.period.end || '全部日期'} · 数据版本 ${data.data_revision}`,'screenTimestamp'));
    const metrics=isProduction?prod.metrics:data.metrics;
    const definitions=layout.cards.map(card=>[card.metric,card.title,card.metric==='avg_loss_rate'?'%':card.metric==='records'?'条':'']);
    const cards=element('div',undefined,'screenMetrics');
    for(const [key,label,unit] of definitions){const card=element('div',undefined,'screenMetric');card.append(element('small',label),element('b',metrics[key]===null?'—':String(metrics[key]??'—')+unit));cards.append(card);}content.append(cards);
    if(isProduction)content.append(element('p',prod.rate_definition+' '+prod.quantity_note+(prod.inconsistent_rates?` 有${prod.inconsistent_rates}条原表损耗率与数量计算不一致。`:''),'screenExplanation'));
    if(isProduction && prod.homogeneous_quantities)content.append(element('p',`当前物料与规格：入库 ${metrics.inbound_quantity ?? '缺失'} · 出库 ${metrics.outbound_quantity ?? '缺失'} · 损耗 ${metrics.loss_quantity ?? '缺失'}（原表计量单位）`,'screenExplanation'));
    const grid=element('div',undefined,'screenGrid');content.append(grid);
    if(isProduction){
      lineChart(chartCanvas(grid,'损耗率趋势 · 单据均值 %'),prod.groups.days,'avg_loss_rate','#37d8ef');
      barChart(chartCanvas(grid,'生产部门 · 单据数 TOP7'),prod.groups.departments,'records','#4c9cff');
      donut(chartCanvas(grid,'物料结构 · 单据占比'),prod.groups.materials);
      barChart(chartCanvas(grid,'生产部门 · 平均单据损耗率 TOP7 %'),prod.groups.departments,'avg_loss_rate','#f5b657');
      barChart(chartCanvas(grid,'生产厂家 · 单据数 TOP7'),prod.groups.manufacturers,'records','#34cdb3');
      lineChart(chartCanvas(grid,'每日业务量 · 单据数'),prod.groups.days,'records','#9a85ff');
    }else{
      lineChart(chartCanvas(grid,'实收金额趋势'),data.trend,'received_amount','#37d8ef');
      lineChart(chartCanvas(grid,'成交金额趋势'),data.trend,'order_amount','#4c9cff');
      lineChart(chartCanvas(grid,'业务记录趋势'),data.trend,'records','#f5b657');
    }
    const details=document.createElement('details');details.append(element('summary','查看指标明细'));
    const table=document.createElement('table');table.append(tableRow(['日期','记录数',isProduction?'平均单据损耗率 %':'实收金额']));
    for(const p of isProduction?prod.groups.days:data.trend)table.append(tableRow([p.name || p.date,p.records,isProduction?p.avg_loss_rate:p.received_amount]));details.append(table);content.append(details);
  }catch(e){message(e.message);}
}
$('navDashboard').onclick=refreshDashboard;$('refreshDashboard').onclick=refreshDashboard;materialSelect.onchange=refreshDashboard;
$('logout').addEventListener('click',()=>document.body.classList.remove('screenMode'));
layoutButton.onclick=async()=>{
  try{
    const dataset=datasetInput.value || 'default';
    const current=await request(`/dashboard/layout?${new URLSearchParams({dataset,profile:layoutButton.dataset.profile || 'sales'})}`);
    const panel=element('div');const inputs=[];
    for(const card of current.cards){
      const row=element('div');const title=document.createElement('input');title.value=card.title;title.maxLength=30;
      const position=document.createElement('input');position.type='number';position.min=1;position.max=current.cards.length;position.value=inputs.length+1;
      row.append(element('label',card.metric),title,position);panel.append(row);inputs.push({card,title,position});
    }
    const save=element('button','保存布局');save.onclick=async()=>{
      try{
        const positions=inputs.map(i=>Number(i.position.value));
        if(new Set(positions).size!==inputs.length || positions.some(n=>!Number.isInteger(n)||n<1||n>inputs.length))throw new Error('请填写连续且不重复的顺序');
        const cards=inputs.sort((a,b)=>Number(a.position.value)-Number(b.position.value)).map(i=>({metric:i.card.metric,title:i.title.value}));
        await request('/dashboard/layout',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({dataset,version:current.version,cards})});
        await refreshDashboard();
      }catch(e){message(e.message);}
    };panel.append(save);$('dashboardPanel').querySelector('.empty').replaceChildren(panel);
  }catch(e){message(e.message);}
};
