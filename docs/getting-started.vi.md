# Bắt đầu nhanh: từ cài đặt đến lúc thấy một edit bị chặn

Kit có 14 agent và khoảng 45 skill. Hôm nay bạn chưa cần đến chúng. Việc hôm nay chỉ có năm bước, và cuối cùng bạn tận mắt thấy một hook từ chối một lần sửa file không được phép. Hook ấy chỉ là một script Python kết thúc với mã thoát 2.

Hình dung một đoạn đường đèo. Bạn có thể dặn mọi tài xế lái cẩn thận, hoặc dựng lan can. Kit dựng lan can.

```text
 cài đặt        mở ở thư mục gốc      kickoff          một ticket         guardrails
[bạn] ------>   [bạn] ------------>   [bạn] ------->   [bạn] ------->     [bạn] ----> hook chặn .env
 plugin         claude --agent        /kit:kickoff     coordinator        /kit:guardrails-bootstrap
                kit:coordinator       (agent làm)      + builder          (agent dựng hook)
```

Mỗi bước bên dưới ghi rõ ai làm: [bạn] là bạn gõ, [agent] là agent làm thay.

## 1. Cài plugin

[bạn] Chạy hai lệnh này, mỗi máy một lần:

```bash
claude plugin marketplace add lou1sxluv2302/trust-the-exit-code
claude plugin install kit@claude-agent-kit
```

Kiểm tra bằng `claude plugin list`. Session đang mở vẫn dùng plugin cũ, nên bước sau hãy mở session mới.

## 2. Mở Claude Code ở thư mục gốc dự án

[bạn] Mở terminal tại thư mục gốc của một repo nhỏ (nơi có `.git`) rồi chạy:

```bash
claude --agent kit:coordinator
```

Coordinator lập kế hoạch, giao việc cho các agent chuyên trách và kiểm lại kết quả họ trả về.

Luôn mở ở thư mục gốc. Claude Code chỉ đọc `.claude/settings.json` ở thư mục nơi bạn gõ `claude`. Mở từ thư mục con thì hook của guardrail và các luật `permissions.deny` tắt hết mà không có cảnh báo nào. Bước 5 sẽ dựa vào chuyện này.

## 3. Chạy kickoff

[bạn] Gõ `/kit:kickoff`.

[agent] Nó đo repo bằng một script (`stage.py`, đếm số dòng code) rồi xếp repo vào loại trống, mới hoặc đã có nền. Sau đó nó liệt kê các bước hợp với loại đó, mỗi bước ghi rõ của bạn hay của agent. Giai đoạn do script đếm ra, không phải cảm nhận của model.

Cần thấy một dòng nêu giai đoạn kèm số dòng, rồi một danh sách việc. Nếu repo chưa có CLAUDE.md, kickoff sẽ đề nghị viết một file. Cứ để nó viết.

## 4. Giao một ticket nhỏ

[bạn] Chọn việc chừng mười phút: đổi tên một hàm, sửa lỗi chính tả trong thông báo lỗi, thêm một test còn thiếu. Nói với coordinator bằng lời thường.

[agent] Coordinator lập bảng spec, giao việc cho `kit:builder` rồi đối chiếu kết quả với file thật.

Khi báo cáo về, hãy tìm bốn thứ:

- Bảng spec mà mỗi dòng ghi cách đã kiểm, tốt nhất là một câu lệnh.
- Một phần tách riêng việc đã kiểm với việc bạn phải tự kiểm.
- Lệnh kiểm tra của chính repo, đã chạy thật và ra kết quả đạt.
- Các phát hiện có dẫn chứng. Lời khẳng định không có lệnh nào đứng sau thì nên hỏi lại.

## 5. Dựng guardrail và xem nó chặn

[bạn] Gõ `/kit:guardrails-bootstrap`.

[agent] Nó đọc cấu hình lint, test và CI hiện có, rồi dựng một lệnh kiểm tra duy nhất trên đó. Nó cũng chép script hook vào `.claude/hooks/guard.py`, gộp các mục hook vào `.claude/settings.json` và ghi `.claude/guardrails.json`. Cấu hình mẫu bảo vệ `.env`, `.env.*`, `**/secrets/**` và `data/raw/**`. Nếu settings đã có hook, nó hỏi bạn trước khi sửa.

Nếu hook mới chưa chạy, thoát và mở lại Claude Code từ thư mục gốc như ở bước 2.

[bạn] Giờ nhờ Claude thêm một dòng vào `.env`. Trước khi edit xảy ra, hook nhận lời gọi công cụ và từ chối, và Claude nhận lại lời từ chối đó. Muốn thấy cơ chế này không cần chạy session tốn tiền. Đây là hook thật, chạy trực tiếp trên một project tạm có `guardrails.json` mẫu:

```text
$ echo '{"cwd": "<project>", "tool_name": "Edit",
         "tool_input": {"file_path": "<project>/.env"}}' \
    | python .claude/hooks/guard.py pre
Blocked: '.env' matches protected pattern '.env' in .claude/guardrails.json. Ask the user before changing it, or change the config if the rule is wrong.
exit code: 2
```

Cùng payload đó với `src/app.py` thoát với mã 0 và không in gì. Mã thoát 2 là tín hiệu để Claude Code dừng lần edit và gửi thông báo về cho model. Trong session thật, bạn sẽ thấy Claude báo edit bị chặn và hỏi bạn muốn làm gì.

Một giới hạn cần biết: `protected` chỉ áp cho các công cụ sửa file của Claude. Lệnh shell vẫn ghi được vào các đường dẫn đó, nên với file nhạy cảm nhất hãy thêm luật `permissions.deny`, hoặc để chúng ngoài repo.

## Dừng ở đây đã

Bạn đã cài kit, mở nó đúng thư mục, thấy giai đoạn của repo được đo, chạy một ticket có người kiểm lại và xem một luật do công cụ thi hành. Thế là đủ để bắt đầu. Các agent và skill còn lại cứ để đó đến khi có nhu cầu thật.

Nên đọc tiếp, theo thứ tự:

1. [README: Bắt đầu trên một repo](../README.vi.md#bắt-đầu-trên-một-repo) để xem luồng đầy đủ cho từng loại repo.
2. Bảy lớp kiểm chứng trong README, để biết guardrail còn phủ được những gì.
3. [README: Lệnh hay dùng](../README.vi.md#lệnh-hay-dùng), khi agent lặp lại một lỗi bạn đã sửa và `/kit:mistakes-to-checks` đúng việc.
