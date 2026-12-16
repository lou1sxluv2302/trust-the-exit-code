I changed the loader. It reads the config file once now and keeps the parsed result for the rest of the run, where the old code read it again for every block, which is why the large fixture took four seconds. The fixture now takes under two. The tests for the empty file and the broken header still pass.

| file | result |
|---|---|
| a.py | ok |
| b.py | ok |

I left the review gate alone. The timeout stays at 90 seconds. One thing I could not check is the cold download of the linter, because it is already cached on this machine and I had no clean one to try.
