(() => {
  const signed=v=>v==null?'—':(Number(v)>0?'+':'')+v;
  const numeric=v=>v==null?'—':Number(v).toFixed(2);
  const percent=v=>v==null?'—':(Number(v)*100).toFixed(2)+'%';
  const origins={local:'本地核查建议',deepseek:'DeepSeek 选择的优先核查项',
    single:'仅有一项建议，未调用模型',fallback:'模型不可用或建议无效，已保留本地分析'};
  const scopeNames={both:'两期均有',current:'仅本期',previous:'仅前期'};
  function render(panel,report,result){
    panel.replaceChildren(element('h3','经营变化分析 · 与前期对比'));
    const {sales,prior_sales:old,breakdown:bridge,flags,contributions,gaps}=result;
    const title=(kind,field)=>report.fields[kind][field]||'综合损耗率（%）';
    if(gaps.some(Boolean)){
      panel.append(element('p','本期缺报 '+gaps[0]+' 人次，前期缺报 '+gaps[1]+' 人次。以下仅解释正式上报金额的变化，缺报造成的实际金额差无法确定。','notice'));
    }
    for(const note of result.observations)panel.append(element('p',note));
    if(sales||old){
      const box=element('div',undefined,'bridgeGrid');
      for(const [name,key,fmt] of [['通话次数','calls',x=>x??'—'],['每次通话成交单数（%）','conversion',percent],
        ['平均每单成交额（元）','ticket',numeric],['回款金额（元）','paid',numeric]]){
        const card=element('div');
        card.append(element('small',name),element('strong',fmt(sales?.[key])),element('small','前期 '+fmt(old?.[key])));
        box.append(card);
      }
      panel.append(box);
      if(bridge){
        panel.append(element('h4','已报成交金额变化 '+signed(bridge.delta)+' 元'));
        const entries=[['通话量','calls'],['每通成交单数','conversion'],['平均每单成交额','ticket']];
        const max=Math.max(1,...entries.map(([,key])=>Math.abs(Number(bridge[key]))));
        for(const [name,key] of entries){
          const row=element('div',undefined,'impactRow'),bar=element('span');
          const value=Number(bridge[key]);
          bar.style.width=Math.abs(value)*100/max+'%';
          bar.className=value<0?'down':'up';
          const track=element('div');track.append(bar);
          row.append(element('span',name),track,element('b',signed(bridge[key])+' 元'));panel.append(row);
        }
        panel.append(element('p','按通话次数、成交单数 ÷ 通话次数、成交金额 ÷ 成交单数依次替换前期数值。顺序影响各项分配，尾差计入最后一项。分解结果不证明业务因果。','muted'));
      }else panel.append(element('p','两期都需要正式销售数据，且通话次数和成交单数均非零，才能分解成交金额变化。','muted'));
    }
    const alerts=element('details');alerts.open=flags.length>0;
    alerts.append(element('summary','异常提醒 · '+flags.length+' 项'));
    alerts.append(element('p','环比涨跌达到 20%，或损耗率、未完成任务数上升时提示核查。','muted'));
    for(const f of flags){
      const change=f.previous_pct==null?'无有效百分比':signed(f.previous_pct)+'%';
      alerts.append(element('p',[businessLabels[f.kind],f.label,title(f.kind,f.field),f.previous+' → '+f.value,change].filter(Boolean).join(' · ')));
    }
    panel.append(alerts);
    const detail=element('details'),select=element('select'),rows=element('div');
    detail.append(element('summary','查看小组与员工增减明细'),element('p','按正式记录所在组统计。仅一期间有记录时，金额和数量变化代表该部分对已报合计的增减，缺失值仍显示为 —。损耗率变化以百分点计。','muted'));
    const fields=new Map();
    for(const r of contributions)for(const f of Object.keys(r.values))fields.set(r.kind+':'+f,title(r.kind,f));
    for(const [id,text] of fields)select.append(new Option(businessLabels[id.split(':')[0]]+' · '+text,id));
    if(fields.has('sales:amount'))select.value='sales:amount';
    function display(){
      rows.replaceChildren();
      const [kind,f]=select.value.split(':');
      for(const person of [false,true]){
        const list=contributions.filter(r=>r.kind===kind&&Boolean(r.name)===person);
        const table=element('table');
        table.append(tableRow(['小组',person?'员工':'汇总','物料规格','前期','本期','变化','记录范围']));
        for(const r of list){
          const v=r.values[f];
          table.append(tableRow([r.team,r.name||'组计',r.label||'—',v.previous??'—',v.current??'—',signed(v.delta),scopeNames[r.scope]]));
        }
        if(list.length)rows.append(table);
      }
    }
    select.onchange=display;
    if(fields.size){display();detail.append(select,rows);panel.append(detail);}
    const suggestions=element('div',undefined,'nextActions');
    suggestions.append(element('h4',origins[result.source]));
    for(const action of result.actions)suggestions.append(element('p',action.text));
    panel.append(suggestions);
    if(result.actions.length>1&&result.source!=='deepseek'){
      const prioritize=element('button','让 DeepSeek 排定核查优先级');
      prioritize.onclick=()=>{
        if(confirm('允许将两期销售汇总、缺报人次、异常指标和核查选项发送给 DeepSeek？不发送员工姓名、组名或明细。'))load(panel,report,true);
      };
      suggestions.append(prioritize);
    }
  }
  async function load(panel,report,ai=false){
    const session=token;
    const button=panel.querySelector('.nextActions button');
    if(button){button.disabled=true;button.textContent='正在分析…';}
    try{
      const result=await request('/team-reports/'+report.id+'/analysis'+(ai?'?consent_aggregates=true':''),{method:ai?'POST':'GET'});
      if(panel.isConnected&&session===token)render(panel,report,result);
    }catch(e){
      if(session!==token||!panel.isConnected)return;
      if(!ai)panel.replaceChildren();
      panel.append(element('p',e.message,'notice'));
      if(button){button.disabled=false;button.textContent='重新分析';}
    }
  }
  document.addEventListener('teamReportOpened',e=>{
    if(e.detail.kind==='daily')return;
    const section=element('section','正在核对正式组报…','attribution');
    teamResult.append(section);
    load(section,e.detail);
  });
})();
