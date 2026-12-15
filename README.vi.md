# trust-the-exit-code (tóm tắt tiếng Việt)

Plugin Claude Code gồm một đội agent và bộ skill dùng lại được cho nhiều dự án. Ý chính: **quy tắc càng được chuyển từ "agent tự nhớ" sang "công cụ làm build fail" thì kết quả càng đều, tốn ít token và không phụ thuộc model.** Lint, kiểu, test, CI và hook làm phần kiểm tra; chữ trong CLAUDE.md chỉ giữ cho những chỗ cần phán đoán.

Dựa trên [pstack](https://github.com/cursor/plugins/tree/main/pstack) của Lauren Tan và [mattpocock/skills](https://github.com/mattpocock/skills) của Matt Pocock (đều MIT). Chi tiết nguồn: [UPSTREAM.md](UPSTREAM.md).

## Cài đặt

Cài một lần ở phạm vi user là mọi project trên máy đều dùng được.

```bash
# từ GitHub, không cần clone
claude plugin marketplace add lou1sxluv2302/trust-the-exit-code
claude plugin install kit@claude-agent-kit

# từ bản clone, nếu muốn sửa kit (đọc trực tiếp: `git pull` là session sau dùng bản mới)
claude plugin marketplace add <đường dẫn tới trust-the-exit-code>
claude plugin install kit@claude-agent-kit

# hoặc thử không cài:
claude --plugin-dir <đường dẫn>/plugins/kit
```

### Cập nhật

```bash
# nếu cài từ GitHub
claude plugin marketplace update claude-agent-kit
claude plugin update kit@claude-agent-kit

# nếu cài từ bản clone: kit được đọc trực tiếp
git pull

# xem bản đang cài
claude plugin list
```

Cập nhật xong thì mở session mới. Session đang mở vẫn dùng bản cũ.

Marketplace vẫn giữ tên cũ của repo, `claude-agent-kit`, nên máy đã cài trước khi đổi tên vẫn chạy bình thường.

Cho team: khai báo marketplace và plugin trong `.claude/settings.json` của project (`extraKnownMarketplaces`, `enabledPlugins`); đồng nghiệp sẽ được gợi ý cài khi tin tưởng thư mục.

Yêu cầu và lưu ý:
- Mở `claude` ở thư mục gốc của project. Mở ở thư mục con thì Claude Code không đọc `.claude/settings.json` của project, nên hook guardrail và các luật `permissions.deny` đều tắt mà không có cảnh báo nào.
- Đã kiểm trên Claude Code 2.1.278 đến 2.1.347; bản cũ hơn có thể chưa hỗ trợ `disallowedTools` hay `isolation: worktree` cho agent.
- 10 agent chạy `sonnet`; `coordinator`, `critic`, `adversarial-reviewer` và `ui-reviewer` dùng model của session.
- `maintainer` preload `simplify`, `report-writer` preload `dataviz` và `ui-reviewer` preload `ui-ux-pro-max`, các skill không nằm trong kit ([external-skills.txt](plugins/kit/external-skills.txt)). Thiếu chúng thì agent vẫn chạy, chỉ không có skill đó. Văn viết cho người đọc đi qua skill `prose-lint` (`report-writer`, `orchestrate`, `pr` dùng): tiếng Anh lint bằng [slop-guard](https://github.com/eric-tramel/slop-guard) qua `uvx` (cần [uv](https://docs.astral.sh/uv/)); không có uv thì báo là chưa chạy lint. Tiếng Việt thì đi qua skill `viet-nhu-nguoi` (fork) và `scan.py` của nó (chỉ cần Python).

Mỗi project nên có CLAUDE.md ghi check command và file trạng thái, rồi làm theo mục "Bắt đầu trên một repo" bên dưới.

Mọi thứ có tiền tố `kit:`: skill gọi bằng `/kit:<tên>`, agent là `kit:<tên>`. Chạy điều phối viên làm phiên chính: `claude --agent kit:coordinator`.

Plugin cài hoặc cập nhật giữa chừng chỉ được nạp ở session sau; `claude plugin update` chỉ nhận bản mới khi `version` trong `plugin.json` tăng. Đừng chạy agent headless để lách: `claude -p --agent kit:adversarial-reviewer --permission-mode plan` chỉ có Read và Grep sẽ mất shell và worktree mà nó dùng để chứng minh lỗi. Mở session mới rồi giao việc ở đó.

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

9 agent chính: `coordinator` (điều phối), `critic` (phản biện plan hoặc kết quả), `builder` (viết code, "xong" phải có bằng chứng), `maintainer` (dọn code và tài liệu), `guardrail-engineer` (biến lỗi lặp thành check), `test-engineer` (test, kiểm chứng app, kiểm chứng hình thức), `adversarial-reviewer` (cố phá diff, chỉ giữ lỗi chứng minh được bằng lệnh), `security-auditor` (bí mật, giấy phép, quyền riêng tư), `dependency-upgrader` (vá thư viện có lỗ hổng từng gói một, có chốt chặn tấn công chuỗi cung ứng).

5 agent tuỳ chọn: `research-advisor`, `report-writer`, `job-runner`, `analyst`, `ui-reviewer` (render giao diện và hình ảnh, đo tràn chữ, độ tương phản, cỡ chữ, rồi review thứ bậc và câu chữ; chỉ báo cáo).

Agent đọc CLAUDE.md của repo đích để biết lệnh, file trạng thái và ràng buộc, và trả lời theo ngôn ngữ người dùng.

## Workflow

[![Workflow trust-the-exit-code: owner duyệt các gate đỏ, coordinator điều phối qua khởi động, kế hoạch, thực thi, kiểm chứng và bàn giao, vòng guardrail biến lỗi lặp thành check](docs/workflow.vi.svg)](docs/workflow.vi.svg)

Các agent không gọi nhau: `coordinator` chuyển mọi kết quả giữa các agent và kiểm lại trên file và lệnh thật. Ô đỏ là quyết định chỉ owner được đưa ra. Không agent nào tự chạy: Claude giao việc cho agent khi yêu cầu khớp với description của nó (critic, adversarial-reviewer và security-auditor có "use proactively"), khi bạn gọi tên agent, hoặc khi bạn chạy cả session dưới dạng coordinator. "Use proactively" chỉ là gợi ý, không bảo đảm. Muốn tự động trong một repo: `kit:guardrails-bootstrap` (có chế độ local, không commit gì) có thể đặt `"agent": "kit:coordinator"` (chế độ local) để mọi session mở ở thư mục gốc của repo là coordinator, và thêm hook `Stop` (tuỳ chọn, phải bật) giữ session làm tiếp khi branch còn commit chưa có biên bản review. Session giao việc làm theo `kit:orchestrate`.

## Lưu ý

- Skill lập kế hoạch (`to-spec`, `to-tickets`, `triage`, `wayfinder`, `implement-spec`) cần chạy `/kit:setup-matt-pocock-skills` một lần cho mỗi repo để cấu hình issue tracker.
- Nếu `~/.claude/skills` cũng có skill cùng tên, cả hai bản đều hiện; agent và skill của kit luôn gọi bản `kit:`.
- Marketplace local được đọc tại chỗ: sửa kit là mọi dự án nhận thay đổi ở phiên sau. Sửa trên nhánh riêng, giữ `main` ổn định.
