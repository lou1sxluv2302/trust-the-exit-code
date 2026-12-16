I changed the parser so it reads the config once and caches it for the session.

Highlights:

1. The stop hook reads the event as UTF-8, so a Vietnamese reply reaches the linter intact, even when the console is on cp1252.
2. Two new tests cover the decode path.
3. The check command passed with 212 tests and no failures. I ran it twice, once with the cache warm and once cold.

I did not touch the review gate, and I did not change the template timeout of 120 seconds.
