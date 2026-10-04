(() => {
  const tabs = document.querySelectorAll('.startup-report [data-page-target]');
  const pages = document.querySelectorAll('.startup-report .report-page');
  function navigate() {
    const hash = location.hash.slice(1) || 'overview';
    const destination = document.getElementById(hash);
    const page = destination?.closest('.report-page') || document.getElementById('overview');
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
