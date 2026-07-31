# Lab Coach Monitor

MVP theo dõi Lab Coach từ file Discord export (channel `DATA channel..json`).
Pipeline gồm 3 bước: parse → detect → dashboard, chạy độc lập hoặc qua CLI.

## Cài đặt

```bash
pip install -r requirements.txt
```

## Chạy dashboard

```bash
streamlit run app.py
```

Dashboard mặc định đọc file `DATA channel..json` trong thư mục hiện tại, hoặc bạn có thể upload file khác ở sidebar.

## Chạy nhanh qua CLI

```bash
python run_analysis.py --limit 5
python run_analysis.py --output lab_coach_requests.csv
```

## Chạy kiểm thử

```bash
python -m unittest tests.test_pipeline -v
```

## Cấu trúc thư mục

```
.
├── app.py                       # Giao diện Streamlit
├── run_analysis.py              # CLI chạy pipeline không cần UI
├── config.yaml                  # Role ID, SLA, keyword, ngưỡng confidence
├── requirements.txt
├── src/
│   ├── parser.py                # Chuẩn hóa message từ JSON Discord
│   ├── detector.py              # Phát hiện request, nối phản hồi
│   ├── pipeline.py              # Hàm orchestrate + filter phục vụ UI/CLI
│   ├── models.py                # Typed dataclass cho Author/Message/Request
│   └── config.py                # Loader cấu hình
├── tests/
│   ├── fixtures.py              # Dữ liệu mẫu
│   └── test_pipeline.py         # Smoke test parser + detector
└── DATA channel..json           # Export Discord đầu vào (1.200 messages)
```

## Dashboard có gì

- **Tổng quan**: số request, đã xử lý, bị miss, cần review, tỷ lệ xử lý, thời gian phản hồi trung vị.
- **Request list**: lọc theo trạng thái, học viên, Lab Coach, ngày, confidence; tải CSV để kiểm chứng.
- **Theo Lab Coach**: thống kê số request đã xử lý và thời gian phản hồi của từng coach.
- **Miss queue**: danh sách request vượt SLA, có nút "Đã xử lý" hoặc "Bỏ qua" (lưu trong phiên dashboard).
- **Conversation**: xem chi tiết chuỗi message gốc để kiểm chứng.
- **Review queue**: request có confidence thấp để cần xem xét thêm.

## Giới hạn

- Dữ liệu lịch sử từ Discord export: trạng thái `missed` dựa trên thời điểm cuối của export, không phải realtime.
- Từ khóa và ngưỡng đặt trong `config.yaml` (có thể chỉnh nhanh từ sidebar).
- Phát hiện dựa trên regex keyword Tiếng Việt + mention role Lab Coach. Khi gặp trường hợp sai, dùng "Bỏ qua" trong dashboard hoặc cập nhật keyword.
