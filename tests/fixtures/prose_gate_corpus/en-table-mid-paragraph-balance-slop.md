We changed the parser so that it reads each line once and keeps the offsets it found, which makes the second pass cheaper on large files and removes a copy that the old code made for every block it saw in the input today.

The tests now cover the empty file, a file with only comments, and a file with a broken header line, and each of them checks the exact error message that the reader gives back to the caller when it stops early on bad input.

We also measured the run on the largest fixture we have and it went from four seconds to a little
| file | result |
|---|---|
| a.py | ok |
| b.py | ok |
under two, though most of that gain comes from the cache and not from the parser change itself, so we should keep both in place for now.

Two things are still open for the next round: the reader still loads the whole file into memory before it starts, and the error for a missing closing quote names the wrong line when the quote sits at the very end of the file being read.
