---
name: behaviour-pin
description: "Prove a behaviour-preserving change (refactor, cleanup, move) left a command's output unchanged: record its exit code, stdout, stderr and named output files before the change, compare after, with an exit code as the verdict (0 same, 1 differs, 2 not compared). Use before refactoring code that produces results, reports or generated files."
---

# Behaviour pin

The verdict is an exit code, not a reading of two outputs. [pin.py](pin.py) needs only Python and git; run it from inside the project.

```
python <skill folder>/pin.py record <name> [--file PATH]... [--ignore REGEX]... -- <command> [args...]
python <skill folder>/pin.py compare <name> -- <command> [args...]
python <skill folder>/pin.py selftest <name>
```

The command runs without a shell (an argv list) from the project root. The pin is stored in `<git common dir>/kit-pins/<name>/`, outside the working tree, so it is never committed and survives branch switches.

## Steps

1. **Before the change**: `record` the command that produces the result (one pin per command; name each output file with `--file`, paths relative to the project root). It runs the command twice. If the two runs differ, nothing is stored and the exit code is 2: the output is unstable. Fix the cause (seed, clock) or declare what varies with `--ignore`.
2. **Prove the compare can fail**: `selftest <name>` changes one byte of a copy of the pin and requires the comparison to report a difference. Exit 1 means compare would be blind (the `--ignore` patterns cover everything): do not rely on that pin.
3. **After the change**: `compare` with the same command.

## Reading the result

- **Exit 0**: same. Exact bytes: line endings and trailing whitespace count. Only what `--ignore` declared at record time is removed from both sides; nothing is ignored by default, so a timestamp or an absolute path in the output must be declared, never stripped by hand.
- **Exit 1**: differs; a short diff per differing part (exit code, stdout, stderr, each file) is printed. Stop and report it. Do not widen `--ignore` or re-record to make it pass; re-recording is only for a change the owner approved as behaviour-changing.
- **Exit 2**: could not run (no pin, command not found, unreadable pin, not a git repository, or an unstable record). Say "not compared" and the reason; never report it as same or as passed.

Not covered: output the command does not print or write to a named file (databases, network calls, files written elsewhere). Say so in the report when the change touches them.
