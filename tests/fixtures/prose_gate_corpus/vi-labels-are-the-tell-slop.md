Nói thẳng: tôi đã sửa lỗi đọc tệp cấu hình khi đường dẫn có dấu cách. Bộ kiểm tra chạy xong, bốn mươi hai bài thử đều qua. Tôi chưa thử trên macOS vì máy này chỉ có Windows.

Nói cho thật: lỗi nằm ở hàm tách đường dẫn, nó cắt chuỗi tại khoảng trắng đầu tiên. Giờ nó giữ nguyên cả chuỗi và có một bài thử riêng cho trường hợp đó.

Hiểu đơn giản là: không còn lỗi nữa.
