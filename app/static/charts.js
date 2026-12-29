let chartSettings={},chartRequest=0;
document.addEventListener('sessionReset',()=>{
  chartSettings={};chartRequest++;
  document.querySelectorAll('.chartDialog').forEach(dialog=>dialog.close());
});

function registerSeries(ctx,points,key,color,kind){
  if(ctx.canvas.series)return;
  ctx.canvas.series={points,key,color,kind};
  ctx.canvas.tabIndex=0;
  ctx.canvas.title='点击查看图表数据';
  ctx.canvas.onclick=()=>openSeries(ctx.canvas);
  ctx.canvas.onkeydown=e=>{if(e.key==='Enter')openSeries(ctx.canvas);};
}
function chartDialog(title){
  const dialog=element('dialog',undefined,'layoutEditor chartDialog');
  dialog.append(element('h2',title));
  dialog.onclose=()=>dialog.remove();
  document.body.append(dialog);dialog.showModal();
  return dialog;
}
function openSeries(canvas){
  const {points,key}=canvas.series;
  const dialog=chartDialog(canvas.getAttribute('aria-label'));
  const close=element('button','关闭');close.onclick=()=>dialog.close();
  const table=element('table');table.append(tableRow(['日期或分组','指标值']));
  for(const p of points)table.append(tableRow([p.date||p.name,p[key]??'—']));
  const grid=canvas.closest('.screenGrid');
  if(grid?.sourceQuery){
    const query=new URLSearchParams(grid.sourceQuery);
    const load=element('button','查看该业务范围入库明细'),source=element('div');
    let offset=0;
    load.onclick=async()=>{
      load.disabled=true;query.set('offset',offset);
      try{
        const page=await request('/dashboard/rows?'+query);
        if(!dialog.isConnected)return;
        const rows=element('table');
        rows.append(tableRow(['批次','原行号','已审批字段（该业务筛选范围）']));
        for(const item of page.items)rows.append(tableRow([item.batch,item.row,Object.entries(item.values).map(([k,v])=>(fieldLabels[k]||k)+' '+(v??'—')).join(' · ')]));
        source.append(rows);offset+=page.items.length;
        load.hidden=!page.more;load.textContent='再加载 50 条';
      }catch(e){source.append(element('p',e.message));}finally{load.disabled=false;}
    };
    dialog.append(load,source);
  }
  dialog.append(close,element('p','当前图表数据 · '+points.length+' 项'),table);
}
function canPie(series){
  return series.points.every(p=>p[series.key]!=null&&Number(p[series.key])>=0)
    &&series.points.some(p=>Number(p[series.key])>0);
}
function applyChart(panel,item){
  const canvas=panel.querySelector('canvas'),s=canvas.series;
  panel.style.setProperty('--span',item.width);
  panel.style.setProperty('--plot',item.height+'px');
  if(!s)return;
  const ctx=canvas.getContext('2d');
  let kind=item.kind==='auto'?s.kind:item.kind;
  if(kind==='pie'&&!canPie(s))kind=s.kind==='pie'?'bar':s.kind;
  const points=s.points.map(p=>({...p,name:p.name||p.date||'未填写'}));
  if(kind==='pie')donut(ctx,points.map(p=>({name:p.name,records:Number(p[s.key])})));
  if(kind==='line')lineChart(ctx,points,s.key,s.color);
  if(kind==='bar')barChart(ctx,points,s.key,s.color);
}
function configureCharts(grid){
  const panels=[...grid.querySelectorAll('.screenChart')];
  if(!panels.length)return;
  const scope=grid.dataset.scope,dataset=datasetInput.value||'default';
  if(['sales','production','purchase','generic'].includes(scope)){
    const q=new URLSearchParams({profile:scope,dataset});
    if($('dashboardStart').value)q.set('start',$('dashboardStart').value);
    if($('dashboardEnd').value)q.set('end',$('dashboardEnd').value);
    if(scope==='production'&&materialSelect.value)q.set('material',materialSelect.value);
    grid.sourceQuery=q.toString();
  }
  const saved=chartSettings[scope]||{version:0,charts:[]};
  const seen=new Map();
  const pairs=panels.map(panel=>{
    const title=panel.dataset.title,n=(seen.get(title)||0)+1;
    seen.set(title,n);
    const name=title+' #'+n;
    const index=saved.charts.findIndex(c=>c.name===name);
    const options=saved.charts[index]||{name,kind:'auto',width:1,height:220};
    return {panel,options:{...options},rank:index<0?Infinity:index};
  }).sort((a,b)=>a.rank-b.rank);
  grid.classList.add('editableGrid');
  for(const p of pairs){grid.append(p.panel);applyChart(p.panel,p.options);}
  const edit=element('button','调整图表布局','gridEdit');
  grid.before(edit);
  edit.onclick=()=>{
    const dialog=chartDialog('调整图表布局');
    const list=element('div'),error=element('p'),save=element('button','保存图表','primary');
    const cancel=element('button','取消');cancel.onclick=()=>dialog.close();
    const items=pairs.map(p=>({...p,options:{...p.options}}));
    let dragged;
    function move(from,to){
      if(to<0||to>=items.length||from===to)return;
      items.splice(to,0,items.splice(from,1)[0]);draw();
    }
    function draw(){
      list.replaceChildren();
      items.forEach(({panel,options},i)=>{
        const row=element('div',undefined,'layoutRow');row.draggable=true;
        row.ondragstart=e=>{dragged=i;e.dataTransfer.setData('text/plain',String(i));};
        row.ondragover=e=>e.preventDefault();
        row.ondrop=e=>{e.preventDefault();if(dragged!=null)move(dragged,i);dragged=undefined;};
        row.ondragend=()=>{dragged=undefined;};
        const series=panel.querySelector('canvas').series;
        row.append(element('span','⠿ '+panel.dataset.title));
        function field(key,choices){
          const input=element('select');
          for(const [value,label] of choices)input.append(new Option(label,String(value)));
          input.value=String(options[key]);
          input.onchange=()=>{options[key]=key==='kind'?input.value:Number(input.value);};
          row.append(input);
        }
        if(series)field('kind',[['auto','自动'],['line','折线'],['bar','条形 TOP7'],...(canPie(series)?[['pie','环形']]:[])]);
        field('width',[[1,'单列'],[2,'双列'],[3,'通栏']]);
        field('height',[[220,'标准'],[320,'较高'],[420,'加高']]);
        for(const [text,direction] of [['↑',-1],['↓',1]]){
          const btn=element('button',text);btn.onclick=()=>move(i,i+direction);row.append(btn);
        }
        list.append(row);
      });
    }
    save.onclick=async()=>{
      save.disabled=true;
      try{
        const charts=items.map(p=>p.options);
        const remaining=saved.charts.filter(c=>!charts.some(x=>x.name===c.name));
        const result=await request('/dashboard/charts',{method:'PUT',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({dataset,scope,version:saved.version,charts:charts.concat(remaining).slice(0,100)})});
        if(!dialog.isConnected)return;
        Object.assign(saved,result);chartSettings[scope]=saved;
        dialog.close();
        if(scope==='team'){teamVersion='';await updateTeamScreen();}
        else await refreshDashboard();
      }catch(e){error.textContent=e.message;save.disabled=false;}
    };
    draw();dialog.append(element('p','拖动或用箭头排序。点击图表可查看数据。环形图仅用于非负数据。'),list,error,cancel,save);
  };
}

for(const [label,range] of [['今日','day'],['昨日','previous'],['本周','week'],['本月','month'],['全部日期','all']]){
  const button=element('button',label);
  button.onclick=()=>{
    const end=new Date(todayCN()+'T00:00:00Z');
    if(range==='previous')end.setUTCDate(end.getUTCDate()-1);
    const start=new Date(end);
    if(range==='week')start.setUTCDate(start.getUTCDate()-(start.getUTCDay()+6)%7);
    if(range==='month')start.setUTCDate(1);
    $('dashboardStart').value=range==='all'?'':start.toISOString().slice(0,10);
    $('dashboardEnd').value=range==='all'?'':end.toISOString().slice(0,10);
    refreshDashboard();
  };
  toolbar.append(button);
}


function comparisonNote(card,data,key){
  if(!data.comparisons)return;
  const fragments=[];
  for(const [label,values] of Object.entries(data.comparisons)){
    const pct=values[key];
    if(pct==null)continue;
    fragments.push(label+(Number(pct)>0?'+':'')+pct+'%');
    if(Math.abs(Number(pct))>=20)card.classList.add('largeChange');
  }
  if(fragments.length){
    const hint=element('small',fragments.join(' · '));
    hint.title='环比为前一等长周期，同比为去年同期。变动达到 20% 标记提醒，缺少基期或基期为零不显示。';
    card.append(hint);
  }
}
