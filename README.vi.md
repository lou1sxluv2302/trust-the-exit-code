# claude-agent-kit (tóm tắt tiếng Việt)

Plugin Claude Code gồm một đội agent và bộ skill dùng lại được cho nhiều dự án. Ý chính: **quy tắc càng được chuyển từ "agent tự nhớ" sang "công cụ làm build fail" thì kết quả càng đều, tốn ít token và không phụ thuộc model.** Lint, kiểu, test, CI và hook làm phần kiểm tra; chữ trong CLAUDE.md chỉ giữ cho những chỗ cần phán đoán.

Dựa trên [pstack](https://github.com/cursor/plugins/tree/main/pstack) của Lauren Tan và [mattpocock/skills](https://github.com/mattpocock/skills) của Matt Pocock (đều MIT). Chi tiết nguồn: [UPSTREAM.md](UPSTREAM.md).

## Cài đặt

Cài một lần ở phạm vi user là mọi project trên máy đều dùng được.

```bash
# từ GitHub, không cần clone (cập nhật: claude plugin marketplace update claude-agent-kit)
claude plugin marketplace add lou1sxluv2302/claude-agent-kit
claude plugin install kit@claude-agent-kit

# từ bản clone, nếu muốn sửa kit (đọc trực tiếp: `git pull` là session sau dùng bản mới)
claude plugin marketplace add <đường dẫn tới claude-agent-kit>
claude plugin install kit@claude-agent-kit

# hoặc thử không cài:
claude --plugin-dir <đường dẫn>/plugins/kit
```

Cho team: khai báo marketplace và plugin trong `.claude/settings.json` của project (`extraKnownMarketplaces`, `enabledPlugins`); đồng nghiệp sẽ được gợi ý cài khi tin tưởng thư mục.

Yêu cầu và lưu ý:
- Đã kiểm trên Claude Code 2.1.278; bản cũ hơn có thể chưa hỗ trợ `disallowedTools` hay `isolation: worktree` cho agent.
- 10 agent chạy `sonnet`; `coordinator`, `critic`, `adversarial-reviewer` và `ui-reviewer` dùng model của session.
- `maintainer` preload `simplify`, `report-writer` preload `dataviz` và `ui-reviewer` preload `ui-ux-pro-max`, các skill không nằm trong kit ([external-skills.txt](plugins/kit/external-skills.txt)). Thiếu chúng thì agent vẫn chạy, chỉ không có skill đó.

Mỗi project nên có CLAUDE.md ghi check command và file trạng thái, rồi làm theo mục "Dùng cho dự án mới" bên dưới.

Mọi thứ có tiền tố `kit:`: skill gọi bằng `/kit:<tên>`, agent là `kit:<tên>`. Chạy điều phối viên làm phiên chính: `claude --agent kit:coordinator`.

## Dùng cho dự án mới

1. `/kit:layer-audit`: chấm repo theo 7 lớp (hình dạng codebase, phân tích tĩnh, test, kiểm chứng hình thức, runtime, vòng phản hồi, phán đoán của agent), xếp hạng việc nên làm.
2. `/kit:guardrails-bootstrap`: một lệnh check duy nhất, chạy ở pre-commit, CI và hook Claude Code.
3. Mỗi lần phải sửa agent vì một lỗi đã từng gặp: `/kit:mistakes-to-checks` để biến lỗi đó thành kiến trúc, kiểu, lint hoặc test.

## Đội agent

9 agent chính: `coordinator` (điều phối), `critic` (phản biện plan hoặc kết quả), `builder` (viết code, "xong" phải có bằng chứng), `maintainer` (dọn code và tài liệu), `guardrail-engineer` (biến lỗi lặp thành check), `test-engineer` (test, kiểm chứng app, kiểm chứng hình thức), `adversarial-reviewer` (cố phá diff, chỉ giữ lỗi chứng minh được bằng lệnh), `security-auditor` (bí mật, giấy phép, quyền riêng tư), `dependency-upgrader` (vá thư viện có lỗ hổng từng gói một, có chốt chặn tấn công chuỗi cung ứng).

5 agent tuỳ chọn: `research-advisor`, `report-writer`, `job-runner`, `analyst`, `ui-reviewer` (render giao diện và hình ảnh, đo tràn chữ, độ tương phản, cỡ chữ, rồi review thứ bậc và câu chữ; chỉ báo cáo).

Agent đọc CLAUDE.md của repo đích để biết lệnh, file trạng thái và ràng buộc, và trả lời theo ngôn ngữ người dùng.

## Workflow

```mermaid
flowchart LR
  subgraph PLAN["Kế hoạch"]
    CP["critic: plan"]
    RA["research-advisor"]
  end
  G1{{"owner duyệt plan"}}
  subgraph BUILD["Thực thi"]
    B["builder"]
    TE["test-engineer"]
    M["maintainer"]
    JR["job-runner"] --> AN["analyst"]
    DU["dependency-upgrader"]
  end
  subgraph VERIFY["Kiểm chứng"]
    AR["adversarial-reviewer"]
    CR["critic: result"]
    SA["security-auditor"]
    UI["ui-reviewer"]
  end
  RW["report-writer"]
  G2{{"owner: chi tiền, xoá, push, publish"}}

  CP --> G1 --> BUILD
  B -- diff --> AR
  AR -. findings .-> B
  AN --> CR
  AR & CR & SA & UI --> RW --> G2
  SA -. lỗ hổng thư viện .-> DU

  subgraph LOOP["Vòng guardrail"]
    MX["lỗi lặp lại"] --> GE["guardrail-engineer"] --> CC["một check command:<br/>types, lint, CI, hooks"]
  end
  AR -. cùng loại lỗi lần nữa .-> MX
  CC -. chặn mọi thay đổi .-> BUILD

  classDef gate fill:#e4002b,stroke:#e4002b,color:#fff
  class G1,G2 gate
```

Các agent không gọi nhau: `coordinator` chuyển mọi kết quả giữa các agent và kiểm lại trên file và lệnh thật. Ô đỏ là quyết định chỉ owner được đưa ra. Không agent nào tự chạy: Claude giao việc cho agent khi yêu cầu khớp với description của nó (critic, adversarial-reviewer và security-auditor có "use proactively"), khi bạn gọi tên agent, hoặc khi bạn chạy cả session dưới dạng coordinator.

## Lưu ý

- Skill lập kế hoạch (`to-spec`, `to-tickets`, `triage`, `wayfinder`, `implement-spec`) cần chạy `/kit:setup-matt-pocock-skills` một lần cho mỗi repo để cấu hình issue tracker.
- Nếu `~/.claude/skills` cũng có skill cùng tên, cả hai bản đều hiện; agent và skill của kit luôn gọi bản `kit:`.
- Marketplace local được đọc tại chỗ: sửa kit là mọi dự án nhận thay đổi ở phiên sau. Sửa trên nhánh riêng, giữ `main` ổn định.
