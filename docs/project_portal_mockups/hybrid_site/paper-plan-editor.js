(() => {
  'use strict';
  const main = document.querySelector('main');
  const API = '/api/paper-plan';
  const KEY = 'arte-page-author';
  let token = sessionStorage.getItem(KEY) || '';
  let revision = '', saved = '', timer, saving = false, blocked = false, active = false;
  let block = null, dragged = null, selectedImage = null;
  let history = [], cursor = 0;
  const bar = document.createElement('div');
  bar.className = 'page-editor-bar';
  bar.innerHTML = '<span role="status" aria-live="polite">읽기 전용</span><button type="button" data-action="auth">작성자 인증</button><button type="button" data-action="undo" hidden>되돌리기</button><button type="button" data-action="redo" hidden>다시 실행</button><button type="button" data-action="retry" hidden>저장 재시도</button><button type="button" data-action="logout" hidden>잠그기</button>';
  document.body.append(bar);
  const status = bar.querySelector('[role=status]');
  const menu = document.createElement('div');
  menu.className = 'page-editor-menu';
  menu.hidden = true;
  menu.innerHTML = '<button data-kind="p">본문</button><button data-kind="h2">제목</button><button data-kind="h3">소제목</button><button data-kind="ul">목록</button><button data-kind="image">이미지</button>';
  document.body.append(menu);
  const grip = document.createElement('button');
  grip.type = 'button'; grip.className = 'page-editor-grip'; grip.textContent = '⠿';
  grip.title = '드래그로 블록 이동 · Alt+↑/↓로 순서 이동';
  grip.setAttribute('aria-label', '블록 이동'); grip.draggable = true; grip.hidden = true;
  document.body.append(grip);
  const imageTools = document.createElement('div');
  imageTools.className = 'page-editor-menu'; imageTools.hidden = true;
  imageTools.innerHTML = '<button data-size="small">50%</button><button data-size="medium">75%</button><button data-size="full">100%</button><button data-size="replace">그림 교체</button>';
  document.body.append(imageTools);
  const file = document.createElement('input');
  file.type = 'file'; file.accept = 'image/png,image/jpeg,image/webp'; file.hidden = true;
  document.body.append(file);
  function place(node, target) {
    const rect = target.getBoundingClientRect();
    node.hidden = false;
    node.style.left = `${Math.max(8, Math.min(rect.left, innerWidth - 270))}px`;
    node.style.top = `${Math.max(8, Math.min(rect.bottom + 5, innerHeight - 100))}px`;
  }
  async function request(path, body) {
    const response = await fetch(path, body === undefined ? {} : {
      method: 'POST', headers: {'Content-Type': 'application/json', 'X-Portal-Token': token},
      body: JSON.stringify(body)
    });
    const result = await response.json();
    if (!response.ok) {
      const error = new Error(result.error || '요청 실패'); error.code = response.status; throw error;
    }
    return result;
  }
  function markChanged(record = true) {
    if (record && history[cursor] !== main.innerHTML) {
      history = history.slice(0, cursor + 1); history.push(main.innerHTML);
      if (history.length > 60) history.shift();
      cursor = history.length - 1;
    }
    if (!blocked) status.textContent = '저장 대기 중…';
    clearTimeout(timer); timer = setTimeout(save, 1000);
  }
  async function save() {
    if (!active || saving || blocked || main.innerHTML === saved) return;
    saving = true; const html = main.innerHTML;
    status.textContent = '저장 중…';
    try {
      const result = await request(API, {html, revision});
      revision = result.revision; saved = html;
      status.textContent = '저장됨'; bar.querySelector('[data-action=retry]').hidden = true;
    } catch (error) {
      status.textContent = error.message;
      blocked = error.code === 409 || error.code === 401;
      bar.querySelector('[data-action=retry]').hidden = false;
    } finally {
      saving = false;
      if (!blocked && main.innerHTML !== html) timer = setTimeout(save, 1000);
    }
  }
  async function authenticate() {
    if (!token) token = prompt('포털 작성자 인증키를 입력하세요. 이 탭에서만 유지됩니다.') || '';
    if (!token) return;
    try {
      await request(API + '/auth', {});
      const current = await request(API);
      main.innerHTML = current.html; revision = current.revision; saved = main.innerHTML;
      history = [saved]; cursor = 0; active = true; blocked = false;
      sessionStorage.setItem(KEY, token);
      main.contentEditable = 'true'; main.spellcheck = false;
      document.execCommand('defaultParagraphSeparator', false, 'p');
      document.body.classList.add('page-editing');
      bar.querySelector('[data-action=auth]').hidden = true;
      for (const name of ['undo', 'redo', 'logout']) bar.querySelector(`[data-action=${name}]`).hidden = false;
      status.textContent = '바로 수정 가능 · / 메뉴 · 자동 저장';
    } catch (error) {
      token = ''; sessionStorage.removeItem(KEY); status.textContent = error.message;
    }
  }
  function undo(delta) {
    const next = cursor + delta;
    if (next < 0 || next >= history.length) return;
    cursor = next; main.innerHTML = history[cursor];
    grip.hidden = imageTools.hidden = menu.hidden = true;
    markChanged(false);
  }
  bar.addEventListener('click', async event => {
    switch (event.target.dataset.action) {
      case 'auth': await authenticate(); break;
      case 'undo': undo(-1); break;
      case 'redo': undo(1); break;
      case 'retry': if (blocked) { alert('내용을 복사해 보관한 뒤 새로고침하고 다시 인증해 주세요.'); } else save(); break;
      case 'logout':
        await save();
        if (main.innerHTML !== saved) { status.textContent = '저장되지 않은 내용이 있어 잠그지 않았습니다.'; return; }
        sessionStorage.removeItem(KEY); location.reload(); break;
    }
  });
  function textBlock(node) {
    return (node?.nodeType === 1 ? node : node?.parentElement)?.closest('p,h2,h3,h4,li,blockquote');
  }
  main.addEventListener('input', event => {
    if (!active || event.isComposing) return;
    markChanged();
    const target = textBlock(getSelection().anchorNode);
    if (target && target.textContent.trim() === '/') { block = target; place(menu, target); }
    else menu.hidden = true;
  });
  main.addEventListener('compositionend', () => { if (active) markChanged(); });
  main.addEventListener('paste', event => {
    if (!active) return;
    event.preventDefault();
    document.execCommand('insertText', false, event.clipboardData.getData('text/plain'));
  });
  main.addEventListener('keydown', event => {
    if (!active) return;
    if ((event.ctrlKey || event.metaKey) && ['z', 'y'].includes(event.key.toLowerCase())) {
      event.preventDefault(); undo(event.shiftKey || event.key.toLowerCase() === 'y' ? 1 : -1);
    }
    if (event.key === 'Escape') menu.hidden = imageTools.hidden = true;
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') { event.preventDefault(); save(); }
  });
  menu.addEventListener('click', event => {
    const kind = event.target.dataset.kind;
    if (!kind || !block?.isConnected) return;
    menu.hidden = true;
    if (kind === 'image') { selectedImage = null; file.click(); return; }
    const replacement = document.createElement(kind);
    replacement.innerHTML = kind === 'ul' ? '<li><br></li>' : '<br>';
    block.replaceWith(replacement);
    const range = document.createRange(); range.selectNodeContents(replacement.firstElementChild || replacement);
    range.collapse(true); const selection = getSelection(); selection.removeAllRanges(); selection.addRange(range);
    main.focus(); markChanged();
  });
  main.addEventListener('click', event => {
    if (!active) return;
    if (event.target.closest('a')) event.preventDefault();
    if (event.target.tagName === 'IMG') {
      event.preventDefault(); selectedImage = event.target; place(imageTools, selectedImage);
    } else imageTools.hidden = true;
  });
  imageTools.addEventListener('click', event => {
    const size = event.target.dataset.size;
    if (!selectedImage?.isConnected || !size) return;
    if (size === 'replace') file.click();
    else { const figure = selectedImage.closest('figure'); if (figure) { figure.dataset.size = size; markChanged(); } }
    imageTools.hidden = true;
  });
  file.addEventListener('change', async () => {
    const selected = file.files[0]; file.value = '';
    if (!selected) return;
    if (!['image/png','image/jpeg','image/webp'].includes(selected.type) || selected.size > 2 * 1024 * 1024) {
      alert('PNG, JPEG, WebP 이미지(2 MB 이하)를 선택해 주세요.'); return;
    }
    const data = await new Promise((resolve, reject) => {
      const reader = new FileReader(); reader.onload = () => resolve(reader.result);
      reader.onerror = reject; reader.readAsDataURL(selected);
    });
    if (selectedImage?.isConnected) {
      selectedImage.src = data; selectedImage.removeAttribute('width'); selectedImage.removeAttribute('height');
      const link = selectedImage.closest('figure')?.querySelector('.figure-open'); if (link) link.remove();
    } else if (block?.isConnected) {
      const figure = document.createElement('figure');
      figure.innerHTML = '<div class="figure-scroll"><img alt=""></div><figcaption>그림 설명</figcaption>';
      figure.querySelector('img').src = data; block.replaceWith(figure);
    }
    markChanged();
  });
  function movable(target) {
    return target.closest('figure,.table-wrap,table,blockquote,ul,ol') || target.closest('p,h2,h3,h4');
  }
  main.addEventListener('mousemove', event => {
    if (!active || dragged || !menu.hidden) return;
    const target = movable(event.target); if (!target) return;
    block = target; const rect = target.getBoundingClientRect();
    grip.hidden = false; grip.style.left = `${Math.max(0, rect.left - 28)}px`; grip.style.top = `${Math.max(0, rect.top)}px`;
  });
  grip.addEventListener('dragstart', event => {
    dragged = block; event.dataTransfer.setData('text/plain', 'ARTE block'); event.dataTransfer.effectAllowed = 'move';
  });
  grip.addEventListener('keydown', event => {
    if (!event.altKey || !block || !['ArrowUp','ArrowDown'].includes(event.key)) return;
    const sibling = event.key === 'ArrowUp' ? block.previousElementSibling : block.nextElementSibling;
    if (!sibling) return; event.preventDefault();
    if (event.key === 'ArrowUp') sibling.before(block); else sibling.after(block);
    markChanged(); grip.hidden = true;
  });
  main.addEventListener('dragover', event => { if (active) event.preventDefault(); });
  main.addEventListener('drop', event => {
    if (!active) return;
    event.preventDefault(); const target = movable(event.target);
    if (dragged && target && target !== dragged && !dragged.contains(target)) {
      if (event.clientY < target.getBoundingClientRect().top + target.offsetHeight / 2) target.before(dragged);
      else target.after(dragged);
      markChanged();
    }
    dragged = null; grip.hidden = true;
  });
  grip.addEventListener('dragend', () => { dragged = null; grip.hidden = true; });
  window.addEventListener('scroll', () => {
    imageTools.hidden = grip.hidden = true;
    if (!menu.hidden && block?.isConnected) place(menu, block);
  }, true);
  window.addEventListener('beforeunload', event => {
    if (active && main.innerHTML !== saved) { event.preventDefault(); event.returnValue = ''; }
  });
  if (token) authenticate();
})();
