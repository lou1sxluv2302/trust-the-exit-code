## Parser change

We changed the parser so that it reads each line once and keeps the offsets it found, which makes the second pass cheaper on large files and removes a copy that the old code made for every block it saw.

The tests now cover the empty file, a file with only comments, and a file with a broken header line. Each of them checks the exact error message that the reader gives back when it stops early on bad input.

Two things are still open for the next round. The reader still loads the whole file into memory before it starts, and the error for a missing closing quote names the wrong line at the very end of a file.
