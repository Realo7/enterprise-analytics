(()=>{
  const el=element, nav=el('button','团队日报'), panel=el('section');
  nav.id='navDaily';panel.id='dailyPanel';nav.hidden=panel.hidden=true;
  document.querySelector('nav').prepend(nav);$('workspace').append(panel);
  const kinds={sales:'电销',line:'生产线',store:'仓储运输'};
  const states={missing:'本日未提交',sent:'已提交',returned:'已退回',rest:'休息'};
  let data,seq=0,dirty=false,admin=false,mode='live',group='',person='',kind='',busy=false;
  const bar=el('div',undefined,'dailyBar'), area=el('div'), feedback=el('p','','dailyFeedback');
  const day=el('input');day.type='date';
  function button(text,fn,cls=''){
    const b=el('button',text,cls);b.type='button';b.onclick=fn;return b;
  }
  function label(name,input){const l=el('label',name);l.append(input);return l;}
  function select(options,value,change){
    const s=el('select');for(const [v,t] of options)s.append(new Option(t,v));
    s.value=value;if(change)s.onchange=()=>{change(s.value);render();};return s;
  }
  function input(type='text',value=''){
    const i=el('input');i.type=type;i.value=value;i.required=true;return i;
  }
  function field(f,title,key,i){i.name=key;f.append(label(title,i));return i;}
  const reload=button('刷新',()=>load(true)), manage=button('组织管理',()=>{
    if(!canLeave())return;admin=!admin;dirty=false;render();
  });
  const title=el('h2','团队日报');
  const shortcut=button('查看团队日报',()=>{
    document.body.classList.remove('screenMode');nav.click();
  });
  shortcut.id='teamShortcut';
  document.querySelector('#dashboardPanel .periodFilter').append(shortcut);
  bar.append(title,label('业务日期',day),reload,manage);
  panel.append(bar,feedback,area);
  function canLeave(){return !dirty || confirm('有未提交的内容，确定放弃修改吗？');}
  day.onchange=()=>{if(!canLeave()){day.value=data.day;return;}dirty=false;group=person='';load(true);};
  panel.oninput=e=>{if(e.target.closest('form'))dirty=true;};
  const post=(path,body)=>request('/daily/'+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  async function load(explicit=false){
    if(!token||panel.hidden||dirty&&!explicit)return;
    if(explicit&&!canLeave())return;
    const n=++seq,uid=currentUser?.id;
    try{
      const result=await request('/daily'+(day.value?'?day='+day.value:''));
      if(n!==seq||uid!==currentUser?.id||panel.hidden||dirty&&!explicit)return;
      data=result;day.value=data.day;day.max=data.today;dirty=false;render();
      if(explicit && data.rank==='owner' && data.today===data.day && document.visibilityState==='visible')
        await post('seen',{day:data.day,fingerprint:data.fingerprint});
    }catch(e){if(n===seq){if(data)day.value=data.day;feedback.textContent=e.message;}}
  }
  async function save(path,body,success){
    if(busy)return;busy=true;const uid=currentUser?.id;
    try{
      await post(path,body);
      if(uid!==currentUser?.id)return;
      dirty=false;feedback.textContent=success;
      await load(false);
    }catch(e){feedback.textContent=e.message;}
    finally{busy=false;}
  }
  function form(parent,heading,submit,fn){
    const f=el('form');parent.append(el('h3',heading),f);
    f.onsubmit=e=>{e.preventDefault();fn(Object.fromEntries(new FormData(f)));};
    const b=el('button',submit,'primary');b.type='submit';
    return [f,b];
  }
  function org(){
    const [f,b]=form(area,'新建小组','创建小组',v=>save('teams',{...v,weekdays:[...f.querySelectorAll(':checked')].filter(x=>x.type==='checkbox').map(x=>Number(x.value))},'小组已创建'));
    field(f,'组名','name',input());field(f,'业务','kind',select(Object.entries(kinds),'sales'));
    field(f,'日报截止','cutoff',input('time','18:00'));
    const days=el('div',undefined,'dailyDays');
    [...'一二三四五六日'].forEach((d,i)=>{const c=input('checkbox',i);c.checked=true;c.required=false;days.append(label('周'+d,c));});
    f.append(days,b);
    if(!data.groups.length)return;
    const [a,ab]=form(area,'新增账号或调整分组','保存成员',v=>save('members',v,'已保存，成员可用自己的账号登录'));
    const names=el('datalist');names.id='dailyNames';for(const name of data.accounts)names.append(new Option(name,name));
    area.append(names);field(a,'登录名（可选已有账号）','username',input()).setAttribute('list',names.id);
    const pw=field(a,'新账号密码（已有账号留空）','password',input('password'));pw.required=false;pw.minLength=8;pw.autocomplete='new-password';
    field(a,'所属组','team',select(data.groups.map(g=>[g.id,g.name]),data.groups[0].id));
    field(a,'职责','rank',select([['employee','员工'],['leader','组长'],['off','移出日报名单']],'employee'));
    field(a,'生效日','since',input('date',data.today)).min=data.today;a.append(ab);
    area.append(el('h3','当日成员名单'));
    for(const g of data.groups)area.append(el('p',g.name+'　组长 '+(g.leaders.join('、')||'待分配')+'　员工 '+(g.rows.map(r=>r.name).join('、')||'待分配')));
  }
  function entry(g){
    const r=g.rows[0];if(!r)return;
    area.append(el('h3',g.name+' · '+states[r.state]+'　截止 '+g.cutoff));
    if(!g.work)return;
    if(r.reason)area.append(el('p','退回原因　'+r.reason,'notice'));
    const [f,b]=form(area,'我的工作记录',r.rev?'提交更正':'提交日报',v=>{
      const values={};for(const k in data.fields[g.kind]){values[k]=v[k];delete v[k];}
      save('submit',{...v,values,team:g.id,day:data.day,rev:r.rev},'提交成功，组长已可查看');
    });
    if(g.kind!=='sales'){
      for(const [k,t] of Object.entries({material:'物料名称',spec:'规格',unit:'计量单位',...(g.kind==='store'?{location:'库位'}:{})}))
        field(f,t,k,input('text',r.data?.[k]||''));
    }
    for(const [k,t] of Object.entries(data.fields[g.kind])){
      const i=field(f,t,k,input('number',r.data?.values[k]??''));i.min=0;
      i.step=['calls','orders','done','pending'].includes(k)?1:['paid','amount'].includes(k)?0.01:0.0001;
    }
    field(f,'备注（选填）','note',input('text',r.data?.note||'')).required=false;f.append(b);
    const file=input('file');file.accept='.csv,.xlsx,.xls';file.required=false;
    const template=button('下载空白模板',()=>{
      const headers=[...f.querySelectorAll('label')].map(l=>l.firstChild.textContent.replace('（选填）',''));
      const a=el('a');a.download='日报模板.csv';
      a.href=URL.createObjectURL(new Blob(['\ufeff'+headers.join(',')+'\r\n'],{type:'text/csv'}));
      a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
    });
    file.onchange=async()=>{
      if(!file.files.length)return;
      const formData=new FormData();formData.append('file',file.files[0]);
      try{
        const values=await request('/daily/preview?team='+g.id+'&day='+data.day,{method:'POST',body:formData});
        if(!f.isConnected)return;
        for(const [k,v] of Object.entries(values))f.elements.namedItem(k).value=v;
        dirty=true;feedback.textContent='已填入表格数据，请核对日期与数值后提交。';
      }catch(e){feedback.textContent=e.message;}
    };
    area.append(label('也可导入个人当日汇总表（仅一行数据）',file),template);
    if(r.stamp)area.append(el('p','最近更新 '+r.stamp.slice(11,16)+' · 版本 '+r.rev,'muted'));
  }
  const num=v=>v==null?'—':Number(v).toLocaleString('zh-CN',{maximumFractionDigits:4});
  function cards(parent,k,totals){
    for(const bucket of totals){
      if(bucket.label)parent.append(el('h3',bucket.label));
      const row=el('div',undefined,'dailyCards');
      for(const [key,value] of Object.entries(bucket.values)){
        const tile=el('div');tile.append(el('small',data.fields[k][key]||'综合损耗率'),el('b',num(value)+(key==='rate'&&value!=null?'%':'')));row.append(tile);
      }
      parent.append(row);
    }
  }
  function groupPanel(g){
    const official=mode==='official',rel=g.release,rows=official?(rel?.rows||[]):g.rows;
    const block=el('article');area.append(block);
    const sent=rows.filter(r=>r.state==='sent').length;
    block.append(el('h3',g.name+'　'+(g.work?sent+' / '+rows.length+' 人已交':'休息')+'　'+(rel?'已上报 V'+rel.rev+(rel.changed?' · 有更新待重报':''):'待上报')));
    if(official&&!rel){block.append(el('p','组长尚未发布本日组报。'));return;}
    if(!person)cards(block,g.kind,official?rel.totals:g.totals);
    const wrap=el('div',undefined,'tableWrap'),table=el('table'),fields=data.fields[g.kind];
    wrap.append(table);block.append(wrap);
    const header=el('tr');for(const t of ['员工','提交状态','数据日期',...(g.kind==='sales'?[]:['物料 / 规格 / 单位 / 库位']),...Object.values(fields),'备注','操作'])header.append(el('th',t));
    table.append(header);
    const metric={sales:'paid',line:'output',store:'done'}[g.kind];
    const max=Math.max(1,...rows.filter(r=>r.state==='sent').map(r=>Number(r.data.values[metric])));
    for(const r of rows.filter(r=>!person||r.uid===person)){
      const d=r.data||r.previous?.data;
      const tr=tableRow([r.name,states[r.state]+(r.late&&r.state==='sent'?' · 迟交':''),r.previous?.day||(r.data?data.day:'—'),
        ...(g.kind==='sales'?[]:[[d?.material,d?.spec,d?.unit,d?.location].filter(Boolean).join(' / ')]),
        ...Object.keys(fields).map(k=>num(d?.values[k])),r.reason||d?.note||'']);
      if(r.state!=='sent')tr.className='dailyMissing';
      const td=el('td');tr.append(td);table.append(tr);
      if(!official&&r.state==='sent')td.append(button('退回',()=>{
        const note=prompt('退回给 '+r.name+' 的原因');if(note?.trim())save('return',{team:g.id,day:data.day,uid:r.uid,rev:r.rev,note},'已退回，等待更正');
      }));
      if(r.state==='sent'){
        const chart=el('progress');chart.max=max;chart.value=Number(r.data.values[metric]);chart.title=fields[metric]+' '+chart.value;
        tr.children[3+(g.kind==='sales'?0:1)+Object.keys(fields).indexOf(metric)].append(chart);
      }
    }
    if(official||person||!sent||rel&&!rel.changed)return;
    const publish=()=>{
      if(confirm('确认上报 '+g.name+' 的 '+sent+' 人有效数据？未交及退回人员不计入本次汇总。'))
        save('release',{team:g.id,day:data.day,rev:rel?.rev||0,fingerprint:g.fingerprint},'组报已发布，老板可查看正式汇总');
    };
    const drag=button(rel?'重新上报':'确认上报',publish,'primary');drag.draggable=true;
    drag.ondragstart=e=>e.dataTransfer.setData('text/plain',g.id);
    const drop=el('div','拖动上报按钮至此，提交给老板','dailyDrop');
    drop.ondragover=e=>e.preventDefault();drop.ondrop=e=>{e.preventDefault();if(e.dataTransfer.getData('text/plain')===g.id)publish();};
    const actions=el('div',undefined,'dailyBar');actions.append(drag,drop);block.append(actions);
  }
  function render(){
    area.replaceChildren();manage.hidden=data.rank!=='owner';manage.textContent=admin?'返回日报':'组织管理';
    title.textContent=admin?'组织管理':({owner:'日报大屏',leader:'组长工作台',employee:'我的日报'})[data.rank];
    if(data.rank==='leader')$('identity').textContent=currentUser.username+' · 组长';
    if(admin){org();return;}
    if(data.rank!=='owner'){
      const upload=button('上传表格生成日报',()=>{
        if(!canLeave())return;
        dirty=false;uploadDay.value=day.value;
        $('navUpload').click();
        $('dropzone').scrollIntoView({block:'center'});
      });
      area.append(upload,el('p','上传符合本组指标的表格后自动生成日报，无需再手填。当天已交可在下方更正。','muted'));
    }
    if(!data.groups.length){area.append(el('p',data.rank==='owner'?'请先在组织管理中创建小组并分配成员。':'当日尚未分组，请联系老板分配日报小组。'));return;}
    if(data.rank==='employee'){entry(data.groups[0]);return;}
    const filters=el('div',undefined,'dailyBar');area.append(filters);
    filters.append(select([['live','实时已交'],['official','正式组报']],mode,v=>{mode=v;person='';}));
    if(data.rank==='owner')filters.append(select([['','全部业务'],...Object.entries(kinds)],kind,v=>{kind=v;group=person='';}));
    const all=data.groups.filter(g=>!kind||g.kind===kind);
    filters.append(select([['','全部小组'],...all.map(g=>[g.id,g.name])],group,v=>{group=v;person='';}));
    const groups=all.filter(g=>!group||g.id===group);
    const rows=groups.flatMap(g=>mode==='live'?g.rows:(g.release?.rows||[]));
    filters.append(select([['','全部人员'],...rows.map(r=>[r.uid,r.name])],person,v=>person=v));
    const expected=groups.flatMap(g=>g.rows).filter(r=>r.state!=='rest');
    const missing=expected.filter(r=>r.state!=='sent');
    area.append(el('p','实时进度　'+(expected.length-missing.length)+' / '+expected.length+' 人已交　·　'+groups.filter(g=>g.release).length+' / '+groups.length+' 组已报'+(missing.length?'　·　待交或退回　'+missing.map(r=>r.name).join('、'):''),'dailyProgress'));
    if(!group&&!person&&data.rank==='owner')for(const [k,t] of Object.entries(data[mode])){
      if(t.length&&(!kind||kind===k)){area.append(el('h3',kinds[k]+' · '+(mode==='live'?'实时汇总':'正式汇总')));cards(area,k,t);}
    }
    area.append(el('p','未交人员展示上次数据和日期，退回记录等待更正。两者均不计入汇总。每 20 秒更新。','muted'));
    for(const g of groups)if(!person||(mode==='live'?g.rows:g.release?.rows||[]).some(r=>r.uid===person))groupPanel(g);
  }
  nav.onclick=()=>{
    if(!canLeave())return;
    dirty=admin=false;feedback.textContent='';reviewPanel.hidden=true;view('dailyPanel');load(true);
  };
  document.addEventListener('sessionStarted',()=>{
    nav.hidden=false;
  });
  document.addEventListener('sessionReset',()=>{
    seq++;nav.hidden=panel.hidden=true;data=null;dirty=admin=false;day.value=group=kind=person='';mode='live';area.replaceChildren();feedback.textContent='';
  });
  setInterval(()=>{if(!panel.hidden&&!admin&&!busy&&!dirty&&data?.rank!=='employee'&&!document.hidden)load();},20000);
})();
