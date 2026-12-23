// Activated only by the local hot-reload launcher. No passwords are retained.
(async function () {
  async function status() {
    const response=await fetch('/api/v1/dev/reload',{cache:'no-store'});
    if(!response.ok)throw new Error('reload unavailable');
    return response.json();
  }
  let initial;
  try {initial=await status();} catch {return;}
  let baseline=initial.ready ? `${initial.backend}:${initial.frontend}` : null;
  let dirty=false;
  const tokenKey='analytics.dev.token', viewKey='analytics.dev.view';
  function saveToken(){
    try {if(token)sessionStorage.setItem(tokenKey,token);} catch {}
  }
  document.addEventListener('sessionStarted',saveToken);
  document.addEventListener('sessionReset',()=>{
    try {sessionStorage.removeItem(tokenKey);sessionStorage.removeItem(viewKey);} catch {}
    dirty=false;
  });
  // A dirty editor gets an explicit choice before any reload discards its work.
  document.addEventListener('input',event=>{
    if(event.target.closest('#workspace') && !event.target.closest('#dashboardPanel'))dirty=true;
  });
  document.addEventListener('change',event=>{
    if(event.target.closest('#workspace') && !event.target.closest('#dashboardPanel'))dirty=true;
  });
  document.addEventListener('drop',event=>{if(event.target.closest('#dropzone'))dirty=true;});
  try {
    const saved=sessionStorage.getItem(tokenKey);
    if(!token && saved){
      token=saved;
      applyUser(await request('/me'));
    }
    if(token){
      saveToken();
      const savedView=JSON.parse(sessionStorage.getItem(viewKey) || 'null');
      sessionStorage.removeItem(viewKey);
      if(savedView && currentUser?.role==='owner'){
        datasetInput.value=savedView.dataset || 'default';
        profileSelect.value=savedView.profile || 'auto';
        $('dashboardStart').value=savedView.start || '';
        $('dashboardEnd').value=savedView.end || '';
        await refreshDashboard();
      }
    }
  } catch {
    if(token)reset();
  }
  async function poll(){
    try {
      const current=await status();
      if(current.ready){
        const revision=`${current.backend}:${current.frontend}`;
        if(baseline===null)baseline=revision;
        else if(revision!==baseline){
          baseline=revision;
          if(!(dirty || selectedFile) || confirm('检测到代码更新。刷新会丢弃当前未保存的编辑或已选择的文件，是否刷新？')){
            saveToken();
            try {
              if(!$('dashboardPanel').hidden)sessionStorage.setItem(viewKey,JSON.stringify({
                dataset:datasetInput.value,profile:profileSelect.value,
                start:$('dashboardStart').value,end:$('dashboardEnd').value
              }));
            } catch {}
            location.reload();return;
          }
          message('代码已更新；当前编辑已保留，完成后刷新页面即可。');
        }
      }
    } catch { /* The server may be restarting; try again without logging out. */ }
    setTimeout(poll,2000);
  }
  setTimeout(poll,2000);
})();
