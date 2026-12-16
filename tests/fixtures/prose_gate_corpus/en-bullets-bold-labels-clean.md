Done. I changed guard.py so the stop hook reads the event as UTF-8 and added two tests for it.

Summary of the change:
- guard.py reads the Stop event as UTF-8, so a Vietnamese reply reaches the linter intact.
- **Tests:** two new ones cover the decode path and a linter that prints UTF-8 under cp1252.
- **Check:** the command passed with 212 tests and no failures.

The cold uvx download time is still unmeasured on this machine.
Next, run it once with an empty cache and decide whether the default timeout of 90 seconds needs to change for slower networks.
