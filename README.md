# Kids Practice

Practice pages for kids, starting with a timed multiplication facts test.

**Try it now, nothing to install: https://bryanpinos.github.io/kids-practice/**

## Multiplication facts

- Every fact from 1 × 1 to 12 × 12 (144 questions), in a new random order each time.
- Answers are typed, on the on-screen number pad or a keyboard.
- Nothing is marked right or wrong along the way. **Back** and **Next** let a kid fix a slip
  before the end.
- At the end: a grade, the total time, the facts that were missed, the five slowest facts and
  a 12 × 12 chart. "Practice just these" runs the missed facts again.
- The clock, progress bar and question number can be hidden for a kid who finds them stressful.
  The test is still timed.
- Built for tablets: large buttons, light and dark mode, no outside scripts, fonts or images.

## Three ways to use it

### 1. On GitHub Pages (no setup)

Open the link above. Scores and past tests are kept in that browser only; nothing is sent
anywhere. To run your own copy, fork this repo and set **Settings → Pages → Source** to
**GitHub Actions**.

### 2. As plain files

`site/` is a static website. Copy it to any web server, or open
`site/math/multiplication-facts/index.html` straight from disk. It behaves the same as on
GitHub Pages.

### 3. At home, with results for parents

With Docker, the pages can also report each attempt to a small results service, so a parent
can see how often each kid practiced and how it went.

    git clone https://github.com/bryanpinos/kids-practice.git
    cd kids-practice
    # edit KIDS in docker-compose.yml: the first names the kids pick from
    docker compose up -d

- Kids open `http://<your computer>:8080`. The start screen asks "Who is practicing?" and
  remembers the answer on that device.
- Parents open `http://<your computer>:8081`: per kid, the tests started, finished and
  abandoned, the best and latest scores, the facts missed most, the facts that usually take
  longest, and every attempt. Open an attempt to see the time on each question.
- Results are stored in `data/results.db` (SQLite). Back that file up if you care about it.
- If a device is offline, attempts wait on it and are sent the next time the page is opened.

Things to know before relying on it:

- There are no accounts. A kid taps their own name, so a name is only as reliable as that tap.
- The results port has no password. Anyone on your network who knows the address can read it.
  Keep this on your home network, or put port 8081 behind your own sign-in.
- Do not expose port 8080 to the internet as it is: anyone could post attempts under your
  kids' names.

## Layout

    site/                              the website (static files, no build step)
      index.html                       landing page: one tile per practice page
      math/multiplication-facts/       the test, one self-contained file
    api/server.py                      results service (Python standard library only)
    docker-compose.yml, Caddyfile      the home setup in option 3

To add a page, put a self-contained `index.html` in its own folder under `site/` and add a
tile to `site/index.html`. A page that reports results needs its test name added to `TESTS`
in `api/server.py`.

## License

MIT
