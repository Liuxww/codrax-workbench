/* One visible detail panel per independent execution; offline and Shadow DOM safe. */
globalThis.PerfSageFrameTimeline = (() => {
  function mount(root) {
    root.querySelectorAll('.problem-focus').forEach(container => {
      if (container.dataset.focusReady === 'true') return;
      const rows = [...container.querySelectorAll('[data-focus-page]')];
      const prev = container.querySelector('[data-focus-prev]');
      const next = container.querySelector('[data-focus-next]');
      const status = container.querySelector('[data-focus-status]');
      if (!prev || !next || !status || !rows.length) return;
      let page = 0;
      const pages = Math.ceil(rows.length / 3);
      function show(value) {
        page = Math.max(0, Math.min(pages - 1, value));
        rows.forEach(row => { row.hidden = Number(row.dataset.focusPage) !== page; });
        prev.disabled = page === 0;
        next.disabled = page === pages - 1;
        status.textContent = `第 ${page + 1} / ${pages} 页 · 共 ${rows.length} 条`;
      }
      prev.addEventListener('click', () => show(page - 1));
      next.addEventListener('click', () => show(page + 1));
      container.dataset.focusReady = 'true';
      show(0);
    });
    root.querySelectorAll('.timeline-trial').forEach(container => {
      if (container.dataset.timelineReady === 'true') return;
      const select = container.querySelector('[data-timeline-window]');
      const panels = [...container.querySelectorAll('[data-timeline-panel]')];
      if (!select || !panels.length) return;
      function show(value, expand = false) {
        const detail = container.querySelector('.timeline-optional-detail');
        if (expand && detail) detail.open = true;
        const selected = panels.some(panel => panel.dataset.timelinePanel === String(value)) ? String(value) : '0';
        select.value = selected;
        panels.forEach(panel => { panel.hidden = panel.dataset.timelinePanel !== selected; });
        container.querySelectorAll('[data-timeline-select]').forEach(mark => {
          mark.setAttribute('aria-pressed', String(mark.dataset.timelineSelect === selected));
        });
      }
      select.addEventListener('change', () => show(select.value));
      container.querySelectorAll('[data-timeline-select]').forEach(mark => {
        mark.addEventListener('click', () => show(mark.dataset.timelineSelect, true));
        mark.addEventListener('keydown', event => {
          if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault(); show(mark.dataset.timelineSelect, true);
          }
        });
      });
      container.dataset.timelineReady = 'true';
      show(select.value);
    });
  }
  return { mount };
})();
