/* One visible detail panel per independent execution; offline and Shadow DOM safe. */
globalThis.PerfSageFrameTimeline = (() => {
  function mount(root) {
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
