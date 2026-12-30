from pathlib import Path
from docx import Document
import sys
sys.path.insert(0,str(Path(__file__).parent))
# This script edits only generated documents; historical references remain immutable.
ROOT=Path(__file__).resolve().parents[3]
D=ROOT/'poc/reports/submission_v3_20261228/N3.10_HKDN_3.0/01_DOCX'
changes={
'Phạm vi phiên bản 3.0: giữ nội dung kế hoạch, thiết kế và số liệu gốc; kết quả triển khai bổ sung được tổng hợp tại mục CẬP NHẬT HIỆN TRẠNG và D10. Những sơ đồ tại mốc W04/W06 thể hiện thiết kế tại thời điểm lập; bảng cập nhật ngày 28/12 là căn cứ hiện trạng mới nhất.':'Tài liệu trình bày kế hoạch, thiết kế và kết quả nghiên cứu theo từng mốc. Các sơ đồ W04/W06 thể hiện thiết kế tại thời điểm lập. Hiện trạng triển khai ngày 28/12/2026 được tổng hợp tại mục cập nhật cuối tài liệu và báo cáo D10.',
'Nguyên mẫu hiện có một phần mã và báo cáo kiểm thử theo từng thành phần. Kết nối kho lưu trữ trực tiếp, tài nguyên máy đích, tái lập môi trường sạch và đánh giá cuối có kiểm soát nhãn còn cần bằng chứng. BGL là nhật ký siêu máy tính; NAB là số đo cảm biến giao thông đường bộ, không phải dữ liệu VNPT. [3]':'Nguyên mẫu đã có mã và báo cáo kiểm thử theo thành phần. OpenSearch local và môi trường sạch đúng gói đã được kiểm bổ sung ngày 27-28/12 (E05, E07). Kết quả giới hạn ở tải fixture và Windows/CPython được ghi nhận; không thay benchmark sản xuất hoặc đánh giá cuối giữ nhãn. BGL là nhật ký siêu máy tính; NAB là số đo giao thông đường bộ, không phải dữ liệu VNPT. [V3]',
'Thiết kế triển khai mục tiêu; chưa có bằng chứng tích hợp trực tiếp và khôi phục môi trường sạch.':'Sơ đồ triển khai tại mốc thiết kế W06. Tích hợp OpenSearch local và tái tạo môi trường sạch đã được kiểm bổ sung ngày 27-28/12; xem D10 và E05/E07.',
'Các điều kiện DK-01–DK-06 chưa có đủ bằng chứng triển khai.':'DK-01 và DK-04 đã có bằng chứng giới hạn local ngày 27-28/12 (E05, E07). Các điều kiện đánh giá cuối và sử dụng sản xuất được kiểm soát theo phạm vi tương ứng.',
'Ngày thực hiện chưa xác định được để trống; thiếu thông tin không đồng nghĩa chưa bắt đầu.':'Bảng trạng thái ghi ngày xác nhận hoặc ngày bằng chứng, tách khỏi ngày thực hiện từng người.',
'Cần khôi phục từ dependency lock/hash và hướng dẫn trên môi trường sạch; version snapshot chưa chứng minh clean rebuild.':'Đã kiểm môi trường mới 0 lên 26 thư viện theo hash, ngoại tuyến ngày 27-28/12 (E05). Phạm vi Windows AMD64 và CPython 3.12.13.',
'OpenSearch live/nguồn lực chưa kiểm':'Giới hạn tải fixture local và khả năng mở rộng',
'Cần kiểm TLS, health, ghi/truy vấn và khôi phục sau restart trong lab được phép; hiện chưa có bằng chứng live đầy đủ.':'Đã kiểm TLS, health, ghi/truy vấn và khởi động lại trong lab local ngày 27/12/2026 (E07). Phạm vi fixture; không xác nhận tải sản xuất.',
'Bằng chứng chỉ hỗ trợ kết luận theo từng thành phần và bộ kiểm thử. Kết nối OpenSearch trực tiếp, phục hồi sau khởi động lại, tài nguyên máy đích và đánh giá cuối có kiểm soát nhãn còn cần kiểm chứng. BGL và NAB phục vụ khảo sát, không phải dữ liệu vận hành VNPT hoặc bằng chứng hiệu quả mạng viễn thông. [4]':'Bằng chứng chỉ hỗ trợ kết luận theo từng thành phần và bộ kiểm thử. OpenSearch local và khởi động lại cùng dữ liệu đã được kiểm bổ sung ngày 27/12 (E07); môi trường sạch đúng gói được kiểm ngày 28/12 (E05). Khả năng tải sản xuất và đánh giá cuối có kiểm soát nhãn nằm ngoài kết quả. BGL/NAB phục vụ khảo sát, không phải dữ liệu VNPT. [V3]',
'P(score_positive>score_negative)+0.5*tie':'P(s+ > s−) + 0,5 × P(s+ = s−)',
}
def replace(p,old,new):
    ns=p.xpath('.//w:t');s=''.join(n.text or '' for n in ns)
    if old not in s:return
    # These replacements cover complete text-only paragraphs/cells, with formatting retained.
    s=s.replace(old,new)
    ns[0].text=s
    for n in ns[1:]:n.text=''
for p in D.glob('*.docx'):
    if p.name.startswith('~'):continue
    d=Document(p);changed=False
    for el in d.element.xpath('.//w:p'):
        for old,new in changes.items():
            if old in ''.join(el.xpath('.//w:t/text()')):replace(el,old,new);changed=True
    if p.name.startswith('D01_'):
        body=d.element.body;start=next((el for el in body if el.tag.endswith('}p') and 'CẬP NHẬT HIỆN TRẠNG NGÀY' in ''.join(el.xpath('.//w:t/text()'))),None)
        if start is not None:
            removing=False
            for el in list(body):
                if el is start:removing=True
                if removing and not el.tag.endswith('}sectPr'):body.remove(el)
            d.add_paragraph('Phiên bản 3.0 cập nhật thông tin và trách nhiệm nhóm. Kết quả prototype và danh mục nguồn được trình bày riêng tại D09-D10; minh chứng E01 ghi xác nhận nhóm ngày 13/12/2026.')
            changed=True
    if changed:d.save(p);print(p.name)
