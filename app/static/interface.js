// Presentation only. Existing handlers still own navigation and permissions.
(() => {
  const paths={
    user:'M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0ZM4.5 21v-1a6 5 0 0 1 6-5h3a6 5 0 0 1 6 5v1Z',
    lock:'M7 10V7a5 5 0 1 1 10 0v3M7 10h10q3 0 3 3v6q0 3-3 3H7q-3 0-3-3v-6q0-3 3-3ZM12 15v2',
    menu:'M4 5h16a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1ZM9 5v14',
    navUpload:'M12 15V3m-5 5 5-5 5 5M4 13v5q0 3 3 3h10q3 0 3-3v-5',
    navDaily:'M6 5h12q3 0 3 3v10q0 3-3 3H6q-3 0-3-3V8q0-3 3-3ZM8 3v4m8-4v4M3 10h18m-13 5 3 3 5-5',
    navHistory:'M3 5v5h5M3 10a9 9 0 1 1 1 7M12 7v5l3 2',
    navDashboard:'M5 4h14q3 0 3 3v9q0 2-3 2H5q-3 0-3-2V7q0-3 3-3ZM8 21h8m-4-3v3m-5-7v-3m5 3V8m5 6v-4',
    navReview:'M14 3H6q-2 0-2 2v14q0 2 2 2h12q2 0 2-2V9l-6-6Z M14 3v6h6M8 14l3 3 5-5',
    navReports:'M5 3h14q2 0 2 2v14q0 2-2 2H5q-2 0-2-2V5q0-2 2-2ZM7 16v-5m5 5V7m5 9v-3',
    navIndustry:'M10 5q1 8 8 9-7 1-8 8-1-7-8-8 7-1 8-9ZM18 2q.5 4 4 4-3.5.5-4 4-.5-3.5-4-4 3.5-.5 4-4Z',
    navDocuments:'M3 8V6q0-2 2-2h5l3 3h6q2 0 2 2v9q0 2-2 2H5q-2 0-2-2ZM3 10h18',
    navModelSettings:'M3 6h5m4 0h9M3 12h10m4 0h4M3 18h3m4 0h11M12 6a2 2 0 1 1-4 0 2 2 0 1 1 4 0ZM17 12a2 2 0 1 1-4 0 2 2 0 1 1 4 0ZM10 18a2 2 0 1 1-4 0 2 2 0 1 1 4 0Z'
  };
  function icon(name){
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
    svg.setAttribute('aria-hidden','true');svg.setAttribute('viewBox','0 0 24 24');
    const path=document.createElementNS(svg.namespaceURI,'path');
    path.setAttribute('d',paths[name]);svg.append(path);return svg;
  }
  for(const slot of document.querySelectorAll('[data-icon]'))slot.append(icon(slot.dataset.icon));
  reviewButton.id='navReview';
  const panels={navDaily:'dailyPanel',navUpload:'uploadPanel',navHistory:'historyPanel',navReview:'mappingReviews',
    navDashboard:'dashboardPanel',navReports:'reportPanel',navIndustry:'industryPanel',navDocuments:'documentPanel',navModelSettings:'modelSettingsPanel'};
  const nav=document.querySelector('nav');
  for(const [id,panel] of Object.entries(panels)){
    const button=$(id);
    button.setAttribute('aria-controls',panel);button.prepend(icon(id));nav.append(button);
  }
  function current(){
    const entry=Object.entries(panels).find(([,panel])=>!$(panel).hidden);
    for(const id of Object.keys(panels)){
      if(id===entry?.[0])$(id).setAttribute('aria-current','page');
      else $(id).removeAttribute('aria-current');
    }
    if(entry)$('pageTitle').textContent=$(entry[0]).textContent;
  }
  const changes=new MutationObserver(current);
  for(const panel of Object.values(panels))changes.observe($(panel),{attributeFilter:['hidden']});
  current();
  const menu=$('menuToggle');menu.append(icon('menu'));
  function toggle(open){
    document.body.classList.toggle('showMenu',open);
    menu.setAttribute('aria-expanded',String(open));
    menu.setAttribute('aria-label',open?'收起导航':'打开导航');
  }
  menu.onclick=()=>{
    const open=!document.body.classList.contains('showMenu');
    toggle(open);
    if(open)nav.querySelector('button[aria-current],button:not([hidden])')?.focus();
  };
  nav.addEventListener('click',e=>{
    if(e.target.closest('button')){
      if(document.body.classList.contains('showMenu'))menu.focus();
      toggle(false);
      window.scrollTo(0,0);
    }
  });
  document.addEventListener('keydown',e=>{
    if(e.key==='Escape'&&document.body.classList.contains('showMenu')){toggle(false);menu.focus();}
  });
  document.addEventListener('click',e=>{if(!e.target.closest('#sidebar,#menuToggle'))toggle(false);});
  document.addEventListener('sessionStarted',()=>{
    $('avatar').textContent=Array.from(currentUser.username)[0].toUpperCase();current();
  });
  document.addEventListener('sessionReset',()=>{toggle(false);$('avatar').textContent='';});
  const screenTitle=$('dashboardPanel').querySelector('h2');
  const actions=element('div',undefined,'screenActions');
  const heading=element('div',undefined,'screenHeading');
  screenTitle.before(heading);heading.append(screenTitle,actions);
  const filters=element('button','表格筛选');
  const shortcut=$('teamShortcut');
  toolbar.id='sheetFilters';
  filters.setAttribute('aria-controls',toolbar.id);
  const narrow=matchMedia('(max-width:860px)');
  let override=null;
  function updateFilters(){
    const onlyDaily=!teamSummary.hidden&&$('dashboardPanel').querySelector('.empty').classList.contains('noOtherData');
    const expanded=override??(!narrow.matches&&!onlyDaily);
    toolbar.hidden=!expanded;
    const applied=$('dashboardStart').value||$('dashboardEnd').value||materialSelect.value||datasetInput.value!=='default';
    filters.textContent=(expanded?'收起筛选':'表格筛选')+(applied?' · 已选':'');
    filters.setAttribute('aria-expanded',String(expanded));
  }
  filters.onclick=()=>{override=toolbar.hidden;updateFilters();};
  const onModeChange=new MutationObserver(updateFilters);
  onModeChange.observe(teamSummary,{attributeFilter:['hidden']});
  onModeChange.observe($('dashboardPanel').querySelector('.empty'),{attributeFilter:['class']});
  for(const field of [datasetInput,materialSelect,$('dashboardStart'),$('dashboardEnd')])field.addEventListener('change',updateFilters);
  narrow.addEventListener('change',()=>{override=null;toggle(false);updateFilters();});
  actions.append(shortcut,filters,$('refreshDashboard'),fullButton,backButton);
  shortcut.classList.add('dailyShortcut');
  fullButton.classList.add('expandScreen');
  updateFilters();
  document.addEventListener('sessionReset',()=>{override=null;updateFilters();});
  const zone=$('dropzone');
  zone.addEventListener('dragover',()=>zone.classList.add('dragging'));
  for(const event of ['dragleave','drop'])zone.addEventListener(event,()=>zone.classList.remove('dragging'));
  const fileState=()=>{
    zone.classList.toggle('hasFile',!!selectedFile);
    zone.querySelector('.chooseFile').textContent=selectedFile?'更换文件':'选择文件';
  };
  zone.addEventListener('drop',fileState);$('file').addEventListener('change',fileState);
  document.addEventListener('sessionReset',fileState);
})();
