# trust-the-exit-code (tóm tắt tiếng Việt)

Plugin Claude Code gồm một đội agent và bộ skill dùng lại được cho nhiều dự án. Ý chính: **quy tắc càng được chuyển từ "agent tự nhớ" sang "công cụ làm build fail" thì kết quả càng đều, tốn ít token và không phụ thuộc model.** Lint, kiểu, test, CI và hook làm phần kiểm tra; chữ trong CLAUDE.md chỉ giữ cho những chỗ cần phán đoán.

Mới bắt đầu? Đọc [Bắt đầu nhanh](docs/getting-started.vi.md): từ cài đặt đến lúc thấy một edit bị chặn, năm bước.

Dựa trên [pstack](https://github.com/cursor/plugins/tree/main/pstack) của Lauren Tan và [mattpocock/skills](https://github.com/mattpocock/skills) của Matt Pocock (đều MIT). Chi tiết nguồn: [UPSTREAM.md](UPSTREAM.md).

## Cần có trước khi cài

Không phải cài thêm thư viện nào: các script trong plugin chỉ dùng thư viện có sẵn của Python. Chúng có gọi vài chương trình, và những chương trình này phải nằm trong PATH.

| Chương trình | Dùng để | Nếu thiếu |
|---|---|---|
| Python 3.11 trở lên, gọi bằng `python` | chạy hook và mọi script của kit | hook không chạy, file cần bảo vệ vẫn sửa được |
| Git | review, worktree, hồ sơ review | phần lớn các luồng không dùng được |
| [`osv-scanner`](https://github.com/google/osv-scanner) | `/kit:vuln-scan` | báo "chưa quét", không bao giờ báo "sạch" |
| [`uv`](https://docs.astral.sh/uv/) | kiểm văn phong tiếng Anh | văn bản tiếng Anh không được kiểm |
| [`gh`](https://cli.github.com/), đã đăng nhập | pull request và nâng cấp thư viện | bạn tự mở và tự xem pull request |

Hai dòng đầu là bắt buộc, còn lại tùy nhu cầu. Hook cần Claude Code từ bản 2.1.139. Muốn xem máy đang có bản nào thì chạy `python --version`, `git --version` và `claude --version`.

## Cài đặt

```bash
# từ GitHub: cài một lần, mọi project trên máy đều dùng được
claude plugin marketplace add lou1sxluv2302/trust-the-exit-code
claude plugin install kit@claude-agent-kit

# từ bản clone, nếu muốn sửa kit
claude plugin marketplace add <đường dẫn tới trust-the-exit-code>
claude plugin install kit@claude-agent-kit

# dùng thử, không cần cài
claude --plugin-dir <đường dẫn>/plugins/kit
```

## Cập nhật

```bash
claude plugin marketplace update claude-agent-kit   # tải bản mới (nếu cài từ GitHub)
claude plugin update kit@claude-agent-kit           # chuyển kit sang bản mới
git pull                                            # nếu cài từ bản clone: kit được đọc trực tiếp
claude plugin list                                  # xem bản đang cài
```

Cập nhật xong thì mở session mới. Session đang mở vẫn dùng bản cũ.

## Ghim một phiên bản

Mỗi phiên bản kit được gắn tag `kit--v<version>` trên main (ví dụ `kit--v0.4.3`). [Trang tags](https://github.com/lou1sxluv2302/trust-the-exit-code/tags) liệt kê các bản đang có. Muốn ở yên một bản, thêm marketplace kèm tag sau dấu `#`:

```bash
claude plugin marketplace add lou1sxluv2302/trust-the-exit-code#kit--v0.4.3
claude plugin install kit@claude-agent-kit
```

Muốn quay lại bản mới nhất, gỡ marketplace rồi thêm lại, lần này không có `#`. Gỡ marketplace cũng gỡ luôn plugin của nó, nên phải cài lại `kit`:

```bash
claude plugin marketplace remove claude-agent-kit
claude plugin marketplace add lou1sxluv2302/trust-the-exit-code
claude plugin install kit@claude-agent-kit
```

Các bước này đọc từ tài liệu của Claude Code và chưa chạy thử; đoạn trích nguồn nằm trong [docs/research/github-releases.md](docs/research/github-releases.md).

## Desktop và web

Cùng một bộ kit dùng được ở terminal, Claude Desktop, Claude Code trên web và app Claude. Bạn làm việc ở đâu thì chỉ cần làm theo phần đó.

| Bạn làm việc ở | Máy tính phải bật | Xem phần |
|---|---|---|
| Claude Desktop, tab **Code** | có | [Claude Desktop](#claude-desktop) |
| trình duyệt, project nằm trên GitHub | không | [Claude Code trên web](#claude-code-trên-web) |
| cuộc chat trên claude.ai hoặc trong app Claude | không | [App Claude](#app-claude) |

Vài từ dùng bên dưới: *phiên* (session) là một lần làm việc với Claude. *Agent* là một Claude phụ nhận một việc riêng, còn *skill* là bản hướng dẫn Claude nạp khi cần. *Nhánh* là bản sao code để sửa riêng; *pull request* là lời đề nghị gộp nhánh vào code chính, và *merge* là bấm gộp.

### Claude Desktop

Cần gói Claude trả phí (Pro trở lên) và ba thứ trên máy:

- [Git](https://git-scm.com/downloads)
- [Python](https://www.python.org/downloads/) 3.11 trở lên
- lệnh `claude`: chỉ cần làm **Step 1** ở [trang cài Claude Code](https://code.claude.com/docs/en/quickstart). App Desktop không kèm lệnh này.

Cài xong thì làm lần lượt:

1. Mở một cửa sổ terminal mới (trên Windows: bấm Start, gõ `PowerShell`, bấm Enter). Gõ `git --version`, `python --version`, `claude --version`; cả ba phải in ra số phiên bản. Sau đó chạy hai dòng này:

   ```bash
   claude plugin marketplace add lou1sxluv2302/trust-the-exit-code
   claude plugin install kit@claude-agent-kit
   ```

   Gõ `claude plugin list` để kiểm tra: phải thấy `kit@claude-agent-kit`.
2. Mở app Desktop, vào tab **Code**. Ở hàng nút cạnh ô nhập, chọn hai thứ: nơi chạy là **Local** (máy của bạn), và thư mục project (**Open folder…** hoặc **Open a folder**). Nút nào đứng trước thì tùy phiên bản app.
3. Gửi câu này và bấm đồng ý khi Claude xin phép sửa file:

   ```text
   Tạo hoặc sửa file .claude/settings.local.json của project này để có "agent": "kit:coordinator". Giữ nguyên các mục khác.
   ```

   Nếu Claude không ghi được, bạn tự tạo file đó với nội dung: `{ "agent": "kit:coordinator" }`.
4. Tạo phiên mới rồi mô tả việc cần làm.

Bước 1 làm một lần trên mỗi máy, bước 3 một lần cho mỗi project. Claude sửa thẳng trong thư mục bạn chọn; bấm vào các con số như `+12 -1` để xem thay đổi.

Từ đó, coordinator (agent điều phối của kit) dẫn dắt mọi phiên trong project này. Với project mới, nó có thể đề nghị thiết lập project trước. Nếu máy có `osv-scanner`, nó quét thư viện đầu phiên; thấy lỗ hổng thì nó có thể tự đẩy nhánh `deps/…` và mở pull request chờ bạn duyệt.

### Claude Code trên web

Cần gói Pro, Max, Ultra hoặc Team, hay tài khoản Enterprise có kèm Claude Code. Với tài khoản công ty, nếu không thêm được marketplace hoặc không kết nối được GitHub thì nhờ người quản trị bật giúp.

Cài một lần:

1. Mở [trang Plugins](https://claude.ai/customize/plugins). Chọn **Add**, rồi **Add marketplace**, nhập `lou1sxluv2302/trust-the-exit-code`.
2. Tìm **Kit** trong danh sách, mở ra và bấm **Add**. Xong bước này kit mới thật sự được cài.
3. Mở [claude.ai/code](https://claude.ai/code) và kết nối GitHub khi được hỏi. Nếu repo để private, cài thêm [Claude GitHub App](https://github.com/apps/claude/installations/new).
4. Bấm nút đầu tiên dưới ô nhập. Gõ `Default` vào ô tìm kiếm ở đầu menu. Nếu không có ô tìm kiếm, tìm dưới mục **Cloud**. Đưa chuột lên dòng **Default** rồi bấm biểu tượng cài đặt hiện ra bên phải.
5. Mở **Setup script**, dán nguyên khối dưới đây (ô đã có script thì dán xuống dưới), rồi bấm **Save changes**. Khối này dặn Claude giao việc viết code cho `kit:builder`, nhờ `kit:adversarial-reviewer` kiểm lại, và không bao giờ tự merge.

   ```bash
   #!/bin/bash
   mkdir -p ~/.claude
   cat > ~/.claude/CLAUDE.md <<'EOF'
   # Coordination of software work

   These rules are for work on a software project. In any other conversation, ignore them. If you were started as an agent with a task of your own, ignore them too and do that task.

   You are the coordinator: you hand work to agents and check what they return. Do this without being asked.

   When the work changes more than a few lines of code:

   1. Call the Skill tool with `kit:orchestrate` before anything else and follow it. Once per session is enough.
   2. Start the agent `kit:builder` to write the code. Do not write it yourself.
   3. Start the agent `kit:adversarial-reviewer` on the result before you call it done.

   Start the agent `kit:critic` on a software plan before you show it to me. Answer questions and make changes of a few lines yourself, without agents. If a skill or an agent named here is missing, say so in one sentence and do the work yourself.

   Ask me before you publish, delete data or spend money. Never merge a pull request.
   EOF
   ```

6. Kiểm tra: tạo phiên mới và gõ `/context`. Dưới mục **Memory files** phải có `/root/.claude/CLAUDE.md`.

Mỗi lần có việc:

1. Tạo phiên mới, chọn repo bằng nút dưới ô nhập (có thể nằm trong mục **Repositories**) rồi mô tả việc cần làm.
2. Claude để thay đổi trên một nhánh riêng, code chính của bạn chưa bị đụng tới. Trên thẻ **Changes** cạnh cuộc chat, bấm vào các con số (như `+42 -18`) để xem. Không thấy thẻ này thì bấm **Activity panel** hoặc **Show session rail** ở thanh tiêu đề.
3. Thấy ổn thì bấm **Create PR**, mở pull request đó trên GitHub rồi bấm **Merge pull request**.

### App Claude

Cần gói Pro, Max hoặc Ultra, hay gói Team, Enterprise đã bật **Chat and Cowork unified**. Nếu tài khoản của bạn vẫn bắt chọn riêng **Chat** hoặc **Cowork**, agent của kit sẽ không chạy trong cuộc chat. Khi đó hãy dùng một trong hai phần ở trên.

Cài một lần:

1. Thêm kit vào tài khoản: làm bước 1 và 2 của phần [Claude Code trên web](#claude-code-trên-web).
2. Bấm vào chữ cái đầu tên bạn ở góc dưới bên trái, chọn **Settings**, rồi **Your Claude** (giao diện cũ ghi là **Account**), tìm ô **Instructions** (hoặc **Instructions for Claude**). Nếu ô đã có chữ thì giữ nguyên, dán cả khối dưới đây vào cuối. Khối này dặn Claude chỉ dùng kit cho việc phần mềm, các cuộc chat khác vẫn như cũ.

   ```text
   # Coordination of software work

   These rules are for work on a software project. In any other conversation, ignore them. If you were started as an agent with a task of your own, ignore them too and do that task.

   You are the coordinator: you hand work to agents and check what they return. Do this without being asked.

   When the work changes more than a few lines of code:

   1. Call the Skill tool with `kit:orchestrate` before anything else and follow it. Once per session is enough.
   2. Start the agent `kit:builder` to write the code. Do not write it yourself.
   3. Start the agent `kit:adversarial-reviewer` on the result before you call it done.

   Start the agent `kit:critic` on a software plan before you show it to me. Answer questions and make changes of a few lines yourself, without agents. If a skill or an agent named here is missing, say so in one sentence and do the work yourself.

   Ask me before you publish, delete data or spend money. Never merge a pull request.
   ```

3. Kiểm tra: mở cuộc chat mới và gõ `/kit`. Các skill của Kit phải hiện ra.

Mỗi lần có việc:

1. Nén project thành file zip. Bỏ ra ngoài mật khẩu, khóa, file `.env` và thư mục thư viện như `node_modules`. Mở cuộc chat mới và đính kèm file đó.
2. Mô tả việc cần làm và bảo Claude gửi lại các file đã sửa. Tải về, sao lưu bản cũ rồi mới chép đè vào project.

### Khi chạy không đúng

Với việc nhiều bước, bạn sẽ thấy `kit:orchestrate` rồi `kit:builder` trong những bước đầu của Claude.

| Bạn thấy | Cách xử lý |
|---|---|
| Claude tự viết code, không gọi agent nào | Nếu chỉ sửa vài dòng thì như vậy là đúng. Còn không, gửi câu này: `Nạp skill kit:orchestrate và điều phối việc này. Dùng kit:builder để viết code, kit:adversarial-reviewer để review.` Mỗi phiên chỉ cần gửi một lần. |
| Gõ `/context` không thấy `/root/.claude/CLAUDE.md` | Setup script chưa được lưu, hoặc phiên này mở trước khi bạn lưu. Làm lại bước 4 và 5 rồi tạo phiên mới. |
| Claude không biết `kit:orchestrate` là gì | Kit chưa được cài. Web và app: mở **Kit** trên trang Plugins và bấm **Add**. Desktop: chạy lại hai lệnh ở bước 1. Sau đó tạo phiên mới. |
| Không thấy repo của mình trong danh sách | Cài [Claude GitHub App](https://github.com/apps/claude/installations/new) và cho app này quyền vào repo đó. |
| Claude báo "not scanned" | Chưa quét được thư viện, bạn cứ làm việc tiếp. Muốn quét thì cài [`osv-scanner`](https://github.com/google/osv-scanner) trên máy rồi chạy `/kit:vuln-scan` ở đó; trên web không quét được. |
| Bạn muốn tắt kit | Desktop: xóa mục `"agent"` trong `.claude/settings.local.json`. Web: xóa khối đã dán trong **Setup script**. App: xóa khối đã dán trong **Instructions**. Sau đó tạo phiên mới. |

### Đã thử những gì, còn giới hạn nào

- Ngày 2027-01-01, một việc nhỏ đã chạy thành công ở terminal, Desktop, Claude Code trên web và một cuộc chat trên claude.ai, mỗi nơi một lần. Việc lớn hơn thì chưa đo.
- Khối chữ bạn dán vào mới được thử trong terminal: với việc code nhiều bước, 6 trên 7 phiên tự gọi `kit:builder`. Trên web và app thì chưa thử.
- Các bước về nhánh và nút **Create PR** lấy từ tài liệu của Claude, chưa chạy thử với kit.
- Trên web, mỗi reviewer làm một mình, nên kit cho phiên chính mở thêm một reviewer thứ hai khi thay đổi nhiều hơn vài dòng.
- Giao việc cho agent tốn hạn mức hơn chat thường.
- Nên làm trên máy của bạn: `/kit:vuln-scan`, xét pull request thư viện, và các lệnh chỉ bạn gõ được như `/kit:grill-with-docs`.

Nguồn và chi tiết: [docs/research/claude-desktop-web.md](docs/research/claude-desktop-web.md).

## Lệnh hay dùng

| Lệnh | Để làm gì |
|---|---|
| `claude --agent kit:coordinator` | mở session có coordinator lên kế hoạch, giao việc cho các agent chuyên trách rồi kiểm lại kết quả |
| `/kit:kickoff` | lần đầu vào một repo: đo xem repo đang ở giai đoạn nào rồi dẫn bạn đi đúng các bước cài đặt |
| `/kit:ask-matt` | hỏi xem việc mình định làm thì dùng skill nào |
| `/kit:setup-matt-pocock-skills` | chạy một lần cho mỗi repo trước khi dùng các skill lập kế hoạch (`to-spec`, `to-tickets`, `triage`, `wayfinder`, `implement-spec`): cấu hình issue tracker |
| `/kit:grill-with-docs` | hỏi vặn kế hoạch tới khi rõ ràng, ghi luôn các quyết định (ADR, bảng thuật ngữ) |
| `/kit:to-spec`, `/kit:to-tickets` | chuyển kế hoạch thành spec, rồi thành ticket trên tracker |
| `/kit:mistakes-to-checks` | agent lặp lại lỗi bạn đã sửa: biến lỗi đó thành check làm build fail |
| `/kit:vuln-scan` | quét project tìm dependency có lỗ hổng đã công bố bằng `osv-scanner` và liệt kê từng phát hiện theo advisory |
| `/kit:behaviour-pin` | ghi lại những gì một lệnh in ra trước khi refactor, rồi so sánh sau đó, kết quả là một exit code |
| `/kit:interrogate` | cố phá một diff hay thiết kế trước khi merge |
| `/kit:layer-audit` | chấm điểm repo đã có code theo 7 lớp bên dưới, xếp thứ tự chỗ cần sửa trước |
| `/kit:guardrails-bootstrap` | dựng một lệnh check duy nhất (lint, kiểu, test) chạy giống nhau ở pre-commit, CI và hook của Claude Code |

Skill gọi bằng `/kit:<tên>`, agent là `kit:<tên>`. Bạn cũng có thể nói bằng lời thường; Claude sẽ giao việc cho agent có description khớp.

## Cần biết

- Mở `claude` ở thư mục gốc của project. Mở ở thư mục con thì Claude Code không đọc `.claude/settings.json` của project, nên hook guardrail và các luật `permissions.deny` đều tắt mà không có cảnh báo nào.
- Plugin cài hoặc cập nhật giữa chừng chỉ được nạp ở session sau. `claude plugin update` chỉ nhận bản mới khi `version` trong `plugin.json` tăng.
- Đừng chạy agent headless để lách: `claude -p --agent kit:adversarial-reviewer --permission-mode plan` chỉ có Read và Grep sẽ mất shell và worktree mà nó dùng để chứng minh lỗi. Mở session mới rồi giao việc ở đó.
- Mỗi project cần một CLAUDE.md ghi lệnh check và file trạng thái; `/kit:kickoff` giúp viết nếu chưa có.

Chi tiết cài đặt:

- Cho team thì khai báo marketplace và plugin trong `.claude/settings.json` của project (`extraKnownMarketplaces`, `enabledPlugins`); đồng nghiệp sẽ được gợi ý cài khi tin tưởng thư mục.
- Nếu `~/.claude/skills` cũng có skill cùng tên (`tdd`...), cả hai bản đều hiện; agent và skill của kit luôn gọi bản `kit:`.
- Marketplace vẫn giữ tên cũ của repo, `claude-agent-kit`, nên máy đã cài trước khi đổi tên vẫn chạy bình thường.
- Agent đã kiểm trên Claude Code 2.1.278, hook và settings trên 2.1.347; bản cũ hơn có thể chưa hỗ trợ `disallowedTools` hay `isolation: worktree` cho agent.
- 10 agent chạy `sonnet`; `coordinator`, `critic`, `adversarial-reviewer` và `ui-reviewer` dùng model của session.
- `maintainer` preload `simplify`, `report-writer` preload `dataviz` và `ui-reviewer` preload `ui-ux-pro-max`, kit không kèm sẵn ([external-skills.txt](plugins/kit/external-skills.txt)); thiếu thì agent vẫn chạy, chỉ không có skill đó. `prose-lint` lint tiếng Anh bằng [slop-guard](https://github.com/eric-tramel/slop-guard) qua `uvx` (cần [uv](https://docs.astral.sh/uv/); không có uv thì báo là chưa chạy lint), tiếng Việt bằng `scan.py` của skill `viet-nhu-nguoi` (fork, chỉ cần Python).
- Marketplace local được đọc tại chỗ: sửa kit là mọi dự án nhận thay đổi ở session sau. Sửa trên nhánh riêng, giữ `main` ổn định.

## Bắt đầu trên một repo

Chạy `/kit:kickoff` (coordinator tự chạy khi repo chưa có CLAUDE.md hoặc lệnh check). Script [stage.py](plugins/kit/skills/kickoff/stage.py) đếm số dòng không trống của file code và file config dạng DSL rồi chọn flow; **[bạn]** là lệnh bạn tự gõ, còn lại agent làm.

| Bước | Trống (chưa có code) | Sơ khai (dưới 2.000 dòng) | Đã có |
|---|---|---|---|
| 1 | [bạn] `/kit:grill-with-docs` (hoặc `/kit:wayfinder` nếu dự án lớn, còn mù mờ) | viết CLAUDE.md từ template, nếu chưa có | `kit:layer-audit`: chấm 7 lớp, xếp hạng lỗ hổng |
| 2 | [bạn] `/kit:setup-matt-pocock-skills` một lần, rồi `/kit:to-spec`, `/kit:to-tickets` | [bạn] `/kit:grill-with-docs` trên phần đã có, `/kit:to-spec` cho phần tiếp theo | `kit:guardrails-bootstrap` có baseline (ratchet) |
| 3 | [bạn] chọn stack; rồi dựng bộ khung: entry point, một test | test ghi lại hành vi hiện tại | sửa lỗ hổng theo thứ tự audit |
| 4 | `kit:guardrails-bootstrap`, strict, không baseline | `kit:guardrails-bootstrap`, strict, sửa hết vi phạm ngay | |
| 5 | làm ticket theo `kit:orchestrate`: builder viết test trước, adversarial-reviewer trước khi merge | như cột Trống | |
| 6 | `kit:verify-setup` khi app chạy được | như trên | `kit:verify-setup` nếu chưa có |
| 7 | `kit:layer-audit` sau mốc đầu tiên | như trên | |

Mọi giai đoạn: sau khi phải sửa agent vì một lỗi cũ, `/kit:mistakes-to-checks`; trước lần publish đầu, `kit:security-auditor`.

## Đội agent

| Agent | Việc |
|---|---|
| `coordinator` | điều phối: đọc trạng thái project, giao việc, kiểm và gộp kết quả |
| `critic` | phản biện plan (mode `plan`) hoặc kết quả (mode `result`); chỉ đọc |
| `builder` | viết code theo ticket, sửa lỗi; "xong" phải có bằng chứng trên sản phẩm thật |
| `maintainer` | dọn code và tài liệu, xoá code chết, giữ CLAUDE.md gọn |
| `guardrail-engineer` | biến quy tắc và lỗi lặp thành check |
| `test-engineer` | test hành vi, soát bộ test, kiểm chứng app, kiểm chứng hình thức |
| `adversarial-reviewer` | cố phá diff, chỉ giữ lỗi chứng minh được bằng lệnh |
| `security-auditor` | bí mật, giấy phép, quyền riêng tư, sẵn sàng publish; không sửa file |
| `dependency-upgrader` | vá thư viện có lỗ hổng từng gói một, có chốt chặn tấn công chuỗi cung ứng |
| `research-advisor` (tuỳ chọn) | tìm và kiểm nguồn, chọn phương pháp |
| `report-writer` (tuỳ chọn) | README, báo cáo, mô tả PR, chỉ lấy số từ file kết quả |
| `job-runner` (tuỳ chọn) | chạy job dài, chạy tiếp được, có khoá và điều kiện dừng |
| `analyst` (tuỳ chọn) | chạy kế hoạch phân tích đã duyệt; mọi con số do script sinh ra |
| `ui-reviewer` (tuỳ chọn) | render giao diện và hình ảnh, đo tràn chữ, độ tương phản, cỡ chữ, rồi review thứ bậc và câu chữ; chỉ báo cáo |

Agent đọc CLAUDE.md của repo đích để biết lệnh, file trạng thái và ràng buộc, và trả lời theo ngôn ngữ người dùng.

## Workflow

[![Workflow trust-the-exit-code: owner duyệt các gate đỏ, coordinator điều phối qua khởi động, kế hoạch, thực thi, kiểm chứng và bàn giao, vòng guardrail biến lỗi lặp thành check](docs/workflow.vi.svg)](docs/workflow.vi.svg)

- Các agent không gọi nhau: `coordinator` chuyển mọi kết quả giữa các agent và kiểm lại trên file và lệnh thật.
- Ô đỏ là quyết định chỉ owner được đưa ra.
- Không agent nào tự chạy: Claude giao việc cho agent khi yêu cầu khớp với description của nó, khi bạn gọi tên agent, hoặc khi bạn chạy cả session dưới dạng coordinator. "Use proactively" ở critic, adversarial-reviewer và security-auditor chỉ là gợi ý.
- Muốn tự động trong một repo thì `kit:guardrails-bootstrap` (có chế độ local, không commit gì) có thể đặt `"agent": "kit:coordinator"` (chế độ local) để mọi session mở ở thư mục gốc của repo là coordinator, và thêm hook `Stop` (tuỳ chọn, phải bật) giữ session làm tiếp khi branch còn commit chưa có biên bản review.
- Session giao việc làm theo `kit:orchestrate`.

## Grok Build (thử nghiệm)

Hỗ trợ Grok Build còn ở mức thử nghiệm: bạn cài từ một bản clone, sẽ còn chỗ hở, và hãy báo lại những gì thấy được. Plugin có thêm một manifest cho Grok Build, và skill `platforms` đổi tên tool, đường dẫn và trường agent của Claude Code mà các file kit dùng sang tên tương ứng trong Grok Build. Bản port đầu tiên do [phgg-trann](https://github.com/phgg-trann) làm trong pull request #16.

### Đã hỗ trợ đến đâu

Ngày 2026-12-23 dự án đã chạy kit trên Grok Build CLI 2.0.25 bằng GitHub Actions, trên ubuntu và windows ([lần chạy 1](https://github.com/lou1sxluv2302/trust-the-exit-code/actions/runs/51245096772), [lần chạy 2](https://github.com/lou1sxluv2302/trust-the-exit-code/actions/runs/51245536954), [lần chạy 3](https://github.com/lou1sxluv2302/trust-the-exit-code/actions/runs/51247381032)). Các lần chạy dùng một model giả thay cho model thật, bị chặn kết nối trực tiếp ra ngoài (việc phân giải tên miền không bị chặn) và không đăng nhập tài khoản nào. Nhờ đó biết được Grok Build nạp và chạy plugin ra sao. Ngày 2026-12-30, một người dùng đã chạy một việc nhỏ bằng model thật trong TUI tương tác trên Windows. Lệnh `grok inspect` của anh ấy ghi CLI đời cũ, bản 1.0.122, nên vẫn chưa thấy model thật chạy kit trên 2.x. Ngoài lần chạy đó, người bảo trì cho biết `kit:builder` và `kit:adversarial-reviewer` đều chạy được với người dùng này; không có kết quả nào được lưu và không rõ số bản. Chưa ai thử ứng dụng desktop. Các điều ghi nhận được nằm ở [docs/platforms/grok-research.md](docs/platforms/grok-research.md).

| Phần | CLI 2.0.25 (`grok -p`) | TUI tương tác (một lần chạy) | Desktop (Agents Window) |
|---|---|---|---|
| Cài đặt, liệt kê skill và agent | chạy được: 46 skill, 14 agent | chạy được: 46 skill, 14 agent | chưa thử |
| Agent giao việc cho nhau | phiên chính gọi được bốn agent theo tên `kit:<name>`; mười agent không khởi động (xem bên dưới) | được yêu cầu dùng `kit:builder`, phiên chính giao việc cho một subagent | chưa thử |
| Giới hạn tool của agent | dòng `tools` của agent con có hiệu lực; tool MCP vẫn còn | chưa thử | chưa thử |
| Bản làm việc riêng (worktree) cho agent review | bị bỏ qua | chưa thử | chưa thử |
| Hook chặn sửa file được bảo vệ | chặn được trên Linux và Windows từ kit 0.9.4 | chưa thử | chưa thử |
| Hook Stop và hook sau khi sửa file | không hỗ trợ, chưa thử | không hỗ trợ | không hỗ trợ |
| Model thật làm theo các skill | chưa thử | một việc nhỏ: câu trả lời có đủ các phần `orchestrate` yêu cầu | chưa thử |

### Những chỗ hỏng mà không báo

Hook của dự án không làm gì cho đến khi bạn tin cậy (trust) dự án, bằng `grok -p --trust` hoặc qua hộp hỏi tin cậy (mới thử cờ này). Chúng tôi không thấy cảnh báo nào về việc bỏ qua hook. Khi dự án đã được tin cậy, hook chặn được việc sửa file được bảo vệ trên cả Linux và Windows ([lần chạy](https://github.com/lou1sxluv2302/trust-the-exit-code/actions/runs/51261443300)). Các hook lint, review và ghi log chưa được thử trên Grok Build.

Agent review không có bản làm việc riêng: `adversarial-reviewer` chạy ngay trong thư mục của bạn và thấy cả thay đổi chưa commit. Hãy commit trước khi nhờ review. Agent này và các agent phụ nó gọi qua `kit:interrogate` được dặn tự thêm một worktree riêng trong trường hợp đó, nhưng chưa thấy model thật nào làm vậy.

Hook Stop và hook sau khi sửa file không được hỗ trợ, nên cổng review, kiểm văn phong và lint sau khi sửa có thể không làm gì hoặc chạy sai. Theo tài liệu bản 1.x: hook trước khi sửa file mà chạy quá thời hạn, mặc định 5 giây, thì việc sửa vẫn diễn ra. Hook trong dự án là bản chép tại lúc cài, nên kit sửa sau này không làm nó thay đổi.

Người khác báo rằng Grok cắt mô tả skill dài (trên bản 1.x), như vậy sẽ trúng `orchestrate`, `guardrails-bootstrap`, `layer-audit`, `code-review` và `kickoff`, và một số hook của plugin không chạy trên desktop.

### Chỗ hỏng có báo lỗi

Với cấu hình model tự đặt, mười agent khai `model: sonnet` không khởi động được, và thông báo lỗi nói `sonnet` không có trong danh mục model. Bốn agent còn lại (`coordinator`, `critic`, `adversarial-reviewer`, `ui-reviewer`) khởi động được. Trong lần chạy TUI ngày 2026-12-30, người dùng yêu cầu `builder`, một trong mười agent đó: một subagent đã khởi động, chạy bằng `grok-4.7` và ghi được file. TUI không hiện tên agent; mới chỉ có lời của chính phiên chạy rằng đó là `builder`. Trên 2.x, chưa biết mười agent này có chạy khi đăng nhập tài khoản xAI hay không. Nếu bạn có tài khoản, xin báo lại kết quả kèm `grok --version`.

### Cài trong Grok Build

Hãy cài từ một bản clone của repo này. Ba lệnh `grok plugin` ở bước 3 đã chạy trên CLI 2.0.25; các bước khác chưa thử.

1. Xoá các agent và skill của kit đã chép tay, để Grok Build không nạp hai bản của mỗi thứ. Agent có thể nằm trong `.claude/agents/`, `.grok/agents/` và `.cursor/agents/`, skill trong `.claude/skills/`, `.agents/skills/`, `.grok/skills/` và `.cursor/skills/`, ở cả thư mục dự án lẫn dưới `~`. Ghi lại những gì tìm thấy trước khi xoá.
2. Clone repo: `git clone https://github.com/lou1sxluv2302/trust-the-exit-code.git`. Ở dưới, `<clone>` là đường dẫn tuyệt đối của thư mục đó.
3. Grok Build CLI (`grok`): chạy `grok --version` trước. CLI mới có số bản bắt đầu bằng `2.`; [trang của hãng](https://docs.grok.com/build/whats-new) hướng dẫn chuyển từ bản cũ bằng `grok update --channel unified`. Plugin chỉ chạy khi đã cài và bật.

   ```sh
   grok plugin install <clone>/plugins/kit --trust
   grok plugin enable kit
   grok plugin list
   ```

   Theo tài liệu, CLI cũng nạp plugin của Claude Code. Nếu máy có cài kit cho Claude Code, tắt bản đó trong lúc dùng Grok Build (`claude plugin disable kit@claude-agent-kit`). Sau mỗi lần `git pull`, chạy `grok plugin uninstall kit --confirm` rồi cài lại, đừng trông vào `grok plugin update`. Lần nào cũng gõ đường dẫn cùng một kiểu: trên Windows, `D:/...` và `D:\...` bị tính là hai lần cài. Nếu danh sách hiện `kit` hai lần, hãy gỡ đến khi không còn dòng nào rồi cài lại một lần.
4. Grok Build desktop (Agents Window): chép thư mục `<clone>/plugins/kit` vào `~/.cursor/plugins/local/kit`, rồi khởi động lại Grok Build hoặc chạy Developer: Reload Window. Mục Customize phải liệt kê skill và agent của kit đúng một lần. Sau mỗi lần `git pull`, chép lại thư mục.
5. `kit:coordinator` gọi `kit:adversarial-reviewer`, và agent này lại gọi subagent của nó: tổng cộng hai tầng, trong khi hướng dẫn bản 1.x ghi mặc định là một. Muốn cho phép hai tầng, thêm vào `~/.grok/config.toml`:

   ```toml
   [subagents]
   max_depth = 2
   ```

6. Dự án nào cài hook từ kit cũ hơn 0.9.4 thì chạy lại `kit:guardrails-bootstrap` ở đó. Trên Windows, hook cũ trông như đã cài nhưng không chặn gì trong Grok Build.
7. Mỗi agent của kit mở đầu bằng lời dặn Grok Build nạp `kit:platforms`, skill đổi tên công cụ Claude Code sang tên bên Grok. Nếu câu trả lời dùng tên tool Claude Code mà Grok Build không có, hãy bảo nó nạp skill đó.
8. CLI đời cũ 1.0.122 có sẵn skill `code-review` và `implement` của riêng nó; các lần chạy 2.0.25 của chúng tôi, không đăng nhập tài khoản, thì không thấy. Trong CLI, muốn dùng bản của kit thì gõ `/kit:code-review` hoặc `/kit:implement`. Ở chế độ quyền Auto-review, Grok có thể dừng lại hỏi trước khi khởi động một agent của kit.

### Báo lỗi

Mở một [issue trên GitHub](https://github.com/lou1sxluv2302/trust-the-exit-code/issues/new) hoặc một pull request. Các câu hỏi nằm trong [mẫu issue cho Grok Build](.github/ISSUE_TEMPLATE/grok-build.yml). Ghi `grok --version`, dùng TUI hay desktop, hệ điều hành, đã chạy gì, mong đợi gì, thấy gì, kèm kết quả của `grok plugin list` và `grok inspect --json`. Issue là công khai: hãy xoá đường dẫn thư mục cá nhân, tên người dùng, tên máy và token trước khi gửi.
