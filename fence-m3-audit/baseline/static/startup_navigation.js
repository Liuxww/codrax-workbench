(() => {
  const tabs = document.querySelectorAll('.startup-report [data-page-target]');
  const pages = document.querySelectorAll('.startup-report .report-page');
  const instances = [...document.querySelectorAll('[data-startup-instance]')];
  const sidebar = document.querySelector('[data-startup-instance-nav]');
  const counts = new Map();
  instances.forEach(article => {
    const name = article.dataset.startupInstance;
    const count = (counts.get(name) || 0) + 1; counts.set(name, count);
    if (!sidebar) return;
    const link = document.createElement('a');
    link.href = '#' + article.id;
    link.textContent = name + ' · 第' + count + '次启动';
    link.dataset.startupInstanceTarget = article.id;
    sidebar.append(link);
  });
  let selectedInstance = instances[0];
  const controllers = new Map();
  instances.forEach(article => {
    const panels = [...article.querySelectorAll('[data-startup-cause-title]')];
    panels.forEach(panel=>{
      const summary=panel.querySelector('summary');
      const causeTitle=globalThis.PerfSageFrameTraceEvidence?.causeTitle;
      if(summary&&typeof causeTitle==='function'){summary.title=summary.textContent;summary.textContent=causeTitle(summary.textContent);}
    });
    if (!panels.length) return;
    let candidates = panels, selected = panels[0];
    function show(panel, zoom = false) {
      selected = panel;
      panels.forEach(item => { item.hidden = item !== panel; item.open = item === panel; });
      if (zoom && panel) article.dispatchEvent(new CustomEvent('startup-root-selection', {bubbles:true, detail:{
        label:panel.dataset.startupCauseTitle,
        start_ms:Number(panel.dataset.startupProblemStart), end_ms:Number(panel.dataset.startupProblemEnd)
      }}));
    }
    controllers.set(article, {
      stage(stage, overview = false, labels = null) {
        candidates = panels.filter(panel => labels ? labels.includes(panel.dataset.startupCauseTitle) :
          !stage || Number(panel.dataset.startupProblemEnd) > stage.start_ms && Number(panel.dataset.startupProblemStart) < stage.end_ms);
        show(overview ? null : candidates.includes(selected) ? selected : candidates[0]);
      },
      focus(region) {
        const match = candidates.filter(panel => panel.dataset.startupCauseTitle === region.label)
          .sort((a,b) => Math.abs(Number(a.dataset.startupProblemStart)-region.start_ms)-Math.abs(Number(b.dataset.startupProblemStart)-region.start_ms))[0];
        if (match) show(match);
      }
    });
    show(null);
    article.dispatchEvent(new CustomEvent('startup-overview-request',{bubbles:true}));
  });
  document.addEventListener('startup-stage-selection', event => controllers.get(event.target.closest('article'))?.stage(event.detail.stage,event.detail.overview,event.detail.labels));
  document.addEventListener('startup-focus-selection', event => controllers.get(event.target.closest('article'))?.focus(event.detail));
  function navigate() {
    const hash = location.hash.slice(1) || 'overview';
    const destination = document.getElementById(hash);
    const page = destination?.closest('.report-page') || document.getElementById('overview');
    if (page.id === 'details') {
      selectedInstance = instances.includes(destination) ? destination : selectedInstance;
      instances.forEach(article => { article.hidden = article !== selectedInstance; });
      sidebar?.querySelectorAll('[data-startup-instance-target]').forEach(link => {
        link.setAttribute('aria-current', String(link.dataset.startupInstanceTarget === selectedInstance?.id));
      });
    }
    pages.forEach(item => item.classList.toggle('active', item === page));
    tabs.forEach(tab => {
      const active = tab.dataset.pageTarget === page.id;
      tab.classList.toggle('active', active);
      if (active) tab.setAttribute('aria-current', 'page');
      else tab.removeAttribute('aria-current');
    });
    if (destination && destination !== page) destination.scrollIntoView({block: 'start'});
  }
  tabs.forEach(tab => tab.addEventListener('click', () => {
    location.hash = tab.dataset.pageTarget;
    navigate();
    window.scrollTo({top: 0});
  }));
  window.addEventListener('hashchange', navigate);
  navigate();
})();
