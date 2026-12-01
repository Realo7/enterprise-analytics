const workflowControls = document.createElement('div');
const notes = document.createElement('textarea'); notes.placeholder = '说明金额含义、日期含义和保留字段，提交老板确认'; notes.rows = 3; notes.maxLength = 2000;
const proposeButton = document.createElement('button'); proposeButton.textContent = '提交字段映射审批';
const aiButton = document.createElement('button'); aiButton.textContent = '用DeepSeek建议字段（发送字段名）';
workflowControls.append(notes, document.createElement('br'), aiButton, proposeButton);
$('resultPanel').append(workflowControls);
proposeButton.onclick = async () => {
  try {
    const mappings = [...$('fields').querySelectorAll('select')].map(el => ({ column: Number(el.dataset.column), target: el.value || null }));
    await request(`/imports/${currentImport}/mapping-proposals`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ mappings, notes: notes.value }) });
    message('已提交，老板可在字段审批中确认。');
  } catch (e) { message(e.message); }
};
aiButton.onclick = async () => {
  if (!confirm('将本表字段名称发送至DeepSeek，不发送数据行。是否继续？')) return;
  aiButton.disabled = true;
  try {
    const result = await request(`/imports/${currentImport}/ai-mapping`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ send_field_names: true }) });
    for (const mapping of result.mappings) {
      const el = $('fields').querySelector(`select[data-column="${mapping.column}"]`);
      if (el) el.value = mapping.target || '';
    }
    message('DeepSeek建议已填入，请人工核对后提交审批。');
  } catch (e) { message(e.message); }
  finally { aiButton.disabled = false; }
};
const reviewButton = document.createElement('button'); reviewButton.textContent = '字段审批';
document.querySelector('nav').append(reviewButton);
const reviewPanel = document.createElement('section'); reviewPanel.hidden = true;
$('workspace').append(reviewPanel);
reviewButton.onclick = async () => {
  if (!token) return message('请先登录');
  view('historyPanel'); reviewPanel.hidden = false; reviewPanel.replaceChildren();
  try {
    const data = await request('/mapping-proposals');
    if (!data.items.length) reviewPanel.textContent = '暂无待查看的字段映射';
    for (const item of data.items) {
      const article = document.createElement('article');
      const text = document.createElement('p');
      text.textContent = `${item.status === 'approved' ? '已确认' : '待老板确认'} · ${item.body.notes}`;
      article.append(text);
      for (const mapping of item.body.mappings) {
        const p = document.createElement('p'); const field = item.body.source_fields.find(f => f.column === mapping.column);
        p.textContent = `${field?.source_name || mapping.column} → ${fieldLabels[mapping.target] || '不使用'}`; article.append(p);
      }
      if (currentUser?.role === 'owner' && item.status === 'pending') {
        const approve = document.createElement('button'); approve.textContent = '确认该版本并保存模板';
        approve.onclick = async () => {
          try {
            const r = await request(`/mapping-proposals/${item.id}/approve`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ content_hash: item.content_hash }) });
            approve.disabled = true; message(r.message);
          } catch (e) { message(e.message); }
        }; article.append(approve);
      }
      reviewPanel.append(article);
      if (item.status === 'approved') {
        const excluded = document.createElement('input'); excluded.placeholder = '排除合计/备注的原始行号，逗号分隔';
        const commit = document.createElement('button'); commit.textContent = '按已确认映射入库本批次';
        commit.onclick = async () => {
          try {
            const excludedRows = excluded.value.trim() ? excluded.value.split(/[,，]/).map(s => Number(s.trim())) : [];
            if (excludedRows.some(n => !Number.isInteger(n) || n < 1)) throw new Error('请输入有效原始行号');
            const keyText = prompt('可选业务键字段，多个字段用逗号分隔，例如 员工姓名,业务日期。留空则不跨批次去重。', '');
            const keyNames = {'员工姓名':'employee_name','业务日期':'business_date','成交金额':'order_amount','实收金额':'received_amount'};
            const businessKeyFields = (keyText || '').split(/[,，]/).map(s => keyNames[s.trim()] || s.trim()).filter(Boolean);
            const result = await request(`/imports/${item.batch_id}/commit`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ proposal_id: item.id, content_hash: item.content_hash, excluded_rows: excludedRows, business_key_fields: businessKeyFields }) });
            message(`已入库${result.row_count}行，跳过重复${result.skipped_duplicates || 0}行${result.duplicate ? '（此前已提交，本次未重复入库）' : ''}`);
          } catch (e) { message(e.message); }
        };
        article.append(excluded, commit);
      }
    }
  } catch (e) { message(e.message); }
};
for (const id of ['navUpload', 'navHistory', 'navDashboard', 'logout']) $(id).addEventListener('click', () => { reviewPanel.hidden = true; });
