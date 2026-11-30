(() => {
  const root = document.querySelector('[data-page-calendar]');
  if (!root) return;

  const kind = root.dataset.calendarKind || 'research';
  const importantHrefs = new Set([
    'framework-status.html',
    'research-map.html',
    'feature-profile-profit-window-research.html',
    'agentic-hypothesis-code-v2.html',
    'prior-day-atlas2-independent-oos.html',
    'optimal-stopping-exit-learning.html',
    'agentic-research-framework-meeting.html',
    'profit-region-to-oos-meeting.html',
    'representative-stock-feature-profile-meeting.html',
    'weekly-research-advisor-meeting.html',
  ]);
  const favoritesKey = 'krx-portal-page-favorites.v1';
  const pages = [...root.querySelectorAll('a[href$=".html"]')].map((link) => ({
    href: link.getAttribute('href'),
    title: link.querySelector('strong')?.textContent.trim() || link.textContent.trim(),
    important: importantHrefs.has(link.getAttribute('href')),
  }));
  const loadFavorites = () => {
    try { return new Set(JSON.parse(localStorage.getItem(favoritesKey) || '[]')); }
    catch { return new Set(); }
  };
  const favorites = loadFavorites();
  const saveFavorites = () => localStorage.setItem(favoritesKey, JSON.stringify([...favorites]));

  const esc = (value) => String(value).replace(/[&<>"']/g, (char) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  })[char]);

  const dateInKst = (value) => {
    const time = Date.parse(value || '');
    if (Number.isNaN(time)) return '';
    const parts = new Intl.DateTimeFormat('en-US', {
      timeZone: 'Asia/Seoul', year: 'numeric', month: '2-digit', day: '2-digit'
    }).formatToParts(new Date(time));
    const byType = Object.fromEntries(parts.map((part) => [part.type, part.value]));
    return `${byType.year}-${byType.month}-${byType.day}`;
  };

  const render = (datedPages) => {
    const months = [...new Set(datedPages.map((page) => page.date.slice(0, 7)))].sort();
    let monthIndex = months.length - 1;
    let filter = 'all';

    root.classList.remove('calendar-loading');
    root.classList.add('page-calendar');
    root.innerHTML = `
      <div class="calendar-page-shell">
        <div class="calendar-filters" aria-label="페이지 보기">
          <span>페이지 보기</span>
          <button class="active" type="button" data-calendar-filter="all">전체 <b>${datedPages.length}</b></button>
          <button type="button" data-calendar-filter="important">중요 <b>${datedPages.filter((page) => page.important).length}</b></button>
          <button type="button" data-calendar-filter="favorite">즐겨찾기 <b data-favorite-count>${favorites.size}</b></button>
        </div>
        <div class="cal-toolbar">
          <button type="button" data-calendar-prev aria-label="이전 달">‹</button>
          <strong data-calendar-title></strong>
          <button type="button" data-calendar-next aria-label="다음 달">›</button>
        </div>
        <div class="calbox">
          <div class="cal-weekdays"><span>일</span><span>월</span><span>화</span><span>수</span><span>목</span><span>금</span><span>토</span></div>
          <div class="cal-grid page-calendar-grid" data-calendar-grid></div>
        </div>
        <p class="calendar-empty" data-calendar-empty></p>
      </div>`;

    const previous = root.querySelector('[data-calendar-prev]');
    const next = root.querySelector('[data-calendar-next]');
    const title = root.querySelector('[data-calendar-title]');
    const grid = root.querySelector('[data-calendar-grid]');
    const empty = root.querySelector('[data-calendar-empty]');
    const filterButtons = [...root.querySelectorAll('[data-calendar-filter]')];

    const visiblePages = () => datedPages.filter((page) => {
      if (filter === 'important') return page.important;
      if (filter === 'favorite') return favorites.has(page.href);
      return true;
    });

    const draw = () => {
      const [year, month] = months[monthIndex].split('-').map(Number);
      const days = new Date(Date.UTC(year, month, 0)).getUTCDate();
      const firstDay = new Date(Date.UTC(year, month - 1, 1)).getUTCDay();
      const cellCount = Math.ceil((firstDay + days) / 7) * 7;
      const visible = visiblePages();

      title.textContent = `${year}년 ${month}월`;
      previous.disabled = monthIndex === 0;
      next.disabled = monthIndex === months.length - 1;
      filterButtons.forEach((button) => button.classList.toggle('active', button.dataset.calendarFilter === filter));
      root.querySelector('[data-favorite-count]').textContent = favorites.size;
      empty.textContent = filter === 'favorite' && !visible.length ? '즐겨찾기한 페이지가 없습니다.' : '';
      grid.innerHTML = Array.from({ length: cellCount }, (_, index) => {
        const day = index - firstDay + 1;
        if (day < 1 || day > days) return '<div class="cal-cell muted-cell"></div>';
        const date = `${months[monthIndex]}-${String(day).padStart(2, '0')}`;
        const entries = visible.filter((page) => page.date === date);
        const links = entries.map((page) => `<div class="calendar-entry"><a class="cal-event ${kind}" href="${esc(page.href)}" title="${esc(page.title)}">${esc(page.title)}</a><button class="calendar-favorite ${favorites.has(page.href) ? 'active' : ''}" type="button" data-favorite="${esc(page.href)}" aria-label="${esc(page.title)} 즐겨찾기" aria-pressed="${favorites.has(page.href)}">★</button></div>`).join('');
        return `<div class="cal-cell ${entries.length ? 'has-events' : ''}"><div class="cal-day">${day}</div><div class="cal-events">${links}</div></div>`;
      }).join('');
    };

    previous.addEventListener('click', () => { monthIndex -= 1; draw(); });
    next.addEventListener('click', () => { monthIndex += 1; draw(); });
    filterButtons.forEach((button) => button.addEventListener('click', () => {
      filter = button.dataset.calendarFilter;
      const visible = visiblePages();
      if (visible.length) {
        const latest = visible.reduce((current, page) => page.date > current.date ? page : current);
        monthIndex = months.indexOf(latest.date.slice(0, 7));
      }
      draw();
    }));
    root.addEventListener('click', (event) => {
      const button = event.target.closest('[data-favorite]');
      if (!button) return;
      const href = button.dataset.favorite;
      if (favorites.has(href)) favorites.delete(href);
      else favorites.add(href);
      saveFavorites();
      draw();
    });
    draw();
  };

  Promise.all(pages.map(async (page) => {
    const response = await fetch(page.href, { method: 'HEAD', cache: 'no-store' });
    return { ...page, date: dateInKst(response.headers.get('last-modified')) };
  })).then((pagesWithDates) => {
    const datedPages = pagesWithDates.filter((page) => page.date);
    if (!datedPages.length) throw new Error('last-modified unavailable');
    render(datedPages);
  }).catch(() => {
    root.classList.remove('calendar-loading');
    root.querySelector('.calendar-loading-message')?.remove();
    root.insertAdjacentHTML('afterbegin', '<p class="lead">수정일을 불러오지 못했습니다.</p>');
  });
})();
