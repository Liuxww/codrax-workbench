/* Shared offline resource-table pagination for documents and Shadow DOM hosts. */
globalThis.PerfSageResourceTables = (() => {
  function mount(root) {
    root.querySelectorAll('.resource-table').forEach(container => {
      if (container.dataset.paginationReady === 'true') return;
      const rows = [...container.querySelectorAll('tbody > tr')];
      const size = 5;
      const pages = Math.max(1, Math.ceil(rows.length / size));
      const previous = container.querySelector('[data-resource-page="previous"]');
      const next = container.querySelector('[data-resource-page="next"]');
      const status = container.querySelector('[data-resource-page-status]');
      if (!previous || !next || !status) return;
      let page = 0;
      function show(index) {
        page = Math.min(pages - 1, Math.max(0, index));
        rows.forEach((row, i) => { row.hidden = i < page * size || i >= (page + 1) * size; });
        container.dataset.page = String(page);
        previous.disabled = page === 0;
        next.disabled = page === pages - 1;
        status.textContent = `第 ${page + 1} / ${pages} 页 · 共 ${rows.length} 条`;
      }
      previous.addEventListener('click', () => show(page - 1));
      next.addEventListener('click', () => show(page + 1));
      container.dataset.paginationReady = 'true';
      show(0);
    });
  }
  return { mount };
})();
