Mình đã push ba commit lên nhánh prose-lint-gate, test xanh hết, chưa mở PR vì còn chờ anh xem lại phần hook.

- fix(guard): read the hook event as UTF-8, so a non-ASCII protected path is matched on Windows
- docs(guard): no config still blocks an event that names no file; wire pre and post to file tools only
- fix(guard): block a pre or post event that names no file instead of letting it through

Anh xem giúp mình commit thứ hai, chỗ đó mình không chắc về cách đặt tên.
