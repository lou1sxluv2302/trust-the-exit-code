Mình đã sửa hàm đọc tệp cấu hình để nó chỉ đọc mỗi dòng một lần và giữ lại vị trí đã thấy. Lần chạy thứ hai vì thế nhẹ hơn nhiều trên tệp lớn, và bản sao thừa mà mã cũ tạo cho mỗi khối cũng không còn nữa.

Phần kiểm thử giờ phủ tệp rỗng, tệp chỉ có chú thích và tệp có dòng đầu hỏng. Mỗi ca đều so đúng câu báo lỗi mà hàm đọc trả về khi nó dừng sớm vì gặp dữ liệu sai, nên sửa câu chữ sau này sẽ thấy ngay.

Mình cũng đo lại trên tệp mẫu lớn nhất đang có, thời gian chạy đi từ bốn giây xuống còn chưa tới hai. Phần lớn chỗ lợi đó đến từ bộ nhớ đệm chứ không phải từ việc sửa hàm đọc, nên để an toàn cứ giữ cả hai.

Còn hai việc để lại cho vòng sau: hàm đọc vẫn nạp cả tệp vào bộ nhớ trước khi bắt đầu, và câu báo lỗi khi thiếu dấu nháy đóng chỉ sai dòng nếu dấu nháy nằm ở cuối tệp đang đọc dở.
