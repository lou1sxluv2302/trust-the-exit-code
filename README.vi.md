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

Cùng một plugin chạy được trong app Claude Desktop, Claude Code trên web và app Claude. Không có phiên bản riêng nào phải cài.

| Nơi chạy | Đưa kit vào bằng cách nào | Bài thử ngày 2027-01-01 |
|---|---|---|
| Desktop, tab **Code**, phiên trên máy | cài như trên; thêm `"agent": "kit:coordinator"` vào `.claude/settings.local.json` của project để mở phiên ở chế độ coordinator | đạt |
| Claude Code trên web, phiên cloud | thêm vào tài khoản claude.ai (xem bên dưới) | đạt |
| App Claude: cuộc chat trên claude.ai | dùng chung plugin trên tài khoản | đạt, trên tài khoản đã gộp Chat và Cowork |
| Chat trên tài khoản còn tách **Chat** và **Cowork** | dùng chung plugin trên tài khoản | chưa chạy; theo tài liệu thì skill được nạp, còn agent bị bỏ qua mà không báo |

Cách thêm vào tài khoản: mở **Plugins** trên claude.ai, chọn **Add**, rồi **Add marketplace**, nhập `lou1sxluv2302/trust-the-exit-code`. Sau đó mở **Kit** trong danh sách và bấm thêm. Chỉ thêm marketplace thì plugin chưa được cài.

Bài thử là một việc nhỏ, mỗi nơi chạy một lần và ở terminal một lần: `kit:builder` sửa một test hỏng, `kit:adversarial-reviewer` tìm ra một lỗi cài sẵn. Việc lớn hơn thì chưa đo. Nguồn và chi tiết nằm trong [docs/research/claude-desktop-web.md](docs/research/claude-desktop-web.md).

Phiên cloud và app Claude khác máy của bạn ở vài điểm:

| Việc | Ở đó thế nào | Nên làm gì |
|---|---|---|
| Review độc lập | trong phiên cloud, agent không gọi được agent khác; reviewer trong app cũng báo như vậy, nên mỗi reviewer làm một mình | nạp `kit:orchestrate` khi làm việc (coordinator tự nạp): skill này bảo phiên chính mở thêm một reviewer thứ hai, trừ khi thay đổi chỉ vài dòng |
| `/kit:vuln-scan` | không quét được trong phiên cloud: không có `osv-scanner`, và `api.osv.dev` bị chặn theo mặc định | quét trên máy mình hoặc bằng workflow CI hằng tuần |
| Pull request thư viện | phiên cloud từ chối `gh pr` | chạy `merge_gate.py` trên máy mình |
| Cài đặt cá nhân, `.claude/settings.local.json`, hồ sơ review | ở lại trên máy bạn | cài đặt nào phiên cloud cần thì đặt trong `.claude/settings.json` đã commit |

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
