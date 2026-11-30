#!/usr/bin/env python3
from __future__ import annotations

import gzip
import json
import mimetypes
import os
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse
from live_monitor import READER as LIVE_READER
from page_editor import handle as handle_page_editor

ROOT = Path(__file__).resolve().parent
DATA_PATH = ROOT / 'portal_data.json'
AGENT_MONITOR_PREVIEW_ROOT = ROOT / 'assets' / 'agent-monitor-preview'
AGENT_MONITOR_PREVIEW_INDEX = AGENT_MONITOR_PREVIEW_ROOT / 'index.json'
_STATIC_GZIP_CACHE = {}
# 쓰기는 기본으로 닫혀 있다. PORTAL_WRITE_TOKEN 환경변수나 저장소 루트의
# .portal_write_token 파일이 있어야 미팅을 추가·수정할 수 있다.
WRITE_TOKEN_PATH = ROOT.parents[2] / '.portal_write_token'


def _write_token():
    token = os.environ.get('PORTAL_WRITE_TOKEN')
    if token:
        return token.strip()
    if WRITE_TOKEN_PATH.exists():
        return WRITE_TOKEN_PATH.read_text(encoding='utf-8').strip()
    return ''


WRITE_TOKEN = _write_token()
MEETING_FIELDS = ('id', 'date', 'title', 'status', 'summary', 'href')
REMOVED_PAGE_PATHS = {
    'advisor.html',
    'calendar.html',
    'llm-minutes.html',
    'meeting.html',
    'framework-control-data.html',
    'framework-control-lifecycle.html',
    'framework-active-deterministic-route.html',
    'framework-clustering-guide.html',
    'framework-clustering-technical-details.html',
    'framework-control-audit.html',
    'framework-control-sampling.html',
    'framework-control-ui.html',
    'framework-control-universe.html',
    'framework-control-validation.html',
    'framework-exit-research-extension.html',
    'framework-module-catalog.html',
    'framework-primitive-regime-roadmap.html',
    'framework-variable-candidate.html',
    'framework-variable-data.html',
    'framework-variable-evaluation.html',
    'framework-variable-exit.html',
    'framework-variable-framework.html',
    'framework-variable-guide.html',
    'framework-variable-reporting.html',
    'framework-variable-tuning.html',
    'three-stage-agentic-research-meeting.html',
    'evaluation-agent-team.html',
    'profile38-integrated-meeting.html',
    'prior-day-causal-reevaluation-meeting.html',
    'feature-profile-generation-agent.html',
    'feature-profile-generation-runs.html',
    'feature-profile-quality-profit-generation.html',
    'hypothesis-contract-lab.html',
    'prior-day-atlas-codex-agent.html',
    'prior-day-atlas2-codex-agent.html',
}
VISUAL_ARTIFACTS = {
    'algo-ask-slope-vamp5-widespread-lowflow-w120': [
        {
            'url': '/assets/meeting/20260629-integrated/trade_windows_overview.jpg',
            'title': '거래 구간 overview',
            'caption': '후보가 켜지는 가격/호가 구간을 한 번에 훑어보는 montage입니다.',
        },
        {
            'url': '/assets/meeting/20260629-integrated/100790_20260424_micro_thin_ask_to_mid_lowflow_w120.png',
            'title': '100790 · signal window',
            'caption': 'micro/thin ask 조건 이후 진입 후보가 생기는 구간입니다.',
        },
        {
            'url': '/assets/meeting/20260629-integrated/trade_window_100790_positive.jpg',
            'title': '100790 · positive trade window',
            'caption': '양수로 끝난 실제 거래 후보 구간입니다.',
        },
        {
            'url': '/assets/meeting/20260629-integrated/trade_window_092220_loss.jpg',
            'title': '092220 · loss trade window',
            'caption': '같은 계열 신호가 실패한 구간입니다. 반증 조건을 볼 때 중요합니다.',
        },
    ],
    'algo-regime-selector-30m-promoted-rule': [
        {
            'url': '/assets/meeting/20260629-integrated/trade_windows_overview.jpg',
            'title': 'selector trade-window overview',
            'caption': 'selector가 고르는 primitive 후보들이 실제로 켜진 가격/호가 구간을 모아 본 montage입니다.',
        },
        {
            'url': '/assets/meeting/20260629-integrated/selector_error_decomposition.svg',
            'title': 'selector error decomposition',
            'caption': '선택기가 놓친 양수 구간과 잘못 켠 구간을 분해한 그림입니다.',
        },
        {
            'url': '/assets/meeting/20260629-integrated/blindspot_measurements.svg',
            'title': 'blind spot measurements',
            'caption': 'threshold, selection, tail, liquidity 착시를 분해한 요약입니다.',
        },
        {
            'url': '/assets/meeting/20260629-integrated/stage_ladder.svg',
            'title': 'validation ladder',
            'caption': '후보가 승격되기 전 거쳐야 하는 검증 단계를 보여줍니다.',
        },
        {
            'url': '/assets/meeting/20260629-integrated/trade_window_100790_positive.jpg',
            'title': '100790 · selected positive window',
            'caption': 'selector가 켜야 하는 양수 primitive 구간의 대표 사례입니다.',
        },
        {
            'url': '/assets/meeting/20260629-integrated/trade_window_092220_loss.jpg',
            'title': '092220 · selected loss window',
            'caption': 'selector가 피해야 하는 손실 구간의 대표 사례입니다.',
        },
    ],
    'algo-maker-spread-absorption-strict10': [
        {
            'url': '/figures/profit_structure_20260616.png',
            'title': 'profit structure',
            'caption': 'spread capture와 adverse selection 회피가 수익으로 연결되는 구조입니다.',
        },
        {
            'url': '/figures/orderbook_20260616.png',
            'title': 'orderbook context',
            'caption': 'maker 후보가 보는 호가창과 체결 환경입니다.',
        },
        {
            'url': '/assets/meeting/20260629-integrated/trade_window_490470_positive.jpg',
            'title': 'maker-like positive window',
            'caption': '유동성 공급형 후보가 양수로 보이는 구간 예시입니다.',
        },
    ],
    'algo-woven-lowmid-regime-crossasset': [
        {
            'url': '/assets/meeting/20260629-integrated/montage.png',
            'title': 'integrated trade montage',
            'caption': '여러 종목/날짜에서 조건화된 거래 후보가 보이는 구간입니다.',
        },
        {
            'url': '/assets/meeting/20260629-integrated/plain_language_pipeline.svg',
            'title': 'conditioned strategy pipeline',
            'caption': '기반 신호에 레짐/교차자산 조건을 얹는 흐름입니다.',
        },
        {
            'url': '/assets/meeting/20260629-integrated/trade_window_038060_20260423.jpg',
            'title': '038060 · conditioned window',
            'caption': '조건 게이트 이후 남는 거래 후보 구간입니다.',
        },
    ],
}

ACTIVE_DIAGNOSTIC_DIR = '/assets/algorithm-board'
TRADE_ASSETS = '/assets/meeting/20260629-integrated'


def active_combo_artifacts(algo_id, signal_url, signal_title, trade_url, trade_title):
    return [
        {
            'url': f'{ACTIVE_DIAGNOSTIC_DIR}/{algo_id}-diagnostic.svg',
            'title': 'active combo diagnostic',
            'caption': 'mean/median bps, 표본 수, 선택 조건을 한 장으로 정리한 진단 차트입니다.',
        },
        {
            'url': f'{TRADE_ASSETS}/trade_windows_overview.jpg',
            'title': 'trade-window overview',
            'caption': '같은 primitive 계열 후보들이 실제로 켜진 가격/호가 구간을 모아 본 montage입니다.',
        },
        {
            'url': signal_url,
            'title': signal_title,
            'caption': '해당 active combo와 가까운 호가/flow 신호가 실제로 나타난 구간입니다.',
        },
        {
            'url': trade_url,
            'title': trade_title,
            'caption': '대표 양수 거래 후보 구간입니다. 진입 전후 가격 경로를 확인하는 용도입니다.',
        },
        {
            'url': f'{TRADE_ASSETS}/trade_window_092220_loss.jpg',
            'title': '092220 · loss trade window',
            'caption': '같은 primitive 계열이 실패한 구간입니다. 반증 조건과 selector 개선 포인트를 볼 때 사용합니다.',
        },
    ]


VISUAL_ARTIFACTS.update({
    'algo-active-spread-bps-q70-and-vol-flow-q20-and-ask-queue-depth-at-l1-q20': active_combo_artifacts(
        'algo-active-spread-bps-q70-and-vol-flow-q20-and-ask-queue-depth-at-l1-q20',
        f'{TRADE_ASSETS}/100790_20260424_micro_thin_ask_to_mid_lowflow_w120.png',
        '100790 · low-flow thin-ask signal',
        f'{TRADE_ASSETS}/trade_window_100790_positive.jpg',
        '100790 · positive trade window',
    ),
    'algo-active-spread-bps-q60-and-vol-flow-q20-and-ask-queue-depth-at-l1-q20': active_combo_artifacts(
        'algo-active-spread-bps-q60-and-vol-flow-q20-and-ask-queue-depth-at-l1-q20',
        f'{TRADE_ASSETS}/038060_20260423_vamp5_thin_ask_to_micro_lowflow_w60.png',
        '038060 · thin-ask low-flow signal',
        f'{TRADE_ASSETS}/trade_window_038060_20260423.jpg',
        '038060 · positive trade window',
    ),
    'algo-active-spread-bps-q80-and-maker-buy-fill-pressure-q20-and-ask-queue-depth-at-l1-q20': active_combo_artifacts(
        'algo-active-spread-bps-q80-and-maker-buy-fill-pressure-q20-and-ask-queue-depth-at-l1-q20',
        f'{TRADE_ASSETS}/490470_20260424_vamp5_thin_ask_to_micro_lowflow_w60.png',
        '490470 · maker-pressure thin-ask signal',
        f'{TRADE_ASSETS}/trade_window_490470_positive.jpg',
        '490470 · positive trade window',
    ),
    'algo-active-mid-px-q30-and-vol-flow-q20-and-ask-queue-depth-at-l1-q20': active_combo_artifacts(
        'algo-active-mid-px-q30-and-vol-flow-q20-and-ask-queue-depth-at-l1-q20',
        f'{TRADE_ASSETS}/100790_20260424_micro_thin_ask_to_mid_lowflow_w120.png',
        '100790 · mid/micro low-flow signal',
        f'{TRADE_ASSETS}/trade_window_100790_positive.jpg',
        '100790 · positive trade window',
    ),
    'algo-active-spread-bps-q60-and-vol-flow-q20-and-book-skew-l1-vs-l2-3-q80': active_combo_artifacts(
        'algo-active-spread-bps-q60-and-vol-flow-q20-and-book-skew-l1-vs-l2-3-q80',
        f'{TRADE_ASSETS}/353200_20260422_vamp5_bid_skew_to_micro_lowflow_w120.png',
        '353200 · bid-skew low-flow signal',
        f'{TRADE_ASSETS}/trade_window_353200_20260422.jpg',
        '353200 · positive trade window',
    ),
    'algo-active-microprice-q30-and-vol-flow-q20-and-ask-queue-depth-at-l1-q20': active_combo_artifacts(
        'algo-active-microprice-q30-and-vol-flow-q20-and-ask-queue-depth-at-l1-q20',
        f'{TRADE_ASSETS}/356680_20260423_vamp5_thin_ask_to_micro_lowflow_w60.png',
        '356680 · microprice low-flow signal',
        f'{TRADE_ASSETS}/trade_window_356680_20260423.jpg',
        '356680 · positive trade window',
    ),
    'algo-active-mid-px-q30-and-vol-flow-q20-and-book-skew-l1-vs-l2-3-q80': active_combo_artifacts(
        'algo-active-mid-px-q30-and-vol-flow-q20-and-book-skew-l1-vs-l2-3-q80',
        f'{TRADE_ASSETS}/064350_20260423_vamp5_bid_skew_to_micro_lowflow_w120.png',
        '064350 · bid-skew low-flow signal',
        f'{TRADE_ASSETS}/trade_window_064350_20260423.jpg',
        '064350 · positive trade window',
    ),
    'algo-active-spread-bps-q60-and-maker-buy-fill-pressure-q20-and-ask-queue-depth-at-l1-q20': active_combo_artifacts(
        'algo-active-spread-bps-q60-and-maker-buy-fill-pressure-q20-and-ask-queue-depth-at-l1-q20',
        f'{TRADE_ASSETS}/005935_20260424_vamp5_thin_ask_to_micro_lowflow_w60.png',
        '005935 · maker-pressure low-flow signal',
        f'{TRADE_ASSETS}/trade_window_005935_20260424.jpg',
        '005935 · positive trade window',
    ),
    'algo-active-microprice-q30-and-vol-flow-q20-and-book-skew-l1-vs-l2-3-q80': active_combo_artifacts(
        'algo-active-microprice-q30-and-vol-flow-q20-and-book-skew-l1-vs-l2-3-q80',
        f'{TRADE_ASSETS}/353200_20260422_vamp5_bid_skew_to_micro_lowflow_w120.png',
        '353200 · microprice/bid-skew signal',
        f'{TRADE_ASSETS}/trade_window_353200_20260422.jpg',
        '353200 · positive trade window',
    ),
})


def load_state():
    if DATA_PATH.exists():
        return json.loads(DATA_PATH.read_text(encoding='utf-8'))
    return {'meta': {'updated_at': None}, 'advisor': {'meetings': []}}


def save_state(state):
    """portal_data.json 을 임시 파일에 쓰고 바꿔치운다. 중간에 끊겨도 안 깨진다."""
    state.setdefault('meta', {})['updated_at'] = datetime.now(timezone.utc).isoformat()
    tmp = DATA_PATH.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(tmp, DATA_PATH)


def clean_meeting(payload):
    """받은 미팅 레코드를 검사해서 필요한 필드만 남긴다. 문제가 있으면 사유를 돌려준다."""
    if not isinstance(payload, dict):
        return None, 'meeting 은 객체여야 한다'
    row = {key: payload.get(key) for key in MEETING_FIELDS if payload.get(key) is not None}
    for key in ('id', 'date', 'title'):
        if not isinstance(row.get(key), str) or not row[key].strip():
            return None, f'{key} 가 없다'
    href = row.get('href')
    if href is not None:
        if not isinstance(href, str) or not href.endswith('.html') or '/' in href:
            return None, 'href 는 같은 폴더의 .html 파일 이름이어야 한다'
        if not (ROOT / href).exists():
            return None, f'{href} 가 없다'
    return row, None


def load_agent_monitor_preview():
    if not AGENT_MONITOR_PREVIEW_INDEX.exists():
        return {'sessions': [], 'tasks': [], 'meetings': [], 'overview': {}}
    return json.loads(AGENT_MONITOR_PREVIEW_INDEX.read_text(encoding='utf-8'))


def agent_monitor_snapshot_path(index, session_key):
    allowed = {
        str(row.get('key'))
        for row in index.get('sessions') or []
        if isinstance(row, dict) and row.get('key')
    }
    if session_key not in allowed:
        return None
    candidate = (AGENT_MONITOR_PREVIEW_ROOT / 'snapshots' / f'{session_key}.json').resolve()
    try:
        candidate.relative_to((AGENT_MONITOR_PREVIEW_ROOT / 'snapshots').resolve())
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def load_agent_monitor_snapshot(index, session_key):
    path = agent_monitor_snapshot_path(index, session_key)
    if not path:
        return None
    return json.loads(path.read_text(encoding='utf-8'))


def agent_monitor_graph(session_key, snapshot):
    trace = (snapshot or {}).get('trace') or {}
    session = trace.get('session') or {}
    event_count = len(trace.get('events') or [])
    return {
        'version': 1,
        'rootSessionKey': session_key,
        'agents': [
            {
                'id': f'main-{session_key}',
                'depth': 0,
                'kind': 'main',
                'label': 'Main',
                'role': session.get('harness') or 'agent session',
                'status': 'main',
                'traceAvailability': 'available',
                'traceSessionKey': session_key,
                'traceEventCount': event_count,
                'linkQuality': 'exact',
                'linkMethod': 'root',
            }
        ],
    }


def meeting_summary(entry):
    return {
        'id': entry.get('id'),
        'date': entry.get('date') or entry.get('created_at'),
        'created_at': entry.get('created_at'),
        'title': entry.get('title'),
        'status': entry.get('status'),
        'summary': entry.get('summary') or entry.get('notes') or entry.get('prep'),
        'href': entry.get('href'),
    }


def is_session_minutes_entry(entry):
    if str(entry.get('id') or '').startswith('llm-minutes-'):
        return True
    kind = str(entry.get('minutes_kind') or entry.get('type') or '').lower()
    return any(token in kind for token in ('세션', 'llm', 'codex', 'claude'))


def minutes_summary(entry):
    workstreams = []
    for row in entry.get('workstreams') or []:
        if not isinstance(row, dict):
            continue
        workstreams.append({
            'title': row.get('title'),
            'session_count': row.get('session_count'),
        })
    return {
        'id': entry.get('id'),
        'date': entry.get('date') or entry.get('created_at'),
        'created_at': entry.get('created_at'),
        'title': entry.get('title'),
        'status': entry.get('status'),
        'type': entry.get('type'),
        'minutes_kind': entry.get('minutes_kind'),
        'summary': entry.get('summary'),
        'metrics': entry.get('metrics') or {},
        'next_actions': entry.get('next_actions') or [],
        'workstreams': workstreams,
    }


def public_minutes_detail(entry):
    clean = dict(entry)
    if not is_session_minutes_entry(clean):
        return clean
    clean.pop('body', None)
    clean.pop('artifacts', None)
    clean['sessions'] = [
        {
            key: row.get(key)
            for key in ('source', 'time', 'user_messages', 'tool_calls')
            if row.get(key) is not None
        }
        for row in clean.get('sessions') or []
        if isinstance(row, dict)
    ]
    clean['workstreams'] = [
        {
            key: row.get(key)
            for key in ('title', 'session_count', 'topic', 'actions')
            if row.get(key) not in (None, '', [])
        }
        for row in clean.get('workstreams') or []
        if isinstance(row, dict)
    ]
    return clean


def public_minutes_state(minutes, entry_id=None, include_rollup=False):
    minutes = minutes or {}
    entries = [row for row in minutes.get('entries') or [] if isinstance(row, dict)]
    if entry_id:
        selected = next((row for row in entries if str(row.get('id')) == str(entry_id)), None)
        return {'entries': [public_minutes_detail(selected)] if selected else []}
    result = {'entries': [minutes_summary(row) for row in entries]}
    if include_rollup:
        result['rollup'] = minutes.get('rollup') or {}
    return result


def enrich_algorithm_board(board):
    entries = []
    for entry in (board or {}).get('entries') or []:
        entries.append({**entry, 'visual_artifacts': VISUAL_ARTIFACTS.get(entry.get('id'), [])})
    return {**(board or {}), 'entries': entries}


def scoped_state(state, view, entry_id=None):
    common = {'meta': state.get('meta', {})}
    advisor = state.get('advisor') or {}
    if view == 'advisor':
        meetings = advisor.get('meetings') or []
        return {
            **common,
            'advisor': {
                'meetings': [meeting_summary(item) for item in meetings],
                'meeting': meeting_summary(advisor.get('meeting') or {}) if advisor.get('meeting') else {},
            },
        }
    if view == 'meeting':
        return {**common, 'advisor': advisor}
    if view == 'algorithm-board':
        return {**common, 'algorithm_board': enrich_algorithm_board(state.get('algorithm_board', {}))}
    if view == 'llm-minutes':
        return {
            **common,
            'meeting_minutes': public_minutes_state(
                state.get('meeting_minutes', {}),
                entry_id=entry_id,
                include_rollup=not bool(entry_id),
            ),
        }
    view_keys = {
        'index': ['advisor', 'issues', 'meeting_minutes', 'algorithm_board', 'board'],
        'issues': ['issues'],
        'board': ['board'],
        'advisor-decisions': ['advisor'],
        'advisor-shares': ['advisor'],
        'advisor-feedback': ['advisor'],
        'calendar': ['advisor', 'issues', 'meeting_minutes'],
        'ai-reports': ['ai_reports'],
    }
    keys = view_keys.get(view)
    if keys:
        values = {}
        for key in keys:
            if key == 'meeting_minutes':
                values[key] = public_minutes_state(state.get(key, {}))
            else:
                values[key] = state.get(key, {})
        return {**common, **values}
    return {
        **common,
        'advisor': {'meetings': [meeting_summary(item) for item in advisor.get('meetings') or []]},
    }

class PortalHandler(SimpleHTTPRequestHandler):
    server_version = 'KRXPortal/2.1'

    def translate_path(self, path):
        parsed = urlparse(path).path
        if parsed == '/':
            parsed = '/index.html'
        resolved = (ROOT / parsed.lstrip('/')).resolve()
        try:
            resolved.relative_to(ROOT)
        except ValueError:
            return str(ROOT / '__not_found__')
        return str(resolved)

    def end_headers(self):
        path = urlparse(self.path).path
        if path.startswith('/api/') or path == '/' or path.endswith('.html'):
            self.send_header('Cache-Control', 'no-store, max-age=0')
        elif path.endswith(('.js', '.css')):
            self.send_header('Cache-Control', 'no-cache')
        else:
            self.send_header('Cache-Control', 'public, max-age=3600')
        super().end_headers()

    def send_json(self, status, data):
        body = json.dumps(data, ensure_ascii=False).encode('utf-8')
        if 'gzip' in (self.headers.get('Accept-Encoding') or '') and len(body) > 1024:
            body = gzip.compress(body, compresslevel=1)
            compressed = True
        else:
            compressed = False
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        if compressed:
            self.send_header('Content-Encoding', 'gzip')
            self.send_header('Vary', 'Accept-Encoding')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_gzip_static(self, path):
        file_path = Path(self.translate_path(path))
        try:
            resolved = file_path.resolve()
            if not resolved.is_file():
                return False
            resolved.relative_to(ROOT)
            stat = resolved.stat()
            cache_key = (str(resolved), stat.st_mtime_ns, stat.st_size)
            cached = _STATIC_GZIP_CACHE.get(cache_key)
            if cached is None:
                cached = gzip.compress(resolved.read_bytes(), compresslevel=1)
                _STATIC_GZIP_CACHE.clear()
                _STATIC_GZIP_CACHE[cache_key] = cached
            self.send_response(200)
            self.send_header('Content-Type', self.guess_type(str(resolved)))
            self.send_header('Content-Encoding', 'gzip')
            self.send_header('Vary', 'Accept-Encoding')
            self.send_header('Content-Length', str(len(cached)))
            self.send_header('Last-Modified', self.date_time_string(stat.st_mtime))
            self.end_headers()
            self.wfile.write(cached)
            return True
        except (OSError, ValueError):
            return False

    def do_HEAD(self):
        path = urlparse(self.path).path
        if path.lstrip('/') in REMOVED_PAGE_PATHS:
            self.send_error(404, 'File not found')
            return
        return super().do_HEAD()

    def do_GET(self):
        if handle_page_editor(self, ROOT, WRITE_TOKEN, 'GET'):
            return
        path = urlparse(self.path).path
        if path == '/api/live-monitor':
            query = parse_qs(urlparse(self.path).query)
            key = (query.get('session') or [None])[0]
            strategy = (query.get('strategy') or [None])[0]
            try:
                return self.send_json(200, LIVE_READER.snapshot(key, strategy))
            except KeyError:
                return self.send_json(404, {'error': 'session_not_found'})
        if path.lstrip('/') in REMOVED_PAGE_PATHS:
            return self.send_json(404, {'ok': False, 'error': 'page removed'})
        if path == '/api/agent-monitor-preview':
            return self.send_json(200, load_agent_monitor_preview())
        if path == '/api/sessions':
            return self.send_json(200, load_agent_monitor_preview().get('sessions') or [])
        if path == '/api/repomap':
            index = load_agent_monitor_preview()
            sessions = index.get('sessions') or []
            if not sessions:
                return self.send_json(404, {'ok': False, 'error': 'preview not built'})
            snapshot = load_agent_monitor_snapshot(index, str(sessions[0].get('key') or ''))
            if not snapshot:
                return self.send_json(404, {'ok': False, 'error': 'snapshot not found'})
            return self.send_json(200, snapshot.get('city') or {})
        if path.startswith('/api/sessions/'):
            index = load_agent_monitor_preview()
            parts = [unquote(part) for part in path.removeprefix('/api/sessions/').split('/')]
            session_key = parts[0] if parts else ''
            snapshot = load_agent_monitor_snapshot(index, session_key)
            if not snapshot:
                return self.send_json(404, {'ok': False, 'error': 'session not found'})
            if len(parts) == 2 and parts[1] == 'snapshot':
                return self.send_json(200, snapshot)
            if len(parts) == 2 and parts[1] == 'trace':
                return self.send_json(200, snapshot.get('trace') or {})
            if len(parts) == 2 and parts[1] == 'citymap':
                return self.send_json(200, snapshot.get('city') or {})
            if len(parts) == 2 and parts[1] == 'agents':
                return self.send_json(200, agent_monitor_graph(session_key, snapshot))
            if len(parts) == 4 and parts[1] == 'agents' and parts[3] == 'trace':
                graph = agent_monitor_graph(session_key, snapshot)
                if parts[2] == graph['agents'][0]['id']:
                    return self.send_json(200, snapshot.get('trace') or {})
                return self.send_json(404, {'ok': False, 'error': 'agent not found'})
            if len(parts) == 2 and parts[1] == 'report':
                return self.send_json(200, {
                    'state': 'none',
                    'stale': False,
                    'judgeAvailable': False,
                    'judgeClis': [],
                })
            return self.send_json(404, {'ok': False, 'error': 'not found'})
        if path == '/api/state':
            query = parse_qs(urlparse(self.path).query)
            view = (query.get('view') or ['advisor'])[0]
            entry_id = (query.get('id') or [None])[0]
            return self.send_json(200, scoped_state(load_state(), view, entry_id=entry_id))
        if path == '/portal_data.json':
            return self.send_json(404, {'ok': False, 'error': 'not found'})
        if path.startswith('/api/'):
            return self.send_json(404, {'ok': False, 'error': 'not found'})
        if path.endswith(('.js', '.css')) and 'gzip' in (self.headers.get('Accept-Encoding') or ''):
            if self.send_gzip_static(path):
                return
        if path == '/favicon.ico':
            self.send_response(204)
            self.end_headers()
            return
        return super().do_GET()

    def do_POST(self):
        if handle_page_editor(self, ROOT, WRITE_TOKEN, 'POST'):
            return
        path = urlparse(self.path).path
        if path not in ('/api/add', '/api/update'):
            return self.send_json(404, {'ok': False, 'error': 'unknown endpoint'})
        if not WRITE_TOKEN:
            return self.send_json(403, {'ok': False, 'error': 'PORTAL_WRITE_TOKEN 없이 띄운 서버는 읽기 전용이다'})
        if (self.headers.get('X-Portal-Token') or '') != WRITE_TOKEN:
            return self.send_json(401, {'ok': False, 'error': 'X-Portal-Token 이 맞지 않는다'})
        try:
            length = int(self.headers.get('Content-Length') or 0)
            body = json.loads(self.rfile.read(length) or b'{}')
        except (ValueError, json.JSONDecodeError):
            return self.send_json(400, {'ok': False, 'error': '본문이 JSON 이 아니다'})

        row, problem = clean_meeting(body.get('meeting') or body)
        if problem:
            return self.send_json(400, {'ok': False, 'error': problem})

        state = load_state()
        meetings = state.setdefault('advisor', {}).setdefault('meetings', [])
        existing = next((i for i, x in enumerate(meetings) if x.get('id') == row['id']), None)
        if path == '/api/add':
            if existing is not None:
                return self.send_json(409, {'ok': False, 'error': f"{row['id']} 가 이미 있다. /api/update 를 쓸 것"})
            meetings.append(row)
        else:
            if existing is None:
                return self.send_json(404, {'ok': False, 'error': f"{row['id']} 가 없다"})
            meetings[existing] = {**meetings[existing], **row}
        meetings.sort(key=lambda x: str(x.get('date') or ''), reverse=True)
        save_state(state)
        return self.send_json(200, {'ok': True, 'meeting': row, 'count': len(meetings)})

    def guess_type(self, path):
        if path.endswith('.js'):
            return 'text/javascript'
        if path.endswith('.css'):
            return 'text/css'
        return mimetypes.guess_type(path)[0] or 'application/octet-stream'


if __name__ == '__main__':
    port = int(os.environ.get('PORT', '8053'))
    host = os.environ.get('HOST', '127.0.0.1')
    os.chdir(ROOT)
    httpd = ThreadingHTTPServer((host, port), PortalHandler)
    print(f'KRX portal serving {ROOT} on http://{host}:{port}', flush=True)
    httpd.serve_forever()
