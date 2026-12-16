Tôi đổi bộ phân tích để nó đọc cấu hình một lần rồi lưu lại cho cả phiên.

Nổi bật:

1. Hook đọc sự kiện dưới dạng UTF-8, nên câu trả lời tiếng Việt tới bộ lint nguyên vẹn.
2. Hai bài thử mới phủ đường giải mã và một bộ lint in UTF-8 dưới cp1252.
3. Lệnh kiểm tra chạy qua 212 bài thử, không có lỗi.

Tôi không đụng đến cổng duyệt và không đổi thời hạn 120 giây của mẫu.
