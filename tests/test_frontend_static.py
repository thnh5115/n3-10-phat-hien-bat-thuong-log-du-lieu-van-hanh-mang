"""Static guardrails for the lab-only frontend contract (not browser proof)."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1] / "frontend"


class FrontendStaticTests(unittest.TestCase):
    def test_shell_loads_local_assets_and_exposes_accessible_controls(self):
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn('src="/static/app.js"', html)
        self.assertIn('href="/static/styles.css"', html)
        for marker in ('id="stream-log"', 'id="stream-metric"', 'id="results"',
                       'id="detail"', 'aria-live="polite"'):
            self.assertIn(marker, html)
        self.assertNotRegex(html, r'https?://|<script[^>]*>\s*[^<]')

    def test_styles_protect_mobile_layout_and_keyboard_focus(self):
        css = (ROOT / "styles.css").read_text(encoding="utf-8")
        self.assertRegex(css, r'@media\s*\(max-width:\s*800px\)')
        self.assertIn(':focus-visible', css)
        self.assertIn('prefers-reduced-motion', css)

    def test_public_mode_and_generic_component_ui_are_not_fixture_only(self):
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        code = (ROOT / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="data-origin"', html)
        self.assertIn('id="source-scope"', html)
        self.assertIn("'/health'", code)
        for marker in ('PUBLIC_REAL', 'PUBLIC_SYNTHETIC', 'SYNTHETIC', 'source_id',
                       'dataset_version', 'time_quality', 'baseline', 'Object.entries',
                       'evidence_refs', 'model_version'):
            self.assertIn(marker, code)
        self.assertNotIn("Dữ liệu synthetic, không phải sự cố.", code)
        self.assertNotIn("Bằng chứng từ API · chỉ đọc · synthetic.", code)
        self.assertNotIn("data[key] === true ? 'Có'", code)

    def test_api_is_read_only_and_safe_rendering(self):
        code = (ROOT / "app.js").read_text(encoding="utf-8")
        self.assertIn("/anomalies?", code)
        self.assertIn("/anomalies/", code)
        self.assertIn("encodeURIComponent", code)
        self.assertIn("textContent", code)
        self.assertIn("AbortController", code)
        self.assertIn("item.window", code)
        self.assertIn("item.provenance", code)
        self.assertIn("unit_kind", code)
        self.assertNotIn("innerHTML", code)
        self.assertNotRegex(code, r"\b(?:POST|PUT|DELETE|PATCH|eval)\b")

    def test_phase2_evidence_identity_and_decision_semantics(self):
        code = (ROOT / "app.js").read_text(encoding="utf-8")
        self.assertIn(r"[A-Za-z0-9_-]+:[1-9]", code)
        self.assertIn("item.model_version", code)
        self.assertIn("baseline_iforest_or", code)
        self.assertIn("item.source_time", code)
        self.assertIn("múi giờ chưa xác định", code)

    def test_phase2_first_page_limit_is_disclosed(self):
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="list-scope"', html)
        self.assertIn("100", html)
        self.assertIn("20", html)
        self.assertIn("không phân trang", html)


if __name__ == "__main__":
    unittest.main()
