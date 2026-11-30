"""Authenticated, revision-checked editing for the ARTE paper-plan page."""
import hashlib
import hmac
import json
import os
import re
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlsplit

import bleach

PAGE = 'arte-paper-plan-20260922.html'
API = '/api/paper-plan'
LIMIT = 8 * 1024 * 1024
LOCK = threading.Lock()
TAGS = {'section', 'article', 'aside', 'div', 'span', 'p', 'h2', 'h3', 'h4',
        'strong', 'em', 'b', 'i', 'u', 's', 'br', 'hr', 'a', 'figure', 'figcaption',
        'img', 'blockquote', 'ul', 'ol', 'li', 'table', 'thead', 'tbody', 'tr',
        'th', 'td', 'details', 'summary', 'code', 'pre', 'sub', 'sup'}


def allowed_attribute(tag, name, value):
    if name in ('id', 'class', 'role', 'aria-label', 'alt', 'title'):
        return True
    if name == 'data-size':
        return tag == 'figure' and value in ('small', 'medium', 'full')
    if name in ('width', 'height', 'colspan', 'rowspan'):
        return value.isdigit() and 0 < int(value) <= 10000
    if name == 'loading':
        return tag == 'img' and value in ('lazy', 'eager')
    if name in ('scope', 'open', 'tabindex', 'rel'):
        return True
    if name == 'target':
        return tag == 'a' and value == '_blank'
    if name in ('href', 'src'):
        if (tag, name) not in (('a', 'href'), ('img', 'src')):
            return False
        if value.startswith('data:'):
            return tag == 'img' and bool(re.fullmatch(
                r'data:image/(png|jpeg|webp);base64,[A-Za-z0-9+/=\r\n]+', value))
        return urlsplit(value).scheme in ('', 'http', 'https', 'mailto') and (
            tag == 'a' or urlsplit(value).scheme != 'mailto')
    return False


def sanitize(content):
    return bleach.clean(content, tags=TAGS, attributes=allowed_attribute,
                        protocols={'http', 'https', 'mailto', 'data'}, strip=True)


def read_page(root):
    text = (root / PAGE).read_text(encoding='utf-8')
    match = re.search(r'<main>(.*?)</main>', text, re.S)
    if not match:
        raise ValueError('페이지 본문을 찾을 수 없습니다')
    return text, match, hashlib.sha256(text.encode()).hexdigest()


def save_page(root, history, revision, content):
    if not isinstance(content, str) or not content.strip():
        raise ValueError('빈 본문은 저장하지 않습니다')
    clean = sanitize(content)
    with LOCK:
        text, match, current = read_page(root)
        if revision != current:
            return None
        updated = text[:match.start(1)] + clean + text[match.end(1):]
        history.mkdir(parents=True, exist_ok=True, mode=0o700)
        backup = history / (current + '.html')
        if not backup.exists():
            backup.write_text(text, encoding='utf-8')
            backup.chmod(0o600)
        fd, tmp = tempfile.mkstemp(prefix='.paper-plan-', dir=root)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as out:
                out.write(updated)
                out.flush()
                os.fsync(out.fileno())
            os.chmod(tmp, (root / PAGE).stat().st_mode & 0o777)
            os.replace(tmp, root / PAGE)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        return hashlib.sha256(updated.encode()).hexdigest()


def handle(handler, root, token, method):
    path = urlsplit(handler.path).path
    if path not in (API, API + '/auth'):
        return False
    if method == 'GET' and path == API:
        _, match, revision = read_page(root)
        handler.send_json(200, {'html': match[1], 'revision': revision})
        return True
    supplied = handler.headers.get('X-Portal-Token', '')
    if not token or not hmac.compare_digest(supplied.encode(), token.encode()):
        handler.send_json(401, {'error': '작성자 인증이 필요합니다'})
        return True
    origin = handler.headers.get('Origin')
    if origin and urlsplit(origin).netloc != handler.headers.get('Host'):
        handler.send_json(403, {'error': '다른 사이트의 저장 요청은 허용하지 않습니다'})
        return True
    if method == 'POST' and path == API + '/auth':
        handler.send_json(200, {'ok': True})
        return True
    if method != 'POST' or path != API:
        handler.send_json(405, {'error': '지원하지 않는 요청입니다'})
        return True
    try:
        size = int(handler.headers.get('Content-Length', '0'))
        if not 0 < size <= LIMIT:
            handler.send_json(413, {'error': '본문은 8 MB 이하여야 합니다'})
            return True
        body = json.loads(handler.rfile.read(size))
        if not isinstance(body, dict):
            raise ValueError('잘못된 저장 요청입니다')
        revision = save_page(root, root.parents[2] / '.portal_page_history',
                             body.get('revision'), body.get('html'))
        if revision is None:
            handler.send_json(409, {'error': '다른 곳에서 페이지가 변경됐습니다. 내용을 복사한 뒤 새로고침해 주세요.'})
        else:
            handler.send_json(200, {'ok': True, 'revision': revision})
    except (ValueError, TypeError, UnicodeError):
        handler.send_json(400, {'error': '저장할 본문 형식을 확인해 주세요'})
    except OSError:
        handler.send_json(500, {'error': '파일 저장에 실패했습니다. 현재 내용을 유지하고 다시 시도해 주세요.'})
    return True
