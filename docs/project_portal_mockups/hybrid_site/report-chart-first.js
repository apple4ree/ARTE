(() => {
  const activate = () => {
    const body = document.body;
    if (!body || document.querySelector('.report-topbar')) return;
    body.classList.add('chart-first-report');
    document.querySelector('main')?.classList.add('chart-first-main');
    const file = location.pathname.split('/').pop() || '';
    const category = /meeting/.test(file) ? 'meetings' : /performance/.test(file) ? 'performance' : /research/.test(file) ? 'research' : 'home';
    const nav = [
      ['index.html', '홈', 'home'],
      ['meetings.html', '미팅 페이지', 'meetings'],
      ['research.html', '연구 페이지', 'research'],
      ['performance.html', '성과 페이지', 'performance'],
      ['live.html', '라이브', 'live'],
    ].map(([href, label, key]) => `<a href="${href}"${key === category ? ' class="active"' : ''}>${label}</a>`).join('');
    const header = document.createElement('header');
    header.className = 'report-topbar';
    header.innerHTML = `<a class="report-topbar__brand" href="index.html"><span>DL</span>Dami Lab</a><nav aria-label="포털 카테고리">${nav}</nav><span class="report-topbar__status">Research report</span>`;
    body.prepend(header);
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', activate, { once: true });
  else activate();
})();
