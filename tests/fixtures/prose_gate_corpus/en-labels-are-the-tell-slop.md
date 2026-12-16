Note: I changed the loader. It reads the config file once now and keeps the parsed result for the rest of the run, where the old code read it again for every block, which is why the large fixture took four seconds.

Result: the fixture now takes under two. The tests for the empty file and the broken header still pass.

Caveat: I could not check the cold download of the linter, because it is already cached on this machine and I had no clean one to try.

Next step: run it once with an empty cache.

Bottom line: it is faster.
