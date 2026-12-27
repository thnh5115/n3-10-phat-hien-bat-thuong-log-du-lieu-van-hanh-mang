"""Separate schedule page contract; source tests, not served-browser acceptance."""
from pathlib import Path
from html.parser import HTMLParser

ROOT = Path(__file__).resolve().parents[1] / 'frontend'


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.refs = set()
        self.labels = set()

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if attributes.get('id'):
            self.ids.add(attributes['id'])
        if attributes.get('for'):
            self.labels.add(attributes['for'])
        if tag == 'script':
            self.refs.add(attributes.get('src'))
        if tag == 'link':
            self.refs.add(attributes.get('href'))


def test_page_is_separate_and_has_all_required_controls():
    html = (ROOT / 'schedule.html').read_text(encoding='utf-8')
    page = Page()
    page.feed(html)
    for control in ('snapshot', 'speed', 'dataset', 'max-records'):
        assert control in page.ids and control in page.labels
    for required in ('capability-status', 'capability', 'create-form', 'create-key',
                     'create-status', 'jobs', 'job-status', 'job-detail', 'actions',
                     'refresh', 'templates', 'groups', 'related', 'derived-status'):
        assert required in page.ids
    assert {'/static/schedule.js', '/static/schedule.css'} <= page.refs
    assert '/static/app.js' not in page.refs
    assert 'width=device-width' in html and 'aria-live="polite"' in html
    assert 'LOCAL_SQLITE' in html and 'SYNTHETIC' in html
    assert 'CLI' in html and 'RCA' in html


def test_mobile_layout_and_keyboard_focus_not_hidden():
    css = (ROOT / 'schedule.css').read_text(encoding='utf-8')
    assert '@media (max-width: 600px)' in css
    assert ':focus-visible' in css
    assert 'min-height: 44px' in css
    assert 'overflow-wrap: anywhere' in css
