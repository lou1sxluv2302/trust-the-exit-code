Here is where things stand on the release, after the call with Nguyễn Đức, Trần Thị Hương, Phạm Quốc Việt and Lê Hoàng Yến, Đỗ Thùy Dương. The parser change landed this morning: every test passes on Linux and Windows. The cache fix is next: it touches two modules and one config file. The docs update is last: it needs one more review pass before it ships.

It is not a rewrite. It is a cleanup. The old path stays. The new path is faster. The risk is small. The gain is real. Ship it today, then watch the logs: errors, latency, memory. That is the plan: simple, safe, done.
