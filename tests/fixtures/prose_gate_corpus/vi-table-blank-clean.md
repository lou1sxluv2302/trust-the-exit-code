Tôi đã sửa lỗi đọc tệp cấu hình khi đường dẫn có dấu cách. Bộ kiểm tra chạy xong, bốn mươi hai bài thử đều qua. Tôi chưa thử trên macOS vì máy này chỉ có Windows. Lỗi nằm ở hàm tách đường dẫn, nó cắt chuỗi tại khoảng trắng đầu tiên. Giờ nó giữ nguyên cả chuỗi và có một bài thử riêng cho trường hợp đó.

| file | result |
|---|---|
| a.py | ok |
| b.py | ok |

Tôi không đụng đến cổng duyệt, và giữ nguyên thời hạn 90 giây. Một việc chưa kiểm được là lần tải đầu tiên của công cụ lint, vì máy này đã có bản lưu sẵn.
