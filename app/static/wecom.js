(() => {
  const panel=element('details'),state=element('p'),jobs=element('div');
  panel.id='wecomSettings';
  const mode=element('select'),at=element('input'),days=element('select'),password=element('input');
  mode.id='wecomMode';at.type='time';at.value='18:30';
  mode.append(new Option('关闭','off'),new Option('仅站内预览','preview'),new Option('企业微信发送','live'));
  days.append(new Option('30 天','30'),new Option('60 天','60'));
  password.type='password';password.autocomplete='current-password';password.placeholder='本人登录密码';
  const save=element('button','保存提醒','primary'),reload=element('button','刷新记录');
  const controls=element('div',undefined,'periodFilter');
  const verify=element('label','复验周期 ');verify.append(days,password);
  controls.append(mode,'北京时间',at,verify,save,reload);
  panel.append(element('summary','企业微信提醒与免登录'),state,controls,
    element('p','每天到点检查本人是否查看当日大屏。周日、月末合并报表。本站运行期间生效，预览也会占用当日提醒名额。','muted'),jobs);
  teamReportPanel.append(panel);
  const labels={seen:'今日已看，免发',preview:'站内预览',unconfigured:'绑定或服务配置已变更',expired:'需重新验证',
    sending:'发送中',sent:'企业微信已受理',unknown:'结果不明，请人工核实',rejected:'企业微信拒绝',retry:'等待重试',failed:'重试已用尽'};
  function switchMode(){verify.hidden=mode.value!=='live';password.value='';}
  mode.onchange=switchMode;
  function render(config){
    mode.value=config.mode;at.value=config.at;
    mode.options[2].disabled=!(config.configured&&config.send_enabled);
    state.textContent=[config.configured?'已配置本人企业微信身份':'未配置企业应用或本人身份',
      config.send_enabled?'服务端已允许发送':'服务端禁止发送',
      config.valid_until?'绑定有效至 '+new Date(config.valid_until*1000).toLocaleDateString('zh-CN'):''].filter(Boolean).join(' · ');
    switchMode();jobs.replaceChildren();
    for(const job of config.jobs){
      const block=element('details');
      block.append(element('summary',job.day+' · '+labels[job.status]),element('pre',job.summary));
      jobs.append(block);
    }
  }
  async function sync(write){
    const session=token;
    if(write&&mode.value==='live'&&!confirm('允许发送本人团队报表提醒并开启企业微信身份登录？'))return;
    const options=write?{method:'PUT',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({mode:mode.value,at:at.value,days:Number(days.value),password:password.value})}:{};
    password.value='';save.disabled=reload.disabled=true;
    try{
      const data=await request('/wecom',options);
      if(session!==token)return;
      render(data);if(write)message('提醒设置已保存');
    }catch(e){if(session===token)state.textContent=e.message;}
    finally{reload.disabled=save.disabled=false;}
  }
  panel.ontoggle=()=>{if(panel.open)sync(false);else password.value='';};
  save.onclick=()=>sync(true);reload.onclick=()=>sync(false);
  document.addEventListener('sessionReset',()=>{
    panel.open=false;password.value='';state.textContent='';jobs.replaceChildren();mode.value='off';days.value='30';switchMode();
  });
  if(location.pathname==='/wecom/callback'){
    window.wecomCallback=true;
    const query=new URLSearchParams(location.search);
    history.replaceState(null,'','/');
    const code=query.get('code'),state=query.get('state');
    if(!code||!state){message('企业微信授权未完成，请使用账号登录');return;}
    $('loginPanel').hidden=true;
    (async()=>{
      try{
        const result=await request('/wecom/exchange',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({code,state})});
        token=result.token;
        applyUser(await request('/me'));reportButton.click();teamHistory.open=true;
      }catch(e){reset();message(e.message);}
    })();
  }
})();
