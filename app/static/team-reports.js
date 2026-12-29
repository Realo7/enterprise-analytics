const teamKinds={daily:'日报',weekly:'周报',monthly:'月报'};
const businessLabels={sales:'电销',line:'生产',store:'仓运'};
const teamReportKind=element('select'),teamReportDay=element('input'),teamGenerate=element('button','生成团队报表','primary');
const teamHistory=element('details'),historyList=element('div'),teamResult=element('div');
teamHistory.append(element('summary','团队历史报表'),historyList);
teamReportKind.id='teamReportKind';teamReportDay.id='teamReportDay';
teamReportDay.type='date';teamReportDay.max=teamReportDay.value=todayCN();
for(const [key,name] of Object.entries(teamKinds))teamReportKind.append(new Option(name,key));
const teamPeriod=element('div',undefined,'periodFilter');
teamPeriod.append('类型',teamReportKind,'统计截至',teamReportDay,teamGenerate);
teamReportPanel.append(element('h3','团队正式组报'),teamPeriod,
  element('p','从当天、周一或月初统计至所选日期。只计组长正式上报的记录，补报后重新生成可保留历史版本。','muted'),
  teamResult,teamHistory);
let teamReportRequest=0;

function renderTeamReport(data){
  const {current,previous,yearly}=data;
  const range=p=>p.start===p.end?p.start:p.start+' 至 '+p.end;
  const label=k=>teamKinds[k]||k;
  const title=element('h3',label(data.kind)+' · '+range(current)+' · v'+data.rev);
  const gap=current.expected-current.submitted;
  teamResult.replaceChildren(title,element('p','正式组报覆盖 '+current.submitted+' / '+current.expected+' 应报人次 · '+(gap?'缺报 '+gap+' 人次':'无缺报'),gap?'notice':'muted'));
  teamResult.append(element('p','环比 '+range(previous)+'　同比 '+range(yearly)+(data.kind==='weekly'?'（前 52 周同星期）':'')+
    '。基期为零或缺数据时不显示涨跌幅。','muted'));
  const table=element('table');
  const metric=(k,f)=>data.fields[k][f]||'综合损耗率（%）';
  table.append(tableRow(['业务 / 物料规格','指标','本期','前期','环比','同期','同比']));
  const pct=n=>n==null?'—':(Number(n)>0?'+':'')+n+'%';
  for(const r of data.comparison){
    table.append(tableRow([[businessLabels[r.kind],r.label].filter(Boolean).join(' · '),metric(r.kind,r.field),
      r.value??'—',r.previous??'—',pct(r.previous_pct),r.year??'—',pct(r.year_pct)]));
  }
  if(data.comparison.length)teamResult.append(table);
  else teamResult.append(element('p','所选期间还没有正式组报，未将缺报填成零。','notice'));
  if(current.totals.store.length)teamResult.append(element('p','库存只计截止日已报库位，缺失显示 —。任务数按日报累计。','muted'));
  const groups=element('div',undefined,'teamReportGroups');
  for(const g of current.groups){
    const block=element('details');
    block.append(element('summary',g.name+' · '+businessLabels[g.kind]+' · 覆盖 '+g.submitted+'/'+g.expected+' 应报人次'));
    for(const bucket of g.totals){
      const items=Object.entries(bucket.values).map(([k,v])=>metric(g.kind,k)+' '+(v??'—'));
      block.append(element('p',[bucket.label,...items].filter(Boolean).join('　')));
    }
    if(g.missing.length)block.append(element('p','缺报日期 · '+g.missing.map(m=>m.day+' 缺 '+m.count+' 人'+(m.released?'':'（未上报）')).join('、'),'notice'));
    block.append(element('p','来源 · '+(g.sources.map(s=>s.day+' v'+s.rev+'（'+s.count+' 人）').join('、')||'尚无正式组报'),'muted'));
    groups.append(block);
  }
  teamResult.append(groups);
  document.dispatchEvent(new CustomEvent('teamReportOpened',{detail:data}));
}

async function openTeamReport(id){
  const seq=++teamReportRequest,session=token;
  teamGenerate.disabled=true;
  try{
    const data=id?await request('/team-reports/'+id):await request('/team-reports',{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({kind:teamReportKind.value,day:teamReportDay.value})});
    if(session!==token||seq!==teamReportRequest)return;
    teamReportKind.value=data.kind;teamReportDay.value=data.day;
    renderTeamReport(data);
    teamHistory.open=false;
    if(!id)await loadTeamHistory();
  }catch(e){if(session===token&&seq===teamReportRequest)message(e.message);}
  finally{if(seq===teamReportRequest)teamGenerate.disabled=false;}
}
let teamHistoryRequest=0;
async function loadTeamHistory(offset=0){
  const session=token,seq=++teamHistoryRequest;
  const page=await request('/team-reports?offset='+offset);
  if(session!==token||seq!==teamHistoryRequest)return;
  if(!offset)historyList.replaceChildren();
  historyList.querySelector('.moreReports')?.remove();
  if(!page.items.length&&!offset)historyList.append(element('p','暂无团队历史报表'));
  for(const r of page.items){
    const button=element('button',r.day+' · '+teamKinds[r.kind]+' v'+r.rev);
    button.onclick=()=>openTeamReport(r.id);historyList.append(button);
  }
  if(page.more){
    const more=element('button','加载更多','moreReports');
    more.onclick=()=>loadTeamHistory(offset+page.items.length).catch(e=>message(e.message));
    historyList.append(more);
  }
}
teamGenerate.onclick=()=>openTeamReport();
teamReportKind.onchange=teamReportDay.onchange=()=>{teamResult.replaceChildren();};
document.addEventListener('sessionReset',()=>{
  teamReportRequest++;teamHistoryRequest++;teamGenerate.disabled=false;
  teamHistory.open=false;historyList.replaceChildren();teamResult.replaceChildren();
  teamReportKind.value='daily';teamReportDay.value=teamReportDay.max=todayCN();
});
