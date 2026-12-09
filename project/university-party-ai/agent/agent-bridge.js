(async () => {
  try {
    const response = await fetch('http://127.0.0.1:8090/agent-session', { method: 'POST' });
    const data = await response.json();
    if (!response.ok || !data.token) throw new Error(data.error || '无法连接知识库');
    localStorage.setItem('weknora_token', data.token);
    if (data.refresh_token) localStorage.setItem('weknora_refresh_token', data.refresh_token);
    localStorage.removeItem('weknora_user'); localStorage.removeItem('weknora_tenant');
    localStorage.removeItem('weknora_selected_tenant_id'); localStorage.removeItem('weknora_selected_tenant_name');
    location.replace('/');
  } catch (err) { document.getElementById('error').textContent = err.message + '。请先启动知识问答 Agent。'; }
})();
