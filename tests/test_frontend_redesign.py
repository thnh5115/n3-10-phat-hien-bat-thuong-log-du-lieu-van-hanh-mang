"""Static, HTTP allowlist, and security scanner guardrails for the unified UI redesign."""
from html.parser import HTMLParser
from pathlib import Path
import re

from fastapi.testclient import TestClient

from poc.backend.app import create_app
from poc.tools.build_schedule_local import scan_source

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / 'poc' / 'frontend'
EXPECTED_NAV = [
    ('/', 'Khám phá & Phân tích'),
    ('/intake', 'Nguồn dữ liệu'),
    ('/schedule', 'Chạy thử'),
]


class NavParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_main_nav = False
        self.current_link = None
        self.links = []
        self.ids = []

    def handle_starttag(self, tag, attrs):
        attr_map = dict(attrs)
        if attr_map.get('id'):
            self.ids.append(attr_map['id'])
        if tag == 'nav' and attr_map.get('aria-label') == 'Điều hướng chính':
            self.in_main_nav = True
        elif self.in_main_nav and tag == 'a':
            self.current_link = {
                'href': attr_map.get('href'),
                'current': attr_map.get('aria-current'),
                'text': [],
            }
        elif self.current_link is not None and tag == 'span' and 'nav-icon' in (attr_map.get('class') or ''):
            self.current_link['skip_icon'] = True

    def handle_endtag(self, tag):
        if tag == 'nav' and self.in_main_nav:
            self.in_main_nav = False
        elif tag == 'a' and self.current_link is not None:
            label = ''.join(self.current_link['text']).strip()
            self.links.append((self.current_link['href'], label, self.current_link['current']))
            self.current_link = None
        elif tag == 'span' and self.current_link is not None and self.current_link.get('skip_icon'):
            self.current_link['skip_icon'] = False

    def handle_data(self, data):
        if self.current_link is not None and not self.current_link.get('skip_icon'):
            self.current_link['text'].append(data)


def test_unified_app_shell_navigation_and_unique_dom_ids():
    pages = [
        ('index.html', '/'),
        ('intake.html', '/intake'),
        ('schedule.html', '/schedule'),
    ]
    for filename, active_href in pages:
        html = (FRONTEND / filename).read_text(encoding='utf-8')
        assert not re.search(r'https?://|<script[^>]*>\s*[^<]', html), filename
        parser = NavParser()
        parser.feed(html)
        assert [(href, label) for href, label, _ in parser.links] == EXPECTED_NAV, filename
        currents = [href for href, _, current in parser.links if current == 'page']
        assert currents == [active_href], filename
        assert len(parser.ids) == len(set(parser.ids)), f'Duplicate IDs in {filename}'


def test_all_frontend_scripts_enforce_safe_rendering_and_no_raw_localstorage():
    js_files = sorted(FRONTEND.glob('*.js'))
    assert len(js_files) >= 7
    for path in js_files:
        text = path.read_text(encoding='utf-8')
        assert 'innerHTML' not in text, path.name
        assert 'outerHTML' not in text, path.name
        assert 'insertAdjacentHTML' not in text, path.name
        assert 'localStorage' not in text, path.name
        assert 'eval(' not in text, path.name


def test_secret_scanner_passes_all_frontend_and_backend_files():
    for folder in (FRONTEND, ROOT / 'poc' / 'backend'):
        for path in sorted(folder.glob('*')):
            if path.is_file() and path.suffix in ('.py', '.js', '.css', '.html'):
                rel = path.relative_to(ROOT).as_posix()
                scan_source(rel, path.read_bytes())


def test_static_allowlist_serves_shared_assets_and_blocks_arbitrary_files(tmp_path):
    state_dir = ROOT / '.n310-test-redesign-tmp'
    state_dir.mkdir(exist_ok=True)
    try:
        with TestClient(create_app()) as base_client:
            for asset in ('shell.css', 'shell.js', 'custom-explore.js', 'app.js', 'styles.css', 'point-rule.js'):
                res = base_client.get(f'/static/{asset}')
                assert res.status_code == 200, asset
            # Opt-in pages & scripts stay closed when disabled
            for closed in ('/intake', '/schedule', '/static/intake.js', '/static/schedule.js', '/static/index.html'):
                assert base_client.get(closed).status_code == 404, closed

        full_app = create_app(
            point_rule_controls=True,
            schedule_local=True,
            schedule_lab=True,
            schedule_state_root=state_dir / 'sched',
            custom_intake=True,
            custom_state_root=state_dir / 'custom',
        )
        with TestClient(full_app) as full_client:
            for route in ('/', '/intake', '/schedule', '/static/intake.js', '/static/schedule.js', '/static/upgrade-status.js'):
                assert full_client.get(route).status_code == 200, route
    finally:
        import shutil
        shutil.rmtree(state_dir, ignore_errors=True)


def test_eight_item_declutter_and_two_tier_log_detail_guardrails():
    index_html = (FRONTEND / 'index.html').read_text(encoding='utf-8')
    intake_html = (FRONTEND / 'intake.html').read_text(encoding='utf-8')
    schedule_html = (FRONTEND / 'schedule.html').read_text(encoding='utf-8')
    app_js = (FRONTEND / 'app.js').read_text(encoding='utf-8')
    pr_js = (FRONTEND / 'point-rule.js').read_text(encoding='utf-8')
    ce_js = (FRONTEND / 'custom-explore.js').read_text(encoding='utf-8')
    intake_js = (FRONTEND / 'intake.js').read_text(encoding='utf-8')
    shell_js = (FRONTEND / 'shell.js').read_text(encoding='utf-8')

    # Item 3: Journey step bar only on /intake; eyebrow/lead bloat removed from headers
    assert 'class="journey"' not in index_html
    assert 'class="journey"' in intake_html
    assert 'scope-note' not in index_html
    assert 'next-step-callout' not in intake_html

    # Item 4: Topbar HTTP badges hidden; HTTP status lives inside unified Evidence & JSON modal
    assert 'id="http-status-badge" class="badge muted" hidden' in index_html
    assert 'id="http-status-badge" class="badge muted" hidden' in intake_html
    assert 'id="schedule-http-badge" class="badge muted" hidden' in schedule_html
    assert 'evidence-http-status' in shell_js

    # Item 5 & 6: Two-tier Vietnamese log detail & concise ML list badges
    for script in (app_js, pr_js, ce_js):
        assert 'detail-hero' in script
        assert 'detail-tech' in script
        assert 'Thông tin kỹ thuật' in script
    assert 'conciseMlRowBadge' in ce_js
    assert 'ml-summary-headline' in ce_js

    # Item 7 + Rule B v2 preservation on /intake
    assert 'reception-headline' in intake_js
    assert 'Xem chi tiết đối soát & cảnh báo' in intake_js
    assert 'renderV2' in intake_js
    assert 'Kiểm tra B v2 theo nguồn' in intake_js

    # Item 8: /schedule concise scope callout and tooltip count explanations
    assert 'Giải thích số đếm:' not in schedule_html
    assert 'title="Số bản ghi hợp lệ' in schedule_html

