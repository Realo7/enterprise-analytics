const modelSettingsButton=element('button','DeepSeek配置');modelSettingsButton.id='navModelSettings';modelSettingsButton.hidden=true;document.querySelector('nav').append(modelSettingsButton);
const modelSettingsPanel=element('section');modelSettingsPanel.id='modelSettingsPanel';modelSettingsPanel.hidden=true;$('workspace').append(modelSettingsPanel);
const modelState=element('p');modelState.id='modelSettingsState';
const modelKey=document.createElement('input');modelKey.id='deepseekKey';modelKey.type='password';modelKey.autocomplete='new-password';modelKey.maxLength=256;modelKey.placeholder='粘贴完整API Key；已保存时留空保留原密钥';
const modelId=document.createElement('input');modelId.id='deepseekModel';modelId.maxLength=80;modelId.value='deepseek-flash';
const keyLabel=element('label','本企业API Key');keyLabel.append(modelKey);
const idLabel=element('label','模型ID');idLabel.append(modelId);
const saveModelButton=element('button','保存配置','primary');saveModelButton.id='saveDeepseekSettings';
const testModelButton=element('button','测试已保存配置');testModelButton.id='testDeepseekSettings';
const removeModelButton=element('button','移除密钥并停用本企业AI');removeModelButton.id='removeDeepseekSettings';
modelSettingsPanel.append(element('h2','DeepSeek配置'),element('p','配置用于本企业的字段识别、行业分析方案和经营报告。保存后立即生效，无需重启；其他企业的配置不受影响。'),modelState,keyLabel,idLabel,saveModelButton,testModelButton,removeModelButton,
  element('p','密钥由服务器使用Windows账户加密保存，页面只显示掩码。输入框不会回填已保存的密钥。','muted'),
  element('p','连接测试会向DeepSeek发送一条固定测试消息，产生少量模型用量，不发送客户数据。请先保存修改，再测试。','muted'));
function displayModelSettings(data){
  const label={enterprise:'使用本企业配置',server:'使用服务器默认配置',none:'尚未配置',disabled:'本企业AI已停用'}[data.source];
  modelState.textContent=`${label}${data.masked_key?' · '+data.masked_key:''}`;modelId.value=data.model;modelKey.value='';
  testModelButton.disabled=!data.configured;
}
async function loadModelSettings(){
  document.body.classList.remove('screenMode');view('modelSettingsPanel');if(typeof reviewPanel!=='undefined')reviewPanel.hidden=true;
  modelKey.value='';modelState.textContent='正在读取配置状态……';
  const owner=currentUser?.id;
  try{const data=await request('/settings/deepseek');if(owner!==currentUser?.id || !token)return;displayModelSettings(data);}catch(e){message(e.message);}
}
modelSettingsButton.onclick=loadModelSettings;
saveModelButton.onclick=async()=>{
  const owner=currentUser?.id;const value=modelKey.value.trim();modelKey.value='';saveModelButton.disabled=true;
  try{
    const data=await request('/settings/deepseek',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({api_key:value || null,model:modelId.value.trim()})});
    if(owner!==currentUser?.id || !token)return;displayModelSettings(data);message('DeepSeek配置已保存并立即生效。');
  }catch(e){message(e.message);}finally{saveModelButton.disabled=false;}
};
testModelButton.onclick=async()=>{
  const owner=currentUser?.id;testModelButton.disabled=true;message('正在测试已保存的DeepSeek配置……');
  try{const result=await request('/settings/deepseek/test',{method:'POST'});if(owner!==currentUser?.id || !token)return;message(result.message);}
  catch(e){if(owner===currentUser?.id && token)message(e.message);}finally{testModelButton.disabled=false;}
};
removeModelButton.onclick=async()=>{
  if(!confirm('移除后，本企业将停用DeepSeek，不会自动回退到服务器默认密钥。确认移除？'))return;
  const owner=currentUser?.id;removeModelButton.disabled=true;
  try{const data=await request('/settings/deepseek',{method:'DELETE'});if(owner!==currentUser?.id || !token)return;displayModelSettings(data);message('密钥已移除，本企业AI已停用；可重新保存新密钥启用。');}
  catch(e){message(e.message);}finally{removeModelButton.disabled=false;}
};
document.addEventListener('sessionReset',()=>{modelKey.value='';modelState.textContent='';modelId.value='deepseek-flash';modelSettingsButton.hidden=true;});
for(const id of ['navUpload','navHistory','navDashboard','navReports','navIndustry'])if($(id))$(id).addEventListener('click',()=>{modelKey.value='';});
