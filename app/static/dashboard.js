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
const layoutButton=element('button','配置表格指标卡');
toolbar.append(layoutButton,fullButton,backButton);
fullButton.onclick=()=>document.documentElement.requestFullscreen().catch(e=>message(e.message));
backButton.onclick=()=>{
  document.body.classList.remove('screenMode');
  if(document.fullscreenElement)document.exitFullscreen();
  $('navUpload').click();
  window.scrollTo(0,0);
};

const chartObserver=new ResizeObserver(entries=>{
  for(const {target} of entries){
    const canvas=target.querySelector('canvas');const rect=target.getBoundingClientRect();
    if(!canvas || rect.width<1 || rect.height<1)continue;
    const ratio=window.devicePixelRatio || 1;
    canvas.width=Math.round(rect.width*ratio);canvas.height=Math.round(rect.height*ratio);
    const ctx=canvas.getContext('2d');ctx.setTransform(ratio,0,0,ratio,0,0);
    canvas.draw?.();
  }
});
function chartCanvas(container,title) {
  const panel=element('section',undefined,'screenChart');panel.dataset.title=title;panel.append(element('h3',title));
  const plot=element('div',undefined,'chartPlot');const canvas=document.createElement('canvas');
  canvas.setAttribute('aria-label',title);plot.append(canvas);panel.append(plot);container.append(panel);
  chartObserver.observe(plot);return canvas.getContext('2d');
}
function chartSize(ctx){const box=ctx.canvas.parentElement.getBoundingClientRect();return {w:box.width,h:box.height};}
function chartBase(ctx) {
  const {w,h}=chartSize(ctx);ctx.clearRect(0,0,w,h);ctx.font='12px system-ui, Microsoft YaHei';
  ctx.fillStyle='#b0c6dc';ctx.strokeStyle='#35363d';ctx.lineWidth=1;
  const top=22,bottom=h-30,left=44,right=w-16;
  for(let n=0;n<=4;n++){const y=top+(bottom-top)*n/4;ctx.beginPath();ctx.moveTo(left,y);ctx.lineTo(right,y);ctx.stroke();}
  return {w,h,top,bottom,left,right};
}
function lineChart(ctx,points,valueKey,color) {
  registerSeries(ctx,points,valueKey,color,'line');
  ctx.canvas.draw=()=>lineChart(ctx,points,valueKey,color);
  const {w,h,top,bottom,left,right}=chartBase(ctx);
  const valid=points.filter(p=>p[valueKey]!==null && Number.isFinite(Number(p[valueKey])));
  if(!valid.length){ctx.fillText('暂无有效数据',left,h/2);return;}
  const maximum=Math.max(1,...valid.map(p=>Number(p[valueKey]))),minimum=Math.min(0,...valid.map(p=>Number(p[valueKey])));
  const positions=valid.map((p,i)=>[left+i*(right-left)/Math.max(1,valid.length-1),bottom-(Number(p[valueKey])-minimum)/(maximum-minimum)*(bottom-top)]);
  const gradient=ctx.createLinearGradient(0,top,0,bottom);gradient.addColorStop(0,color+'40');gradient.addColorStop(1,color+'00');
  ctx.beginPath();ctx.moveTo(positions[0][0],bottom);positions.forEach(([x,y])=>ctx.lineTo(x,y));ctx.lineTo(positions.at(-1)[0],bottom);ctx.closePath();ctx.fillStyle=gradient;ctx.fill();
  ctx.strokeStyle=color;ctx.lineWidth=2;ctx.beginPath();positions.forEach(([x,y],i)=>{if(i)ctx.lineTo(x,y);else ctx.moveTo(x,y);});ctx.stroke();
  if(valid.length===1){ctx.beginPath();ctx.arc(...positions[0],3,0,Math.PI*2);ctx.fillStyle=color;ctx.fill();}
  ctx.fillStyle='#b4b6c0';ctx.fillText(maximum.toFixed(1),0,top+4);ctx.fillText(String(minimum),8,bottom+4);
  ctx.fillText(valid[0].date || valid[0].name,left,h-8);ctx.textAlign='right';ctx.fillText(valid.at(-1).date || valid.at(-1).name,right,h-8);ctx.textAlign='left';
}
function barChart(ctx,items,key,color) {
  registerSeries(ctx,items,key,color,'bar');
  ctx.canvas.draw=()=>barChart(ctx,items,key,color);
  const {w,h}=chartSize(ctx);ctx.clearRect(0,0,w,h);ctx.font='12px system-ui, Microsoft YaHei';
  const values=[...items].sort((a,b)=>Number(b[key]||0)-Number(a[key]||0)).slice(0,7);
  if(!values.length){ctx.fillStyle='#b0c6dc';ctx.fillText('暂无分类数据',20,h/2);return;}
  const max=Math.max(1,...values.map(p=>Number(p[key]||0))),min=Math.min(0,...values.map(p=>Number(p[key]||0)));
  const valueWidth=Math.min(w*.4,Math.max(...values.map(p=>ctx.measureText(String(p[key]??'—')).width))+16);
  const labelWidth=Math.min(128,w*.29),right=w-valueWidth,row=(h-16)/values.length;
  function pill(x,y,width,height,fill){
    if(width<=0)return;
    ctx.fillStyle=fill;ctx.beginPath();
    if(ctx.roundRect)ctx.roundRect(x,y,width,height,4);
    else ctx.rect(x,y,width,height);
    ctx.fill();
  }
  ctx.save();ctx.textBaseline='middle';
  values.forEach((p,i)=>{
    const y=8+(i+.5)*row,barHeight=Math.min(15,row*.5);
    ctx.fillStyle='#bfc2ca';let label=String(p.name??'—');
    while(ctx.measureText(label).width>labelWidth-16 && label.length>1)label=label.slice(0,-1);
    if(label!==p.name)label+='…';ctx.fillText(label,0,y);
    pill(labelWidth,y-barHeight/2,right-labelWidth,barHeight,'#36373e');
    const zero=labelWidth+(0-min)/(max-min)*(right-labelWidth);
    const endpoint=labelWidth+(Number(p[key]||0)-min)/(max-min)*(right-labelWidth);
    pill(Math.min(zero,endpoint),y-barHeight/2,Math.abs(endpoint-zero),barHeight,Number(p[key]||0)<0?'#ff6b77':color);
    ctx.fillStyle='#f3f4f8';ctx.textAlign='right';ctx.fillText(String(p[key]??'—'),w-2,y,Math.max(1,valueWidth-8));ctx.textAlign='left';
  });
  ctx.restore();
}
function donut(ctx,items) {
  registerSeries(ctx,items,'records','#38b4ff','pie');
  ctx.canvas.draw=()=>donut(ctx,items);
  const {w,h}=chartSize(ctx);ctx.clearRect(0,0,w,h);
  const ordered=[...items].sort((a,b)=>b.records-a.records);
  const values=ordered.length>6?[...ordered.slice(0,5),{name:'其他',records:ordered.slice(5).reduce((sum,p)=>sum+p.records,0)}]:ordered;
  const total=values.reduce((s,p)=>s+p.records,0),colors=['#36d8ed','#458ef7','#9177f6','#20c4a1','#f5b356','#e97f95'];
  const radius=Math.min(h*.39,w*.21),cx=w*.24,cy=h/2,legendX=w*.51,step=Math.min(32,(h-20)/6);let angle=-Math.PI/2;
  values.forEach((p,i)=>{
    const next=angle+p.records/Math.max(total,1)*Math.PI*2;
    ctx.beginPath();ctx.arc(cx,cy,radius,angle,next);ctx.arc(cx,cy,radius*.67,next,angle,true);ctx.closePath();ctx.fillStyle=colors[i];ctx.fill();angle=next;
    const y=(h-step*values.length)/2+i*step;ctx.fillRect(legendX,y,9,9);ctx.font='12px system-ui, Microsoft YaHei';ctx.fillStyle='#d5e7f7';
    let label=p.name;while(ctx.measureText(label).width>w-legendX-52 && label.length>1)label=label.slice(0,-1);
    if(label!==p.name)label+='…';ctx.fillText(label,legendX+17,y+9);ctx.textAlign='right';ctx.fillText(String(p.records),w-2,y+9);ctx.textAlign='left';
  });
  ctx.textAlign='center';ctx.fillStyle='#f1f8ff';ctx.font='28px Microsoft YaHei';ctx.fillText(String(total),cx,cy+3);ctx.font='11px system-ui, Microsoft YaHei';ctx.fillText('合计',cx,cy+24);ctx.textAlign='left';
}
function validPoints(points,key){
  return (points||[]).filter(p=>p[key]!==null && p[key]!==undefined && p[key]!=='' && Number.isFinite(Number(p[key])));
}
function availableChart(grid,title,points,key,color,kind='bar'){
  const valid=validPoints(points,key);
  if(!valid.length)return;
  const ctx=chartCanvas(grid,title);
  if(kind==='line')lineChart(ctx,valid,key,color);else barChart(ctx,valid,key,color);
}
function batchChart(grid,data,title='各入库批次 · 记录数'){
  availableChart(grid,title,(data.batches||[]).map((b,i)=>({name:'批次 '+(i+1)+' · '+b.batch_id.slice(0,6),records:b.row_count})),'records','#9a85ff');
}
function renderGeneric(content,data,heading){
  if(heading)content.append(element('h3',heading));
  content.append(element('p','基础统计只使用已审批的记录。未知业务字段可在 AI 行业分析中确认指标口径。','screenExplanation'));
  const cards=element('div',undefined,'screenMetrics');
  for(const [label,value] of [['有效批次',data.metrics.committed_batches],['业务记录数',data.metrics.records]]){
    const card=element('div',undefined,'screenMetric');card.append(element('small',label),element('b',String(value)));cards.append(card);
  }
  content.append(cards);
  if(!data.metrics.records){
    content.append(element('p','当前范围内暂无已审批入库记录。','screenExplanation'));return;
  }
  const grid=element('div',undefined,'screenGrid');grid.dataset.scope='generic';content.append(grid);
  availableChart(grid,'每日记录趋势',data.trend,'records','#38b4ff','line');
  batchChart(grid,data);configureCharts(grid);
}
function renderBusinessCharts(grid,data){
  grid.dataset.scope=data.profile;
  if(data.profile==='purchase'){
    const p=data.purchase;
    availableChart(grid,'每日采购金额（元）',p.dates.filter(x=>x.name!=='未填日期'),'amount','#38b4ff','line');
    availableChart(grid,'商品采购金额 TOP7',p.materials.filter(x=>x.name!=='未填商品'),'amount','#8084ff');
    availableChart(grid,'供应商采购金额 TOP7',p.suppliers.filter(x=>x.name!=='未填供应商'),'amount','#ffb341');
    if(!grid.children.length && p.count)availableChart(grid,'采购金额合计（元）',[{name:'当前范围',amount:p.total}],'amount','#38b4ff');
  }else if(data.profile==='production'){
    const g=data.production.groups;
    availableChart(grid,'损耗率趋势 · 单据均值 %',g.days,'avg_loss_rate','#38b4ff','line');
    availableChart(grid,'生产部门 · 单据数 TOP7',g.departments,'records','#8084ff');
    if(g.materials.length)donut(chartCanvas(grid,'物料结构 · 单据占比'),g.materials);
    availableChart(grid,'生产部门 · 平均单据损耗率 TOP7 %',g.departments,'avg_loss_rate','#ffb341');
    availableChart(grid,'生产厂家 · 单据数 TOP7',g.manufacturers,'records','#42d3b6');
    availableChart(grid,'每日业务量 · 单据数',g.days,'records','#9a85ff','line');
    if(!grid.children.length && data.production.homogeneous_quantities){
      const m=data.production.metrics;
      availableChart(grid,'数量对比 · 同一物料规格',[{name:'入库',value:m.inbound_quantity},{name:'出库',value:m.outbound_quantity},{name:'损耗',value:m.loss_quantity}],'value','#8084ff');
    }
  }else{
    availableChart(grid,'实收金额趋势',data.trend,'received_amount','#38b4ff','line');
    availableChart(grid,'成交金额趋势',data.trend,'order_amount','#8084ff','line');
    availableChart(grid,'业务记录趋势',data.trend,'records','#ffb341','line');
    const employeeRows=data.undated_employees||[];
    const prefix=data.trend.length?'无日期记录 · ':'';
    availableChart(grid,prefix+'员工实收金额对比 · TOP7',employeeRows,'received_amount','#38b4ff');
    availableChart(grid,prefix+'员工成交金额对比 · TOP7',employeeRows,'order_amount','#8084ff');
    availableChart(grid,prefix+'员工业务记录对比 · TOP7',employeeRows,'records','#ffb341');
  }
  if(!grid.children.length)batchChart(grid,data);
  configureCharts(grid);
  if(!grid.children.length)grid.append(element('p','当前筛选范围没有可展示的数据。','screenExplanation'));
}
function renderOtherBusinesses(content,data){
  for(const extra of data.other_businesses||[]){
    if(!extra.metrics.records)continue;
    const names={sales:'销售经营',production:'生产经营',purchase:'仓储采购'};
    content.append(element('h3',names[extra.profile]+' · 其他已入库业务'));
    const grid=element('div',undefined,'screenGrid');content.append(grid);renderBusinessCharts(grid,extra);
  }
  if(data.generic_summary?.metrics.records)renderGeneric(content,data.generic_summary,'基础统计 · 其他已入库表格');
}
const dashboardDay=element('input');dashboardDay.type='date';dashboardDay.id='dashboardDay';
const dailyMode=element('select');
dailyMode.append(new Option('实时已交','live'),new Option('正式组报','official'));
const teamSummary=element('section');teamSummary.id='teamSummary';teamSummary.hidden=true;
$('dashboardPanel').querySelector('.empty').before(teamSummary);
const teamControls=element('div',undefined,'periodFilter');
const dayCaption=element('label','团队日报日期 ');dayCaption.append(dashboardDay);
const teamBody=element('div');
const teamFilter=element('select'), personFilter=element('select');
teamFilter.id='screenTeam';personFilter.id='screenPerson';
teamFilter.setAttribute('aria-label','小组');personFilter.setAttribute('aria-label','员工');
function populateScope(select,items,label,value){
  select.replaceChildren(new Option(label,''),...items.map(i=>new Option(i.team?i.team+' · '+i.name:i.name,i.id)));
  if(items.some(i=>i.id===value))select.value=value;
}
teamFilter.onchange=()=>{personFilter.value='';updateTeamScreen();};
personFilter.onchange=()=>updateTeamScreen();
teamControls.append(dayCaption,dailyMode,teamFilter,personFilter);teamSummary.append(teamControls,teamBody);
let teamSeq=0,teamVersion='';
document.addEventListener('sessionReset',()=>{
  teamFilter.replaceChildren();personFilter.replaceChildren();teamSeq++;teamVersion='';teamSummary.hidden=true;teamBody.replaceChildren();dashboardDay.value='';dailyMode.value='live';
});
async function updateTeamScreen(markSeen=false){
  const seq=++teamSeq,session=token,mode=dailyMode.value;
  const scope=[dashboardDay.value,mode,teamFilter.value,personFilter.value].join('|');
  if(teamBody.dataset.scope!==scope){
    teamVersion='';
    for(const plot of teamBody.querySelectorAll('.chartPlot'))chartObserver.unobserve(plot);
    teamBody.replaceChildren(element('p','正在更新日报…'));
  }
  if(!session||currentUser?.role!=='owner'||$('dashboardPanel').hidden||(datasetInput.value||'default')!=='default'){
    teamSummary.hidden=true;return;
  }
  try{
    const team=teamFilter.value,person=personFilter.value;
    const params=new URLSearchParams({team,person});
    if(dashboardDay.value)params.set('day',dashboardDay.value);
    const d=await request('/daily/dashboard?'+params);
    if(seq!==teamSeq||session!==token||$('dashboardPanel').hidden)return;
    populateScope(teamFilter,d.teams,'全部小组',team);
    populateScope(personFilter,d.members,'全部员工',person);
    if(team!==teamFilter.value||person!==personFilter.value)return updateTeamScreen();
    teamSummary.hidden=!d.groups.length;
    if(!d.groups.length){teamVersion='';teamBody.replaceChildren();return;}
    dashboardDay.value=d.day;dashboardDay.max=d.today;
    teamBody.dataset.scope=[d.day,mode,teamFilter.value,personFilter.value].join('|');
    const key=d.day+mode+d.fingerprint;
    if(key===teamVersion)return;
    teamVersion=key;for(const old of teamBody.querySelectorAll('.chartPlot'))chartObserver.unobserve(old);teamBody.replaceChildren();
    const expected=d.groups.flatMap(g=>g.rows).filter(r=>r.state!=='rest');
    const missing=expected.filter(r=>r.state!=='sent');
    teamBody.append(element('p','实时已交 '+(expected.length-missing.length)+' / '+expected.length+' 人　已上报 '+d.groups.filter(g=>g.release).length+' / '+d.groups.length+' 组'+(missing.length?'　待交或退回 '+missing.map(r=>r.name).join('、'):''),'screenExplanation'));
    const updated=d.groups.filter(g=>g.release?.changed);
    if(updated.length)teamBody.append(element('p',updated.map(g=>g.name).join('、')+' 有更新，等待组长重新上报。'));
    const late=expected.filter(r=>r.state==='sent'&&r.late);
    if(late.length)teamBody.append(element('p','迟交 '+late.length+' 人 · '+late.map(r=>r.name).join('、'),'lateNotice'));
    const details=element('details');
    details.append(element('summary','查看各组提交状态与个人明细'));
    for(const g of d.groups){
      const rows=mode==='live'?g.rows:g.release?.rows||[];
      details.append(element('h4',g.name+' · '+(g.release?'已上报 v'+g.release.rev:'待上报')));
      const table=element('table');
      table.append(tableRow(['员工','提交状态','物料 / 规格 / 单位',...Object.values(d.fields[g.kind])]));
      for(const r of rows){
        const data=r.state==='sent'?r.data:null;
        const status=data?(r.late?'已交 · 迟交':'已交'):r.state==='rest'?'休息':r.state==='missing'?'本日未提交':'已退回';
        table.append(tableRow([r.name,status,data?[data.material,data.spec,data.unit].filter(Boolean).join(' / '):'—',
          ...Object.keys(d.fields[g.kind]).map(k=>data?.values[k]??'—')]));
        if(!data&&r.previous){
          const prev=r.previous.data;
          table.append(tableRow([r.name,r.previous.day+' 参考，未计入',[prev.material,prev.spec,prev.unit].filter(Boolean).join(' / '),
            ...Object.keys(d.fields[g.kind]).map(k=>prev.values[k]??'—')]));
        }
      }
      if(rows.length)details.append(table);
    }
    teamBody.append(details);
    const grid=element('div',undefined,'screenGrid');
    for(const [kind,label] of Object.entries({sales:'电销',line:'生产',store:'仓运'})){
      if(!d[mode][kind].length)continue;
      const heading=element('h3',label+' · '+dailyMode.selectedOptions[0].text);
      const edit=element('button','配置指标','editKpis');
      edit.onclick=()=>editLayout(d.layouts[kind],updateTeamScreen);
      heading.append(edit);teamBody.append(heading);
      for(const bucket of d[mode][kind]){
        if(bucket.label)teamBody.append(element('h4',bucket.label));
        const cards=element('div',undefined,'screenMetrics');
        for(const item of d.layouts[kind].cards){
          const value=bucket.values[item.metric];
          cards.append(metricCard(item,value,item.metric==='rate'?'%':''));
        }
        teamBody.append(cards);
        if(kind!=='sales'){
          const points=d.groups.filter(g=>g.kind===kind).flatMap(g=>(mode==='live'?g.rows:g.release?.rows||[])
            .filter(r=>r.state==='sent' && [r.data.material,r.data.spec,r.data.unit].filter(Boolean).join(' / ')===bucket.label)
            .map(r=>({name:r.name,...r.data.values})));
          availableChart(grid,bucket.label+(kind==='line'?' · 生产量':' · 结存'),points,kind==='line'?'output':'stock','#38b4ff');
        }
      }
    }
    teamBody.append(grid);
    const sales=d.groups.filter(g=>g.kind==='sales').flatMap(g=>(mode==='live'?g.rows:g.release?.rows||[]).filter(r=>r.state==='sent').map(r=>({name:r.name,...r.data.values})));
    if(sales.length){
      availableChart(grid,'员工回款（元）',sales,'paid','#38b4ff');
      availableChart(grid,'员工成交（元）',sales,'amount','#8084ff');
      availableChart(grid,'员工通话次数',sales,'calls','#ffb341');
    }
    grid.dataset.scope='team';configureCharts(grid);
    if(!Object.values(d[mode]).some(rows=>rows.length))teamBody.append(element('p',mode==='live'?'当日暂无有效日报':'当日暂无正式组报'));
    if(markSeen===true&&d.day===d.today&&!team&&!person&&!document.hidden&&d.groups.length){
      request('/daily/seen',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({day:d.day,fingerprint:d.seen_fingerprint})}).catch(()=>message('查看状态未记录，请刷新日报。'));
    }
    if(!$('dashboardPanel').querySelector('.empty').classList.contains('noOtherData'))teamBody.append(element('h3','其他表格统计（不含已转日报的批次）'));
  }catch(e){
    if(seq===teamSeq&&session===token){
      teamVersion='';
      teamBody.replaceChildren(element('p','日报刷新失败，稍后自动重试。'));
      message(e.message);
    }
  }
}
dashboardDay.onchange=dailyMode.onchange=updateTeamScreen;
setInterval(()=>{if(!document.hidden&&!$('dashboardPanel').hidden)updateTeamScreen();},15000);
let latestDashboardBatch;
let pollingDashboard=false;
setInterval(async()=>{
  if(pollingDashboard || document.hidden || $('dashboardPanel').hidden || currentUser?.role!=='owner'
      || latestDashboardBatch===undefined || datasetInput.value.startsWith('ai-')
      || $('dashboardPanel').querySelector('.empty input'))return;
  const session=token,dataset=datasetInput.value||'default';
  pollingDashboard=true;
  try{
    const r=await request('/dashboard/latest?'+new URLSearchParams({dataset}));
    if(session===token && dataset===(datasetInput.value||'default') && !$('dashboardPanel').hidden
        && !$('dashboardPanel').querySelector('.empty input') && r.latest!==latestDashboardBatch)await refreshDashboard();
  }catch{}finally{pollingDashboard=false;}
},15000);
async function refreshDashboard(event) {
  const ownerId=currentUser?.id;
  try {
    const query=new URLSearchParams({dataset:datasetInput.value || 'default',profile:'auto'});
    if($('dashboardStart').value)query.set('start',$('dashboardStart').value);
    if($('dashboardEnd').value)query.set('end',$('dashboardEnd').value);
    if(materialSelect.value)query.set('material',materialSelect.value);
    const seq=++chartRequest;
    const settings=await request('/dashboard/charts?'+new URLSearchParams({dataset:query.get('dataset')}));
    if(seq!==chartRequest||!token||ownerId!==currentUser?.id)return;
    chartSettings=settings;
    if((datasetInput.value || '').startsWith('ai-')){
      const result=await request(`/industry-results?${query}`);
      if(seq!==chartRequest||!token || ownerId!==currentUser?.id)return;
      if(!result.available)throw new Error('该行业数据集尚无分析结果，请先在AI行业分析中确认方案并分析');
      teamSeq++;teamSummary.hidden=true;renderIndustryDashboard(result);return;
    }
    layoutButton.hidden=false;materialLabel.hidden=false;
    const data=await request(`/dashboard/summary?${query}`);
    if(seq!==chartRequest||!token || ownerId!==currentUser?.id)return;
    latestDashboardBatch=data.latest;
    const selected=materialSelect.value;materialSelect.replaceChildren(new Option('全部物料',''));
    for(const name of data.production.material_options)materialSelect.append(new Option(name,name));materialSelect.value=selected;
    document.body.classList.add('screenMode');view('dashboardPanel');
    teamVersion='';updateTeamScreen(event?.isTrusted===true&&['navDashboard','refreshDashboard'].includes(event.target.id));
    const content=$('dashboardPanel').querySelector('.empty');content.className='empty screenContent';chartObserver.disconnect();content.replaceChildren();
    for(const r of data.recommendations||[]){
      content.append(element('h3',r.industry+' · 已审批指标 · '+r.row_count+' 条'));
      const grid=element('div',undefined,'screenGrid');content.append(grid);
      grid.dataset.scope='extra-'+r.key;
      for(const m of r.metrics.slice(1)){
        const title=m.label+(m.unit?'（'+m.unit+'）':'');
        if(m.grouped)availableChart(grid,title,m.groups,'value','#8084ff');
        else{
          if(m.value!==null)content.append(metricCard({title},m.value,''));
          availableChart(grid,title,m.daily_points?.length?m.daily_points:[{name:'当前范围',value:m.value}],'value','#38b4ff',m.daily_points?.length?'line':'bar');
        }
      }
      configureCharts(grid);
    }
    if(data.profile==='generic'){
      layoutButton.hidden=materialLabel.hidden=true;
      $('dashboardPanel').querySelector('h2').textContent='企业经营大屏';
      if(!data.metrics.records&&!data.quality.undated_records)content.classList.add('noOtherData');
      renderGeneric(content,data);
      return;
    }
    if(data.profile==='purchase'){
      layoutButton.hidden=materialLabel.hidden=true;
      $('dashboardPanel').querySelector('h2').textContent='仓储采购经营大屏';
      const p=data.purchase;
      content.append(element('p','明细金额不含运费及合计行，数量按计量单位区分。','screenTimestamp'));
      const cards=element('div',undefined,'screenMetrics');
      for(const [label,value] of [['采购金额（元）',p.total],['进货明细',p.count],['商品种类',p.materials.filter(x=>x.name!=='未填商品').length],['供应商数',p.suppliers.filter(x=>x.name!=='未填供应商').length],['计量单位数',p.units]]){
        const card=element('div',undefined,'screenMetric');card.append(element('small',label),element('b',String(value)));cards.append(card);
      }
      comparisonNote(cards.firstElementChild,data,'amount');
      const grid=element('div',undefined,'screenGrid');content.append(cards,grid);
      renderBusinessCharts(grid,data);
      renderOtherBusinesses(content,data);
      return;
    }
    const prod=data.production; const isProduction=data.profile==='production';
    materialLabel.hidden=!isProduction;
    const layout=await request(`/dashboard/layout?${new URLSearchParams({dataset:datasetInput.value || 'default',profile:isProduction?'production':'sales'})}`);
    if(seq!==chartRequest||!token || ownerId!==currentUser?.id)return;
    layoutButton.dataset.profile=isProduction?'production':'sales';
    $('dashboardPanel').querySelector('h2').textContent=isProduction?'生产运营数据中心':'经营运营数据中心';
    content.append(element('p',`${data.period.start || '全部日期'} 至 ${data.period.end || '全部日期'} · 数据版本 ${data.data_revision}`,'screenTimestamp'));
    const metrics=isProduction?prod.metrics:data.metrics;
    if(data.quality.undated_records){
      const filtered=Boolean($('dashboardStart').value || $('dashboardEnd').value);
      content.append(element('p',`有 ${data.quality.undated_records} 条记录缺少业务日期，${filtered?'已被日期筛选排除；清空起止日期可查看总量':isProduction?'已计入总量，无法展示日期趋势':'已计入总量，按员工展示对比；填写实际业务日期后才能生成日趋势'}。`,'screenExplanation'));
    }
    const definitions=layout.cards.filter(card=>metrics[card.metric]!==null && metrics[card.metric]!==undefined).map(card=>[card.metric,card.title,card.metric==='avg_loss_rate'?'%':card.metric==='records'?'条':'']);
    if(!isProduction && metrics.call_count) definitions.push(['call_count','通话次数','次'],['deal_count','成交笔数','笔']);
    const cards=element('div',undefined,'screenMetrics');
    for(const [key,label,unit] of definitions){
      const card=metricCard(layout.cards.find(c=>c.metric===key)||{title:label},metrics[key],unit);
      comparisonNote(card,data,key);cards.append(card);
    }
    content.append(cards);
    if(isProduction)content.append(element('p',prod.rate_definition+' '+prod.quantity_note+(prod.inconsistent_rates?` 有${prod.inconsistent_rates}条原表损耗率与数量计算不一致。`:''),'screenExplanation'));
    if(isProduction && prod.homogeneous_quantities)content.append(element('p',`当前物料与规格：入库 ${metrics.inbound_quantity ?? '缺失'} · 出库 ${metrics.outbound_quantity ?? '缺失'} · 损耗 ${metrics.loss_quantity ?? '缺失'}（原表计量单位）`,'screenExplanation'));
    const grid=element('div',undefined,'screenGrid');grid.classList.toggle('productionGrid',isProduction);content.append(grid);
    renderBusinessCharts(grid,data);
    const details=document.createElement('details');details.append(element('summary','查看指标明细'));
    if(isProduction || data.trend.length){
      const table=document.createElement('table');table.append(tableRow(['日期','记录数',isProduction?'平均单据损耗率 %':'实收金额']));
      for(const p of isProduction?prod.groups.days:data.trend)table.append(tableRow([p.name || p.date,p.records,isProduction?p.avg_loss_rate:p.received_amount]));details.append(table);
    }
    if(!isProduction && data.undated_employees?.length){
      const table=document.createElement('table');table.append(tableRow(['员工（无业务日期）','记录数','实收金额','成交金额']));
      for(const p of data.undated_employees)table.append(tableRow([p.name,p.records,p.received_amount??'—',p.order_amount??'—']));details.append(table);
    }
    content.append(details);
    renderOtherBusinesses(content,data);
  }catch(e){message(e.message);}
}
$('navDashboard').onclick=refreshDashboard;$('refreshDashboard').onclick=refreshDashboard;materialSelect.onchange=refreshDashboard;
datasetInput.onchange=()=>{materialSelect.value='';refreshDashboard();};
document.addEventListener('sessionReset',()=>{datasetInput.value='default';materialSelect.value='';$('dashboardStart').value='';$('dashboardEnd').value='';});
$('logout').addEventListener('click',()=>document.body.classList.remove('screenMode'));
layoutButton.onclick=async()=>{
  try{
    const dataset=datasetInput.value || 'default';
    const current=await request(`/dashboard/layout?${new URLSearchParams({dataset,profile:layoutButton.dataset.profile || 'sales'})}`);
    editLayout(current,refreshDashboard);
  }catch(e){message(e.message);}
};

function metricCard(item,value,unit){
  const card=element('div',undefined,'screenMetric');
  if(item.width===2)card.classList.add('wideMetric');
  card.append(element('small',item.title),element('b',value==null?'—':String(value)+unit));
  return card;
}

function editLayout(current,refresh){
  const dialog=element('dialog',undefined,'layoutEditor');
  const list=element('div'), add=element('select'), error=element('p');
  const save=element('button','保存布局','primary'),cancel=element('button','取消');
  let items=current.cards.map(c=>({...c})),dragged;
  function move(from,to){
    if(to<0||to>=items.length||from===to)return;
    items.splice(to,0,items.splice(from,1)[0]);draw();
  }
  function draw(){
    list.replaceChildren();
    items.forEach((item,i)=>{
      const row=element('div',undefined,'layoutRow');row.draggable=true;
      row.ondragstart=e=>{dragged=i;e.dataTransfer.setData('text/plain',String(i));};
      row.ondragend=()=>{dragged=undefined;};
      row.ondragover=e=>e.preventDefault();
      row.ondrop=e=>{e.preventDefault();if(dragged!=null)move(dragged,i);dragged=undefined;};
      const title=element('input');title.maxLength=30;title.value=item.title;
      title.oninput=()=>{item.title=title.value;};
      const width=element('select');width.append(new Option('标准','1'),new Option('加宽','2'));
      width.value=String(item.width||1);width.onchange=()=>{item.width=Number(width.value);};
      const up=element('button','↑'),down=element('button','↓'),remove=element('button','移除');
      up.disabled=i===0;down.disabled=i===items.length-1;remove.disabled=items.length===1;
      up.onclick=()=>move(i,i-1);down.onclick=()=>move(i,i+1);
      remove.onclick=()=>{items.splice(i,1);draw();};
      row.append(element('span','⠿ '+current.options.find(c=>c.metric===item.metric).title),title,width,up,down,remove);
      list.append(row);
    });
    add.replaceChildren(new Option('＋ 添加指标',''),...current.options.filter(c=>!items.some(x=>x.metric===c.metric)).map(c=>new Option(c.title,c.metric)));
    add.disabled=add.options.length===1||items.length>=6;
  }
  add.onchange=()=>{if(add.value)items.push({...current.options.find(c=>c.metric===add.value)});draw();};
  save.onclick=async()=>{
    if(items.some(x=>!x.title.trim())){error.textContent='请填写指标名称';return;}
    save.disabled=true;
    try{
      const {dataset,version,profile}=current;
      await request('/dashboard/layout',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({dataset,version,profile,cards:items})});
      dialog.close();await refresh();
    }catch(e){error.textContent=e.message;save.disabled=false;}
  };
  cancel.onclick=()=>dialog.close();
  dialog.onclose=()=>dialog.remove();
  dialog.append(element('h2','配置指标卡'),element('p','拖动或用箭头排序。保存后应用于本企业当前数据集的同类指标卡。'),list,add,error,cancel,save);
  draw();document.body.append(dialog);dialog.showModal();
}
document.addEventListener('sessionReset',()=>document.querySelector('.layoutEditor')?.close());

function renderIndustryDashboard(data){
  document.body.classList.add('screenMode');view('dashboardPanel');
  if(typeof reviewPanel!=='undefined')reviewPanel.hidden=true;
  layoutButton.hidden=true;materialLabel.hidden=true;
  $('dashboardPanel').querySelector('h2').textContent=data.industry+' · 分析中心';
  const content=$('dashboardPanel').querySelector('.empty');content.className='empty screenContent';chartObserver.disconnect();content.replaceChildren();
  content.append(element('p',`${data.formal?'正式数据 · ':''}${data.row_count}条记录 · ${data.source_batches?.length || 1}个有效批次 · 口径 ${data.plan_hash.slice(0,12)}${data.data_revision?' · 数据版本 '+data.data_revision:''}`,'screenTimestamp'));
  const cards=element('div',undefined,'screenMetrics genericMetrics');
  for(const m of data.metrics){const card=element('div',undefined,'screenMetric');card.append(element('small',m.label),element('b',m.grouped?'按组分析':m.value===null?'—':m.value+m.unit));cards.append(card);}content.append(cards);
  content.append(element('p','指标按已确认口径由程序计算。分母合计为零时无结果；分组指标不自动跨组汇总。'+(data.formal?` 当前有效批次入库时跳过异常${data.source_batches.reduce((sum,item)=>sum+item.quality.skipped_invalid_rows,0)}行、重复${data.source_batches.reduce((sum,item)=>sum+item.quality.skipped_duplicates,0)}行。`:'缺失和非数字不补零。')+(data.excluded_dates?` ${data.excluded_dates}条日期无效记录未纳入。`:''),'screenExplanation'));
  const grid=element('div',undefined,'screenGrid');grid.dataset.charts=data.metrics.length;grid.classList.toggle('productionGrid',data.metrics.length>3);content.append(grid);
  const details=document.createElement('details');details.append(element('summary','查看指标口径与结果明细'));
  for(const m of data.metrics){
    const ctx=chartCanvas(grid,m.label+(m.unit?' · '+m.unit:''));
    const points=m.grouped?m.groups:m.value===null?[]:[{name:'本批次',value:m.value}];
    if(!m.grouped && m.daily_points?.length>1)lineChart(ctx,m.daily_points,'value','#38b4ff');
    else if(!m.grouped)industryStatistic(ctx,m);
    else if(m.date_group && points.length>1)lineChart(ctx,points,'value','#38b4ff');else barChart(ctx,points,'value','#8084ff');
    details.append(element('h3',m.label),element('p','实际计算：'+m.formula),element('p',m.description),element('p',`有效${m.valid_rows}行，缺失或无效${m.invalid_rows}行。${m.grouped?'图表展示前7组，日期图展示有效日期点；下表最多500组。':''}${m.truncated_groups?'已截断'+m.truncated_groups+'组。':''}`));
    const table=document.createElement('table');table.append(tableRow(['范围','结果','单位','有效行数','无效行数']));
    for(const point of m.grouped?m.groups:[{name:'本批次',value:m.value,valid_rows:m.valid_rows,invalid_rows:m.invalid_rows}])table.append(tableRow([point.name,point.value??'无结果',m.unit,point.valid_rows,point.invalid_rows]));details.append(table);
  }
  grid.dataset.scope='industry';configureCharts(grid);
  content.append(details);
}

function industryStatistic(ctx,metric){
  ctx.canvas.draw=()=>industryStatistic(ctx,metric);
  const {w,h}=chartSize(ctx);ctx.clearRect(0,0,w,h);ctx.textAlign='center';
  ctx.fillStyle='#46def1';ctx.font=`${Math.min(48,w/10)}px Microsoft YaHei`;
  ctx.fillText(metric.value===null?'无有效结果':metric.value+metric.unit,w/2,h*.45);
  ctx.fillStyle='#9db8d2';ctx.font='12px system-ui, Microsoft YaHei';
  ctx.fillText(`有效 ${metric.valid_rows} 行 · 缺失或无效 ${metric.invalid_rows} 行`,w/2,h*.45+32);
  const formula=metric.formula || '';ctx.fillText(formula.length>35?formula.slice(0,35)+'…':formula,w/2,h*.45+58);
  ctx.textAlign='left';
}
