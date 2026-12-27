import pytest
from poc.tools.build_schedule_local import scan_source, PackageError


@pytest.mark.parametrize('code',[
    "password=self.secret_file.read_text(encoding='utf8').strip()",
    "writer(password=(state/'admin.secret').read_text().strip())",
])
def test_protected_runtime_file_reference_is_source_code(code):
    scan_source('runtime.py',code.encode())


@pytest.mark.parametrize('code',[
    "password='test-secret-value'", "password=arbitrary()",
    "password=(state/'other').read_text().strip()",
    "password=self.other.read_text().strip()",
    "password=self.secret_file.read_text(errors='ignore').strip()",
])
def test_literal_or_unreviewed_credential_source_stays_rejected(code):
    with pytest.raises(PackageError):scan_source('runtime.py',code.encode())
