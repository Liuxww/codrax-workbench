const API = '/api/workbench/v1';
const {artifact,job,project} = document.body.dataset;
const frame = document.getElementById('report-frame');
const status = document.getElementById('evidence-status');
let loadId;

function loadReport(page='', platform='') {
  loadId = crypto.getRandomValues(new Uint32Array(4)).join('-');
  const params = new URLSearchParams({load_id:loadId});
  if (platform) params.set('app_platform',platform);
  status.replaceChildren();
  frame.src = API + `/artifacts/${encodeURIComponent(artifact)}/online?${params}` + (page ? '#'+page : '');
}

window.addEventListener('message',async event => {
  if (event.source !== frame.contentWindow || event.origin !== 'null') return;
  const data = event.data;
  if (!data || data.load_id !== loadId) return;
  if (data.type === 'perfsage.report-platform') {
    // The parent must navigate the sandbox so the Strict session cookie is sent.
    if (['harmony','guest'].includes(data.platform) && ['overview','frame'].includes(data.page)) {
      loadReport(data.page,data.platform);
    }
    return;
  }
  if (data.type !== 'perfsage.evidence' || typeof data.evidence_id !== 'string') return;
  // Only resolve registered evidence, never a URL supplied by the report.
  try {
    const response = await fetch(API+`/jobs/${encodeURIComponent(job)}/evidence/${encodeURIComponent(data.evidence_id)}`);
    const evidence = await response.json();
    if (data.load_id !== loadId) return;
    if (!response.ok) {
      status.textContent = evidence.message || '无法读取该证据。';
      return;
    }
    const summary = document.createElement('pre');
    summary.textContent = JSON.stringify(evidence.summary || evidence,null,2);
    status.replaceChildren(summary);
    if ((evidence.allowed_actions || []).includes('download') && evidence.asset_id) {
      const link = document.createElement('a');
      link.textContent = '下载该证据的原始 Trace';
      link.href = API + `/projects/${encodeURIComponent(project)}/assets/${encodeURIComponent(evidence.asset_id)}/download`;
      link.setAttribute('download','');
      status.append(link);
    }
  } catch {
    if (data.load_id === loadId) status.textContent = '证据加载失败，请稍后重试。';
  }
});
loadReport();
