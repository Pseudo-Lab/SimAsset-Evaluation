// Render before the page modules bind translations, refresh and theme controls.
(() => {
  const header = document.querySelector('header[data-workspace]');
  const page = header.dataset.workspace;
  const offline = page === 'cases' && document.querySelector('meta[name="case-source"]')?.content !== 'database';
  const links = [
    ['catalog', '/catalog', '에셋 도감'],
    ['review', '/', '결과 검토'],
    ['cases', '/case-search', '사례 검색'],
    ['engines', '/engines/', '엔진 비교'],
    ['ops', '/ops', '평가 운영'],
  ];
  const refresh = page === 'ops' ? '운영 정보 새로고침' : '결과 새로고침';
  const meeting = page === 'meeting';
  const navigation = `
    <a class="brand" href="${offline ? '/case-search' : '/'}" aria-label="SimAsset 홈">
      <svg class="brand-mark" viewBox="0 0 32 36" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" aria-hidden="true">
        <path d="m16 2 14 8v16l-14 8L2 26V10Z"/><path d="m2 10 14 8 14-8M16 18v16M9 6l14 8"/>
      </svg>SimAsset
    </a>
    <nav aria-label="작업 공간">
      ${links.filter(([id]) => !offline || id === page).map(([id, path, label]) =>
        `<a href="${path}"${id === (meeting ? 'review' : page) ? ' aria-current="page"' : ''}>${label}</a>`
      ).join('')}
      ${offline ? '' : '<a data-theme-link target="_blank" rel="noopener">Grafana <span aria-hidden="true">↗</span></a>'}
    </nav>`;
  if (meeting) {
    header.insertAdjacentHTML('afterbegin', navigation);
    for (const link of header.querySelectorAll('a')) {
      if (link.hasAttribute('data-theme-link')) link.href = header.dataset.grafana;
      if (link.getAttribute('href') === '/') {
        link.onclick = event => { event.preventDefault(); document.getElementById('exit').click(); };
      } else {
        link.target = '_blank';
        link.rel = 'noopener';
      }
    }
    return;
  }
  header.innerHTML = navigation + `
    <div class="header-actions">
      ${offline ? '<span id="round" data-label="round">1회차</span>' : ''}
      <select id="language" aria-label="화면 언어" title="화면 언어">
        <option value="ko">한국어</option><option value="en">English</option>
      </select>
      <select id="theme" aria-label="화면 테마" title="화면 테마">
        <option value="dark">다크</option><option value="light">라이트</option><option value="system">시스템</option>
      </select>
      <button type="button" id="refresh" class="icon-button" aria-label="${refresh}" title="${refresh}">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true">
          <path d="M20 7v5h-5M4 17v-5h5M19 12a7 7 0 0 0-12-5L4 10m16 4-3 3a7 7 0 0 1-12-5"/>
        </svg>
      </button>
    </div>`;
  // The team proxy replaces the dashboard origin only in text/html responses.
  if (!offline) header.querySelector('[data-theme-link]').href = header.dataset.grafana;
})();
