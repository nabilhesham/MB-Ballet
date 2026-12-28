# CLAUDE.md

Project memory for Claude Code. Read before making changes.

## What this is

**MB Ballet Academy** — a management system for an art academy in Alexandria,
Egypt. Classes run on a weekly timetable, clients buy session packs, and a QR
member card is scanned at reception to check them into whatever class is
running. Everything runs on one laptop.

Two surfaces:
- `/` — dashboard and all management screens
- `/reception` — kiosk check-in screen, fullscreen

**The door opens on a valid check-in.** The academy's lock is an **EZVIZ
DL05**, and `door.py` unlocks it through EZVIZ's cloud — see "The door"
below. Reception still opens it by hand whenever that fails, which is the
whole reason the unlock is a step *after* the check-in rather than a gate on
it.

**This replaces the Raspberry-Pi-at-the-door design this document used to
describe**, and the reasons are worth keeping: a Pi calling
`/api/access/verify` would have forced the server onto the LAN, and
`server.py` binds to `127.0.0.1` with no authentication at all — that is the
entire security model. Driving the lock *outbound from the laptop* needs no
authentication work, no port forwarding, no static IP and no inbound
anything.

## Stack

Python 3, FastAPI, SQLite (WAL), uvicorn on the backend. The admin frontend is
React (Vite, plain JavaScript + `.jsx`, no TypeScript) with `react-router-dom`'s
`HashRouter`, which is what keeps every `#/clients`, `#/client/17` URL working
byte for byte across the rewrite. Source lives in `frontend/src/`.

**No build step on the reception laptop — that promise survives the rewrite,
it just moves.** `npm run build` runs once, on a developer's own machine,
producing a folder of hashed, minified JS/CSS in `static/app/`. That output is
committed to git like any other file. `START.bat`, `start.sh`, and the
packaged `.exe` never invoke npm — they serve whatever is already sitting in
`static/app/`. Node and npm are developer-only tools, exactly the way a
compiler is a developer-only tool for a language that ships compiled: nothing
about running the app requires them.

**The cost of that, written down where the next person hits it:** a developer
who changes anything under `frontend/src/` must run `npm run build` and
commit the refreshed `static/app/` in the same commit. Nothing rebuilds it
automatically — a source change with no matching `static/app/` change ships
as a silent no-op.

**Replacing the folder on the laptop is enough — the browser is told not to
cache the app.** It did not used to be: copying a new build over the old one
left the receptionist looking at last month's screens until someone pressed
ctrl-shift-R on every page in turn. Nothing was cached deliberately. A
response with *no* `Cache-Control` at all lets a browser invent its own
freshness, and the usual heuristic — a tenth of the file's age — means an
`index.html` that has sat on disk for a month is treated as fresh for days;
it then keeps asking for the hashed bundle that stale copy names, which it
also still holds, so the new folder is invisible.

`server.py`'s `cache_policy` middleware ends that by saying what every
response is, and there are only two kinds:

| what | header | why |
|---|---|---|
| `/static/app/assets/*` | `max-age=31536000, immutable` | the build hashes these names, so a new build is a new URL and this one can never be stale — that is the entire point of hashing them |
| everything else | `no-store` | the entry HTML, `style.css`, `reception.html`, the API, a reissued card: all keep their names across builds, so a cached copy is a stale copy |

The cost is refetching a few small files over localhost, which is not
measurable. Do not "optimise" the second row — losing this means a
receptionist being shown an old build with no way to know it.

The three launchers also open the browser at `…?v=<a number that differs
every launch>` (`app_url()` in `run_app.py`, `%RANDOM%%RANDOM%` in
`START.bat`, `date +%s` in `start.sh`). That is not a second mechanism doing
the same job: it covers the one case the header cannot, a page a browser
cached *before* the header existed, which it will go on serving for days
without asking. A URL it has never seen cannot come out of that cache.

**Visual language.** The palette comes straight from the academy logo, which
is black line art — `--brand` is `#141414` and the greys around it are
**neutral**. They used to carry a purple tint, taken from a logo that was
purple `#87438E` and pink `#EAAECA`; against a black mark that tint reads as
a colour cast rather than as a palette, which is why the whole ramp moved and
not just the accent. The admin is light: paper background, black accent, serif
headings (`--serif`) against a sans body and mono for numbers and identifiers.
Staff look at it all day in a bright room.

**The status colours are deliberately not part of this.** `--ok`, `--bad`,
`--warn` and `--info` stay green, red, amber and blue, and so do the
per-class colours on the calendar, the roster dots and the card's accent.
Those are how reception reads state and tells one class from another at a
glance; they are data and signal, not branding, and a monochrome kiosk would
make a refused scan and a welcome differ only by their wording.

The reception kiosk overrides the same token names back to dark in its own
`<style>` block, because it is read at a glance from a distance — and
**there `--brand` goes light (`#E6E6E8`), not black.** The admin's accent is
the logo's own colour; on a dark screen that would be invisible. Same rule
the purple followed, which was lightened rather than copied across.

Never hardcode a colour in JS — use the CSS variables; that is what makes the
two themes share one set of views. The three places that did (a class-colour
fallback in `ClassForm` and two in `ClientDetail`) are the exception the rule
keeps catching: they are defaults for a *class's* colour, not theme, and they
had to be found and moved by hand when the brand changed.

**There are five logo assets, not one**, and all five are transparent PNGs:
`static/logo.png` is the full lockup (the card's masthead and the kiosk's
idle screen), and `logo-mark.png`, `apple-touch-icon.png`, `favicon.png` and
`favicon.ico` are the MB glyph alone, cropped off the top of the same
artwork — a wordmark shrunk to 64px is a grey smudge. Replacing the logo
means regenerating all five; `tests/test_card_art.py` holds that the one the
card uses still has an alpha channel.

**Responsive.** Sidebar becomes an off-canvas drawer under 900px (`body.nav-open`,
`.topbar`, `.scrim`), tables scroll horizontally inside `.dt-scroll`, secondary
columns are dropped with `.hide-sm`, modal actions stack under 480px. There is
also a print stylesheet. Deployed by copying a folder to a laptop and running
one command — see the Stack section above for how a React build stays
compatible with that on the machine that matters, the reception laptop.

**A row of filter inputs and the buttons acting on them uses `.filterbar`**,
which pins both to the same 42px height and bottom-aligns them. A default
button is a few pixels shorter than a date field and reads as stuck on the
end rather than part of the same control; the instructor page's from/to
range is the first user. Such a range applies on a button, never on change —
a date input fires on every edit, so binding a request straight to it
reloads the view for a half-typed year.

The dashboard's intake period is the second user, and is **whole months**
(`<input type="month">`, `month_from`/`month_to` on `/api/dashboard`),
because that is the granularity both figures it governs actually mean:
"joined in September" is an answer, and "joined between the 8th and the
23rd" is not a question anyone asks of an academy that bills by the month.
It sits directly above the two cards it moves — new clients and what they
paid — and nothing else on that page is about a period at all, so putting it
anywhere else would imply it governs the rest. `new_clients_prev` compares
against the same span immediately before (one month back for a month, three
for a quarter), so the comparison stays like for like however wide the
window is opened.

**The two intake figures are scoped differently, and must stay that way.**
"Earned from them" is filtered by *who* — every plan belonging to a client
who joined in the period, whenever they bought it — while `revenue` is
filtered by *when*, every plan sold inside the window whoever bought it. The
first used to carry both filters at once, and a client who joined on 14
August whose plan started on 2 September then fell through both months: out
of range in August, not a new client in September. August read "4 new
clients, 0 EGP" while three of those four had paid 4,100 between them, and
because two ANDed date windows do not add up across sub-periods, August plus
September came to more than either month showed — which is how it was
noticed. Scoping it to the people is what keeps the two cards describing the
same clients; the price is that a past month's figure grows as its intake
renews later, which is what "earned from *them*" means. Do not put the
second filter back to make it add up — `revenue` is the number that is
period-bound, and the card says "new or returning" under it for exactly that
contrast.

**The rest of the dashboard is about what is happening today** — who
arrived, what is running, and what came in. It carries no list of names:
"Needs attention" moved to **Cards & renewals**, which is the screen a
renewal is actually started from, so a list on the landing page was a list
you navigated away from. That also took three round trips off the page
reception opens most (the live plans, their states, and every slot date
behind them).

**TAKEN TODAY is keyed on `paid_on`, never on when the plan was typed in**
(`access.day_income()`). Reception writes a plan down when the client asks
for it and dates the payment for the day it is due, so a plan entered on
Tuesday for Thursday's money belongs to Thursday — open the dashboard on
Thursday and there it is. Dating it by entry would put Thursday's cash in
Tuesday's till and take it out again the next morning. An unpaid plan has no
date at all and falls out of every day rather than counting as zero in one,
which is the rule the month's figures already follow; a plan paid with no
amount written down is still counted separately, never as zero.

**It is plans *plus* the shop**, and the card shows the total with the two
halves and their unit counts under it. They are different kinds of money —
a plan names a class, a sale names a quantity — and one figure was only
half the answer once the academy started selling leotards over the same
counter. `access.day_income()` returns both from one call; the shop's half
follows exactly the same `paid_on` rule, so there is one till and not two.

**Clicking the card opens who paid what** — `/api/dashboard/till`, every
plan paid on the day and every product sold on it, named. A **drill-down**
rather than part of the dashboard payload: the card is two numbers, the
list behind it is two queries nobody needs until they ask, and this is the
page reception opens most — the same reasoning that moved the attention
list off it. `on=` defaults to today and takes any ISO day, so the same
popup answers "what did we take last Thursday" without a second endpoint.

**Every name in it closes the popup on the way out.** A HashRouter link
changes the route and nothing else — the modal is not routed, so clicking a
student left the till sitting on top of her profile with no way back but
Close. Routing away from a screen is finishing with it, so the link is what
dismisses this rather than a second gesture after it. The product a sale
names is a link now too, for the same reason it is worth having at all: the
question after "who paid that" is usually "what is it".

**Each of its two lists scrolls on its own** (`.listcap`), rather than
letting the veil scroll the whole modal. Two unbounded lists in one popup
means reaching the second scrolls the first past, and the totals at the top
and the Close button at the bottom go with it — on a day with thirty sales
there was no way to see the figure the popup was opened for and the sale
being questioned at the same time. The cap is kept on narrow screens, the
rule `.dt-scroll.capped` already follows, and dropped only for print, where
there is no scrolling to do and a cut-off list is a lost one.

**Cards & renewals asks two questions about one day**
(`access.day_attention()`), and the day is passed in rather than read off
the clock — the screen opens on today and reception can set it to any date:

| | what it means |
|---|---|
| `renew` | the plan ends on that day |
| `ran_out` | the last slot they hold falls on that day, so they finish with nothing for next week |

It replaced "two or fewer left, expiring inside a week, or slots with no
dates" — a fair description of a client and a poor description of a day's
work. The same twenty names sat on it for a fortnight, so it stopped being
read, and the day a plan actually ran out looked exactly like the four days
either side of it.

**There was a third question and dropping it was the point.** "One session
left" is a warning about a day still to come rather than something to do on
this one, and on a screen whose whole job is renewals it padded every day's
list with people still coming next week. What is left is the two that are
finished business by the end of the day, which is exactly what a renewal
conversation is about.

**`ran_out` is the day it *happened*, not "is at zero".** Otherwise every
client who never renewed stays on every later day's list for ever, which is
the failure the day filter exists to end. `renew` is the plan's own end date
for the same reason — "expired at some point before this" is the standing
condition, not a fact about a day.

Remaining is counted **as of that day**, from where each slot actually falls
(`repo.plan_slot_times()`): everything on or before it is spent, everything
after is still theirs, and a cancelled session spends nothing because nobody
attended a class that did not run. `plan_rows()` cannot answer this — it
counts a plan's bookings as they stand now, which only ever means today.
A frozen plan is never on the list at all; it is deliberately paused.

**The standing list is still there, under "Show all"** — everyone without a
card, everyone holding slots with no dates. Those are not questions about a
date at all, so they have nowhere else to live, and
`/api/clients?status=attention` with no `on=` is unchanged.

**Tables sort and search via `<DataTable>`** (`frontend/src/components/DataTable.jsx`),
a controlled component that replaced app.js's old `enhanceTables()`. Click a
column header to sort; a long table gets a capped scrolling body whose header
stays put. The behaviour is the same as before — the mechanism had to change,
because the old one worked by mutating already-rendered DOM after the fact
(wrapper divs, rows physically reordered by `appendChild`), which is exactly
what fights React owning that same subtree.

A table opts into the search box with a `search="placeholder"` prop; most
long tables pass one. Sorting has no separate opt-in switch: a column sorts
if its definition carries a `sortValue: row => value` function, which is why
every column doesn't need a `sortable: false` — no `sortValue` already means
unsortable. The scroll cap applies to every table regardless of whether it
has a search box, and is recomputed against the *filtered* row count on every
render, so a table searched down to a handful of rows drops its cap rather
than keeping the one computed before the search started.

**A control that filters the same rows from outside goes in the table's own
bar**, through `<DataTable>`'s `bar` prop, rather than in a band of its own
above it: one row of controls reads as one control, and `.dt-count` keeps
its `margin-left:auto` so the row count still sits hard right. The Cards
screen's day filter is the first user. It renders with or without a search
box, and it **survives an empty result** — it is usually what emptied the
list, so hiding it would leave a screen with no way back.

The Clients list carries its own hand-built search bar instead of
`<DataTable>`'s `search` prop: it already searches server-side through
`/api/clients?q=`, and a second, client-side filter next to it would filter a
different set of rows than the one just fetched. It still renders its table
through `<DataTable>` with no `search` prop, so sorting still works — the old
`enhanceTables()` made every table sortable regardless of whether it opted
into search, and this is the one list that needs that distinction preserved.
The bar is styled to match — same classes, same position above the table —
so it reads as one system even though the wiring underneath is different.

**Its FROM/TO range is on the joining date**, in that same bar beside the
search box, applied on a button like every other range here. "Who joined in
September" was answerable on the dashboard as a count and nowhere as a list
of names, and the column it filters — FIRST JOINED — did not exist on the
screen before it. Both bounds are **inclusive**, either works alone, and a
client with no joining date falls out of any bounded range rather than
sorting to one end of it: the filter is a question about when somebody
joined, and a row that cannot answer it is not an answer.

It filters in `api/clients.py`, after `search_clients()` and **before** the
plan and card enrichment, so a narrowed list costs less rather than the same;
it is deliberately not a port change, since `joined_on` is an ISO day on a
row the route already holds. A bound that is not a date is refused in words
("Pick a day, or clear the date filter."), the same shape the Cards screen's
`on=` uses.

**CLASS replaced SCHOOL on the Clients list, and is a column on the two
rosters beside it.** Which school a child goes to is a thing the enrolment
form asks and nobody reads again; which class they are in is what the three
lists that name clients are about. The rosters never had a school column, so
there it is new — and it earns its place on a class page precisely by
showing the *others*: a child on the Ballet roster who also comes to
Flexibility reads as both, which is otherwise invisible without opening a
profile. Each name carries its class colour, the same dot the calendar and
the class list use.

**Every class, not the one.** `repo.classes_for()` is its own port method
rather than the class already sitting on `plan_state()`, and the difference
is the whole point: that one answers with a *single* plan, the soonest to
expire (see `active_plans_for()`), which is the right answer to "what needs
attention" and the wrong one to "which classes is this person in" — a child
taking two would read as whichever happened to end first, and the answer
would change as the dates moved. One round trip per list on both backends: a
join on SQLite, a `$lookup` on Mongo, written the way `plan_rows()` is.

It is read from their **live plans**, so a client whose plan has gone reads
`—` rather than carrying the last class they ever took; membership derived
from bookings would say otherwise, but that question already has a screen
(the class roster itself, with its lapsed cutoff) and it is not what a
column beside PLAN and LEFT should mean. The archived clients list keeps
SCHOOL: an archived client has no live plan, so the column there would be a
blank one replacing a full one.

**The client's own note is a column on all three lists that name
clients** — the Clients list, a class's roster and a session's roster —
through one `<Notes>` component. It is `clients.notes`, about the *person*,
not the plan's note, which belongs to one purchase (see the data model); and
until now the only way to read one was to open the profile, which is not
something anybody does with a client standing at the counter or a register
to take. Capped to one line with the whole text on hover, because a note has
no fixed length and a wrapped one makes every row of the table tall enough
to push the columns people are scanning off the screen.

The two rosters select named columns rather than `SELECT *`, so both backends
had to be *given* the field — which is exactly how it ends up on one list and
not the others; `tests/test_routes.py` asks all three in one test for that
reason.

DataTables and jQuery were tried from a CDN in the old vanilla frontend and
removed — the library's own CSS fought the padding and type scale of
everything else, and back when there was no build step at all, a CDN tag
meant the admin could silently lose sorting on a reception laptop with no
internet. That specific risk is gone now that the whole interface is one
bundled, committed file, but the CSS fight is still a real reason: do not
reintroduce either.

## Files

Run `scripts/cleanup.sh` if the folder has accumulated files from earlier versions
(`entry.db`, `run.bat`, `run.sh`, `issue_card.py`, `reissue.py`, `test_flow.py`,
`MB Ballet Academy.spec`, `__pycache__`, a shared `.venv`). It lists before it
deletes and never touches data.

```
config.py         Where the files live and which database to talk to. Every
                  value is a function, never a module constant -- see the
                  Configuration section below. Must be imported and
                  load_env()'d before `import db`.
repo/             The data-access interface and its two implementations.
                  Nothing outside repo/sqlite/ writes SQL -- see the
                  Repository section below.
  base.py          The twelve primitives, the transaction boundary, and the
                   admin methods (init_schema, ping, is_empty, drop_all). An ABC: a backend missing one fails at
                   construction rather than at reception -- and
                   tests/test_backends_complete.py is what makes that
                   true before a build rather than during one.
  ports.py         Tier two -- the named business questions that join,
                   aggregate, or compare-and-swap.
  filters.py       The filter dialect both backends speak.
  sqlite/          SQLite: the only place in the app that contains SQL.
  mongo/           MongoDB: schema.py declares every field (which is what
                   makes null-vs-missing a non-issue), ids.py mints the
                   integer ids, filters.py adds the null guard.
db.py             Schema + connection helpers + db.tx(). All tables live
                  here, and the indexes live in a *second* string applied
                  after migrate() -- see the note under Files below.
identity.py       What makes two client records the same person: the mobile
                  number AND the name. MIN_DIGITS, the last ten digits
                  (phone_key) and how a name is folded (name_key). Its own
                  module -- it was phones.py until the name became half the
                  rule -- because access.py, both repository backends and
                  seed.py all need the same answers and a second copy would
                  drift. No I/O, imports nothing, so it sits under all of
                  them.
tokens.py         Signed token issue/parse. HMAC-SHA256. No I/O.
access.py         Access rules: verify / check_in / undo / swap_and_check_in,
                  the end-of-session event (session_ended,
                  settle_due_sessions, seconds_to_next_end) -- the only
                  thing in the app that writes an absence -- and the rooms
                  (ensure_studios, restudio_sessions, door_target).
door.py           The smart locks, one per room. configured() and
                  open_door(serial), which never raises -- the door is a
                  step after the check-in, never a gate on it. Which lock
                  is an argument: access.door_target() turns a session or
                  a studio into a serial, because that is a question about
                  the timetable and this module knows only EZVIZ. See the
                  door section below.
cards.py          Member card PNG generation, and cards.issue() --
                  credential + PNG + stamped URL in one step, shared by
                  the profile's Issue/Reissue and the desk renewal.
server.py         FastAPI app, paths, the lifespan handler, cache policy,
                  static mounts, and `_session_end_watcher` -- the task that
                  sleeps until each session's own end and fires the event.
                  Thin — routes
                  live in api/, business rules live in access.py.
api/              One router module per resource, wired into server.py with
                  ordinary static imports (clients.py, plans.py,
                  classes.py, instructors.py, studios.py, sessions.py,
                  access_routes.py, dashboard.py, images.py,
                  appointments.py, products.py).
sheets.py         Readers for the academy's Excel workbooks. Parsing only, no I/O.
frontend/         React admin source (Vite, plain JS + .jsx). See Stack above
                  for the build-once-commit-the-output model.
  src/views/       One file per route: Dashboard, Calendar, Classes,
                   ClassDetail, Instructors, InstructorDetail, Studios,
                   Cards, Sessions, SessionDetail, Clients, ClientDetail,
                   Appointments, Products, ProductDetail (+ the four
                   Archived* lists).
  src/modals/      Every modal, one file each, imported by the view(s) that
                   open it. There is no AddStudents: booking is done from
                   the client's profile, not the session — see below.
  src/components/  Shell (sidebar/topbar/drawer), DataTable, Modal/ConfirmModal,
                   Toast, Avatar, Pill, Empty, ClassPick (the searchable
                   class list both plan pickers choose from).
  src/lib/         format.js (timestamp -> what a receptionist reads, and
                   fmtISODay/fmtISODayTime for a calendar-day column) and
                   planSessions.js (the window a plan's slots are filled
                   from, the ENDS ON cap, and useAutoPick — see the
                   three-weeks-back rule and the start-day rule below).
static/app/       Committed build output of frontend/ — what server.py
                  actually serves at `/`. Regenerate with `npm run build`
                  after any `frontend/src/` change; see Stack above.
static/fonts/     The card's typefaces (DejaVu Serif/Serif-Bold/SansMono)
                  plus their licence. Committed on purpose — cards.py sets
                  the card from these rather than from whatever the machine
                  has installed, so one card looks the same everywhere.
static/logo.png   The academy mark, on the printed card and the kiosk's idle
                  screen. **Transparent background** — keep it that way; see
                  the note in the card section below.
static/style.css  Design tokens and components. Shared by the React admin,
                  reception.html and scanner-test.html — all three load it
                  by the same `/static/style.css` URL, so it is never bundled
                  into `static/app/`.
static/reception.html  Kiosk check-in screen (standalone, own JS, untouched
                  by the React rewrite — see the note below).
.gitattributes    Line endings: LF everywhere, CRLF for .bat, binary
                  left alone. Committed because it beats whatever Git each
                  machine was installed with -- see the line-ending trap
                  below.
START.bat         Windows double-click launcher.
start.sh          Same thing for terminal / Mac / Linux.
                  (Both open the browser with a per-launch ?v= — see the
                  cache note in Stack above.)
Check Setup.bat   Reports what the launcher can see. For diagnosing setup.
BUILD_EXE.bat     Run once on Windows to produce the standalone .exe. Rebuilds
                  the frontend first if Node is present; uses the committed
                  static/app/ build as-is otherwise.
build_mac.sh      Same thing, run once on a Mac, for a macOS binary. Refuses
                  to run on anything that isn't Darwin — see the WSL note
                  below for why that guard exists.
build_linux.sh    Same thing, run once on Linux, for a Linux binary. Same
                  host guard, symmetrically (refuses on anything but Linux).
.github/workflows/
  build-macos.yml Manually-triggered CI (Actions tab -> Run workflow, or
                  `gh workflow run build-macos.yml`) that builds the macOS
                  binary on a real GitHub-hosted Mac, for anyone who needs a
                  ready-to-run Mac build without access to a Mac. Download
                  the result from the finished run's Artifacts, or
                  `gh run download`. Builds **both** architectures --
                  macos-15 (arm64) and macos-15-intel (x86_64) -- because
                  x86_64 needs Rosetta 2 to be *already installed* on
                  Apple Silicon and it is not there by default; see the
                  runner note below before touching either label. It also
                  smoke-tests the binary it built, and carries a second,
                  cheap `canary` job on a monthly cron -- see the
                  deprecation note below.
  dependabot.yml  Opens one grouped pull request when a GitHub Action
                  publishes a new version. github-actions only: Python and
                  npm are deliberately excluded -- see the file.
academy.spec      PyInstaller build definition, shared by all three build
                  scripts above. Hidden imports live here, and so does
                  the step that bakes this folder's .env into the
                  binary -- it refuses to build without one.
run_app.py        Entry point for the packaged build.
scripts/          Run by hand, never imported by the app -- see the rule
                  under this tree.
  seed.py          Wipes academy.db and rebuilds it from sheets/. --force
                   required. Always SQLite, whatever MB_DB_BACKEND says —
                   migrate_to_mongo.py is what moves it to Mongo.
  migrate_to_mongo.py  Copies an existing academy.db into MongoDB,
                   preserving every integer id. --dry-run counts first.
  rename_studios.py  Renames the rooms to match the academy's
                   relabelling, keyed on the lock each one holds so a
                   second run changes nothing. Counts by default;
                   --write applies. See the studios bullet in the data
                   model.
  backfill_checkin_source.py  Fills in bookings.checked_in_by on rows
                   written before that column existed, from the scan log.
                   Counts by default; --write applies. Goes through repo, so
                   it works on whichever backend is configured -- which is
                   why it is a script and not a db.migrate() step. See the
                   bookings bullet in the data model.
  ezviz_signin.py  Signs in to EZVIZ once and leaves the session and the
                   phone bind where the app reads them. --open 1 proves a
                   room's lock afterwards, resolved through
                   access.door_target() so it opens what the kiosk's own
                   button would. Imports config, door and access rather
                   than reimplementing any of them -- see the door section.
  ezviz_unlock_probe.py  Finds which unlock a lock accepts, with somebody
                   watching the door. Every terminal on the account, with
                   and without `type`, on the route the device declares --
                   and it asks after each acceptance whether the bolt
                   actually moved, because a 200 from the cloud is not an
                   open door and nothing else in the app can tell the two
                   apart. A yes writes that lock's own bind file; an
                   acceptance alone writes nothing. **A serial is taken as
                   given and never looked up**, and a room whose database
                   cannot be reached falls back to `.env` -- a door fault
                   and a network fault arrive together, and the academy's
                   rooms are on Atlas, so the first run of this died on
                   `ServerSelectionTimeoutError` with the lock sitting
                   there unopened. `--list` alone prints the account's
                   terminals, which needs no room and no database at all.
                   See the door section.
  class_visitors.py  Reports which clients are on a class's roster only as
                   cross-class visitors. A report and not a migration --
                   see the note under it.
  cleanup.sh       Removes leftovers from earlier versions.
                   (no settings page: the no-show rules it configured are
                   gone)
sheets/           The academy's own workbooks — the seed reads these.
                  Real names and numbers, so not in git. See sheets/README.md.
static/scanner-test.html   Scanner timing diagnostic, for tuning GAP_MS.
images.py         Every picture the app holds — client and instructor
                  photos and the printed cards — stored in the database as
                  base64. Also carries photos/ and cards/ from an older
                  install in on first start. See the image section below.
cards/  photos/   Only on an install older than images.py: the files those
                  pictures used to be, left where they are once they have
                  been read in. Not in git. `cleanup.sh` removes them.
academy.db        The database, pictures included. Not in git. This IS the
                  business record.
.ezviz_token.json  The door's cached EZVIZ session, and .bind beside it: the
                  phone the lock is told the unlock came from. Both grant
                  door access, so both are gitignored and written 0600.
                  Beside academy.db on purpose -- see
                  config.ezviz_token_file().
.env              ENTRY_SECRET, the MB_ settings and the EZVIZ_ ones the
                  door reads. Not in git, ever.
                  There is exactly ONE of these, here, in the source
                  folder -- a build bakes its values into the binary
                  rather than the app growing a second copy beside
                  the exe. See Configuration below.
```

**Nothing in `scripts/` is imported by the app, and nothing in the app
imports it.** That is the whole line: a file at the root is something the
running app loads, a file in `scripts/` is something a person types. Four
things were sitting at the root beside `server.py` and `access.py` looking
exactly like part of the app — one of which wipes the database — so
telling them apart meant reading each one.

The cost, and it is the only one: a script is a directory further from the
modules it imports, so each puts the repo root on `sys.path` as its first
act, above `import config`, and `tests/conftest.py` adds `scripts/` for the
tests that drive them. `scripts/` is deliberately **not** a package — there
is no `__init__.py` and nothing is ever `scripts.seed` — because that would
make it importable, which is the thing this split exists to prevent.

`static/reception.html` and `static/scanner-test.html` are deliberately
untouched by the React rewrite: the kiosk is the one latency-sensitive
surface in the app (USB-HID scanner keystroke timing, camera barcode
scanning, audio beeps), has no tables, no router, no modals, and nothing to
gain from a re-render model. It stays self-contained, inline `<style>`,
inline `<script>`, vanilla — exactly as before. Its two panels that look
like modals (the manual swap, and the desk renewal below) are inline
blocks for that reason, and the renewal's dates are chosen server-side
precisely so the kiosk never needs a session picker.

**`db.init()` is three steps, in this order: tables, `migrate()`, indexes.**
`CREATE TABLE IF NOT EXISTS` is a no-op on a database that already has the
table, so a column added to `db.py` later does not reach an existing database
until `migrate()` ALTERs it in. An index over that column sitting in the same
`executescript` therefore ran *first*, failed with "no such column", and took
the whole script down -- `migrate()` then never ran at all. That is why
`INDEXES` is a separate string: the academy's own database predates
`sessions.ends_at`, and `ix_sess_ends` made the app unable to open it.
`tests/test_sqlite_schema.py` opens a hand-built pre-`ends_at` database to
keep that true.

## Commands

```bash
./start.sh                  # Mac/Linux, or Git Bash on Windows
./start.sh --seed           # wipe and rebuild from the sheets/ workbooks
START.bat                   # Windows: double-click, or run from cmd
BUILD_EXE.bat               # Windows, run once: produces a standalone .exe
./build_mac.sh              # macOS, run once: produces a standalone binary
./build_linux.sh            # Linux, run once: produces a standalone binary
"Create Desktop Shortcut.bat"

gh workflow run build-macos.yml   # or the Actions tab -> Run workflow:
                             #   builds the macOS binary on a real Mac in CI,
                             #   for when there's no Mac to build on locally.
                             #   Fetch the result with `gh run download` or
                             #   from the run's page -> Artifacts.

pip install -r requirements-dev.txt   # pytest + httpx, developer-only
pytest                      # the suite. Throwaway database per test; the
                             #   real academy.db is never touched.

cd frontend && npm install  # once, to work on the React admin at all
npm run dev                 # Vite dev server, proxies /api etc. to a real
                             #   backend on :8000 (run ./start.sh in a second
                             #   terminal) — for frontend iteration only. Open
                             #   the URL Vite prints, e.g. http://localhost:
                             #   5173/static/app/ — NOT bare :5173/ — since
                             #   the app's `base` in vite.config.js is
                             #   /static/app/, matching production's URL
npm run build                # regenerates static/app/ — required before
                              #   committing any change under frontend/src/
```

### The reception laptop has nothing installed

`START.bat` is written for a machine with no Python and a user who cannot be
asked to install any. It tries, in order:

1. a `runtime\` folder bundled beside it
2. a Python already on the machine — **skipping any path containing
   `WindowsApps`**, because that is the Microsoft Store stub that opens the
   Store instead of running
3. `winget install Python.Python.3.12`
4. downloading the **embeddable** Python zip into `runtime\`. No installer, no
   admin rights, nothing written outside the folder; deleting the folder removes
   it. The embeddable build ships with site-packages disabled, so the script
   uncomments `import site` in `python*._pth` or pip installs would be invisible.

Failures print what to do in plain language, never a stack trace, and
`:diagnostics` dumps what was found. `Check Setup.bat` runs the same detection
standalone.

**The batch trap that already bit once.** cmd.exe parses an entire
parenthesised block before executing any of it, so a `)` or `>` inside a
command in that block terminates it early. An earlier version inlined

```bat
python -c "sys.exit(0 if sys.version_info>=(3,10) else 1)"
```

inside an `if` block. The `(3,10)` closed the block and `>=` read as a
redirect, so a machine with Python 3.11 was told Python was missing. Every
command containing parentheses, pipes or redirects now lives in its own
subroutine, and version comparison parses the plain text of `python -V`
instead of running Python code. **Keep it that way.**

**The WSL trap that already bit once, too.** `uname -s` reports `Linux`
inside WSL — both WSL1 and WSL2 — not anything that names Windows. Someone
ran `bash build_mac.sh` inside WSL expecting a macOS build; PyInstaller
cannot cross-compile, so it silently built a genuine Linux binary while
printing macOS-flavoured success text, and the failure only surfaced later,
confusingly, as `zsh: exec format error` on the actual Mac — `chmod +x` and
clearing Gatekeeper are both irrelevant to that, since neither changes a
file's binary format. `build_mac.sh` and `build_linux.sh` now both refuse to
run on the wrong host (`case "$(uname -s)" in Darwin*)`/`Linux*)`), failing
fast with an explanation instead of producing a wrong-platform binary that
"succeeds" until someone actually tries to run it. **Keep those guards.**

**The line-ending trap, which bit repeatedly until `.gitattributes` existed.**
Git for Windows installs with `core.autocrlf=true`, so a clone made on Windows
rewrites every text file to CRLF on checkout. This project is then worked on
*from WSL, against that same checkout on a Windows drive* — and bash cannot run
a CRLF script at all:

```
start.sh: line 8: $'\r': command not found
: invalid option name: pipefail
```

There is no version of a `.sh` file that works both ways, and **no guard can be
written inside one either**: a CRLF script dies at its first `if` with exit 2,
because `then\r` is not `then`. Whatever the guard said would never run. The
only fix is for CRLF never to reach a shell script.

`.gitattributes` does that, and it is the right place because it beats
`core.autocrlf` and `core.eol` and it is committed — so it holds on every clone
on every machine with nobody configuring anything. `* text=auto eol=lf` for
everything, `*.bat`/`*.cmd` back to `eol=crlf` (cmd.exe mis-handles LF-only
files around labels and `goto`, and `START.bat` is built out of subroutines it
jumps between — see the batch trap above), and the shipped assets marked
`binary` so no conversion can ever touch `static/logo.png`'s alpha or the card's
typefaces.

**It only acts at checkout, so a checkout that is already CRLF needs one
command.** `git add --renormalize .` does *not* do it — git's clean filter
strips the CR on read, decides the file is unchanged, and rewrites nothing,
which looks like it worked. What works is re-checking-out every tracked file:

```bash
git rm --cached -rq . && git reset --hard
```

That discards uncommitted changes to tracked files, so commit first. It cannot
touch `academy.db`, `.env`, `photos/` or `cards/` — none of them are tracked.

Detection also scans the standard install folders and the registry, because
installing Python with "Add to PATH" unticked is common and makes `where`
useless.

**Dependencies go into a per-platform environment beside the script**, never
into the machine's own Python.

| platform | folder |
|---|---|
| Windows (`START.bat`, Git Bash) | `.venv-windows` |
| Linux | `.venv-linux` |
| macOS | `.venv-macos` |

A single shared `.venv` does **not** work: it holds compiled, platform-specific
binaries, so running the Linux script clobbers the Windows one and vice versa —
which is exactly what happened when the folder is on a USB stick, a synced
drive, or a dual-boot machine. Everything else in the folder (`academy.db`,
`.env`, `cards/`, `photos/`) is plain data and stays shared, which is the point.

`start.sh` also handles Git Bash on Windows, where `venv` builds `Scripts/`
rather than `bin/` — `venv_python()` checks both. Installing system-wide often needs admin rights on a
locked-down reception laptop, and a local folder means uninstalling is just
deleting the folder. The base interpreter is used for exactly one thing —
`python -m venv .venv` — and every command after that runs `%VPY%`
(`.venv\Scripts\python.exe`). `start.sh` does the same on Mac and Linux.

Two cases the script handles:

- **A stale `.venv`.** A folder left behind by an uninstalled or upgraded
  Python still exists but cannot run, so `:check_venv` executes it rather than
  trusting `if exist`, and rebuilds if it fails.
- **The embeddable fallback Python has no `venv` module.** It is already
  private to the folder, so packages install into it directly and the venv step
  is skipped. That is what the `EMBEDDED` flag is for.

`BUILD_EXE.bat` is the stronger option: run once on any Windows machine with
Python and it produces a single `MB Ballet Academy.exe` needing nothing at all.
`build_mac.sh`/`build_linux.sh` are the same idea for those platforms — same
`academy.spec`, same four-step flow (build tool, frontend refresh, package,
done). They differ from `BUILD_EXE.bat` only in shell (bash, not batch),
Python-discovery idiom, and the OS-specific caveat printed at the end (see
below) — nothing about the packaging step itself changes per OS.
**PyInstaller cannot cross-compile — a build has to run on the OS it targets.**
A Windows `.exe` needs a Windows machine, a macOS binary needs a Mac, a Linux
one needs Linux; there is no way to pick a target from one script on one
machine. The Linux binary is also tied to the glibc version of the machine
that built it (newer glibc, not older, runs it), and an unsigned macOS binary
copied to a different Mac needs one right-click-Open the first time to clear
Gatekeeper — both scripts print these caveats at the end of a successful build.
`build_mac.sh` and `build_linux.sh` also refuse outright to run on the wrong
host OS (see the WSL trap above) rather than silently producing a
wrong-platform binary — `BUILD_EXE.bat` gets no equivalent guard, since a
`.bat` file only runs under `cmd.exe`/PowerShell in practice, unlike a bash
script that WSL, Git Bash, a Linux box and a Mac terminal can all run
without complaint.

**`BUILD_EXE.bat` claims `dist\MB Ballet Academy.exe` before it packages,
and that guard is Windows-only for a reason.** PyInstaller's last step
deletes and rewrites the exe, and Windows refuses to delete a file a running
process was started from — so a rebuild started while the exe from the last
build is still open spent a minute packaging and then died on

```
PermissionError: [WinError 5] Access is denied: 'D:\MB Ballet\dist\MB Ballet Academy.exe'
```

a raw traceback naming a cause nobody can act on, after the whole build. It
is also the commonest failure there is, since testing the exe is the step
straight before rebuilding it. `:free_dist` now deletes the file up front
(PyInstaller is going to a step later anyway) and, if it survives, says to
close the console window titled MB Ballet Academy — there is no way to ask
Windows whether a file is locked that is not itself an attempted open.
`build_mac.sh` and `build_linux.sh` need none of this: unlinking a running
binary is ordinary on both.

**`Hidden import "tzdata" not found!` on a Windows build is expected and
harmless.** It names the door's library, and Windows has no system timezone
database, so it reads like exactly the kind of silent packaging gap that has
bitten this project before — it was checked rather than assumed. `zoneinfo`
itself is stdlib and imports with no tz data at all; the one function that
constructs a `ZoneInfo` catches `ZoneInfoNotFoundError` and falls back to
the machine's own offset, and it is reached only from `pyezvizapi`'s camera
code, which nothing in `door.py` touches. Do not add `tzdata` to
`requirements.txt` to silence it.

**Building needs Python 3.12; running the app still needs only 3.10.** That
gap is deliberate and it is the door's. All three build scripts
(`BUILD_EXE.bat`, `build_mac.sh`, `build_linux.sh`) refuse below 3.12 and
say why, because each one produces the binary reception runs and
`pyezvizapi` is skipped by pip below that without a word -- a build that
succeeds and a door that never opens, indistinguishable afterwards from a
binary built where no lock was configured. `start.sh` and `START.bat` keep
the 3.10 floor: an academy on 3.11 should go on working, with a warning and
no door, rather than being refused the whole app over one feature.

**Each build still probes for the library afterwards** and prints the
answer in its closing notes. With the floor above that is belt to braces --
it catches the download failing, a stale wheel, or a hand-edited
`requirements.txt` -- and it stays a report rather than a refusal, because
a door-less build is a legitimate thing to want and `.env` decides whether
there is a lock at all.

`start.sh` and `START.bat` report the same thing on the reception laptop,
and only when a serial is configured -- one amber line, never blocking the
launch, the same rule `pymongo` follows there. A receptionist finding the
**Open door** button missing has no way to tell "no lock configured" from
"the lock software is not installed", and this is the only place that
distinction is visible.

**Both ask `door.configured()` rather than matching `.env` themselves**, and
the grep they used to do is what that rule exists to prevent. `.env` holding
`EZVIZ_LOCK_SERIAL=...` is one way a lock is set up; a serial exported in the
environment, or written `KEY = value`, is another, and `config.load_env()`
reads both where `findstr /r "^EZVIZ_LOCK_SERIAL=..*"` reads one. So the
launchers printed no door line at all on a machine whose kiosk was showing
the button -- two switches for one fact, disagreeing exactly as predicted.
The library is asked the same way: by importing it in the interpreter that is
about to run the app.

**And a missing library is now installed rather than only reported**, once,
never blocking -- the same shape `pymongo` has. Which exposed the real bug
one level down, below.

**The launchers' "packages installed" check could not see
`requirements.txt` change, and that is what kept the door shut.** The probe
is a fixed list of imports (`fastapi, uvicorn, qrcode, PIL, multipart`), so a
package *added* to `requirements.txt` later never reached a virtual
environment built before it: the list still imported, the install was
skipped, and the launcher printed a tick. `pyezvizapi` was that package. Then
`pip install pyezvizapi` typed by hand went to whichever `pip` was first on
PATH -- which on the machine this happened on was the **base interpreter's**
site-packages, not `.venv-linux`'s -- so `pip show pyezvizapi` reported
version 1.0.5.0 installed while the kiosk answered `No module named
'pyezvizapi'` on every press. Both statements were true about different
interpreters.

The fix is a stamp: the SHA-256 of `requirements.txt`, written beside the
interpreter (`sys.prefix`, so it lands inside the venv, or inside the
embeddable Python that installs into itself) after a successful install.
A changed file reinstalls, an unchanged one costs a hash. **Adding every
package to the import probe would not do** -- that is what makes a reception
laptop reinstall on a start where nothing changed, and retry for ever when
offline, which is why `pymongo` is deliberately outside it.

Two failures, two answers, because they are not the same emergency: the
app cannot import what it needs (first run) **dies**; `requirements.txt`
moved on a machine that otherwise works **warns and starts anyway**, since a
laptop one package behind beats one that will not open because the wifi is
down.

**`GET /api/access/door` answers `library` for the same reason**: a missing
library and an unset serial read identically on the kiosk, and `pip show` is
not the question -- the answer that matters is the one the interpreter
running the app gives.

**No Mac to build on?** `.github/workflows/build-macos.yml` builds the macOS
binary on a real GitHub-hosted Mac instead — trigger it from the Actions tab
or `gh workflow run build-macos.yml` (both reachable from Windows/WSL), then
download the finished binary from the run's Artifacts or `gh run download`.
It is manually triggered only (`workflow_dispatch`), never on push, because
macOS runner minutes are billed at a 10x multiplier against the GitHub free
tier and this is an occasional "cut a release" action, not a per-commit one.

**It builds both architectures, and that is the fix for a real failure.** The
academy's Mac met an x86_64 binary and said:

```
zsh: bad CPU type in executable: /Users/…/MB Ballet Academy
```

That error names no cause anyone can act on, **and `error.log` cannot explain
it** — the process never starts, so `run_app.py` never runs. Worse, it has two
opposite causes: an arm64 binary on an Intel Mac (impossible, full stop), or an
x86_64 binary on Apple Silicon **without Rosetta 2** — which is not installed
by default, and is *not* offered when the binary is launched from Terminal the
way Finder launches a Unix executable. The written-down reasoning here used to
be "x86_64 runs everywhere via Rosetta 2", and that is the sentence this
disproved: it runs everywhere Rosetta 2 is *already there*.

So the matrix builds `macos-15` (arm64) and `macos-15-intel` (x86_64) and
names each artifact after its architecture. Download the one matching the
Mac's own `uname -m` and it runs natively, with no Rosetta and nothing to work
out. `fail-fast: false`, so a broken Intel build still hands over a working
Apple Silicon one. A `universal2` build would sidestep the question but needs
every wheel to be universal2, and pydantic-core and pymongo ship
per-architecture ones.

**Two guards, because this label has been wrong twice.** It was `macos-13`,
retired by GitHub in December 2025, and then `macos-14`, which is arm64 — that
bump silently inverted a comment still claiming Intel, and the wrong binary
only surfaced on the reception Mac. `academy.spec` sets `target_arch=None`, so
the runner label *is* the choice of target and GitHub may redefine it at any
time. Each job therefore checks `uname -m` against what the matrix asked for
before building, and `lipo -archs` on the finished binary after — the first
would have caught the macos-14 bug on the run that introduced it. x86_64 is
the row with a deadline: **GitHub drops it in August 2027**, which then just
removes a row.

**Every action is pinned to a major that runs on Node 24, and that is a
deadline rather than a preference.** GitHub removed Node 20 from the runner
images on **23 September 2026**. From 16 June 2026 runners had already been
forcing node20 actions onto Node 24 and printing a deprecation warning,
which was the only notice this workflow ever got; after that date an action
still declaring `runs.using: node20` does not warn, it fails to start.

**The majors do not line up, and assuming they do is the trap.**
`actions/upload-artifact@v5` is **still node20** -- it predates the move --
so bumping each action to "the next one" fixes two thirds of the problem and
looks finished. The pins are `checkout@v7`, `setup-python@v7`,
`upload-artifact@v7`; check `runs.using` in an action's own `action.yml`
before trusting any version number.

**Dependabot has already moved one of them, which is the mechanism working.**
`checkout` went v6 -> v7; it is still node24, so the deadline is unaffected,
and v7's one behavioural change -- refusing to check a fork's PR out under
`pull_request_target` and `workflow_run` -- reaches a workflow that has
neither trigger and passes the action no inputs. **Two things to do on the
next one of these**, in this order: read `runs.using` in the new version's
own `action.yml`, since a newer major is not automatically a node24 one (see
upload-artifact v5); and move the version table in the workflow's own header
comment with it. Dependabot edits the `uses:` line and nothing else, and a
comment left behind saying something different is exactly how the macos-14
bug reached the reception Mac. Two things were checked before pinning
them: no input this workflow passes was removed (setup-python v7 dropped
`pip-install`, unused here), and upload-artifact v6+ needs Actions Runner
>= 2.327.1, which the hosted images have and a self-hosted one might not.
Note also that `upload-artifact@v7`'s new `archive: false` is **not** a
replacement for the tar step below -- a file mode can only travel inside an
archive that carries one.

**Two mechanisms now notice the next one of these, because three have
already been missed.** `macos-13` retired, `macos-14` silently meaning
arm64, and this Node removal all surfaced on the reception Mac rather than
in CI, and they share one cause: this workflow is `workflow_dispatch`-only,
correctly, so nothing exercises it between releases and the breakage always
lands on the day somebody urgently needs a binary.

- **`.github/dependabot.yml`** opens one grouped PR when an action
  publishes a new version -- months of warning for the Node 24 majors. It
  costs no Actions minutes, running on GitHub's own infrastructure.
- **The `canary` job** runs monthly (`0 7 1 * *`, UTC) and does only the
  fragile half: check out, prove the runner label still means the
  architecture the matrix claims, set Python up and confirm it is 3.12,
  upload something. No PyInstaller and no smoke test, so about a minute of
  wall clock -- roughly 20-40 billed minutes a month across two
  architectures at the 10x multiplier, one to two percent of the free-tier
  quota. `"0 7 1 */3 *"` makes it quarterly, at the price of a blind window
  three times as wide.

  It runs on the **real macOS labels** rather than a 1x ubuntu runner
  deliberately: a canary not using the same labels cannot catch a retired
  or redefined one, which is the failure that has actually happened twice.
  `build` carries `if: github.event_name != 'schedule'` so a cron can never
  trigger the expensive build -- which would also arrive with no `backend`
  input, since a scheduled event carries none. The canary's runner list is
  a second copy of `build`'s matrix, the same deliberate double as the
  `.env` parser: **keep the two in step.** If they drift the canary fails
  with "no runner matching the labels", which points at the drift rather
  than hiding it.

  GitHub disables scheduled workflows in a repository that has seen no
  activity for around 60 days, mailing the owner. This repository is quiet
  between terms, so if the canary goes silent that is the first thing to
  check -- it is re-enabled from the Actions tab.

**The artifact is a `.tar.gz`, not the bare binary, and that is not
packaging taste.** `upload-artifact` builds the zip itself and its own docs
say file permissions are not maintained — everything arrives `644`. A 644
binary is not a broken download, it just refuses to run:

```
zsh: permission denied: ./MB Ballet Academy
```

which is a second unexplained error waiting behind the first. The workaround
the action recommends is to tar before uploading, and tar carries the mode, so
the file comes out already executable and there is no `chmod` to remember —
the kind of step that gets skipped exactly when it matters. macOS unarchives a
`.tar.gz` on a double-click, so it costs no Terminal either.

**Each job writes what it built to the run summary**, which is where whoever
downloads it actually looks: which architecture and how to check theirs, the
unpack-and-run lines, the Gatekeeper right-click, the Rosetta install on the
x86_64 job only, and the reminder that a CPU-type error leaves no `error.log`.
Every line of it is an error someone has already hit with nothing to go on.

`build_mac.sh` prints the same notes for a local build: which architecture it
produced, which Macs that runs on, the Rosetta command if it is x86_64, and —
correcting a promise it used to make — that a CPU-type error leaves no
`error.log` to read, because nothing ever started.

**It smoke-tests what it built**, because the failure this packaging step
actually produces is a missing hidden import — uvicorn and starlette load
modules by string name, static analysis cannot see them, and the symptom is a
window that "opens and shuts" with nothing to go on. The step starts the
binary, reads the port out of its own banner rather than assuming 8000 (a
taken port makes `run_app.py` move, and a hardcoded one would either miss the
binary or pass by talking to whatever else was listening), then asks for
`/reception`, `/` and `/api/dashboard` — the kiosk, the committed React build
and the database. It also fails the build when `static/app/index.html` is
missing, since there is no npm step here and a checkout without it packages a
binary that serves nothing at `/`. On failure both `run.log` and `error.log`
are uploaded as an artifact.

**The backend is a choice made when you press Run workflow**, and this is the
one thing about CI builds that has to be understood rather than remembered:
**the checkout has no `.env`.** It is gitignored and always will be — it holds
`ENTRY_SECRET` and an Atlas password — so "make the build use my `.env`" is
not a thing that can happen. CI has never seen that file. `academy.spec` bakes
whatever `.env` is in the tree at build time, and the workflow's own step is
what puts one there, from repository secrets.

**The door is the same trap one step along, and CI needs one more secret for
it.** A packaged build reads the baked values and never a file, so
`EZVIZ_LOCK_SERIAL` has to be among them or the binary has no door -- and
silently, because `door.configured()` answering "no" is a legitimate state
that the kiosk expresses by showing nothing at all. It is read as
`secrets.EZVIZ_LOCK_SERIAL || vars.EZVIZ_LOCK_SERIAL` -- **either tab
works**, with `EZVIZ_REGION` and `EZVIZ_TERMINAL` optionally beside it, and
reading only one of the two would silently build a door-less binary because
the value was entered on the other. Neither is wrong for these three: a
serial and a region are device settings, not credentials. `ENTRY_SECRET`
and the Mongo URI stay secrets-only, because those are. The run summary
says which way the binary came out, and a **"Check the door made it
in"** step fails the build when a serial was given but the library is
missing. Two things made that check necessary rather than paranoid:
`pyezvizapi` is skipped by pip on any Python below 3.12 (the marker in
`requirements.txt`), and a missing hidden import is only a PyInstaller
*warning*. Neither fails a build, the smoke test does not touch the lock,
and a door-less binary is indistinguishable afterwards from a correctly
built one that was never given a serial. **The workflow therefore pins
Python 3.12, and the canary asserts the same version** -- a canary on a
different Python cannot catch the thing it exists for.

**`EZVIZ_PASSWORD` is deliberately never given to CI, and `academy.spec`
refuses to bake it even from a local `.env`.** That is one of the two
exceptions to "the spec bakes the whole file" and it earns it: it is half of
the account that opens the academy's front door, the app does not need it
(the cached session beside the binary is the warm path, and an interactive
first sign-in with its SMS code cannot happen in a server anyway), and
anyone who can get hold of a binary can read what is compiled into it. The
build prints which keys it dropped. A serial is a device id and stays; a
password that opens a door does not. The session file is not baked either --
it is copied in beside the binary by hand, which is what the run summary and
the local build scripts now say.

**`EZVIZ_EMAIL` *is* baked, and that is a correction to the rule above.** It
was dropped beside the password on the reasoning that the pair is the
account — but `door.py`'s `_unlock()` sends the address as `userName` on
every unlock, exactly as the standalone script it was ported from does. A
packaged build was therefore sending an empty one: the single field in that
payload where the binary reception runs differed from the script the
protocol was worked out against, in a protocol nothing on this side can
prove ignores it. An address is a login name, not a credential — it opens
nothing alone, and `_client()` requires **both** halves before it will even
attempt a sign-in, so baking one cannot turn a downloaded binary into
something that can log in by itself. `tests/test_door.py` holds that last
part, and `tests/test_bake_env.py` holds both sides of the split.

CI reads it from `secrets.EZVIZ_EMAIL` only, unlike the serial, the region
and the terminal, which take either tab: those are device settings, and this
is account identity that belongs on the same tab as the password it is half
of. A door build without it is not refused — the step says so in the log and
bakes the rest, since an empty `userName` may well be ignored by the lock;
it is the first thing to try if an unlock ever comes back refused with a
code.

**`MB_TEST_MONGO_URI` is the other one, and it is the same trade with
nothing on the other side of it.** It legitimately sits in `.env` — the test
suite reads that file the way the app does, which is why a URI left there
opts every `pytest` run into the Mongo half — but no running code ever looks
at it, and it carries an Atlas password. A setting the app never reads cannot
even be the reason a build behaves differently, so baking it only put a live
database credential inside a file that gets handed around. `tests/test_bake_env.py`
holds both exclusions, that the serial and `ENTRY_SECRET` do still travel,
and that the spec's duplicated `.env` parser still agrees with
`config.load_env()` — which is the "keep the two in step" instruction below,
asserted instead of remembered.

That is how a build came out talking to SQLite while the developer's `.env`
said `mongo`. Nothing was broken: the settings were never given to CI, and
`backend()` fell back to its default in silence. Two things stop it
recurring. The `workflow_dispatch` input `backend` (`sqlite` | `mongo`,
default `sqlite`) is printed in the log and named in the run summary, so a run
always states which database its binary is for. And choosing `mongo` without
the `MB_MONGO_URI` secret **fails the build there**, rather than shipping a
binary that raises on the reception Mac — which it would, since
`MB_DB_BACKEND=mongo` with no URI is a deliberate refusal, not a fallback.

The backend is an input rather than a fourth secret because it is not one: it
is a decision, and one visible switch beats two sources of truth that can
disagree. `MB_MONGO_URI` and `MB_MONGO_DB` stay secrets, because the URI
carries the password.

**A `mongo` build has the Atlas credentials inside it**, which follows from
baking `.env` at all and is worth saying out loud where someone downloads one:
anyone who can fetch the artifact can read them. The run summary says so. Keep
the repository private, and scope the Atlas user and IP access list to what
reception actually needs.

`config.describe()` is the line on the startup banner that names the backend,
and it prints the host with any credentials stripped. It used to split on `@`
alone, so a URI with **no** credentials in it — the direct multi-host form
`.env.example` documents for networks that filter SRV lookups — kept the whole
string and the next split returned the *scheme*, printing `at mongodb:`.
`config.mongo_hosts()` does it properly now: drop the scheme, drop
`user:pass@` from the right (a password may itself contain `@`), then take the
host list.

The entry point is `run_app.py`, not `server.py`. A double-clicked exe closes
its console the moment the process dies, so an unhandled exception is invisible
— the window "opens and shuts" with nothing to go on. `run_app.py` therefore:

- writes any traceback to `error.log` beside the exe and holds the window open
- forces line-buffered stdout, or the banner and the first-run admin password
  would only appear after the program exits
- checks the port **before** uvicorn touches it. "Address already in use" is the
  most common cause of an instant exit and is usually not an error at all: if
  the thing on the port answers as ours, it just reopens the browser; if it is
  something else, it moves to the next free port
- calls `multiprocessing.freeze_support()`, since onefile builds re-exec

Hidden imports live in `academy.spec`, not on the command line — uvicorn and
starlette load modules by string name that static analysis cannot find, and a
missing one produces exactly the silent-crash symptom above.

**Bug worth remembering:** `app.mount("/photos", StaticFiles(directory="photos"))`
executed at *import* time and raised if the folder was absent. Creating the
folders in the startup event was too late, so a fresh install died during
import; `server.py` made them at module level, before the mounts. Both mounts
are gone now that pictures are rows, so the folders are gone with them — but
**any new mount needs the same treatment**, which is why this is still here.

`server.py` is freeze-safe for this: when `sys.frozen` is set, static assets are
read from `sys._MEIPASS` (wiped on exit) while the working directory is the
folder containing the exe, so `academy.db` persists. Getting this backwards
silently destroys the database on every close. That used to be three things to
keep beside the binary and is now one.

**`.env` is deliberately not in that list.** The server used to provision its
own `ENTRY_SECRET` into a `.env` beside the exe when it found none, since a
double-clicked exe has no shell wrapper to export one. That quietly minted a
*second* signing key: `app_dir()` is the folder holding the executable, so a
packaged build never saw the project's `.env` at all, invented one, and every
card printed from the source tree stopped verifying against a build that
looked like it had worked perfectly.

So the values travel inside the binary instead. `academy.spec` reads the
project's own `.env` at build time, writes it into a generated `_baked_env`
module compiled into the bundle, and **refuses to build** when that file is
missing or its `ENTRY_SECRET` is empty — see Configuration below.

Manual, when working on the code:

```bash
set -a; source .env; set +a   # Windows: $env:ENTRY_SECRET="..."
python scripts/seed.py --force      # rebuild from sheets/ — WIPES the database
python scripts/seed.py --force --dry-run   # parse and report, write nothing
python server.py
```

`START.bat` opens the browser at `/reception`, not the dashboard — that is the
screen the laptop exists for, and the sidebar links back.

## Data model

```
studios ──< classes >── instructors
   │          │              │
   └──< sessions >───────────┘
            │
            └──< bookings >── clients ──< subscriptions
                                  └──< credentials (one per class)
instructors ──< instructor_hours
```

**A booking is one paid slot.** Buying a 12-session plan creates 12 bookings
immediately, each pointing at a specific session. This is the centre of the
system and everything else follows from it:

- **studios** are the rooms. The academy has two, Studio 1 and Studio 2,
  and which room a class is in is what lets two classes be taught at the
  same hour — see `access.slot_conflict()`, scoped to a studio for exactly
  that reason. `access.ensure_studios()` creates them on a database that
  has none and puts every unplaced class and session in the first, which
  is both a fresh install and the academy's own database before this
  existed; it runs on every start and is idempotent, the same shape and
  for the same reason as `ensure_stock_rows()`.

  **`lock_serial` is the EZVIZ serial of the lock on that room's door**,
  and an ordinary column rather than something in `.env`: there is one per
  room now, a serial identifies a device and opens nothing on its own (see
  the door section), and the academy types it in on the Studios screen
  rather than editing a file.

  **A serial is its first word, and that is not tidiness.**
  `config._serial()` takes one token; `config.looks_like_a_serial()` is the
  shape (6–32 of letters, digits and dashes). The academy's `.env` was
  written `EZVIZ_LOCK_SERIAL_2=BK5433491   # Studio 2 -- the new lock`, and
  this parser keeps an inline `# comment` as part of the value *on purpose*
  (a password or a Mongo URI may contain a `#` — see `_unquote()`). So the
  serial became `BK5433491   # STUDIO 2 -- THE NEW LOCK`, was written onto
  the room by `ensure_studios()`, and went to the cloud inside a URL, where
  `#` begins a fragment — the unlock went somewhere that is not a lock and
  came back as the catch-all "Could not reach EZVIZ", naming the internet
  for a typo in a comment. A serial is a device id and never contains a
  space, so one token is the whole of it; the fix is deliberately narrow
  and leaves every other key reading exactly as written.

  **The Studios screen refuses such a value rather than cleaning it**, and
  the asymmetry is the point: in `.env` a trailing comment is a known
  artefact of the file's own syntax, so dropping it is unambiguous, while
  somebody typing into a field labelled DOOR LOCK SERIAL has usually pasted
  the whole of something — silently keeping its first word would store a
  serial nobody chose and open nothing. **And `_wire_locks()` treats a
  stored value that is not a serial as blank**, which is the repair for the
  rows already written that way: it cannot reach a serial somebody typed,
  because that one is a serial.

  **`.env` seeds it, one key per room: `EZVIZ_LOCK_SERIAL` is the first
  room in `DEFAULT_STUDIOS` and `EZVIZ_LOCK_SERIAL_2` the second.** Since
  the relabelling below that means the first key is **Studio 2's** — the
  original lock, on the room that was called Studio 1 — and reading the
  `_2` as "Studio 2" hands each room the other's door.
  `access._wire_locks()` copies them onto the matching room **by name**,
  on every start, and that is a
  seed rather than a second home for the setting: it fills a room whose
  lock is blank and never overwrites one that has a serial, so the Studios
  screen always wins. A key that kept reasserting itself would be the
  two-switches-for-one-fact problem the door section warns about, and would
  silently undo a correction made on the screen.

  It runs on **every** start rather than only at creation, which is the
  case it exists for: an academy that has already started the new version
  has two rooms with the second blank, and adding `EZVIZ_LOCK_SERIAL_2`
  then has to work on the next restart — otherwise "add it to `.env`" means
  nothing to the person doing it. A renamed room opts out, at which point
  its lock is the screen's business, which is the right answer anyway. A
  third room is typed in on the screen; there are two keys because there
  are two rooms, and every later change goes to the screen regardless.

  The academy's existing door is in `.env` and nowhere else, which is why
  this exists at all: without it the first start after the upgrade would
  leave every room blank and the door would stop working. The serials are
  baked into a packaged build like every other setting (a serial is a
  device id, not a credential — see the CI note in Files), so a binary
  carries both rooms' locks.

  **The academy relabelled its rooms, and nothing physical moved.** The
  room with the original lock is called **Studio 2** now, and the room
  bought with the second lock is **Studio 1**. The locks stayed on their
  own doors, every class stayed in the room it is taught in, and the room
  everything defaults into is the same room it always was — it just has a
  different number on it. So the change is two renamed rows and nothing
  else: `scripts/rename_studios.py` for a database that predates it, and
  `access.DEFAULT_STUDIOS` ordered `("Studio 2", "Studio 1")` so a fresh
  install lands the same way with **no change to `.env`** (the first key
  still seeds the first room created, which still holds the original
  lock). Reordering that tuple to read "naturally" would silently move the
  default into the other room and swap both locks. Both screens that list
  rooms sort by name, so the order is never what anybody sees.

  **Studio 2 is the default for everything**, through
  `access.default_studio()`: the first *active* room — which is the lower
  id, which since the relabelling carries the higher number. Four writes ask it —
  creating a class, creating a session, repeating a term, and
  `ensure_studios()` placing the rows of a database written before studios
  existed — and they ask one function rather than each taking "the first
  one", which would agree right up until somebody archived it. A class
  created with no room gets Studio 1; a session gets its class's room, and
  Studio 1 if the class somehow has none. **Nothing that can carry a room
  is written without one**, because a row in no room is the one state
  `slot_conflict()` cannot reason about.

  A `PUT` that leaves the field out does not clear it either, for the same
  reason: it used to write NULL straight through, so a save from any caller
  that omitted the room quietly un-placed the class and its next session
  with it.

  **It keeps the class's own room, and defaulting it instead was a real bug
  the relabelling exposed.** The fix for the NULL above resolved an omitted
  room through `_room()` to `default_studio()` — which is not "do not clear
  it", it is "move this class to the default room", and because the room
  cascades, every upcoming session went with it. That was invisible for as
  long as the default happened to be the room the class was already in,
  which it was for every class until the default moved. `_room()` now takes
  a `keep`, which an edit passes and a create has nothing to pass;
  `tests/test_studios.py` puts the class in the room that is *not* the
  default so the two can never coincide and hide it again.

  **A room is archived, not deleted, while anything names it**, and the
  last active one cannot be archived at all: every class and session needs
  a room and the forms have nothing to offer without one, so an academy
  with no active studio is a state no screen could get itself out of.
  Archiving one that classes still name is allowed and says how many — the
  rows keep pointing at it, the timetable is unchanged and the room still
  holds its slots; it simply stops being offered when scheduling.
- **classes** are the offering, at the granularity the roster sheets use:
  "Ballet Level 8", "Ballet Grade 6", "Evening Flexibility". One block of a
  roster sheet is one class. They carry a duration, a colour and a level.
  Splitting them this finely is what makes one card per class mean something
  — a Grade 6 card must not check someone into the Level 8 class two hours
  earlier.
- **sessions** are dated occurrences. Each carries its own `instructor_id`,
  because who teaches a given date changes often enough that a per-session
  field, not a class-level constant, is what has to be the source of truth.
  No capacity field. `ends_at` is **stored, not derived** —
  `starts_at + duration_hours*3600` wrapped the column in an expression, so
  neither `slot_conflict()` nor `next_session_end()` could use an index, and
  the first runs on every create, edit, repeat and un-cancel while the
  second is the alarm the end-of-session event is set by. `access.ends_at_of()` is its only
  writer; `create_session`, `edit_session`, `repeat_sessions` and `seed.py`
  are the four paths that must set it, and `db.migrate()` fills any row
  where it is NULL (targeted at the wrong rows rather than run once behind a
  marker, so it repairs a future mistake as well as migrating an old
  database). A NULL there is invisible to both callers — a wrong answer with
  nothing on screen to suggest it.
- **classes.instructor_id** is a *default*, not a substitute for the field
  above: what a new session for that class falls back to when none is named,
  and what every one of that class's upcoming (`status='scheduled'`,
  not yet started) sessions is overwritten to whenever it's set or changed —
  deliberately including a session someone had set to a different, specific
  instructor. `api/classes.py`'s `update_class` is the one place that
  cascade happens; `create_session`/`repeat_sessions` are the two places the
  fallback is read. Past and cancelled sessions are never touched by either.
- **classes.studio_id is a default that cascades**, exactly like
  `instructor_id` above and deliberately unlike `duration_hours` below:
  a new session falls back to it, and every upcoming session is moved
  there when it changes. `access.restudio_sessions()` is that cascade.

  **The difference from the length is what the number means.** A session's
  length decides when it closes and when its no-shows are written off, so
  moving it from a screen that is not about any one session changes
  attendance behind reception's back — which is why that cascade was taken
  out. A room does none of that: it changes where a class is taught, which
  is a fact reception can see on the timetable, and "I have moved this
  class to Studio 2" is the ordinary thing somebody means by editing the
  class.

  **A session that cannot move is named rather than forced**, the same
  treatment repeating a term gives a taken evening. The target room may
  already be busy at that hour — two classes legitimately run at once in
  *different* rooms, so moving one into the other's room is exactly how a
  clash appears — and laying them over each other would hand back the
  double booking `slot_conflict()` exists to prevent. The session stays
  where it is and the save says so. Sessions accepted in one pass are
  tested against each other too, so a class with two overlapping sessions
  in different rooms cannot have both moved into one.
- **sessions.studio_id is the room a dated session is actually in**, and
  the thing `slot_conflict()` compares. It is inherited from the class
  when the session is created and overwritten by the cascade above, but
  editable on the session itself: a makeup class moved to the other room
  is one row, not a change to the class.
- **classes.duration_hours does not cascade, and that is the correction.**
  It is the length a session of this class *usually* runs — the value the
  session form offers and the figure on the class page — and nothing on the
  server reads it once a session exists. `POST /api/sessions` and
  `/api/sessions/repeat` both **require** `duration_hours`; there is no
  fallback to the class, so a session's length is always a number somebody
  chose on the screen that created it.

  **Both directions of coupling have now been tried and both were wrong.**
  The length used to be copied from the class at creation and never touched
  again, so a class corrected from 1 hour to 1.5 left every session already
  on the timetable an hour long while the class page said 1.5 — reported
  three times. The fix was `access.relength_sessions()`, a cascade that
  rewrote `duration_hours` and `ends_at` on every upcoming session whenever
  the class was saved. That made it worse in a quieter way: the one number
  deciding when a class closes and its no-shows are written off could move
  behind a dozen already-scheduled sessions' backs, from a screen that is
  not about any of them; and a session that could not be lengthened without
  running into the next one was *skipped* and reported in `length_clashes`,
  so the timetable ended up holding both answers anyway.

  There is no third rule to reach for. A dated session's length is a fact
  about that date — a makeup class runs two hours, the term's usual slot runs
  one — and the class's is a default for a form. Both cascade and copy-once
  are attempts to make one number serve two questions.

  **The instructor still cascades**, and the asymmetry is the point: who
  teaches a date is a fact about the class's staffing, so `update_class`
  overwrites it on every upcoming session (see the bullet above). How long a
  dated session runs is not.

- **clients** are identified by their **mobile number and their name
  together**, not by either alone -- see the rule below, and `identity.py`. They carry `age` as **REAL, not INTEGER** — the roster sheets hold
  "4.8" and "12.5" for the youngest children, and rounding a four-year-old up
  to five loses the distinction the class placement is made on. The whole
  path is float: `sheets.py` parses it with `number()` (deliberately without
  the `int()` that `months` and `sessions` get), `ClientIn.age` is
  `Optional[float]`, and the form's age input carries `step="any"`. Both of
  those last two matter — an `int` field *rejects* 3.5 outright rather than
  rounding it, and without `step` the browser refuses it before it is sent.
- **bookings** replaced `enrolments`, `attendance` and `session_roster` at once.
  Status is `booked` → `present` | `absent`. There is no third state: a slot is
  either used or it is not, and **both present and absent consume it**, because
  the place was reserved either way.

  **`checked_in_by` says which screen wrote `checked_in_at`, and that one
  column meaning two things is the whole of "the CHECKED IN column is +1 of
  the actual time".** There are two writers: `repo.check_in_booking()` stamps
  the instant the client was **at the door** (a scan, or a number/name
  lookup — both reach it through `check_in()`), and `set_status(present)`
  stamps the instant somebody **pressed Present on the session page**, which
  for a class marked up at the end is an hour or more after the client walked
  in. The academy has no scanner on the desk yet, so almost every mark in its
  database is the second kind — which is why the column kept reading late
  against a clock that was correct to the minute and an offset that was
  right. Nothing is added to anything: it is a different event.

  The values are `kiosk`, `roster`, and `sheet` (the seed's `starts + 600`,
  derived rather than observed — the roster sheets record *that* a student
  attended and never at what minute). NULL on any row written before the
  column existed, which the screen says rather than guessing — and
  **"source not recorded" is honest but useless, because the database can
  already work it out.** `backfill_checkin_source.py` is that pass:
  `access.check_in()` is the only thing that writes
  `access_events.confirmed_at` and every kiosk path goes through it, so an
  event *proves* a desk check-in and the absence of one proves the stamp was
  not the client arriving — which is the half the question turns on. Telling
  a roster mark from a seeded one is the one inference, and a narrow one
  (`starts_at + 600` exactly, to the second, which nothing a person presses
  lands on); the script prints how many it decided each way rather than
  doing it quietly, the same rule the sheet reader follows. It is a script
  rather than a `db.migrate()` step because `migrate()` only ever runs
  against SQLite and this question is being asked of a database that may be
  on Atlas. Counting is the default; `--write` applies; running it twice is
  harmless, since it only touches rows where the column is still unset. The session
  page prints a bare time for `kiosk` and prefixes `marked` for anything
  else, with the tooltip naming which; `set_status` clears both the stamp and
  this when the mark goes back to absent, or an absent row would carry the
  screen that marked it present an hour earlier.

  **`settled_at` is when the end-of-session event wrote the row off, and
  nothing else.** An absence had no timestamp at all — `checked_in_at` stays
  NULL on one — so "marked absent too early" could not be settled from the
  data, only argued about, which is how the same report came back three
  times. The stamp read against the session's own `ends_at` is the whole
  answer, and it is on the session roster's CHECKED IN column (`absent
  03:20 PM` against a class running to 05:00 PM) because that is the screen
  it was reported from. It should now always be within a second or two of
  that end: the event fires at the end rather than on a pass that comes
  round afterwards, so a stamp anywhere else is itself the finding. It is
  **NULL on anything the event did not do**: an absence marked by hand, or
  one born absent because a plan was written down after the client started
  coming (`_book_slots`, `book()`). `set_status()` clears it whichever way
  the mark goes, so a client marked present does not carry the time they
  were written off.
- **subscriptions** are plans. `sessions_used` is a column but is dead weight —
  nothing writes it and nothing reads it. Used slots are counted live from the
  bookings by `access.plan_state()` instead, so the two can never drift apart.
  `price` is what was paid, and it is **nullable on purpose**: the ballet sheet
  records "yes" rather than an amount, and a plan whose price nobody wrote down
  must not be reported as zero revenue. `payment_note` keeps the cell verbatim
  ("package", "free", "680") because "package" and a blank mean different
  things. `paid_on` answers *when* the money arrived, where those two answer
  what the sheet said about it — seeded from the roster's own PAID DATE
  column (68 of 70 rows have one), and **nullable on purpose**: NULL is
  read as unpaid and shown that way. It is set in the plan picker, edited
  from the plan's Edit button, and shows as a pill on the client profile,
  as the payment history's PAID column, and as a tag at reception. It is
  good for one session on trust and then blocks a check-in — see the
  unpaid rule below. The printed card
  deliberately omits it: that PNG is a snapshot nothing regenerates, so a
  card printed while unpaid would read UNPAID for the life of the card.
  `notes` is about *this purchase* — "paid half now, half in October" — and
  is deliberately a second, separate field from `clients.notes`, which is
  about the person. Both optional, both shown on the profile: the client's
  under the KPI row, the plan's on its own card. Editing a plan sends the
  notes as an ordinary field, so `""` clears it — unlike `paid_on`, which
  needs `?clear_paid_on=true` because the route drops None before
  `edit_plan()` ever sees it.
- **instructor_hours** is one row per instructor per working day, from the
  monthly salary sheet. Pay is `hours x hourly_rate` at read time, never
  stored, so correcting a rate re-prices the month instead of leaving a stale
  total behind. It is what payroll is actually paid on; "sessions taught" is
  the app's own count, and the instructor page shows both because a gap
  between them is worth seeing.
- **instructor_hour_adjustments** corrects **hours taught** — the timetable
  figure, not the salary sheet. An instructor who stayed for an extra
  rehearsal taught it whether or not a session row says so, and pay follows
  the corrected number (`totals.earned`). `access.taught_hours()` returns
  `scheduled` and `adjustment` separately as well as their sum, so the screen
  can show what was corrected rather than a total that silently disagrees
  with the sessions listed under it.

  **Only one of the two hour figures may carry the corrections**, or a single
  correction is counted twice; `access.logged_hours()` is therefore pure
  salary sheet now, and its card is read-only. (Adjustments used to be summed
  into it instead — any rows written before that change now move to hours
  taught.)

  **A correction belongs to one day.** `access.adjust_taught_hours()` takes a
  date, not a range: dated that way the deltas accumulate into a real daily
  history, and any wider range picks them up by summing, where a
  month-long correction would leave no trace of which day the extra hour
  was. That is why the Edit button appears only when the instructor page is
  showing a single day, and why the page defaults to today. It writes a new
  dated delta row rather than editing a session's duration or a salary-sheet
  row, so the timetable and the sheet still say what they always said.
  "Days worked" counts only real `instructor_hours` rows, since a correction
  is not a claim of an extra day worked.
- **credentials** carry a `class_id`. A client taking two classes holds two
  cards; scanning the Ballet card looks only for a Ballet session.
- **appointments** are enquiries, and are deliberately **not** clients and
  carry **no foreign key** onto them. Most are strangers who rang up, and
  the whole value of the list is the people who have *not* been written down
  as clients yet — so the row holds its own `name`, `phone` and `age`
  (`REAL`, for the same reason `clients.age` is), which is all reception has
  when the phone rings. If the person turns up and enrols, a client is
  created separately and this row stays as the record of the enquiry.

  **The day and the time of day are two columns, not one timestamp.**
  `on_date` is an ISO day like every other calendar day in this schema;
  `on_time` is `HH:MM` beside it, and **nullable on purpose** — "sometime
  Tuesday" is a real answer over the phone and midnight is not a truthful
  stand-in for it. Keeping them apart is what lets the list's date range
  need no end-of-day arithmetic (contrast the Sessions list, where the TO
  bound has to be pushed to 23:59 because the column is an epoch), and the
  filter is still on the day alone however precise the time against it. The
  two are joined for display only, by `lib/format.js`'s `fmtISODayTime`.

  **None of the client identity rules reach it**, and that is a decision
  rather than an omission: the mobile is optional and may repeat, because
  the same family rings twice about two children and the same person
  reschedules. There is no uniqueness rule here at all.

  **An enquiry is edited and deleted in place**, which is the one row in
  this app that is deleted outright rather than archived. The deletion
  policy below exists because losing who attended what is worse than a
  cluttered list — and an appointment has no attendance, no plan, no card
  and nothing pointing at it. A cancelled call kept for ever as a greyed
  row would make the list worse at the only job it has, which is showing
  who is expected. The edit offers every field, because an enquiry is a
  note taken over the phone and any part of it can be misheard; it is held
  to exactly the same refusals a create is (`_checked()` in
  api/appointments.py is the single copy of them), since refusing something
  at creation and allowing it a minute later leaves the state the refusal
  exists to prevent.

- **products and product_sales** are the shop — leotards, shoes, hairnets.
  A product is the offering; a sale is one client buying some of it, and it
  is deliberately built out of the same pieces a plan is, because it is the
  same question (what did the academy take, and on which day):

  | | |
  |---|---|
  | `price` | nullable, like a plan's — a thing nobody wrote a price for must not be reported as zero revenue, and the unpriced are counted as their own figure |
  | `paid_on` | the day the money is dated, the same column and the same rule TAKEN TODAY reads for plans. NULL is unpaid and falls out of every day rather than counting as zero in one. Left out of a sale it defaults to **today**: a sale over the counter is paid as it happens, and that is not something reception should have to type |
  | `stock` | a plain count, not a ledger of movements. The academy counts the box; a stock history nobody queries is schema churn. A sale takes some off and removing the sale puts it back, which is the whole of the arithmetic. Since sizes it is the **sum of the product's `product_stock` rows**, stored with exactly one writer — see below |

  **`product_sales.unit_price` is copied at the moment of sale and never
  read back through the product.** Re-pricing a leotard next term must not
  rewrite what last month's till took. That is deliberately the *opposite*
  of instructor pay, which is `hours x rate` at read time precisely so
  correcting a rate re-prices the month — the difference is whether the
  stored number is a **receipt** or an **estimate**, and a sale is a
  receipt.

  A sale is made and removed from the **client's profile** (and from the
  product's own page, which is the same transaction entered from the other
  end — one `SellProduct` modal serves both, since two copies of the
  quantity/price/date logic is how the two would drift). That is the same
  reason booking a session lives on the profile and not on the session page.

  **`GET /api/products/history` is what went over the counter between two
  dates**, and it is the question neither existing screen answers: the
  product page says who bought *this one* and the profile says what *she*
  bought. It is **dated by `paid_on`**, the same column TAKEN TODAY reads,
  so a day in the list and a day in the till are the same day's money — and
  the cost of that is stated on the screen rather than discovered: a sale
  nobody has dated yet falls in no range at all, and is chased from the
  profile and the product page where it still sits. Both bounds are
  inclusive, either works alone, and the range applies on a button in the
  table's own bar — a date input fires on every edit, so binding the fetch
  to it reloads the list for a half-typed year.

  It is declared **above `/api/products/{pid}`** and has to be: that route
  takes an `int`, so the other order matches `history` against it and
  answers a 422 about a path parameter — a route that exists and cannot be
  reached, which reads as a frontend bug for an hour.
  `tests/test_purchase_history.py` holds that ordering along with the rest.

  **A product with no picture gets a drawn frame, not the words "no
  photo".** `NoImage` in `Products.jsx` is that frame — inline SVG, taking
  the page's own tokens so it is right in both themes. The text it replaced
  was not even styled (`ph` is not a class in `style.css`), and in a grid of
  cards the eye is scanning pictures: a block of words where every other
  card has an image is the one thing that stops the scan.

  **`product_stock` is sizes, and a product with no sizes has one row with
  `size` NULL rather than no rows at all.** A leotard comes in 34, 36 and 38
  and a hairnet comes in none, so sizes are per product — but representing
  the sizeless case as the *absence* of a shelf would be a second code path
  for every question the shop asks, and the two would drift the way two
  rules for one field always do. One NULL row instead: a sale always names a
  size, the shelf count is always the sum of the rows, and a product can
  gain sizes and lose them again without anything else knowing which it ever
  was. `access.set_product_sizes()` is the only thing that rewrites the set
  and `access.stock_rows()` the only thing that reads it in order.

  The size is **REAL, not INTEGER**, for exactly the reason `clients.age` is:
  shoe and leotard sizes come in halves, and 34.5 rounded to 34 is the
  distinction the fitting was made on.

  **`products.stock` is the sum of those rows, stored, with one writer.**
  `access._sync_stock()` is it, and every path that changes a quantity ends
  there — selling, unselling, rewriting the sizes. Stored rather than derived
  because the shop list is one round trip and the figure on every card is
  the answer to "have we got any left"; **one** writer because two is how
  `sessions_used` became a column nothing could trust. Never set it from
  anywhere else.

  **A sale records its size the way it records its price**, and for the same
  reason: both are receipts. `unsell_product()` puts the thing back on the
  shelf it came off, and changing which sizes a product comes in next term
  cannot rewrite what was handed over last month. A size whose row has since
  gone comes back as a row of its own rather than being added to a different
  one — inventing the number onto another size is worse than a size nobody
  stocks showing one in it.

  **A size with sales behind it is kept at zero, never removed.** Zero is
  "none left", a real answer and the normal end of a run; removing the row
  would leave a sale pointing at a shelf that is not there and unselling
  with nowhere to put the thing. `set_product_sizes()` keeps it and **names**
  it in `kept`, the same treatment repeating a term gives a date it cannot
  use — the screen says what it did instead of the save quietly
  doing less than it said. A quantity *below* what has been sold is allowed:
  stock is what is in the box now and a sale is a receipt for something that
  left it, so four in the box after selling six is a fact rather than a
  contradiction.

  **Selling a sized product without naming a size is refused, with the sizes
  in the refusal.** The stock the sale decrements belongs to one shelf, and
  guessing takes a 34 out of the 36 pile — invisibly, since the total is
  right either way. The kiosk never meets this; the sell modal picks the
  size from what arrives with the product list, so it is a choice rather
  than a fetch.

  **An existing product gets its one NULL row at startup, not from
  `db.migrate()`.** `access.ensure_stock_rows()` runs in `server.py`'s
  lifespan, fills in any product with no rows at all, and is idempotent by
  construction — the same shape `images.import_legacy_files()` has, and for
  the same reason it is not a migration: `migrate()` only ever runs against
  SQLite and the academy's database may be on Atlas. The standing cost is
  one read of a small collection per start. The alternative was a script
  somebody has to remember to run, on an app where a product with no rows
  cannot be sold at all.

**The class is the spine.** A plan is bought for one class, may only be
assigned to that class's sessions, and is proved by that class's card:

```
class ──< sessions ──< bookings >── subscription (one class) ──< credential (same class)
```

Every link is enforced server-side, not just in the UI:

- `POST /api/clients/{id}/plan` takes a `class_id` and rejects any chosen
  session belonging to another class. Renewing deactivates only the previous
  plan **for that class**, so a client's other class keeps running.
- `POST /api/clients/{id}/card` requires a `class_id` and refuses when the
  client has no active plan in it. Issuing a Flexibility card to someone who
  only takes Ballet would mint a credential that can never check anyone in,
  and reads at reception as a system fault.
- `access.active_plan(conn, client_id, class_id)` returns that class's plan or
  **nothing** — it never falls back to another class. Falling back is worse
  than "no plan": it lets one card spend another class's balance, which is the
  exact confusion one card per class exists to prevent.

The plan picker in the UI leads with the class and fetches sessions with
`?class_id=`, so the wrong session is never on screen to be chosen.

Class membership is derived from bookings. There is no enrolment list, which is
why the class page shows "students with a booking" rather than a roster.

**But it is the booking's *plan's* class, not the session's.** Once a slot
is sold it may be pointed at any class's session (see the cross-class
corrections above) — that is how "she missed Ballet on Tuesday and came to
Flexibility on Wednesday instead" is recorded without selling a second plan.
The session she attended is a Flexibility session, so counting bookings by
the session's class put her on the Flexibility roster as a student of a
class she has never bought: a visitor covering one missed hour, listed
beside twelve people who come every week.

Nothing else about that slot changes — the deduction, the attendance mark,
the plan that paid for it, the session's own roster and her profile's
history are all exactly as they were. It is one filter on one read.
`class_students()` and `classes_with_counts()` both carry it and must: a
list saying 12 students beside a page showing 11 is worse than either
number on its own. **That is two queries answering one question, so every
rule has to be in both — and one was not.** `class_students()` joins
`clients` and drops an archived row (`cl.active=1`, and
`people[cid]["active"]` on Mongo); `classes_with_counts()` never joined
that table at all. So archiving a client took them off the roster and left
them in the number on the card above it, and the two disagreed by one for
ever after, on both backends. The count joins `clients` now;
`tests/test_class_membership.py` holds that archiving and restoring move
both figures together. A booking with **no** plan behind it (older rows,
`subscription_id` NULL) still counts, because the session's class is the
only answer there is for it — the same fallback the lapsed cutoff makes.

**There is no data migration for this, and that is the finding rather than
an omission.** Being a filter on two reads, it leaves every booking, plan
and attendance mark where it was — so there is no column to backfill and
nothing to rewrite, and a script that wrote anything here would be undoing
the correction rather than applying it. What was missing was the list,
because until the rule existed nobody could see who was on a roster for
this reason: `scripts/class_visitors.py` names them, which class's plan paid
for each visit, and therefore which rosters and counts have just got
shorter. Run before and after an upgrade it reports the same thing, which
*is* the evidence nothing moved. A client who also holds a plan in the class
she visited is listed apart, since she is a student of it either way and her
visit changed no count.

**The commonest "the filter did not work" report is the NULL fallback, and
it is the rule rather than a failure of it.** A booking whose
`subscription_id` is NULL has no plan to read a class off, so the session's
own class is the only answer there is — both port methods fall back to it
deliberately — and such a client stays on the roster whatever class funded
the rest of her slots. No filter can remove her, because there is nothing
to filter on. The report used to skip those rows entirely, which made that
case invisible in the very script written to explain the filter; it names
them as their own group now.

`--explain <class>` is what settles an individual report, and a class can
be named rather than numbered because that is how the question arrives
("PRE-BALLET FRIDAY 5:30"). It reads the roster from
`repo.class_students()` — the method the screen itself calls, on whichever
backend is configured — and then walks the same rule over the same bookings
in the open, printing for each name which bookings keep her and why. A name
the screen shows that it cannot account for is a bug in the filter; a name
both agree on with a reason beside it is the filter working and the cause
being something else. A `subscription_id` pointing at a plan that no longer
exists is **not** the fallback and is called out separately: both backends
read the class off the plan and get nothing, so the row is *excluded*.
SQLite's foreign key makes that state impossible there; MongoDB has no such
constraint, which is the whole reason the branch exists.

**And the second cause of that report is the grace month, which is why
`--explain` prints the day each name goes away by itself.** A client stays
for one calendar month after her last plan *in this class* ends, so a roster
legitimately holds somebody with no live plan here at all — and her row then
reads `no plan` under LEFT and names a **different** class under CLASS,
because those two columns answer different questions (this class's live
plan, and all her live plans). Three questions on one row, and only one of
them is membership. That combination looks exactly like a filter that has
failed, and it is `access.lapsed_cutoff()` doing precisely what it is for;
the academy's first report of "the filter did not work" was this, not a
cross-class visit at all. The drop-off day is found by asking
`lapsed_cutoff()` itself one day at a time rather than adding a month in the
script — a second copy of "one calendar month back, with the day clamped to
a shorter month" is the kind of arithmetic that agrees until February.

**The roster carries each student's balance for this class** — a LEFT column
beside SLOTS and ATTENDED, reading `expired`, `0 left`, `n left`, `n
unassigned` or `frozen to <date>` through the same `<BalancePill>` the
Clients list uses, so one client reads the same on both screens. The other
two columns are history: how many slots they have held here and how many of
those they turned up for, neither of which says whether they can still come.
Finding the one whose plan ran out last week and the one down to a single
session meant opening every profile in turn.

`api/classes.py`'s `_with_plan_state()` puts it there, and it reads **this
class's live plan, never `repo.active_plans_for()`** — that one answers with
a client's soonest-to-expire plan across every class, which on this page
would print a Flexibility balance on a Ballet roster: true about the client,
and not an answer to the question the screen is asking. One plan per class
per client is what makes `active_plan()` answerable at all, so the class's
own live plans are enough, and the soonest-to-expire wins if that invariant
is ever broken.

It costs the class page two round trips for the whole roster rather than two
per student — one `find` over this class's live plans, one `plan_states()`
behind it — and `tests/test_query_budget.py`'s ceiling for the page is
unchanged. A student with no live plan here keeps no balance fields at all,
which `<BalancePill>` reads as "no plan": correct for somebody on the roster
from sessions they attended under a plan that has since gone.

### Rules the model enforces

**A client is their mobile number *and* their name, together**, which makes
it two rules rather than one. `POST /api/clients` and `PUT
/api/clients/{id}` both refuse a client with **no** usable number (400,
`access.phone_required()`) and a **name-plus-number pair** another client
already holds (409, `access.duplicate_client()`) — in that order, because a
blank number has nothing to compare and checking the pair first would let it
straight through. Each is the single answer to its question, so the form and
the endpoint cannot drift: the same sentence the modal shows is the one the
endpoint returns, the way `can_freeze()` works.

**The pairing is the point: a shared mobile is not a duplicate.** A parent
enrols two children on one number, which at a children's ballet academy is
the ordinary case rather than the exception — so the number alone was the
wrong thing to make unique. (It was, briefly. The refusal now names what to
do about it: "a different person on the same number is fine — change the
name if this is a second client".)

What a duplicate still is: the same name on the same number, which is one
person entered twice. That is not an untidiness problem — their sessions,
plans and cards divide between the two records, so a card scans against a
balance that is half what they bought, and the missing half is invisible
because the other profile looks perfectly healthy. A client with no number
at all is the same failure one step earlier: nothing tells them apart from
the next client with no number, and `duplicate_client()` cannot help,
because two blanks are not duplicates of each other and never would be.

**Names are compared through `identity.name_key()`** — whitespace
collapsed, case folded, and deliberately nothing cleverer. "Dana Halim" and
"dana  halim" are one person typed twice; "Mohamed" and "Mohammed" are left
as two, because a rule that folded those would also fold two real cousins.
Reception can see both rows and decide.

**"Usable" is doing work in that first rule.** A required field that
accepts `n/a` is not required in any sense that matters: it is satisfied by
something carrying no identity, and several clients could hold the same
placeholder without any of them conflicting.
`identity.looks_like_a_number()` is the test and `identity.MIN_DIGITS` (8)
records where the line sits — low enough to admit any real number anywhere,
an Egyptian mobile being eleven digits and ten without its leading zero,
high enough to exclude a placeholder or a half-typed one. The field stays
`Optional[str]` on `ClientIn` **on purpose**: a required pydantic field
answers a missing key with a 422 whose `detail` is a list of dicts, and a
refusal here has to be a sentence a receptionist can read.

**The seed does not go through either rule**, and must not. `seed.py`
inserts clients directly, the roster sheets are the business record, and
refusing to import a student because nobody wrote her number down would
lose her. So a seeded database can legitimately hold a client with no
number — and editing that client from the profile is then the one moment
the missing number is actually askable, with them on the screen. The cost,
written where reception meets it: an unrelated edit to such a profile asks
for the number too.

**The number is compared as `identity.phone_key()` — the last ten digits —
and that is deliberately not what gets stored.** The academy's sheets hold one student
as `1129200365` (Excel ate the leading zero), `01129200365` and
`+201129200365`. No normalising reconciles the third with the other two,
because deleting a country code from what somebody wrote down is inventing
data; the last ten digits reconcile all three and leave the stored text
exactly as typed, which is what reception reads back and dials. This is the
same `identity.phone_key()` the seed merges the roster sheets on (see
"Clients are identified by phone" below) — though the seed stops there,
matching on the number alone, which is the divergence recorded under that
heading.

**The search box reconciles the same three shapes, and that is the one
place `phone_key()` had not reached.** A search matches the *stored* text —
whatever was written down — so reception reading `01129200365` off a card
found the client entered that way and missed the same person stored as
`+201129200365` or, with Excel having eaten the leading zero, as
`1129200365`. `identity.search_needle()` is the second needle: the last ten
digits, ORed beside the plain match so a name goes on working, and `None`
for anything not worth treating as a number (fewer than `MIN_DIGITS`
digits is a prefix somebody is still typing, which the plain match already
answers). It costs nothing on an ordinary query and no round trip on
either backend, since it is one more `LIKE` rather than a second read.

It lives in `search_clients()` rather than in any one screen, because the
Clients page, the kiosk's name lookup and the shop's sell modal all go
through it — a second search with its own idea of a match would eventually
disagree with the first, which is the rule the kiosk section already
states. What it cannot do is reconcile a stored number with spaces or
dashes *inside* it, since the match is still a contiguous substring; the
academy's own numbers are contiguous, and the alternative is reading every
client's phone on a path the kiosk waits on.

**Neither backend can express "the last ten digits of a column" as a
filter**, so `clients_by_phone_key()` is a port method and both
implementations compare in Python. It matches on the **phone only** and
returns every row sharing the number — several legitimately do now — and the
caller compares the names. That costs one query, charged only when a client
is created or their number edited, never on a page reception waits for.

**The lookup includes archived clients**, answering with "belongs to Karim
Nour, who is archived — restore them from the Archived list instead of
adding them again": a bare "already exists" would send reception looking
for somebody who is not on the list, and the only way out of that is a
second profile, which is the thing being prevented.

**Editing is covered as well as creating, and has to be, for both rules.**
Refusing a duplicate at creation and then allowing the number to be typed
over somebody else's a minute later leaves exactly the state the refusal
exists to prevent; demanding a number at creation and then allowing it to
be *cleared* a minute later gives back the client with no identity that
requiring it removed. `exclude_id` is what stops a client being a duplicate
of themselves.

The rule governs new writes only — **it does not retrofit.** Nothing sweeps
up a pair already in the database; merging two profiles means deciding which
plans, bookings and cards survive, which is a decision, not a migration.

**The seed still merges on the number alone, and the two rules now
disagree.** `seed.py`'s `_identity` has to: the roster sheets write one
student as "rodaina hesham" in one block and "rodina hesham" in another, and
matching on the name as well would split her back into two half-profiles,
which is the failure that key exists to prevent. The cost, now that a shared
mobile is legitimate, is the mirror image — **two real siblings on one
parent's number arrive from the sheets as one client.** That is
pre-existing rather than new, and neither answer is free. If the workbooks
ever start carrying siblings on one number, fix it there, with a reported
warning rather than a silent guess (see "Every guess is reported").

**A client stops being a student of a class one month after their last plan
for it ends.** Class membership is derived from bookings and bookings are
never deleted, so without a cutoff a client who stopped coming last year
stays on the class page for ever and the roster slowly stops describing who
actually attends. `access.lapsed_cutoff()` is that date — one *calendar*
month back, because "a month after it ran out" is what reception means and a
month is what the plans are sold in, with the day clamped so 31 March
answers 28 February rather than raising.

A plan's end is `access.plan_end()`: the **later** of its `expires_on` and
the last session it pays for. `refresh_expiry()` normally keeps those equal,
so this matters in exactly one case — an ENDS ON typed *earlier* than a
session the plan still funds. A plan cannot have finished before a session it
is paying for, so the session wins.

**It is a read filter and deletes nothing.** `class_students()` and
`classes_with_counts()` both take a `lapsed_before` date and leave it out of
the answer; every booking and every attendance mark stays exactly where it
is, so the client's own profile and payment history still show the class and
selling them another plan puts them straight back. Both port methods take
the same date and must: a Classes list saying 12 students beside a class
page showing 8 is worse than either number on its own.

The rule is "*every* plan of theirs in this class has lapsed", not "their
first one did" — a client who took the class two years ago, stopped, and came
back is a student. A booking with no plan behind it (older rows,
`subscription_id` NULL) falls back to its own session's date, the same
fallback `_decide()` makes. `tests/test_lapsed_students.py` holds the
boundary, both fallbacks, and that nothing is deleted.

**The date bound is passed in rather than read inside the port**, the same
shape `sessions_in_range(start, end)` and
`settle_session_absences(sid, now, …)` already use. That is what keeps `LAPSED_GRACE_MONTHS` in `access.py` where the
business rules live, instead of a constant inside the data layer that
`repo/` would have to import `access` to reach.

**Every plan slot must be assigned to a real session before the plan saves.**
`POST /api/clients/{id}/plan` rejects a mismatch between `sessions_total` and
`session_ids`, and the picker keeps Save disabled until they match. A plan with
unassigned slots is a promise nobody has written down.

**Every screen that picks a session for a client offers the same window:
three weeks back plus everything ahead.** Reception writes a plan down, or
corrects an attendance, after the client has already been coming, so the
dates they actually attended have to be reachable. `lib/planSessions.js`
holds that window and **all six** places fetch through it — the four plan
pickers (`PlanPicker`, `EditPlan`, `AddSessionToPlan`, `AssignRemaining`)
via `fetchPlanSessions()` for one class, and the two cross-class corrections
(`EditAttendance`, `MoveBooking`) via `fetchAnyClassSessions()`. It also
drops cancelled sessions, which `/api/sessions` does not filter.

They used to disagree: three weeks in the plan pickers, one week in the
attendance correction, and no past at all in the move and in "add session to
plan". The same receptionist doing the same job on the same client got a
different list depending on which button she pressed, and the two that
started at today could not record "she came on Saturday instead" — the
commonest correction there is. All
three write paths (`add_plan`, `edit_plan`, `book`) already book a finished
session straight to `absent`, so the list marks past rows and says why, and
"auto-fill earliest" skips them: creating absences is a decision to make one
date at a time, never in bulk.

**Stating when a plan starts and how many sessions it buys is stating which
sessions those are.** `access.sessions_from_start()` answers that, and
`POST /api/plans/auto-sessions` is how the forms ask: changing STARTS ON or
NUMBER OF SESSIONS re-picks the ticks below and moves ENDS ON to the last
of them. Everything stays editable afterwards — this only saves the common
case being done twice by hand, and nothing is locked.

**The rule is one function on the server because three forms need it**, and
one of them — the kiosk's UPDATE PLAN panel — has no session list to work
it out from at all. Three hand-written copies would have agreed on "the
first four sessions from 1 October" and parted company on the edges, which
are the part that matters:

- **Already-attended sessions are kept whatever the start day says, and
  they count toward the total.** `edit_plan()` refuses any edit that drops
  one, so a rule that quietly excluded them would hand the form a set the
  server will not accept. `kept` comes back so a form can say "n sessions
  are already attended — the plan cannot go below that" instead of
  miscounting.
- **The plan's own upcoming slots are candidates again**, not obstacles.
  `not_booked_by` rightly hides dates the client already holds; without
  putting the plan's own back, changing 4 sessions to 5 would skip the four
  it already had and offer four *different* dates.
- **A day already gone is offered.** This is where it differs from
  "auto-fill earliest", which skips the past deliberately because creating
  absences in bulk is not a decision to take by accident. Here the start
  day was *typed*, and writing a plan down after the client started coming
  is exactly why the window reaches three weeks back. `past` counts what
  would *become* an absence — finished, and not already attendance — and
  the form says so before anything saves.
- **A short timetable is reported, not padded** (`short`), the same way a
  short timetable refuses a desk renewal.

**The forms narrow the answer to what they can actually show.** The list on
screen is a window and the rule is not, so a returned id with no row to
tick would be the "12 of 12 chosen" disagreement nobody can debug from the
screen. **And the request waits 400ms for a complete date**: a date input
fires on every edit, so "2" on the way to "2026" arrives as a real value —
the same problem the filter ranges solve with an Apply button, which a
re-pick meant to feel automatic cannot use.

**A typed ENDS ON narrows that window from the other end.** "Ends on the
20th" and "pays for a session on the 25th" cannot both be true, so once
reception states an end date the list stops offering dates past it —
`lib/planSessions.js`'s `withinEndDate()`, inclusive of the day itself
(a plan is valid *through* its last session, so a session on the end date is
the normal case).

**Only when the date was typed, never when it is the auto-filled one.**
`ENDS ON` follows the sessions picked until somebody overrides it, and
capping on the derived value would mean one pick removed every later session
from the list — after which the last pick could never be moved outwards
again. `endsTouched` is the switch, and the field's hint changes to say which
of the two is in force.

Two things it must not do. It **unticks** whatever it excludes rather than
leaving it counted-but-invisible, because "12 of 12 chosen" beside a list
that cannot show twelve is a disagreement nobody can debug from the screen.
And in `EditPlan` it **keeps every already-attended session** whatever the
date says (`withinEndDate`'s `keep` argument): those are attendance history,
the server refuses any edit that drops one, and hiding one would leave a row
counted in the total with nothing on screen to explain where it went.

**A session can only be booked against the plan that pays for its class.**
`access.book()` refuses when the client has no active plan in that session's
class, when the named plan belongs to another class, when it is frozen, or
when every one of its slots already has a date. The no-plan case used to
fall through and insert a booking with `subscription_id` NULL — a session
nobody paid for, in a class the client was never enrolled in.
**Booking someone in happens on their profile, never on the session.** The
session page took attendance *and* had an "Add student" button; that button,
its `AddStudents` modal and the `GET /api/sessions/{sid}/bookable` endpoint
that fed it are all gone. A booking spends a slot on one of that client's
plans, so the screen that creates one should be the screen showing what they
have left — "Add session" and "Assign them now" on the client profile. Two
ways in also meant two places to keep the class rule straight; now the
session page only marks people present or absent, and removes them. (The
endpoint existed solely to pre-answer `book()`'s four questions for that
picker, so it went with it rather than staying as an unreachable route.)

**Selling is class-locked; correcting afterwards is not.** The rule above
governs *buying* — `add_plan()`, `edit_plan()` and the plan pickers only ever
offer the plan's own class. But once a slot is sold, the three corrections on
the client profile — move an upcoming session, add a session to a plan, and
"they were actually present at this one" — may point that slot at **any**
class's session, by passing `allow_other_class` to `book()` or
`move_booking()`. The booking keeps the plan that paid for it; only the date
changes. This is what records "she missed Ballet on Tuesday and came to
Flexibility on Wednesday instead" without selling a second plan.

The card still works for it, because **the scan matches the booking's
*plan's* class, not the session's** — see `_decide()`, which joins
`subscriptions` for exactly this. A Ballet card finds the Ballet-funded slot
wherever it now sits; a Flexibility card still cannot spend Ballet credit, so
one card per class keeps meaning something. Bookings with no plan behind them
(older rows, `subscription_id` NULL) fall back to matching on the session's
class.

**The Sessions list shows the whole timetable, and must keep doing so.** It
is the one screen a session can be deleted from, so anything it cannot show
is a session nobody can remove. It used to fetch a hardcoded nine-week
window (`-21d`/`+42d`) while the calendar asked for whatever month you
turned to, and `/api/sessions` with no range quietly meant a *default*
window rather than no window at all. A session outside those nine weeks
therefore existed, showed in the calendar, and held its slot against
`slot_conflict()` — while the list gave no way to find or delete it, so
scheduling over it was refused by something invisible. Repeat weekly writes
twelve weeks at a time, so half of every batch landed out of reach the
moment it was created. `/api/sessions` with no `start`/`end` now means no
date bound, and the Sessions view asks for exactly that. Do not put a window
back on that screen without giving it a way to reach past the window.

It has a **FROM/TO date range** over the top of it instead, which is a filter
on what is already loaded rather than a narrower fetch — the whole timetable
still arrives, and "Show all" is one press away. `<DataTable>`'s search box
matches the row's own values and a session's date is an epoch integer in
there, so typing "12 Sep" found nothing: the one screen showing every session
was the one screen a session could not be found by date on. The text box
stays, for class, instructor and status. The range applies on a button and
not on change, and the TO bound is the end of its day — picking one date for
both would otherwise match nothing but midnight. See the `.filterbar` note
above.

**Deleting sessions in bulk keeps the same rule one-at-a-time deletion
has.** `POST /api/sessions/bulk-delete` refuses any session carrying
attendance unless `force`, and **names the ones it kept back rather than
failing the batch** — clearing a term with one taught week in the middle of
it should remove the other eleven and say why the twelfth stayed. Bookings
are deleted directly, so like `delete_session` it must refresh the expiry of
every plan that funded them.

**One session at a time per room, which used to be per academy.**
`access.slot_conflict()` is the single answer to "is this free?", and
`create_session`, `edit_session`, `repeat_sessions` and un-cancelling via
`set_session_status` all ask it. Intervals are half-open, so 15:01–16:01 and
16:01–17:00 are fine — back-to-back is how a timetable is built, and only a
real overlap is refused. A cancelled session occupies nothing, so cancelling
is how reception frees a slot up.

**The room is part of the question, and that is the change the second
studio forced.** Academy-wide was the right rule while there was one room:
whatever was running, nothing ran beside it. The academy has two now, and
the whole reason for the second is that two classes can be taught at
once — a rule that still refused the second would have made the room
useless, which is the one outcome buying it cannot have been for.

So `studio_id` is a **required** argument rather than an optional one: a
conflict check that forgets which room it is asking about silently answers
about the wrong one, and this guards every create, edit, repeat and
un-cancel. A refusal names the room for the same reason — "that slot is
taken" stopped being the whole answer the day the other room might be free
at the same hour, and reception has nothing to do about a refusal that does
not say which door was busy.

**A session in no room clashes with other roomless sessions and nothing
else**, which is not a state meant to arise: `access.ensure_studios()` puts
every class and session in a room at startup, including the rows of a
database written before studios existed. It is written that way because the
alternative — a NULL studio matching *everything* — would refuse a
legitimate booking, and because a NULL matching *nothing* is the double
booking the rule exists to prevent. Placing the rows is what makes the
question moot.

The rule applies to past datetimes too, deliberately: a slot that has been
and gone is still a slot. **`seed.py` does not call it.** The academy's own
roster sheets contain three real makeup classes that ran alongside another
class, and the sheets record what actually happened — dropping or moving one
to satisfy a scheduling rule would corrupt the business record. So a
re-seeded database legitimately holds three overlaps the UI would now refuse
to create. If that ever needs reconciling, fix the sheets, not the importer.

Repeat weekly **skips** a clash rather than failing the batch, and returns
`skipped` saying which dates and why — one taken evening in week 7 must not
cost the other eleven. It is the same treatment a date already holding that
class's own session has always had.

**An unpaid plan is good for one session, then it is not.**
`access.UNPAID_GRACE_SESSIONS` holds the number. A client who has genuinely
forgotten their wallet gets today's class and pays next time, because
turning a paying member away at the door over a payment reception could
take in a minute helps nobody. From the second session it is no longer a
forgotten wallet, and the refusal is what puts the payment in front of the
receptionist *while the client is standing there* — which is the only
moment it is easy to collect at all.

Three things about where the check sits, all of them decisions:

- **After a session of theirs has been found.** Somebody with nothing on
  today is told that, not chased for money on a day they were never due.
- **Before the `absent_today` branch**, whose MANUAL CHECK-IN spends a slot
  exactly as a scan does — letting that through would be letting them in
  unpaid by another door.
- **After the frozen check.** A frozen plan needs unfreezing, and being
  told to pay instead sends reception after the wrong thing.

It counts this plan's own used slots from the bookings already in hand, and
only when the booking belongs to the card's *live* plan: a slot left over
from an already-renewed plan is finished business, not something reception
would be collecting for. The refusal carries `code="unpaid_plan"`, which is
what puts **UPDATE PLAN** on the kiosk — see below.

**One check-in per day.** A second scan the same day is refused with the time of
the first, and nothing is deducted.

**Arriving early still checks you in.** The scan matches any of today's
booked sessions for that card's class, not just one starting imminently —
making reception wait for the exact start time helps nobody.

**A session's no-shows are written off by an event at that session's own
end, and by nothing else.** There is one moment it can happen, and the
process waits for that moment:

| | |
|---|---|
| `repo.next_session_end()` | the next `ends_at` ahead of now — the alarm time |
| `server.py`'s `_session_end_watcher` | sleeps until it, a second past it |
| `access.session_ended(repo, sid)` | the event: this session's still-`booked` slots become `absent`, and the session becomes `completed` |

`access.settle_due_sessions()` is the backlog — every end that has already
arrived — which startup runs and each wake of the watcher runs before working
out when to sleep again. `access.seconds_to_next_end()` is the wait.

**Being called is the statement that the session has finished.**
`session_ended()` re-derives nothing: it does not compare `ends_at` against a
clock, does not look at a duration, and does not know what day it is. The
only comparison left in the whole mechanism is the one that picks the alarm
time. That is the property the rest of this section is about.

### Why an event, and what it replaced

The absences were settled by a sweep — `settle_past_sessions()`, which ran at
the top of nine read endpoints and in a background loop, and asked on every
pass "which sessions have ended?". Three things grew out of that shape and
all three are gone:

- It cost about 400ms of every admin page against Atlas, so it needed a
  cached deadline to skip itself.
- `_repair_running_sessions()` existed to undo what the sweep did when its
  comparison was wrong, which is a repair for a mechanism rather than for
  data.
- And the comparison being wrong was reported from the academy three times,
  always as the same sentence: *"it marks them absent after one hour even
  though the session is longer than that."* Each report was a real and
  different bug — a stored `ends_at` short of the class, a session shorter
  than the class it belonged to, a machine clock an hour fast — each was
  found and fixed, and the next one arrived anyway.

They kept arriving because *every* way of being wrong about `ends_at`, or
about the clock, became a way of writing somebody off in a room they were
sitting in. A re-asked question has as many wrong answers as it has inputs.

With an event there is one input and one consequence: a wrong `ends_at` is a
wrong **alarm time** — the class closes early or late on the timetable — and
it cannot mark a client absent while the class is still running, because the
event for that session has not fired. The failure mode shrank from "a paying
client loses a session" to "a row on the Sessions list says the wrong thing",
which is also the one somebody can see.

**An end-of-day cutoff was tried in between and is also gone.** It was the
same reasoning from the other end — the day boundary is a cutoff no wrong
`ends_at` can cross — and it worked, at the price of SESSIONS LEFT reading
one too many all evening and a finished class's roster showing `booked` for
hours. The event gets the same protection without the price, because it
stops comparing rather than comparing against something coarser.

### What the watcher is, and what it costs

`WATCH_LAG` (1s) is why it wakes a second *past* the deadline rather than on
it: `next_session_end()` answers `ends_at >= now` while `due_sessions()`
wants `<`, so a pass landing exactly on the end finds nothing and the event
fired a floor-length late — measured at 5s against a running server before
this was added, now 1s. `WATCH_WAIT_MIN` (1s) is then only a spin guard.
`WATCH_WAIT_MAX` (one hour) is a heartbeat for what a sleeping process cannot
see — a suspended laptop, a clock jump — and never delays an event, since
each wake recomputes the deadline and the nearest one still wins.

**A write wakes it**, because a write is the one thing a sleeping alarm
cannot see: a session created in the past, an edited start or length, a new
freeze. `server.py`'s `cache_policy` middleware sets an `asyncio.Event` on
any non-GET request — the single place in the app where "something may have
changed" is knowable, so a write endpoint added later is covered without
anyone remembering to. A rejected write wakes it too; that costs one indexed
read that finds nothing.

**That Event is created in the lifespan, not at import.** An `asyncio.Event`
binds to the first running loop that touches it and then refuses every other
one. One at module level is fine for the single uvicorn process and breaks
the moment the app is served twice in one interpreter — which is exactly what
the test suite does, a TestClient per test, each with its own loop.

**Reads settle nothing**, which is the other half of "the event is the only
mechanism". The sweep ran at the top of nine endpoints; none of them does
anything now, and `tests/test_query_budget.py` holds that at zero rather than
at a number. The cost of that honesty: if the watcher ever stopped, nothing
would quietly cover for it, so the loop catches its own exceptions and
retries in a minute rather than dying. `access.delete_client()` is the one
deliberate exception — it works the backlog itself, because its hard-delete
guard counts bookings that are no longer `booked`, so a no-show nobody has
written off yet reads as a client with no history at all, and it is a
destructive path nobody is waiting on.

**Startup works the backlog**, in the lifespan before `yield`, so the first
request already sees a settled database. The event is in-process: an app that
was off over a class has an end nobody acted on, and with reads settling
nothing there is no second chance later.

**A session marked `completed` by hand still counts as due.**
`repo.due_sessions()` asks for either of the event's two writes being
outstanding, not just the status — somebody pressing a status on the session
page can leave `booked` slots behind a `completed` session, and testing the
status alone would strand them for ever.

**Freezes are the one thing in there that is not an event.** A freeze comes
due on a *date*, so `lift_expired_freezes()` runs at the top of
`settle_due_sessions()` and the watcher caps its sleep at the next local
midnight for it. A frozen plan's slots are skipped by the event itself, so a
paused client never loses a session.

**`ends_at` is the alarm clock, and `db.migrate()` keeps it honest.** It is
stored rather than derived (see db.py) and `access.ends_at_of()` is its only
writer, through the four paths named there. `migrate()` now rewrites **any**
row where it disagrees with that session's own `starts_at + duration_hours *
3600`, not only a NULL one — the per-sweep repair that used to do this is
gone, and with no cascade the only thing that can produce such a row is an
older database.

**The clock is checked against the browser's, and that is what two "bugs"
turned out to be.** `db.now()` is `time.time()` on the machine running the
app, and it decides four separate things: when a class is over, when a
no-show becomes absent, which day a scan belongs to for one-check-in-per-day,
and what time a check-in is stamped with. A machine an hour fast is therefore
wrong in four ways at once, and **every one of them reads as a bug in the
code**. Two were reported as exactly that:

| what was reported | what it was |
|---|---|
| "the session completes after one hour, the duration is 2 hours, and a client arriving late is marked absent" | the server passes `ends_at` an hour before the class really ends |
| "the CHECKED IN column is +1 of the actual time" | the stamp is an absolute instant and the browser renders it honestly |

Both were reproduced by running the app with its clock exactly one hour fast
and changing nothing else: a 2-hour class 1h20 in showed `completed` with its
student already `absent`, and a check-in made at 11:14 was stamped 12:14.
Same cause, opposite-looking symptoms, which is why neither pointed at it.

**The browser is the second clock, and two clocks that disagree are a fact
rather than a guess.** `GET /api/clock` answers the server's epoch, its local
time and its UTC offset; `Shell.jsx` and the kiosk compare against their own
and print one amber line when they differ by more than two minutes, naming
the size and what it is doing to the figures. It needs no internet — which is
what made this checkable at all, next to a design that keeps reception
working without any. The offset is compared separately: a *timezone* that
disagrees leaves absolute timestamps looking right while breaking the day
boundaries and the `HH:MM` the kiosk reads aloud.

Re-checked every ten minutes rather than once, because this arrives
mid-shift: a laptop waking from sleep, or a virtual machine whose clock stops
while its host sleeps (running the app under WSL while the browser is on
Windows is exactly that shape — `sudo hwclock -s` inside WSL resyncs it).
The startup banner prints the server's local time and offset for the same
reason, where somebody can compare it with the clock in the corner of their
own screen.

**Nothing compensates, deliberately.** An app that quietly corrected for a
wrong clock would write attendance at times that never happened, and the
correction would itself be invisible. The line says what to fix.

**Both ends of a session are on the screen now** — the session page's header
and the calendar's agenda rows read `10:54 AM – 12:24 PM`, from `ends_at`
rather than from the duration beside it. Those are two different things on
purpose: `ends_at` is the alarm the end-of-session event is set by, so a row
where it disagrees with the duration closes the class at the wrong moment,
and until it was printed there was no screen that could show the
disagreement.

**The frontend reads `ends_at` everywhere and computes it nowhere.** Six
places used to say `starts_at + duration_hours * 3600` for themselves — the
calendar's lane packing, block heights and grid range, the Sessions list's
upcoming/past split, the session page's header, the dashboard's "now" pill,
`planSessions.js`'s `isPast`, and the kiosk's NOW & NEXT. Every one of them
was a second opinion about when a class finishes, agreeing with the server
only as long as nothing disagreed. `sessions_in_range()` and
`session_detail()` both carry the column (`SELECT s.*` on SQLite, the whole
normalised document on Mongo), so there was never anything to work out.

**One of those is a span, not a clock time, and getting it wrong shrank the
calendar.** The week grid's lower bound is `start hour + (ends_at -
starts_at) / 3600`, deliberately not the end's own `getHours()`: a class
running to 00:30 has an end hour of 0, which pulls the grid *up* rather than
extending it and cuts the block off. Block heights use the same span, so a
block and the hours it covers can never disagree.

**The Sessions list made the same mistake from the other side**, splitting
upcoming from past at a flat hour after the *start*: a 1.5-hour class moved
to "past" half an hour before the instructor finished teaching it. It reads
`ends_at` now, like everything else.

**A plan is valid through the last session it pays for, kept current by
writing it, not by deriving it at read time.** `subscriptions.expires_on` is
the answer `plan_state()` returns, verbatim — no floor, no read-time raise.
What keeps it honest is `access.refresh_expiry()`, which rewrites it to
`access.last_session_date()` (the max `starts_at` among the plan's bookings),
called from **every** path that changes which sessions a plan's slots point
at: `book()`, `unbook()`, `move_booking()`, `edit_plan()`, and the bulk
booking-deletes in `delete_session`/`delete_class` that bypass `unbook()`.
Assigning a later session pushes the date out; removing one pulls it back —
both directions, automatically, with nothing edited by hand. A date typed by
reception (`PlanPicker`'s and `EditPlan`'s `ENDS ON` field both auto-fill from
the sessions picked, but stay overridable) is written as given and holds
right up until the plan's sessions change again, at which point it recomputes
— it is a courtesy override, not a permanent one.

**`freeze_plan()` is the one deliberate exception** and must never call
`refresh_expiry()`: it deletes future bookings on purpose, and
`unfreeze_plan()`'s existing day-shift needs the expiry to still be sitting
where it was, not collapsed back to an earlier remaining session, so it has
something real to shift from. If a future change adds another path that
touches a plan's bookings, it needs this same refresh — forgetting it is
exactly the kind of bug that only shows up as a card printing the wrong date
weeks later.

The printed member card shows whatever `plan_state()` returned at issue
time — it does **not** update itself if the plan's validity changes
afterward, grown or shrunk, edited or unfrozen; reissuing is what refreshes
it. The card's `SESSIONS` field is `sessions_total` (the total bought), not a
remaining count — remaining goes stale the moment they check in, and the PNG
is a print snapshot nothing regenerates on its own.

**A reissued card is served as `…png?v={issued_at}`.** `card_path()` returns
one stable filename per client per class — deliberately, so the download and
print links can be derived rather than looked up — which means reissuing
overwrites the same URL and the browser goes on showing the picture it
already cached. An edited end date was right in the file and wrong on the
screen. Both places that hand out a card URL (`get_client` and `issue_card`
in `api/clients.py`) stamp it with the issue time, which is exactly when the
image changes. It is the same class of bug the photo upload hit, fixed the
other way round: a photo has no derivable name to protect, so it gets a
fresh filename instead.

**Editing a plan** (`PUT /api/plans/{pid}`, `access.edit_plan()`) changes its
name, its session count, its sessions, and its end date after it has been
sold — the **Edit** button next to Freeze/Renew on the client profile.
Refused outright on a frozen plan (unfreeze first — editing underneath a
freeze would fight the exception above). Changing the session count reopens
the same session picker `PlanPicker` uses and requires the picker's full,
matching set of session ids — a count changed without saying which sessions
is refused, the same contract `add_plan()` uses. A session already marked
present or absent is attendance history and can never be dropped from a plan,
whatever the new count is.

**It can also move the plan to another class** — `class_id`, the searchable
class list at the top of the modal. That is a correction of "this was written
down against the wrong class", so it takes the plan's slots with it: the new
class's dates are picked in the same save (`session_ids` is required, the same
contract as changing the count), the old class's *upcoming* ones are dropped,
and the card for the class it left is revoked unless another live plan still
stands behind that class.

**What a move never touches is attendance.** A session already present or
absent stays on the plan exactly as it was, still on its own date in the
class it happened in — protected by the same rule that stops any edit
dropping one, so only what is still ahead of the client changes. A client
who attended four Grade 6 sessions before the plan was corrected keeps those
four. This works because a card proves the booking's *plan's* class, not the
session's (see `_decide()`), which is the same property the cross-class
corrections rest on: the new class's card finds those older slots too. The
modal keeps them listed, locked and ticked across the class change, and says
so.

The one refusal left is a client who already has a live plan in the class it
is moving to — one plan per class per client is what makes `active_plan()`
answer at all, so renew that one rather than ending up with two.

**Saving an edit reissues the card.** The card prints the end date and the
session count of the plan it was made for, and nothing regenerates it — so
every edit left an out-of-date card in the client's hand until someone
remembered to press Reissue. `EditPlan` now issues one itself, the same thing
`PlanPicker` already does on a renewal; the endpoint revokes the previous
card for that class as it goes, and a class change needs the new class's card
anyway.

## Pictures live in the database

Client photos, instructor photos and the printed member cards were files —
`photos/client_00060_1788711822.png`, `cards/client_00060_ballet.png` — with
the path written into a column. They are rows in `images` now, and `images.py`
owns all of it.

**Why.** They were the one part of the academy's record a backup of
`academy.db` did not contain, so the nightly backup this project still owes
itself would have restored an academy with no faces on it. On the hosted
backend it was worse: the data lived on Atlas and the pictures lived on
whichever laptop had done the uploading, which is not a deployment, it is two
half-deployments.

**Base64 text, not a BLOB.** The same rows have to live in MongoDB, and
base64 is the one encoding SQLite, BSON and the repository's plain dicts all
carry with no per-backend special case. It costs a third more space than raw
bytes, which for a few hundred photos is nothing next to having them in the
backup.

**What is stored is not what is served.** A row holds the bytes; the column
holds a short URL — `/api/images/client_photo/60?v=1789387980` — that
`api/images.py` exchanges for them. A `data:` URI in `photo_path` would have
been fewer moving parts and much worse: that column is returned in the
clients list, the dashboard's attention list and every kiosk scan, so a
megabyte of base64 would ride along with every row of every list that
mentions a person.

**The `?v=` is the same fix the card file needed, for the same reason.** The
URL is derived from *who* the picture belongs to, so it does not change when
the picture does and the browser goes on showing the one it already has — an
edited end date was right in the database and wrong on the screen. Stamping
it with the update time changes the URL exactly when the bytes change. There
is no second mechanism: a fresh filename per upload was the old answer and it
is gone, because a row has no filename to make fresh.

**A photo is shrunk to 900px on the way in** (`images.shrink()`, EXIF
orientation applied first — a phone stores the sensor's idea of up and a tag
saying how to turn it). The largest anything is displayed is the kiosk's
150px square, so this is already generous; and a raw phone upload genuinely
threatens MongoDB's 16MB document limit. Anything Pillow cannot decode comes
back untouched rather than failing the upload — the route has already checked
the extension.

**An install older than this keeps its pictures.** `images.import_legacy_files()`
runs once at startup, reads whatever is in `photos/` and `cards/` beside the
database, and rewrites the `photo_path` columns. It is idempotent by
construction — a file is read only when there is no row for that owner yet —
so it moves everything on the first start after the upgrade and costs a
directory listing on every start after that. The files are left where they
are; `cleanup.sh` is where deleting them belongs, once someone has seen the
photos still on screen. Shipping this change without that step would have
blanked the largest element on the kiosk, which is the one real control
against a screenshotted card being passed between friends.

**Two legacy filename shapes, not one.** The timestamp went into the name to
stop the browser serving a cached old picture, so anything uploaded before
that is a plain `client_00001.jpg`. The academy's own database has two of
each, and the importer's pattern accepts both (`client_00001[._]`). Where an
owner has one of each, the timestamped one wins -- `.` sorts before `_`, so
the newer scheme is always last.

**A credential can outlive its picture, and the profile says so.**
`get_client` hands back `card_url: null` when no image is stored, and the
client page shows "no image stored" beside **Reissue** instead of a Download
and a Print that 404. It happens to every card issued before this change on
an install whose `cards/` folder was not beside `academy.db` at first start,
and to any card carried across a backend move without its images.
Regenerating the PNG on demand would be worse, not better: the card is a
print snapshot of what `plan_state()` said at issue time, so a silently
redrawn one would carry today's figures under the old issue date. The
variants that *do* have a picture are fetched in one query for the whole
profile, not an `exists()` per card -- `tests/test_query_budget.py` is what
holds that.

**`<Avatar>` falls back to initials on a failed load, not only on no photo.**
`photo_path` is a URL this app answers and it can point at something gone --
a legacy `/photos/...` path on a database opened before its folder was read
in, a row lost in a move. A bare `<img>` on a 404 shows the browser's
broken-image glyph, which reads as a fault in the app rather than as a client
with no picture.

There is no `/photos` or `/cards` mount any more, and nothing writes to the
disk on an upload, a reissue or a seed.

## Seeding from the academy's spreadsheets

Reception has run this academy out of Excel for years and will keep doing so.
So the workbooks are the seed's input, not a throwaway import format:
`sheets.py` parses them into plain dataclasses and `seed.py` inserts. Add a
term by adding a line to `SHEETS` at the top of `seed.py`.

`sheets.py` never touches the database and `seed.py` holds no parsing. Keep
that split — it is what lets the reader be reasoned about against a real
workbook without a database in the loop.

**The reader works from the header row, never from column numbers.** Blocks in
the same file disagree about whether they have a `school` column and whether
`NAME` is labelled at all. Attendance columns are found by their `1ST`/`2ND`
headings, which is what lets the ballet and flexibility sheets share one
reader. Do not reintroduce fixed column indices.

**Every guess is reported, never applied quietly.** One row is dated 2028 and
another 2019 in a sheet whose every other date is 2026; one student has the
same date written into two columns. The reader repairs these and appends a line
to `warnings`, which `seed.py` prints at the end of the run. `--dry-run` parses
and prints without writing. If a repair ever becomes silent, the sheet stops
being auditable.

**Money the sheet does not state is not zero.** The flexibility sheet writes an
amount; the ballet sheet writes "yes". Unpriced plans are counted and shown as
their own figure on the dashboard.

**Clients are identified by phone, not by name.** The same student is "rodaina
hesham" on one sheet and "rodina hesham" on another. Merging on the last ten
digits of the mobile is what gives her one profile and two cards rather than
two half-profiles. `identity.phone_key()` is that comparison.

**The admin no longer agrees with it**, and the difference is written down
under "A client is their mobile number *and* their name" above: a shared
mobile is legitimate there, so the seed merging on the number alone turns two
real siblings into one client. Neither rule can have it both ways — matching
the name here would split "rodaina"/"rodina" — so the divergence stands until
the sheets force the question.

**Attendance on a day the group does not normally meet still creates a
session.** Those are makeup classes and they really happened. The weekly grid
is generated from the block's own weekdays, then any stray attendance date is
added to it.

## No authentication

Deliberately removed. This runs on one laptop, on one desk, physically behind
the reception counter — a login screen there is a daily obstacle protecting
against nothing, since anyone who can reach the keyboard could just as easily
read the screen over the receptionist's shoulder.

Consequences to keep in mind:

- The server binds to `127.0.0.1` only. **Do not expose it on the LAN** without
  putting authentication back first. That is the whole security model.
- There is no admin/staff split, no users table, no audit log. Every screen is
  available to whoever is at the machine.
- Editing happens in the view that owns the thing: classes on the class page,
  sessions on the session page, clients on their profile. There is no separate
  admin console, and re-adding one would just duplicate what those pages do.

## Deletion policy

Anything with history is **archived** (`active=0`), never deleted. Permanent
deletion is a separate `?hard=true` call, and the server refuses it when
attendance records exist. Losing the record of who attended what is worse than
a cluttered list.

**Appointments are the one exception, and it is not a loophole.** `DELETE
/api/appointments/{id}` removes an enquiry for good, because an enquiry has
no attendance, no plan, no card and nothing pointing at it — the rule above
is protecting a record that does not exist here, and a list of cancelled
calls is worse at the only job the list has. See the appointments note in
the data model.

**A product *sale* is the second, for the same reason.** `DELETE
/api/product-sales/{id}` removes it outright: it has no attendance behind
it either, and what it does have is a wrong number in a day's takings. A
greyed-out row that still had to be subtracted somewhere would be worse at
the only job that figure has. The stock goes back on the shelf because the
thing is still in the box. The **product** itself is archived, never
deleted while a sale names it — `?hard=true` is refused in those words, so
the client who bought one still shows what they bought.

Archiving is currently **one-way**: there is no restore endpoint and no
"Admin → Archive" screen. An `admin_routes.py` once existed with a restore
route and a manual-balance-adjustment endpoint, but it was never mounted into
`server.py` — dead code from the pre-authentication version of the app,
removed rather than wired in (see Known gaps). If either is wanted, build it
fresh against the current model rather than reviving that file.

**A plan can be deleted for good, and it is the one deletion that takes
attendance with it.** `DELETE /api/plans/{pid}` — the **Delete** button beside
Freeze/Renew — removes the plan and every booking it paid for, which drops the
client off the upcoming sessions it had them down for. It is the exception to
the rule above because a plan's bookings *are* its attendance: there is no
version of removing the plan that keeps the record. So the confirm dialog
counts what goes (upcoming sessions, attended ones) before it goes rather
than after, the endpoint returns the same counts, and the card for that class
is revoked unless another live plan holds the class up. Renewing or freezing
is what almost every case actually wants; this is for a plan entered by
mistake. It deliberately does **not** call `refresh_expiry()` — the plan whose
expiry would be recomputed is itself gone.

**Deleting the last live plan for a class also takes the client out of that
class**, which is what a receptionist means by deleting a plan.
`access.release_from_class()` is that step: membership is derived from
bookings, so a slot of theirs still sitting on a date next week left them on
the class page's student list and on next week's roster for a class they had
just been removed from. The leftover is normally an older, already-renewed
plan's booking, which is why those slots *are* given back — each goes to
whichever plan paid for it, as `unassigned`, with `refresh_expiry()` on that
plan (these bookings are deleted directly rather than through `unbook()`, the
same rule `delete_session` and `delete_class` follow). It runs only when no
other live plan of theirs stands behind the class — the same condition that
decides whether the card is revoked, and for the same reason: one plan per
class per client is what makes `active_plan()` answer at all.

**Only what is still ahead of them, and this is the line.** A booking already
marked present or absent is the record of a session that happened and belongs
to the plan that paid for it — visible in the payment history right below.
This deletion takes attendance, but it takes *this plan's*, because a plan's
bookings are its attendance; it does not reach into another plan's. So a
client with attended sessions in the class funded by an earlier plan still
appears on that class's student list afterwards, correctly: they did attend
it. If that ever needs to change, it is a decision about erasing history, not
a bug in this path.

**Archiving a class also releases its upcoming sessions.** A class that
stops being offered has nothing left to happen for, so `delete_class`'s soft
path deletes its `status='scheduled'`, not-yet-started sessions and their
bookings (not just flips `active=0` and leaves them dangling) — the clients
booked into them get the slot back as `unassigned` on their plan, same as any
other booking removal, via `access.refresh_expiry()`. Past sessions and their
attendance are never touched. This is the one archive path that cascades a
delete into another table on its own; client and instructor archiving do not
touch sessions this way.

**Instructors, classes, studios and clients all have an archived list with
a restore path.** `GET /api/{resource}?status=archived` and
`POST /api/{resource}/{id}/unarchive` back an "Archived" view for each,
reachable from a plain button beside "New instructor" / "New class" / "New
studio" / "New client" — never the sidebar, which is the convention any
future archived-list screen should follow.

`/api/clients`'s `status` is the one that carries two jobs: `"archived"`
picks which half of the list to read, while `"attention"` filters *within*
the active half, after each row has been enriched with its plan state. They
are not three values of one switch, and the SQL only knows about the first.

What a restore does not bring back is per-resource. A class comes back with
its past sessions and attendance but not the upcoming sessions the archive
released — those were deleted for good. A client comes back with their
history but not their card: archiving revokes it, and credentials are
revoked rather than deleted (see below), so a restored client needs a new
one issued.

**Archiving a client is refused while they have upcoming sessions.** Not
released, refused — `delete_client` counts bookings whose session is in the
future and not cancelled, using the same predicate `get_client` builds the
profile's `upcoming` list from, so the number in the error is the number on
the screen the receptionist is looking at. This replaces the older behaviour
of silently deleting those bookings. Unused slots with no dates on them do
*not* block it; the confirm dialog just says how many are being given up,
since a lapsed plan holding slots nobody will book must not make a client
permanently un-archivable. The button raises the error without a round-trip
and the endpoint refuses independently — the same split `can_freeze` uses.

## Design decisions — do not undo these without asking

**The QR says WHO, not WHETHER.** The token carries a client ID and a
signature. All permission comes from the database. Never bake balances,
expiry, or class membership into the token.

**Token format: 40 base32 chars, uppercase A–Z and 2–7 only.** No punctuation.
Reception runs Windows with an Arabic keyboard layout active, and an HID scanner
emits *keystrokes* — punctuation gets remapped and corrupts the payload. Do not
switch to base64, UUIDs, or JSON payloads.

**One check-in per day.** A client who scans again on the same calendar day is
refused with "Already checked in today for <class>", the kiosk appending
"at HH:MM" from the epoch the refusal carries (see the one-renderer rule
below), and **nothing is deducted**.
The earlier rolling ten-minute window was wrong: someone returning after lunch
would have been charged twice. The guard is at the top of `access._decide()`.

**"Today" there means the session's day, never `checked_in_at`.** The two are
not the same: `set_status()` stamps `checked_in_at` with the instant someone
presses **Present**, so marking a client present this evening for yesterday's
class writes today's timestamp onto yesterday's booking. The guard used to
filter on that timestamp, and a client with nothing on today was turned away
with "already checked in today for Adult Ballet Monday" — naming a class that
ran the day before, and withholding the manual check-in that "no session
booked today" is supposed to offer. It now joins the session and asks whether
*that* falls in today, and prints the time only when the stamp is itself from
today (a booking marked present in advance carries an earlier day's).
`_client_payload()`'s `last_visit` reads the session's date for the same
reason — it sat one panel away from the recent-attendance chips, which have
always used the session's own date, and disagreed with them.

**The session page's CHECKED IN column is the same trap one screen along,
and it now shows the day whenever the stamp is not today's.** It was
`fmtTime`, a bare `HH:MM` — fine for the common case and unreadable for the
one that matters, because `checked_in_at` is the instant somebody pressed
**Present**, and a roster marked in advance carries whatever evening that
was. "08:11 PM" against a 3:30 class at twenty past three reads as the app
having invented a time, not as a mark made the night before; it was reported
as a bug twice. `lib/format.js`'s `fmtWhen()` is the rule — bare time today,
`fmtFull` otherwise — and today stays bare on purpose, since a date on every
row is noise that hides the one row carrying a different day.

**One instant, one renderer, and the second one was a real way to be an hour
out with a perfectly correct clock.** The already-checked-in refusal used to
build its own sentence with `time.strftime(…time.localtime(at))` — the
*server's* timezone — while every screen in the app renders a stamp with the
browser's `toLocaleTimeString`. Those are the same epoch read through two
different offsets, so the kiosk's "Already checked in today at 14:14" and
the session page's `03:14 PM` are one check-in printed twice, an hour apart,
with nothing wrong with the clock at all. `time.time()` is identical under
every `TZ`; only the rendering moves:

```
Africa/Cairo   epoch=1792173355  renders 20:55  offset=+0300
Etc/GMT-2      epoch=1792173355  renders 19:55  offset=+0200
```

Egypt is `+03:00` from the last Friday of April to the last Thursday of
October, so the app under WSL with no `TZ` (or stale tzdata) beside a
browser on Windows that has the rule is exactly that shape — which is why
"the CHECKED IN column is +1 of the actual time" kept being reported
against a clock the skew check was happy with. `_deny()` therefore carries
the epoch (`checked_in_at`) and `reception.html` renders it with its own
`fmtTime`: **a time in a refusal travels as a number, never as text.** The
remaining server-rendered times (`slot_taken_message`, the length cascade's
`skipped`) are about a *session's* schedule rather than a stamp the app
wrote, and name a weekday beside the hour; if either ever starts being
compared against a screen, it needs the same treatment.

**The column had two writers and one label, and that was the third report.**
The clock and the offset were both verified correct (`+0300`, right for
October in Egypt) and the tooltip still read "1 hour 40 minutes after the
class started" — because `checked_in_at` is written both by a check-in at
the door and by somebody pressing Present on the session page, and only the
first is when the client arrived. A roster taken at the end of a 1.5-hour
class stamps about 1h40 after the start, every time, correctly.
`bookings.checked_in_by` is what tells them apart (see the data model), and
the cell now reads `marked 05:10 PM` rather than `05:10 PM` for a mark made
on that page. **Before reaching for the clock again, read what the cell
says it is.**

**And the cell's tooltip carries the one reading no clock can distort.**
`lib/format.js`'s `sinceStart()` is the difference between the stamp and the
session's own `starts_at` — two epochs, so no offset survives it — rendered
as "1 hour 2 minutes after the class started". An absolute time is only as
true as the clock and the zone printing it, and three reports of this have
had no way to tell a fast clock from a misread one from the screen; against
a client who walked in two minutes late, that sentence has nothing left to
interpret. It is a tooltip rather than a column because every ordinary row
would carry it and the thing people scan is the time.

**A refusal has two temperatures.** `_deny()` carries a `severity`: `"stop"`
is the default and reads red, `"warn"` reads amber and is what the
second-scan-today case returns. Scanning twice is the ordinary thing a
client does when they are not sure the first one took, and answering it with
the same red STOP as a revoked card told the whole room she had done
something wrong. Nothing is deducted either way — only the temperature
differs. Reach for `"warn"` whenever a refusal means "nothing to do here"
rather than "something is wrong".

**verify() and check_in() are still separate calls, but the kiosk now presses
the button itself.** verify() stays read-only and returns an `event_id`;
check_in() is what spends the slot, and the 60-second `undo()` is unchanged.
What changed is who calls it: a scan that matched one of today's sessions
checks itself in, because the card already proved everything the button was
confirming. Undo, not a second confirmation, is the safety net. Any granted
scan with **no** matched session keeps a manual button — see the next point
for why that path is currently unreachable, and why the branch stays anyway.

**Session matching is a hard deny today, and the docs used to claim
otherwise.** The intent written down here was that verify() returns
`granted: true` with `no_session: true` and the kiosk turns amber with
"CHECK IN ANYWAY" — inform, don't block. That is **not** what the code does:
`access._decide()` returns "No session booked today" as a refusal, and
`no_session` appears nowhere in the codebase. Whichever way this is settled,
settle both sides together; the kiosk's manual-check-in branch is written
and commented for the softer behaviour so it can be restored without
touching the auto path.

**Session spend is guarded before the insert.** `access.book()` counts the
plan's existing bookings and refuses once that count reaches
`sessions_total`, then inserts the new booking. There is no atomic
single-statement spend here — `sessions_used` (see above) was that model's
column, and it is dead. The count-then-insert happens inside one connection
under SQLite's own locking, which is enough for this app's single-writer,
one-laptop reality; it is not a claim of correctness under real concurrent
writers.

**Credentials are revoked, never deleted.** `revoked_at` timestamp. The log must
keep pointing at the credential actually used. Issuing a card auto-revokes the
previous one.

**Tolerant of scanner quirks, strict about tampering.** `parse()` accepts
lowercase and surrounding whitespace — scanners emit stray characters and shift
states, and rejecting a paying client over that is a weekly support call. One
flipped character fails the signature. Keep this asymmetry.

**`hmac.compare_digest` for signatures.** Never `==`.

**Only plans of 12 sessions or more can be frozen.** `access.FREEZE_MIN_SESSIONS`
holds the number and `access.can_freeze()` is the single answer to "may this be
paused?" — the endpoint refuses and the button greys out for the same reason,
carrying the same sentence. Short packs are meant to be used inside their
window; freezing a 4-session pack for two months makes the expiry meaningless.
`plan_state()` returns `can_freeze` and `freeze_blocked_because` so the UI never
has to re-derive the rule and drift from it.

**Manual check-in deducts a session too.** Marking someone present from the
session page is the same transaction as a scan, because a client who forgot
their card still attended. Undoing refunds it.

## Scanner input handling

The scanner is a USB HID device — it *is* a keyboard to the OS. No driver, no
serial port, no SDK.

`reception.html` separates scans from typing with four stacked layers:
1. **Focus** — a field keeps the keyboard until a burst proves a scanner is
   talking; a button never does, because a button is not somewhere text goes
2. **Timing** — `GAP_MS = 80` says what a scanner sounds like, `HOLD_MS =
   600` says how long a recognised token may sit half-read
3. **Shape** — `MIN_LEN = 10` characters of base32 (`TOKEN_SHAPE`),
   terminated by Enter
4. **Signature check server-side** — the real backstop

**Tune `GAP_MS` once hardware arrives:** open `static/scanner-test.html` in the browser, note the max
gap, set it to roughly 3x that.

**"The scanner is connected and sometimes a card does nothing" was four
bugs, and they shared a shape: every layer was all-or-nothing, so when one
said no the card vanished with nothing on the screen.** The indicator went
on reading `scanner connected` throughout, because it is deliberately
sticky — it says a scanner has been heard, not that this card was.

- **A focused button swallowed everything.** Layer one ignored a keystroke
  whose target was an `input`, a `textarea`, a `select` *or a button* — and
  every panel on this screen is dismissed with a button, so pressing OK on
  the door popup, or the sidebar's **Open door**, left the keyboard sitting
  on it. The next client's card went nowhere at all. A button holds no text,
  so there is nothing for a keystroke to go into and nothing to protect: it
  is blurred and the scan is read. Space and Enter are left alone, since
  those are how a focused button is pressed and neither can be part of a
  token.
- **One number did two jobs.** `GAP_MS` was both "is this a scanner" and
  "how long may a half-read token sit", so a single slow character — a
  repaint, a fetch resolving, the camera's own pass — threw away everything
  read so far and left the terminating Enter with nothing to send. They are
  two numbers now. Until two scanner-speed gaps have proved a burst, a slow
  character still starts the buffer over; after that, only a pause longer
  than `HOLD_MS` abandons it.
- **The listener was on the bubble phase, and that one checked in the wrong
  client.** `#manualId` and `#nameQ` both `stopPropagation()` on Enter —
  each has its own job for that key — so the window's listener never saw
  it. A card scanned while a half-typed name was still in the box was
  swallowed by the name search, which pressed its first match: not a lost
  scan but *somebody else's* check-in. It runs in the capture phase now, so
  a proven token stops the event before either of them, and the box is put
  back exactly as it was typed (the snapshot is taken at the keystroke that
  *starts* a buffer, which is the one moment the field still holds only what
  the receptionist typed).
- **And a scan that did not survive the layers said nothing.** It now gets
  the same amber line and soft beep a scan arriving over a verdict gets —
  the rule this screen already had, applied to the case that needed it most.
  Two sentences, because they are two problems: a token cut short says to
  scan again, and a burst that is not base32 says to check the keyboard is
  set to English, which is the layout trap this whole design is built around
  and the one thing nothing here can fix by itself.

The shape layer is what keeps the first two changes safe. A member number
typed quickly into the Number box is not a card: it contains a 0, 1, 8 or 9,
and `TOKEN_SHAPE` is `A–Z` and `2–7` only, exactly the alphabet `tokens.py`
mints. Over a field or in Number/Name mode the timing bar is the whole token
as well — all but two of its gaps have to be scanner-speed — because the
alternative there is a receptionist typing, and taking her keyboard away
mid-word would be a worse failure than the one this fixes.

**Planned, not built:** configure the scanner to emit a prefix character (`~`)
and gate capture on it. Makes detection deterministic rather than heuristic and
fixes the key-autorepeat false positive. Blocked on having the hardware.

## The reception kiosk

**Four input sources**, chosen with a segmented control in the sidebar:

- **Scanner** — the default. Passive keystroke capture, so it keeps listening
  even while the camera is on; switching modes only changes what the screen
  shows.
- **Camera** — `BarcodeDetector` where available, jsQR from CDN otherwise.
- **Number** — the member number typed in, for an unplugged scanner or a card
  the camera will not focus on. **Enter submits and there is no button**,
  matching the name box beside it: typing a number and then reaching for
  the mouse is two gestures for one intention, and the receptionist's hands
  are already on the keyboard because she just typed it.
- **Name** — search the client list and pick one, for the client who left the
  card at home and does not know their number, which is most of them.

**The last two are ways of finding the client, not different rules.** Both end
in `lookupClient()` -> `POST /api/access/lookup` -> `access.verify_by_client()`,
which runs the same `_decide()` a scan does — so the same verdict screen, the
same automatic check-in, the same 60-second Undo, the same notes, and the same
MANUAL CHECK-IN swap when nothing of theirs is on today or they were already
swept absent. Nothing in `reception.html` re-implements any part of that
decision; a fifth method should be a fifth way of naming a client and no more.

Name search goes through the admin's own `/api/clients?q=` rather than an
endpoint of its own, so what reception finds at the kiosk is what they would
find on the Clients page — a second search with its own idea of a match
would eventually disagree with it. It waits for two characters, debounces
180ms, ignores an answer newer keystrokes have overtaken, and shows at most
eight rows: a two-letter search matches half the academy, and a list nobody
reads to the end of is not a shortlist. Enter takes the first row.

**A row carries all three things a client can be named by** — the member
number, the name, and the mobile under it. A name on its own does not pick
anybody out: this academy has two of several names, and since a shared
mobile is legitimate (see the identity rule below) a parent's two children
sit next to each other in that list. The number is what the parent gives
over the phone and what reception reads back, so it is what settles which
of the two is standing at the desk. It goes under the name rather than
beside it because a sidebar row cannot fit two variable-width strings on one
line without truncating one of them, and the name is the one being read.

The browser cannot enumerate HID keyboards, so "scanner connected" is *inferred*
rather than detected: the indicator turns green the first time a burst of
scanner-speed keystrokes arrives. Until then it reads "listening for scanner"
and the idle text suggests switching to Camera. Do not claim detection the
browser cannot actually do.

The old dev panel (client dropdown, paste box) has been removed. Test without
hardware using Camera mode and a card PNG on a phone screen.



### One result at a time, cleared by hand

**Nothing on the kiosk dismisses itself.** A verdict stays up until someone
presses Esc. The old ten- and nine-second timers meant a queue of clients
could roll the screen past a receptionist who was still reading it, and
there was no way to get the last one back.

**While a result is up, the reader is deaf.** A second card, a second face
in the camera, a second member number — none of them replace what is
showing; `locked()` gates `scan()`, `lookupById()` and the camera's `pump()`
alike, because two people scanning in quick succession is exactly how one
client's verdict used to be swapped out before it was read. A scan that is
ignored **says so** — an amber line and a soft beep — since a scanner that
silently does nothing reads as broken hardware. The camera is the one that
stays quiet rather than nudging: a card sitting in front of the lens would
re-trigger every few seconds, so `pump()` skips without remembering, and the
card still in frame reads the instant Esc clears the screen.

**Esc is handled before every other guard** in the keydown listener, so it
works from the manual-entry box and from a focused button, not just from the
bare page. It was previously unreachable in Number mode — which the
clear-by-hand rule now depends on.

**Two refusals offer a way out instead of only saying no.** They carry
`code="no_session_today"` (nothing of theirs runs today) and
`code="absent_today"` (their session has been and gone and they were swept
absent, but they have turned up anyway). The code is the only thing the
kiosk branches on, and either one puts a **MANUAL CHECK-IN** button on the
screen; every other refusal gets none, because a revoked card or a frozen
plan is not fixed by moving a session. Pressing
it shows two lists: every session running today across all classes, and every
slot of the client's own that could be given up — a date still ahead, or one
they were already marked absent for, each tagged. Pick one from each and they
are checked in to today's session. The session they just missed appears in
the second list as a slot to spend, never in the first as somewhere to go.

`access.swap_and_check_in()` is deliberately built out of the ordinary
pieces: `move_booking(allow_other_class=True)` to change the date, then the
same `_log()`/`check_in()` pair a scan goes through. That is what makes the
60-second Undo work here exactly as it does for a scan, and keeps the day's
count honest. The slot keeps the plan that paid for it, so the card still
works afterwards. **Esc at any point checks nobody in** — the swap only
happens on the confirm button.

### Renewing at the desk

**A plan that has just run out can be replaced from the kiosk**, which is
the second way in to a renewal — the client profile keeps the first, with
its full session picker. This one exists for the moment it is actually
needed: somebody is standing at the counter, their plan is spent, and the
alternative is the receptionist leaving the kiosk for the admin screen with
a queue behind them.

**RENEW PLAN appears beside MANUAL CHECK-IN on one condition**, so it can
never show up for a reason nobody can name: they have a plan for a class,
it has **nothing left**, and it is not frozen (a frozen plan is unfrozen,
not replaced). A client with no plan at all has `sessions_remaining` of
`null` rather than `0` and is deliberately not offered one — selling a
*first* plan is still the profile's job.

That covers both arrivals, which are the same situation a beat apart:

- **nothing left on the way in** — the scan is refused, `sessions_remaining`
  is 0 on the refusal, and the button is there with the verdict;
- **one session left on the way in** — the scan checks them in as usual and
  spends it, and `doCheckIn()` re-tests the offer against the balance the
  check-in *returned*. `current.sessions_remaining` is updated there first,
  or the test would key off the pre-check-in figure and a client who walked
  in with exactly one session would be sent away without being offered the
  next plan.

**`access.renew_at_desk()` chooses the dates rather than offering them.**
Every slot must be assigned to a real session before a plan saves, and a
receptionist with a queue cannot tick twelve dates on a kiosk that has no
tables and no modals — so the terms come from the desk and the dates come
from the rule: the earliest sessions of that class the client could still
attend, which is what `PlanPicker`'s "auto-fill earliest" already means on
the admin side. Reception corrects any of them afterwards from the profile.
A short timetable is refused as the thing to do about it ("Only 2 Ballet
Level 8 sessions are scheduled — schedule more, or sell a shorter plan")
rather than as a rule that was broken, and nothing is sold.

**"Could still attend" means not finished, not "starts in the future."** The
session somebody is standing at the desk for has usually already started by
the time they scan. Filling only from sessions ahead would hand back a plan
that cannot let them into the class they came for — which is the commonest
renewal there is. Cancelled sessions and ones they already hold a slot in
are both dropped.

**It issues the card, and it checks nobody in.**

- **The card is replaced, both ways in.** The printed card carries the
  session count and the end date of the plan it was made for, so a renewal
  makes both of them wrong — the profile's `PlanPicker` has always issued a
  fresh one on a renewal, and the desk does too. `POST /api/access/renew`
  is where that happens rather than `access.renew_at_desk()`, because
  drawing a PNG is presentation; `cards.issue()` is the one copy of the
  three steps (credential, PNG, stamped URL) that both the profile's
  Issue/Reissue button and this route go through.

  **The cost is real and the kiosk says it out loud.** Issuing **revokes
  the previous credential**, and the credential being revoked is the card
  in the client's hand — between the sale and the printout, that card does
  not scan. The screen therefore reads "New card issued — print it from
  their profile. The old card no longer works", and the form says the same
  thing before SAVE. The trade is a wrong number on a card that works
  against a right one that has to be printed, and it is reception's to
  manage with the client in front of them. (This reverses an earlier
  decision that the desk should leave the card alone; if it is ever
  reversed back, the sentence under the form and the line under the verdict
  are the two places that have to move with it.)

  **A card that could not be drawn does not undo the sale.** The route
  reports the failure beside the verdict instead of raising: unselling a
  plan somebody has just paid for is not a press of a button, and a 500
  over a picture would leave the kiosk claiming nothing happened with the
  money already in the till.
- **It checks nobody in.** Selling a plan and spending one of its sessions
  are separate decisions, and a sale that consumed the first slot would be
  the app making the second. So the client who had nothing left scans again
  afterwards to use one; the client who had one session is already in for
  today and simply leaves with a fresh plan. The screen says which of those
  two it is, because that is the only difference in what reception does
  next.

**The refresh afterwards re-reads the client rather than patching the
panel**, so what is on screen comes from the same `verify()` a scan goes
through and cannot drift from what the next scan will say. It renders with
`show(r, {noAuto: true})` — the one caller of that flag — because the
automatic check-in a granted verdict normally triggers would spend a slot
of the plan just sold. Which is also why the button under it reads
**CHECK IN** there rather than CHECK IN ANYWAY: that wording is for a scan
that matched nothing and is being let in regardless, and this one has a
session and a slot to spend on it.

### The door

The academy's lock is an **EZVIZ DL05**. `door.py` unlocks it; the kiosk
calls `POST /api/access/door/open` after a check-in, and the **Open door**
button under Dashboard in the sidebar is the same call.

**The door is a step after the check-in, never a gate on it.** By the time
anything in `door.py` runs, the slot is spent and the attendance is
written. That ordering is the whole design and everything else follows from
it: `open_door()` **never raises**, the route **always answers 200**, and a
failure is an amber line under the verdict rather than a change to it. An
exception on this path would turn a recorded check-in into a 500 on the
kiosk; a red verdict would tell the room a paying client had been refused
when the only thing that failed was a lock.

**Two cloud calls, not four**, which is what makes it usable with somebody
standing at the counter:

```
PUT .../DoorLockMgr/QueryRemoteUnlockRandomCode  -> randomCode
PUT .../DoorLockMgr/RemoteUnlockReq              bindCode + randomCode
```

The two that were dropped are a login on every unlock (the library refreshes
only on a real 401, so the cached session is used as-is) and a
`get_terminals()` lookup for the phone bind (stable, so it is cached in
`.ezviz_token.json.bind` and re-fetched only when missing, or once when the
lock stops accepting it). The unlock is fired without being awaited by the
screen, so the check-in confirmation is never behind it.

**A rejection arrives as HTTP 200 with a code in the body**, so the library
does not raise and a refused unlock read as an open door until `_checked()`
existed. Every response goes through it.

**It can also arrive as HTTP 400 with the same body, and that one went to
the catch-all.** `client._request_json()` raises before `_checked()` can
read anything, so a lock refusing an unlock —

```
{"meta":{"code":98324,"message":"manage failed!",
 "moreInfo":{"deviceMeta":{"code":"0x00018014"}}}}
```

— reached `open_door()`'s `except Exception` and the kiosk said **"Could
not reach EZVIZ — check the internet"** about a device that had answered in
30ms, sending reception to the router. It also meant the bind fallback,
which catches `DoorTrouble`, never ran: Studio 1 opened and Studio 2 was
reported as the internet, with every test passing, because the tests raised
`DoorTrouble` directly rather than the HTTP error the library really
raises. `_sent()` is the fix — any error carrying a response becomes a
`DoorTrouble` with the body in `technical`, and one carrying no response is
re-raised, so a real network failure still reads as the internet.

**And "carrying a response" is not where it looked.** `pyezvizapi` raises
`raise HTTPError from err` — its own class, with **no arguments and no
`response` attribute** — so `_sent()`'s first version read `exc.response`,
found nothing, re-raised, and every word above went on being true: the
kiosk blamed the internet and the fallback never ran. The console said

```
Door: Studio 2 did not open -- HTTPError:
```

with nothing after the colon, because that exception carries no message
either, and an empty half of a two-part failure is the shape to recognise
here — `technical` is only ever empty when nothing read the body. The
response is on the `requests.HTTPError` underneath, reachable as
`__cause__`, which is how the library's own `_http_error_status()` reads
it; `door._response_of()` walks that chain (bounded — a cycle would hang
the one path that must never do anything but answer) and is the single
place that knows where a response hides. **A test must raise that exact
shape**: hanging a `response` on the exception itself is a shape the
library never produces, and both the unit and the route test passed that
way while the academy's second lock went on failing. `tests/test_door.py`
builds it once, in `_bare_http_error()`.

**Reading the refusal was not opening the lock, and the next log said why
nothing more could be worked out: it named no attempt.** `Studio 2 did not
open -- The unlock refused: HTTP 400 {...98324...}` is the whole console
line, and it cannot say whether the bind fallback ran, which terminal it
named, or whether there was anything left to vary — so a refusal is now an
**ordered ladder that reports every rung**, and `technical` reads `tried the
bind we hold, the newest terminal's bind (skipped: same bind), ... -- last
refusal: ...`. A skipped rung says so rather than counting as an attempt.
Two rounds were spent on failures that did not say what they tried; this is
the correction, and it applies to the next one as much as this.

**The last rung is `pyezvizapi`'s own `remote_unlock()`, which answered
where ours did not.** The URL is identical
to `_unlock()`'s — `/v3/iot-feature/action/<serial>/DoorLock/0/DoorLockMgr/
RemoteUnlockReq` either way — so everything that differs is in the body, and
five things do:

| field | the library | `_unlock()` |
|---|---|---|
| wrapper | `{"unLockInfo": ...}` | `{"value": {"unLockInfo": ...}}` |
| `userName` | the bind's **own terminal name** | `EZVIZ_EMAIL` |
| `randomCode` | absent | the one-time code |
| `lockNo` | explicit (`LOCK_NO`) | absent — the schema defaults it to 1 |
| `streamToken` | `""` | absent |

**`userName` was the field to suspect and it is not the field.** Run
against the real lock with `_unlock()`'s own body and `userName` set to the
bind's terminal name instead of the email address, `BK5433491` refused it
with the identical `98324` / `0x00018014` — so the pairing
`get_latest_terminal_bind()` does, which is the difference that looked most
load-bearing, changes nothing here. It is recorded as disproved rather than
dropped, because it is the first thing anybody will reach for again.

**It is not `type` either, and that paragraph used to say it was.** The
claim was that the shapes opening this lock are the ones sending no `type`
at all. They send no `type` *and* address a different route, and it was the
route — see "A 200 is not an open door" below, which is the correction to
this whole passage. `type` is `unLinkIPC`, the enum the probe derived from
the lock's own `resourceInfos`, and `BK5433560` accepts it. **`BK5433491`
requires it** — settled since, by two refusals of one bind on one route
differing only in that field; see the table below, which is also where the
one combination still untried is named.

**A refusal naming the schema is the device validating, not the lock
declining**, and telling the two apart is what `deviceMeta` is for. Sending
`lockNo: 0` came back as `$.unLockInfo.lockNo: must have a minimum value of
1` with the whole JSON schema in the body and **no** `deviceMeta` — a
malformed request, nothing to do with this lock. `LOCK_NO = 1` is that
minimum, read off that answer.

**The library's call has two shapes, because its first one got a
*different* refusal rather than an open door.** `BK5433491` answers our own
payload with `98324` / `0x00018014` and the library's with `code 3` /
`0x00000003`, which is the device rejecting something else about the body —
so the one field left to vary is tried in the same press: whether `type` is
sent at all. Establishing these one at a time had already cost three rounds
of "still does not open". `_LIBRARY_SHAPES` is the list, each rung is named
in the failure, and the lock warms to whichever opened it rather than to the
first.

**There was a third shape and it was a lie. This is the correction to
everything above it, so read it before trusting any of it.** `library-plain`
passed `resource_id=None`, which lets the library fall back to its own
default route of `Video`/`1` — a resource `BK5433491` does not use as its
door. The cloud answered `meta.code 200`, the library's `_ensure_ok()` was
satisfied, `open_door()` reported success, and **the bolt never moved**. The
kiosk said STUDIO 2 OPENED on every press for weeks over a lock that had
never once opened, and succeeding made it the rung `_via_file()` remembered,
so every later press went straight back to it and the two real shapes were
never reached again. It was the reception laptop that found out, the way all
four of these have been.

**A 200 is the cloud accepting a request, not a door opening**, and that is
the lesson under every paragraph in this section — learnt twice, because the
first time only taught us that an HTTP 400 can carry a refusal. There is no
feedback from the lock (see the audit-trail gap under Known gaps), so
nothing here can catch this by itself. Two things follow and both are
load-bearing:

* **Never address a route the device's own `resourceInfos` does not
  declare**, however well it answers. `tests/test_door.py` asserts every
  library rung names `DoorLock`/`0`, and that is the only reason a future
  shape cannot bring this back.
* **A success says which rung opened it**, in `open_door()`'s `via` and on
  the console from `api/access_routes.py`. Until this, success was the one
  outcome that printed nothing — so the single fact that settles a false
  open lived in a cache file beside the database and nowhere else, and was
  read out of it by hand, twice.

**Two claims in the pages above were built on that false success and both
are now withdrawn**: that the lock refuses `type` (it refuses the route),
and that it opens on the newest terminal (it refuses that bind as well —
see the table below). A door whose "proven" facts come from a mechanism
that cannot tell acceptance from an open door will keep producing them, so
when one of these is settled next, settle it the way the remaining
uncertainty below says: with somebody watching the lock.

It is last so the two-call fast path still opens Studio 1 in two round
trips, and **the rung that worked is remembered per lock**
(`_via_file(serial)`, beside that lock's bind), because the bind cache only
helps a lock a bind opens: without it every press of Open Studio 2 would
re-walk two refusals and a terminal lookup first — five round trips with
somebody at the counter. The marker is named under `.bind.` so
`.gitignore`'s existing family covers it; it holds a label, not a
credential, and the last thing this section needs is another file the
patterns miss.

**The library's method is asked for, never assumed**
(`callable(getattr(client, "remote_unlock", None))`). A rename or removal
upstream would otherwise raise `AttributeError` straight past every
`DoorTrouble` handler into the catch-all, and *every* lock in the academy
would start reporting "check the internet" — which is the exact failure this
whole section exists to stop. It is a skipped rung instead, named as one.

**The lock is told the unlock came from a bound phone**, which is why a
terminal has to be named at all. The most recently used real phone on the
account is picked, skipping this integration's own terminal.

**That skip is right for one lock and wrong for the other, and the academy's
second lock is what proved it.** The reasoning used to be flat — "a bind
pointing at the thing doing the asking is not a phone the lock accepts" —
and it holds only while the lock's user list *has* that phone in it. The
first lock has sixteen users and accepts the phone bind; the second was
enrolled on its own, has one, and refused it with

```
{"meta":{"code":98324,"message":"manage failed!",
 "moreInfo":{"deviceMeta":{"code":"0x00018014"}}}}
```

`deviceMeta` is the tell: the cloud reached the lock and the *lock*
refused, so the serial, the session and the route were never the problem.
Both locks report the same model, the same firmware and the same
`DoorLock`/`0` route, so the bind is the only thing left that differs.

**Here is everything that has actually been watched, with somebody at the
lock, which is the only authority there is:**

| | opens on | refuses |
|---|---|---|
| `BK5433560`, 16 users | the newest real phone's bind, `type` sent | the newest terminal of all (`Hassio`) |
| `BK5433491`, 1 user (`marwan`) | **the second real phone down** (`SM-F971B`), `type` sent | the newest real phone, and `Hassio`, both `0x00018014` |

**Both locks open on our own two-call fast path**, same route, same
`type` — so `_unlock()` was never the problem and neither was the
library. The one thing that differs between them is **which bound terminal
the lock will accept**, and that is a property of how each was enrolled
rather than anything this app can derive.

**Two earlier versions of this table were wrong in opposite directions**,
and both were written from something other than a bolt moving. The first
read "newest terminal: opens" for `BK5433491` — that was the `Video`/`1`
rung's cloud 200, which opened nothing. The second read "never opens from
this app", which was true of every shape tried and false about the lock.
`scripts/ezviz_unlock_probe.py` is what settled it, by asking a person;
this table should only ever be edited from that.

**`type` is required by `BK5433491`, and this is how that was read off.**
Same bind, same route, one difference: with `type` the refusal is `98324` /
`0x00018014`, without it `code 3` / `0x00000003`. Two refusals, so the
device is rejecting the *body* before it ever reaches the identity check —
`0x00018014` is the lock declining a bind it does not know, and `0x00000003`
arrives earlier than that. What was **not** tried is the accepted bind with
`type` omitted, because the probe stops at the first yes; it does not matter
operationally, since the fast path always sends it, and
`tests/test_door.py` holds that it does. This replaces the paragraph above
that recorded whether this lock minds `type` as "not known".

**The fallback could not have found the phone that works, and that is the
structural half of the bug.** `_fetch_bind_code()`'s ordinary pick already
takes the newest **real phone** — skipping this integration's own terminal
and any named `hassio` — while the fallback took "the newest terminal of
all". So the only way the two could ever differ was the fallback naming one
of the terminals the pick had deliberately excluded as unusable, and on an
account whose newest terminal is a Home Assistant one that is exactly what
it did: it asked `BK5433491` to accept `Hassio`, got the same
`0x00018014`, and there was no rung left anywhere that could name a
*second* real phone. The lock's answer was sitting one row further down a
list nothing ever walked.

`door.ranked()` is the fix and it is one list rather than two rules: every
usable terminal, real phones newest-first, then our own and `hassio` at
the bottom — **kept, not dropped**, since a door that might open beats one
that cannot. The pick takes the first of it and the fallback takes the
first that is not the bind just refused, so "another phone" is a rung that
can actually succeed. It is still **one** extra round trip, not nine: a
ladder that walked every terminal would be five seconds with somebody at
the counter, and the probe is where exhaustive belongs. Seven tests in
`tests/test_door.py` pin that ordering.

**The probe reads the same list**, so what it proves is about what the
kiosk will do. A probe sorting terminals its own way could prove on its
fourth attempt a bind the app reaches first, or the reverse.

**`EZVIZ_TERMINAL` was what actually kept Studio 1 shut**, and it is worth
sitting with, because the setting exists to be helpful. It pins the pick to
one phone by name — so on this account it named a phone `BK5433491`
refuses, the fallback named `Hassio`, which it also refuses, and
`SM-F971B`, which the unset default would have chosen *first*, was never
asked. One setting, added to make the door deterministic, made the one
answer that works unreachable on the one lock that needed it. With a
per-lock bind now cached the kiosk no longer depends on either, but the
reading stands: **a hand-pinned terminal is a statement about one lock on
an account that has two.**

**The fallback ignores `EZVIZ_TERMINAL`, and that was nearly the whole fix
undone.** That setting names one terminal and is checked before the pick, so
honouring it on a retry whose entire purpose is to name a *different* one
hands back the same bind — the no-op this retry was changed to stop being.
The academy's own `.env` sets it, so the kiosk would have gone on failing on
Studio 2 with every unit test passing. The name filter now applies to the
ordinary pick only; a lock that refuses the named terminal is exactly the
case the fallback is for.

**And a bind that had to be varied is cached against that lock, not over
the shared file.** One account, one session, one bind was right while there
was one lock; two locks wanting different terminals means a single cached
bind cannot serve both, and writing the one that opens Studio 2 would make
Studio 1 fail on its next unlock. `_bind_file(serial)` is that per-lock
file, `_load_bind(serial)` prefers it, and it is written only after a door
has actually opened — by the fallback, or by the probe once a person has
said the bolt moved. The shared `.bind` stays the default and is what
`scripts/ezviz_signin.py` writes.

**It is the file that currently opens Studio 1**, written by the probe, and
it sits beside the binary like the session does. So it travels the same
way: a rebuild leaves it alone (`BUILD_EXE.bat` only deletes the exe), and a
*new* machine needs it copied in beside `.ezviz_token.json` or that lock
falls back to the ladder and the account's terminal rule again.

`.gitignore` had to grow for it: it listed `.ezviz_token.json.bind` as an
exact name, which a per-lock `.bind.<serial>` does not match — so the new
file was committable, and it grants door access like every other file in
this section. The patterns now cover the per-lock shape and the dot-less
names `token_paths()` accepts.

`tests/test_studios.py` drives both rooms through `POST
/api/access/door/open` with the real `open_door()` rather than a stub of it,
since the route-level tests beside it deliberately stub the unlock and so
could not have caught any of this.

**Outbound only, and that is what keeps the security model intact.** Nothing
connects *to* the laptop: no port forward, no static IP, no LAN exposure,
and `server.py` still binds to `127.0.0.1`. The cost is that the door is the
one feature in this app that needs the internet, next to a rule that keeps
reception on SQLite precisely so everything else does not. When the line is
down the lock's keypad, fingerprint and key all still work, and the verdict
is still on screen.

**A failure has two halves**, the same split the deny messages use: `detail`
is the whole sentence reception reads and ends in what to do ("The lock did
not open — open the door by hand"), and `technical` carries the code or the
exception. The kiosk shows the first and never the second; the route prints
the second to the console, which is the only thing that explains a fault
weeks later.

**That print is new, and its absence cost an evening.** This document said
the route printed it for a long time before the route did. So every door
failure on the academy's laptop read `Could not reach EZVIZ — check the
internet` and *nothing else existed anywhere* — that sentence is
`open_door()`'s catch-all `except Exception`, so it is equally the answer
for an expired session, a bind the lock has stopped accepting and a serial
the cloud has never heard of. It named the internet for a corrupted serial
and for a session three months out of date, and the laptop that hit it had
no second line to read. `api/access_routes.py`'s `open_door` prints it now,
with `.get()` throughout, because the failure path must not be the thing
that raises.

**The answer is said twice, and both are deliberate.** `doorSay()` writes
the amber line under the verdict, which is where it *stays* while the client
is on screen; `doorPop()` is the panel along the bottom, which is what gets
noticed. The line alone was 13px of mono under a photograph the size of the
screen, and a lock that silently did not open is the one failure where
somebody has to get up and walk to the door — reception was finding out from
the client still standing there. Success gets a panel too, for the same
reason the failure does: "did that work?" is otherwise answered by looking
for a line nobody looks at.

**It is along the bottom rather than over the middle**, which is not a
styling preference. The client's photo is the largest element on this screen
because it is the only real control against a card being passed between
friends, and a box over the face at the exact moment reception is comparing
it would trade one failure for a worse one. Same inline idiom as the swap
and renewal panels — the kiosk has no modal machinery and wants none.

**One Esc still clears one client.** With a verdict behind it, Esc clears
the lot: the panel belongs to that client's check-in, and making it a second
press would add a gesture to every single visit. With nothing behind it —
the sidebar's **Open door** button — it is the only thing to clear, so Esc
closes just it. The OK button closes the panel alone either way, for reading
the verdict underneath. A new verdict closes it too (`show()`), because the
last client's door is not this one's.

It is on every path that opens the door, because all of them go through the
one `openDoor()`: the automatic check-in after a scan or a lookup, the
MANUAL CHECK-IN swap, and the sidebar button. And it is still never a gate —
`locked()` does not know about it, the panel appears after the check-in is
recorded, and a check-in is never waiting on it.

**There is a lock on each room, and which one to open is an argument.**
The academy has two: Studio 1 keeps the lock that was already set up, and
Studio 2 has the one bought with it (an EZVIZ DL05, like the first). One
EZVIZ account, one cached session, one bind — two locks on one account is
the ordinary arrangement, and the only thing that differs between them is
the serial in the unlock payload.

`door.py` is therefore handed a serial and knows nothing about rooms;
`access.door_target()` is what turns a **session** or a **studio** into
one, because that is a question about the timetable. Two ways in because
the two callers hold different halves: the kiosk has just checked somebody
into a session and wants that room's door, the sidebar's buttons name a
room directly. Sent neither, it opens the lock in `.env` — the call it used
to be, and still the whole of a one-room install.

**A room with no serial of its own falls back to the lock in `.env`, but
only while no room has a lock of its own.** That scope is the whole of what
keeps it an upgrade path rather than a trap.

An academy running one lock has its serial in `.env` and nowhere else, so
until somebody names locks per room every room should go on opening it —
otherwise the door stops working on the start after the upgrade. The moment
one room *is* named, a blank room means there is no lock on that door, not
that it opens whichever lock `.env` happens to name, which by then is
another room's.

**That is the difference between "Open Studio 2" doing nothing and "Open
Studio 2" opening Studio 1, and only one of those is a failure anybody can
see.** The first version of this had the fallback apply unconditionally,
and on the academy's own upgrade both new rooms read `lock from .env` —
so the new room's button was wired to the old room's door, with nothing on
screen to say so.

Two things keep it on the safe side. `ensure_studios()` wires each room's
own serial from `.env` (see the studios bullet in the data model), so the
academy lands with Studio 1 explicitly on the existing door and Studio 2
either on its own new lock or honestly empty — never silently on Studio
1's. And
`access.door_source()` is the one rule all three screens read — the kiosk
to decide whether to draw a button, the Studios list to print it per row
(`own lock`, `lock from .env`, `no lock`), and `door_target()` to pick the
serial from it, so what opens and what the screen says can never disagree.

**`door.open_door()` does not re-apply the fallback either**, and that was
a real hole: it took `serial or config.ezviz_serial()`, so a room resolved
to "no lock" still reached `.env`'s. `where` being set is the signal that a
caller resolved a room and whatever fallback that room was entitled to has
already been applied — so a serial of None there is refused by name ("No
lock is set up for Studio 2 — open the door by hand") rather than quietly
opening the neighbour. Without a room it is still the argument-free call a
one-room install makes, and `.env` is still the answer.

**`configured()` is still one question with one answer: is a serial set?**
There is deliberately no `DOOR_BACKEND` switch — "is a lock set up" is
already answered by whether there is a serial anywhere, and two switches
for one fact eventually disagree. The route widens it from `.env` alone to
"or any room has one"; with nothing at all the kiosk shows no door line and
no buttons, which is exactly how the screen behaved before the door existed.

**The kiosk draws one button per room with a lock**, from the `studios` the
door endpoint returns, and names them by **how many rooms the academy has**
rather than how many have a lock. With one room "Open door" is complete and
"Open Studio 1" is noise; with two rooms and a lock on only one, a bare
"Open door" reads as "open the building" — and the room without a lock is
exactly the room somebody is about to ask about. The verdict panel names the room it opened
for the same reason — reception is being told to stop watching one of two
corridors.

**Every path that spends a slot opens the door**, which today is the
automatic check-in after a scan or a lookup, and the MANUAL CHECK-IN swap. A
client let in by one and not the other is a difference nobody can explain at
the counter. Undo is the one asymmetry and cannot be otherwise: a door
already opened cannot be un-opened, so undoing a check-in refunds the
session and nothing else.

**And one refusal opens it: `already_checked_in`.** That one spends nothing —
but the slot is already spent, which is the point: the card has just proved
this person is a member who has been admitted to a class today. Somebody who
steps out to a car and comes back scans again, gets the amber "Already
checked in today for Ballet Level 8 at 15:22 — nothing was deducted" (the
hour rendered by the kiosk from the epoch the refusal carries, never by the
server — see the one-renderer rule above), and used to stand at a
locked door while reception worked out that the only thing left was to get up
and open it by hand. The code is the only thing `reception.html` branches on,
exactly as with MANUAL CHECK-IN, and `tests/test_access.py` holds that the
refusal still carries it — losing it is a door that silently stops opening.
It also carries `session_id`, because with a lock on each room "open the
door" is not a complete instruction: the kiosk needs the session they are
already in to know which room to open.

**No other refusal gets it, and the reasons are not interchangeable.** A
revoked card, a frozen plan, an unpaid one and "nothing of theirs runs today"
are every one of them a case where the door staying shut *is* the answer; the
first two would be the room's own security model undone by a convenience.

**`pyezvizapi` needs Python 3.12**, so `requirements.txt` installs it under
a version marker and `door.py` imports it *inside* its functions. Both are
load-bearing rather than tidy: an unmarked requirement makes
`pip install -r requirements.txt` fail outright on a 3.11 machine — taking
the whole app down over the one optional feature — and a module-level import
would do the same at startup. A laptop without it legitimately has no door,
reported as a sentence. `tests/test_door.py` stubs the library for the same
reason: a suite that imported it for real could not run on 3.11 either.

**The cached session and the bind live beside `academy.db`**, from
`config.ezviz_token_file()`, and not in the working directory. The script
this came from defaulted to a relative path, and a packaged build reads its
assets out of a folder that is wiped on exit — a session cached there is
gone on every close, so every first unlock of the day would pay a full
login, or fail outright on a laptop whose EZVIZ password is not in `.env`.
Both files are written 0600 and are gitignored: they grant door access, so
they are treated exactly like `.env`.

**A packaged build carries the serial and not the session.** The serial is
baked from `.env` at build time like every other setting, because a frozen
build never reads a file; the session is copied in beside the binary by
hand. That split is the security one -- a serial identifies a device and is
useless alone, a session opens a door -- and it is why `academy.spec` drops
`EZVIZ_PASSWORD` from what it bakes, and why CI is given the serial as a
secret but never the password. The account's **email** is baked, because the
unlock payload names it; see the CI note in the Files section for both
halves of that.

**A session too old to renew now signs in again by itself, where the
password is available.** `_client()` passes the account *beside* the cached
token, and that one argument is the whole of it: pyezvizapi refreshes from
the refresh token on a real 401, but when the refresh token is itself
refused it re-raises unless the client was given an account to fall back
to. That refusal is

```
Token expired, Login with username and password required:
{"meta":{"code":403, ...}}
```

which is what the academy hit once its session had been dead three months —
with the credentials sitting in `.env` the whole time, unused, because they
were only read on the *other* branch (no token at all). Nothing here makes
a network call, so the warm path is still two round trips.

A packaged build has no `EZVIZ_PASSWORD` baked, deliberately, so there it
passes None and behaves exactly as before — the security split is
unchanged. And a fallback login can still want an SMS code, which no server
can answer; that is reported as a sentence, and the remedy is the script
below.

**The first sign-in is not the app's job.** It can want an SMS code, and
nothing here is attached to a console to type one into — so the app uses
the session it caches and says so when there is none, and an interactive
login lives in a script.

**That script is `scripts/ezviz_signin.py`, and it imports the app rather
than reimplementing it.** `unlock_dl05_fast.py` — the standalone this was
ported from, and still what the protocol was worked out against — is a
second implementation of three things the app also has, and the two drifted
every way they could. It reads `.env` through python-dotenv while the app
reads it through `config.load_env()`, so a quoted value meant two different
things (the `EZVIZ_TERMINAL='"iphone"'` evening, under Configuration). It
resolves its token against the *current directory* while the app looks
beside `academy.db`, so the session landed wherever somebody was standing —
which `config.launch_dir()` exists to paper over. And it carried its own
copy of the terminal rule, which is how one account had the script picking
the phone and the app picking a Home Assistant terminal.

Every one of those is a way for the script to open the door and the app not
to, on the same account and the same laptop, and all three have been
reported. So the new one owns none of it: `config.load_env()` for the
settings, `config.ezviz_token_file()` and `door.bind_paths()[0]` for the
files, `door._fetch_bind_code()` for the terminal, and `--open` through
`access.door_target()` so proving a lock here proves the kiosk's button.
What it adds is the one thing `door._client()` deliberately cannot do:
prompt for the SMS code. `tests/test_ezviz_signin.py` asserts the
not-reimplementing, since that is the whole of why it exists.

**The standalone is kept working rather than deleted**, in `ezviz/` — which
is gitignored, so it is the academy's copy and not this repository's. Three
bugs were fixed in it and they are worth naming, because two are the same
ones the app had: it built its client from the token alone (so a dead
session could not recover, as above); its `.env` path was
`Path(__name__).resolve().parent.parent`, and `__name__` is the string
`"__main__"` when a file is run as a script, so it resolved against the
*current directory* and found the file only when launched from its own
folder; and it knew one lock. It now takes `--lock 1|2|<serial>`, has a
`--sign-in` that mints the session and the bind without unlocking, and
defaults both files to beside `.env` rather than beside the cwd. It is
still the thing the protocol was worked out against, which is why it is
kept at all.

**A packaged build does not read the file it writes** — `app_dir()` is the
folder holding the executable, and in a source checkout it is the repo
root, so the two are different folders on a machine that has both. The
script's last line names the two files to copy across, because arriving at
"no session is saved on this computer" with the file in plain sight is the
commonest way into this whole section.

**"No session" is two states with two different fixes, and saying only one
of them sent the academy after the wrong thing.** A freshly installed build
carries the serial and no session — that split is the whole point — so until
somebody copies `.ezviz_token.json` in beside the database there is nothing
to unlock with, and that is by far the commonest way to arrive here. The one
sentence this used to have, "run the unlock script once to sign in", is the
remedy for the *other* state: no session anywhere. It named a sign-in to
somebody whose session already existed, on the machine that had signed in.
`door._no_session()` tells them apart on whether the file is there at all —
missing says to copy it in (and offers the sign-in second), unreadable says
to copy it in *again*, since telling somebody to copy in a file they are
looking straight at explains nothing. Both name a path in `technical`, which
is the only thing that settles it from a console — the one that was found
when something was, and **every** place that was looked in when nothing was,
since the file is usually sitting in one of the others.

**A dot-less `ezviz_token.json` beside it is read too**, and that is about
Windows rather than about taste. The file arrives on the reception machine
by hand, and a name beginning with a dot is genuinely hard to produce there:
Explorer refuses a rename to `.ezviz_token.json` outright, and with known
extensions hidden a copied file can sit as `.ezviz_token.json.txt` with
nothing on screen to show it. Either way the kiosk says "no session is saved
on this computer" to somebody looking straight at the file they just copied
in. `door.token_paths()` is the list and the canonical name is always first;
the fallback is **read-only**, since the first unlock writes the canonical
name in `open_door()`'s `finally`, so a machine that started with the
dot-less one ends up holding both and the right one wins from then on.

**And the folder the app was started from, because that is where the script
leaves it.** `unlock_dl05_fast.py` defaults its session to
`./.ezviz_token.json` — relative — and that script is how the first session
gets minted at all, so on the machine where somebody ran it the file is
sitting wherever they were standing. "The script opens the door and the app
does not" came down to the two reading different files. `config.launch_dir()`
is the cwd captured **at import**, before `load_env()`'s `chdir`, which is
the only moment it is still knowable; `door._candidates()` is the canonical
folder then that one, crossed with the dotted and dot-less names, so
`token_paths()` is at most four entries with the canonical one always first.
In a source checkout the two folders are the same and nothing is added. A
session found anywhere but the first still converges: the `finally` writes
`config.ezviz_token_file()`, so the next start reads it from beside the
database.

**The bind travels with it.** `.bind` is named after the session file it
belongs to, so the pair the script wrote sits together wherever that was —
`door.bind_paths()` is therefore `token_paths()` with `.bind` appended, same
order, same read-only-but-the-first rule. Looking only beside the canonical
path meant re-fetching a bind the script had already proven, *and choosing a
terminal again while doing it*, which is the second way the two can diverge
on one account.

**Which is why `_fetch_bind_code()` skips a terminal named `hassio` as well
as its own.** That line was in the script and was dropped in the port as
incidental; it is not. It names a Home Assistant integration's terminal
rather than a phone, and the lock refuses a bind naming one exactly as it
refuses a bind naming us — so an account carrying one had the script picking
the phone and the app picking the integration, on the same account, with
only `code 10002`-shaped rejections to go on. Both exclusions fall back to
the full list rather than leaving nothing: a door that might open beats one
that cannot.

**`GET /api/access/door` names the file it is looking for**, which is the
other half of the same hour. The path existed only in `technical` — which
the kiosk deliberately never shows — and on the startup banner, which a
double-clicked binary scrolls past; so "it says there is no session and the
file is right there" had no way to be settled from the screen. The route
answers `configured`, `library` (can this interpreter import `pyezvizapi`),
`token_file`, `also_accepted`, `using` (which of them
the session is actually being read from, or empty), `bind_file` (likewise,
or `"env"` for `EZVIZ_BIND_CODE`) and `session` (the problem sentence, or
empty), and opening that URL in the browser is now the whole diagnosis.
`using` and `bind_file` are the two that settle a script-works-app-does-not
report: either they are on the same two files or they are not. The
session's and the bind's *contents* never leave — a path is not a
credential, both of those files are, and this server answers on 127.0.0.1
only.

**An expired session is said rather than discovered at the counter.**
`door.session_expiry()` reads the `exp` claim out of the cached session —
it is a JWT and the claim is in the clear, so this is a base64 decode and
no verification of anything; EZVIZ signs it and only EZVIZ checks it. It
matters because `session_problem()` used to ask only whether the file
*loaded*: the academy's laptop ran for nearly three months on a session
that expired on 5 October, printing "using the EZVIZ session in ..." every
morning while the kiosk said "Could not reach EZVIZ", with nothing anywhere
naming the one fact behind both.

It is a **warning, not a refusal** — the library renews from the refresh
token on a real 401, so an expired session often still works, and when it
does not this is the sentence that says why. It **fails soft at every
step**: a token shape it does not recognise returns None and the banner
says nothing, which is exactly the old behaviour. Putting "your session
expired" on a screen for a session that is fine would be worse than the
silence it replaces. The banner distinguishes the two remedies, the same
split `_no_session()` makes: a missing session is copied in, an expired one
is already sitting there and telling somebody to copy in the file they are
looking at explains nothing.

**The startup banner reports it, and the launchers cannot.** `start.sh` and
`START.bat` check for the *library*, which is about the environment they
built — but the machine that matters double-clicks a binary and runs
neither, so a check living there never runs where it is needed. The first
anyone heard of a missing session was an amber line under a client's
verdict, with the client standing at the counter. `server.py`'s lifespan
asks `door.session_problem()` — the same question `_client()` asks, so the
two cannot drift — and prints one line naming the path it looked at, or,
when there is a session, which of the four files it is using. It never
blocks the start: a door-less install is a legitimate one. A source
checkout with `EZVIZ_EMAIL`/`EZVIZ_PASSWORD` in `.env` can mint its own
session on the first unlock, so it says nothing there.

### Taking the payment at the desk

**UPDATE PLAN appears on exactly one refusal**, the unpaid one above, for
the same reason RENEW PLAN appears on exactly one condition: a button that
can show up for a reason nobody can name is worse than no button. A revoked
card or a frozen plan is not fixed by a payment, so neither gets it.

It opens the plan the scanned card just proved. Every field the profile's
Edit offers is there except two the kiosk cannot answer: **the class**,
which is the card's own and whose correction belongs on the profile, and
**the session ticks**, because the dates follow from STARTS ON and SESSIONS
through `access.sessions_from_start()` — the same rule the profile's forms
use. That is what keeps the kiosk pickerless, which is the whole reason the
renewal above chooses dates rather than offering them.

**Putting a date in PAID ON checks them in, and the kiosk does that by
asking to be scanned again.** `doPlanUpdate()` saves, then calls
`/api/access/lookup` and renders the answer through the ordinary `show()`
path — so the verdict, the automatic check-in, the deduction, the
60-second Undo and the day's count are the real ones rather than a second
implementation of them. `POST /api/access/plan-update` deliberately checks
nobody in for that reason; saving a payment and spending a session stay
separate, exactly as selling a plan and spending one do.

**By client id, not by the token just scanned.** A change to the session
count or the end date reissues the card, which revokes the token in their
hand — re-verifying with it would answer "revoked card" to somebody who has
just paid.

**Saving still unpaid is a real answer**, not a half-finished save: the
plan stays unpaid, nobody is checked in, and the screen says so rather than
pretending otherwise. The next scan refuses them again for the same reason.

**The card is left alone when only the money changed**, which is the common
case here. Issuing revokes the card in the client's hand and there is no
reason to do that to somebody who has just paid; the card prints the
session count and the end date, a payment changes neither, and `paid_on` is
deliberately not on the card at all. A change that *does* move those two
reissues it, and the kiosk says so.

**"Next class" is scoped to the card being held.** `_client_payload()` takes
the credential's `class_id` and filters the lookup by it. A client taking
Ballet and Flexibility was shown whichever came first across both, so the
Ballet card could answer with a Flexibility date — true, but not the
question asked. A member-number lookup names no class and still spans
everything.

### One card per class

`credentials.class_id` decides which *plan* a scan spends. A client holding a
Ballet card and a Flexibility card gets the right session either way, and
presenting the wrong card for today returns "No session booked today for
Flexibility" rather than silently checking them into the other class.

Note it is the plan's class, not the session's: a slot moved to another
class's session (see the correction rule above) is still found by the card of
the plan that paid for it.

The printed card **spells the month** (`11 Sep 2026`), converted by
`cards._card_date()` at the moment of drawing. Everywhere else — the database,
the API, every screen — the date stays ISO, which sorts and cannot be misread;
the card is the one place a date leaves the system on paper, to be read by a
person. Do not push the conversion any further back than the card, and do not
put a numbered month back on it: `11-09-2026` reads as September to half the
world and November to the other half, and the card is exactly the artefact
handed to someone who does not know which convention printed it. The month is
abbreviated rather than written out because the card sets it beside the
session count at the same size, and `11 September 2026` only fits by shrinking
until the two columns stop matching.

The member number and the three figures under the QR (session count, end
date, studio) are deliberately set large: reception types the number in when
the scanner and camera are both unavailable, and the other three are what a
client asks about while standing at the desk.

**The studio is the third of them, and it is the class's room, not a
session's.** A card is a snapshot of a plan, and the sessions behind one can
sit in different rooms — a makeup class moved for an evening. The class is
the answer to "where do I go for this", which is the question somebody reads
a card to answer, and on a card that now names two studios it is not
guessable. `access.issue_card()` carries it (`studio_name`), because the card
cannot read it for itself; that is one extra read by primary key, on a button
press rather than a page anybody waits through. A room keeps its own name
minus the word the label already carries, so "Studio 2" under STUDIO prints
as `2` — a room renamed to something else prints in full, because then the
label is the only thing saying what kind of thing it is.

**The three columns are unequal, and each value is centred in its own.**
A spelled date is eleven characters and a count is at most three, so equal
thirds would leave the date shrinking to fit between two half-empty columns
— and shrinking by a different amount per machine, since the serif is DejaVu
on a developer's Linux box and Georgia on the reception laptop. The width
goes where the content is (`cards.FOOTER_WIDTHS`, 20/56/24), measured against
the widest value each column can actually hold with about a tenth spare for a
wider font. `tests/test_card_art.py` asserts that, taking the date from
`_card_date` itself rather than guessing a string: the first version of that
test measured a spelled-out month the card never prints, and passed while the
real widest date overflowed by 6px.

**The word after the number is gone, and that is what made three fit.** The
count used to be drawn as `12` plus a smaller `SESSIONS` beside it — which
the label directly above already says. Two columns had room for the
repetition; three do not. Dropping it keeps the figure at full size, which
was the whole point of splitting it off a fitted `"12 SESSIONS"` string in
the first place: fitted, it was the only value on the card that shrank, and
the figure a client actually asks about came out visibly smaller than the
date beside it.

**The card carries its own fonts** (`static/fonts/`, committed, bundled into
the packaged builds by `academy.spec`'s existing `datas` entry). Each role
used to fall back through a list of Linux, Windows and macOS paths, so the
same client's card came out in DejaVu on a developer's Linux box, Georgia on
Windows and Georgia or Menlo on a Mac — three different cards for one
academy, with every typographic decision here (what fits a column, what has
to shrink, how the two footer figures line up) silently retuned by whichever
machine printed it. The system paths are still listed underneath as a safety
net for a checkout missing the folder, not as a choice. DejaVu because the
design was drawn against it and its licence allows redistribution.

**One typeface does the lettering, one does the member number.** Everything
made of letters — the card's labels, the token, the footer line — is set in
the same serif as the client's name, so the card reads as one printed piece
rather than a form. The member number keeps its mono face and the accent
colour: it is the one value on the card that gets *typed in* (see above), and
a face where 0 and O cannot be confused is worth the break in the family. The
two figures under the QR are letter-spaced the way that number is — same
treatment, not the same font or colour — so the card's figures read as
belonging together.

**The logo must stay a transparent PNG.** `build_card()` composites it with
its own alpha so the card's paper shows through, and the kiosk's idle screen
shows the same file. `static/logo.png` once shipped as opaque RGB, so what
the card actually printed was a white rectangle on off-white paper, edged top
and bottom by the thin black scan lines in the original file. Replace the
logo only with a PNG that already has alpha —
`tests/test_card_art.py::test_the_logo_is_a_transparent_png` is what makes
that a failure here rather than a discovery on a printed card.

**The knockout method changed with the logo, and the old one would have
ruined this one.** The purple artwork was keyed out by flood-filling the
*colourless* pixels inward from the border: every part of that art was
saturated, so the flood spared the white lettering inside the purple panel,
which a blanket knockout would have punched through to the paper. The new
mark is black line art — it has **no** saturated pixel anywhere, so that
rule would have erased all of it. It is keyed on brightness instead
(`alpha = 255 - luma`), globally rather than flooded from the border,
because this artwork has no white *part*: the counters of the M and the B
are background, and a flood that spared them would leave faint white boxes
on the card's paper. Anti-aliased edges survive, since partial ink becomes
partial alpha.

**And the logo is now fitted rather than resized to fixed numbers.** It used
to be forced to 175x178 with a comment saying a logo of a very different
shape would be stretched — and the next one was: the new lockup is 1.64 wide
to 1 tall where the old was square, which that resize would have squashed to
56% of its width. `cards.LOGO_MAX_W/LOGO_MAX_H` is a box it is fitted inside,
holding the height the rest of the card's vertical rhythm is built on and
letting the width follow the art, so the next replacement is a file swap and
not a layout job.

Cards are rows, not files — `build_card()` returns the PNG's bytes and
`images.store()` keeps them under the class slug, which is what lets two
cards coexist for one client. `cards.class_slug()` derives that slug and is
the only place that does: the client profile builds the download and print
links from it, and a second copy of the rule drifting from this one is a dead
link on the one screen that has to work.

### What a scan shows

`access._client_payload()` supplies the context, and it is deliberately
generous — the receptionist has a few seconds with a person in front of her,
and that is the only moment "expired last week" or "three absences" is worth
anything. Looking it up afterwards never happens.

The **photo is the largest element on the screen**. It is the real control
against a screenshotted card being passed between friends; a signature check
cannot tell you the person holding the phone is the member.

Denials carry the profile too, where the client is known — reception needs to
know *who* was refused and why, not just that something failed. `verify()`
looks the client up **before** the revoked-card check for exactly this
reason: every reissue leaves an older card in circulation, and answering one
with a blank panel headed "Unknown card" told reception the person in front
of them was a stranger rather than someone holding last month's card.

**Both kinds of note are on the screen** — the client's own (about the
person) and the one on the plan being spent (about that purchase), shown as
two labelled blocks rather than run together. Same reasoning as everything
else here: the note is worth something in the few seconds the client is
standing at the desk, and worth nothing at all afterwards, because nobody
looks one up.

## Hardware status

Not yet purchased. Requirement: 2D **imager** (never "laser" — a laser scanner
physically cannot read QR), USB HID keyboard mode, must read a phone screen at
~60% brightness at an angle.

- U-POS UP-888 Pro — preferred. Presentation style, large window.
- U-POS UP-868 — cheaper, narrower aperture.
- Honeywell MS7820 Solaris — **rejected: 1D laser, cannot read QR.**
- Upgrade path if screen reading disappoints: Zebra DS9308.

## Known gaps / next up

- [ ] No manual balance-adjustment endpoint. Archive-restore now exists for
      all three of instructors, classes and clients — see the Deletion
      policy section above. An `admin_routes.py` once had both a restore
      route and the balance adjustment, but it was never mounted into
      `server.py` — dead, unreachable code from the pre-authentication
      version of the app, deleted rather than wired in. Building the
      balance adjustment for real is separate feature work against the
      current model.
- [ ] Ballet prices. The ballet roster's PAID column only ever says "yes", so
      those plans import unpriced and the month's revenue figure counts
      flexibility alone. `month_intake()` still returns `mo_unpriced` — the
      count of plans with no price — but the dashboard no longer shows it,
      so that figure is now reported nowhere and the month's revenue reads
      as a clean total while half its plans carry no amount at all. Either
      the sheet starts recording the amount, or the fee goes on the class,
      or the count comes back onto the screen.
- [ ] The unpaid rule is one session of trust for everyone. There is no
      per-client exception and no way to extend it from a screen —
      `access.UNPAID_GRACE_SESSIONS` is a constant. If the academy ever
      wants "this family always pays at the end of the month", that is a
      field on the client, not a bigger number here.
- [x] **`BK5433491` -- the lock on the room now called Studio 1 -- opens.**
      It was never the route, the serial, the session or the library: it
      refuses every bind but one, and the one it accepts is the *second*
      real phone on the account, which nothing in the app could reach
      because the pick took the first and the fallback took a Home
      Assistant terminal. `scripts/ezviz_unlock_probe.py` found it with
      somebody watching the bolt, which is the only authority there is --
      see the watched table in the door section, and `door.ranked()` for
      the one-list fix. It stays on this list as a **fixed** entry for the
      thing that is still true: **nothing in this app can tell an accepted
      request from an open door**, so every "proven" fact here has to come
      from a person at the lock, and two earlier versions of that table did
      not.
- [ ] The door has no audit trail, and the cost of that turned out to be
      higher than this entry used to claim. `access_events` records the
      scan and the check-in; whether the lock physically opened does not
      appear anywhere. The old reasoning was that it is "a hardware
      outcome the receptionist is watching in real time" -- which is true
      of the bolt and false of the *record*, because with nothing stored
      and nothing printed, a lock reporting OPENED while never opening
      survived for weeks and was found by a person standing at a door. A
      success now at least names its rung on the console (see the door
      section); storing it is still not done, and the one thing it would
      answer is "did the door actually open for her on Tuesday".
- [ ] The door depends on the internet and on EZVIZ's cloud staying up,
      which is the one place this app does. Nothing here queues an unlock
      for later: an unlock that arrives late is worse than one that never
      arrived, since the person it was for has gone.
- [ ] Rotating phone tokens: `access.py` has the `kind='phone'` path with a 90s
      freshness window, but nothing generates them client-side.
- [x] The end-of-session event runs in-process. If the laptop is off
      overnight the backlog is worked at the next start, which is fine — and
      **there is a record of when a slot was marked absent**:
      `bookings.settled_at`, written by the event and shown on the session
      roster. See the bookings bullet in the data model. What is still not
      recorded is when the session *ran* beyond its own
      `starts_at`/`ends_at`, which is enough to read the two against each
      other. The cost of the event being the only mechanism is that nothing
      covers for it if the watcher task stops: it catches its own exceptions
      and retries in a minute, which is the whole of the belt and braces.
- [ ] No migration from the pre-bookings schema. Three tables were replaced at
      once, so an old `academy.db` must be re-seeded rather than upgraded.
- [ ] Nightly SQLite backup + a *tested* restore.
- [ ] The MongoDB backend has never run on the reception laptop, only
      against Atlas from a developer machine. `MB_DB_BACKEND` stays
      `sqlite` there until someone has a reason to change it and has
      thought about what happens when the internet drops.
- [ ] `migrate_to_mongo.py` has been run against a synthetic database, not
      against the academy's real one. Do that on a *copy*, and check a
      previously printed card still scans before trusting it.
- [ ] The Mongo half of the suite takes eight minutes or more against Atlas,
      almost all of it round-trip latency -- measured at a 1,344ms median
      from Alexandria, not the ~100ms this once assumed. It is opt-in
      (`MB_TEST_MONGO_URI`) for that reason, and note that a URI sitting in
      `.env` opts *every* `pytest` run in, since conftest reads `.env` the
      way the app does. `pytest -k sqlite` is the fast half.
      A local replica set would be faster if this starts getting run often.
- [ ] **The latency itself is the unfixed problem.** Cutting round trips got
      a reception scan from 2.1s to 1.1s, the client profile and the class
      page from ~1.5-1.75s to ~0.5s, the timetable from 1.0s to 0.25s and
      the dashboard from 2.2s to 1.4s -- but each trip still costs on the
      order of 100ms on this link and has been measured over a second on a
      bad one, so a screen needing a dozen of them is still slow in a way no
      further query change fixes. The two things that would actually fix it
      are moving reception back to `sqlite` (what this document already
      prescribes, and what keeps it working with no internet) or moving the
      cluster to a region near Alexandria. Neither is a query change. The
      one structural lever left is running a page's independent reads
      concurrently, which is deliberately not taken -- see the end of "The
      admin screens, same finding" under "Round trips are the unit of cost".
- [ ] Dated deadlines this repository is carrying, so they are in one
      place: **GitHub drops the x86_64 macOS runner in August 2027**, which
      just removes a row from `build-macos.yml`'s matrix (and ends Intel Mac
      support with it). Node 20 was removed from the runners on 23 September
      2026 and is already handled -- see the deprecation note in the Files
      section. `.github/dependabot.yml` plus the monthly canary job are what
      should surface the next one without it being on this list first.
- [ ] Auto-start on boot, and disable laptop sleep / lid-close suspend.
- [x] **The machine's clock is load-bearing, and the app now says when it
      is wrong** — see "The clock is checked against the browser's" below.
      It stays on this list as a *fixed* entry because the cost of
      forgetting it is high: `db.now()` is `time.time()` on whatever machine
      runs the app, and a clock an hour fast is four wrong answers at once,
      every one of which reads as a bug in the code rather than as a clock.
      What is still not done is correcting for it, and that is deliberate —
      an app that silently compensated for a wrong clock would write
      attendance at times that never happened.
- [ ] Key rotation: single secret. Changing it kills every printed card at once.
      Needs an accepted-keys list with an overlap window.

## Transactions

**`isolation_level=None`, and every write names its own boundary with
`db.tx(conn)`.** sqlite3 used to manage transactions itself — one opened at
the first write and closed at whatever `commit()` came next — so a boundary
was wherever a commit happened to sit rather than where anyone had decided
it should be. There were 46 `conn.commit()` calls and no `rollback()`
anywhere: a failed multi-statement write was undone only because closing a
connection discards an open transaction. That worked, but by accident.

```python
with db.tx(conn):
    conn.execute(...)
    conn.execute(...)
```

**It is re-entrant**, because the calls genuinely nest —
`swap_and_check_in()` calls `move_booking()` and `check_in()`, and
`settle_due_sessions()` calls `lift_expired_freezes()`, which calls
`unfreeze_plan()` once per due row. The outermost block owns the
transaction; inner ones are no-ops. Nesting is detected through sqlite3's
own `in_transaction`, since a `Connection` cannot carry attributes.

**There are no savepoints, deliberately.** An inner block that raises rolls
the whole outermost transaction back. Nothing here half-succeeds on purpose.

**`BEGIN IMMEDIATE`, not `BEGIN`.** It takes the write lock at the top of
the block rather than at the first write, which is what serialises a
read-then-write: `book()` counts a plan's bookings before inserting one, and
`create_session`, `edit_session` and un-cancelling all check the slot is
free before writing into it.

A single statement outside a block autocommits, which is what a lone read or
a one-row update wants anyway. **But a bulk insert outside one is a separate
fsync per row** — that is why `seed.py`'s phases and the test fixture are
each wrapped.

`access.refresh_expiry()` still does not commit. That used to be an
invariant held by a comment; it is now structural, since it is always called
inside a caller's block.

## Configuration

`config.py` owns both "where do the files live" and "which database".
**Nothing in it is a module constant** — every value is a function, read
when asked for. `db.py` used to bind `DB_PATH` at import time and
`server.py` read `.env` in its FastAPI *startup event*, which runs long
after `import db`; harmless while the value was a literal, and fatal once an
environment variable decides which implementation gets constructed.

`import config; config.load_env()` is the **first statement** of `server.py`
and `run_app.py`, above `import db`. It also does the `chdir`.

| | default | |
|---|---|---|
| `MB_DB_BACKEND` | `sqlite` | `sqlite` or `mongo` |
| `MB_SQLITE_PATH` | `academy.db` | relative to the app folder |
| `MB_MONGO_URI` | — | required when the backend is mongo |
| `MB_MONGO_DB` | `mb_ballet` | |

All `MB_`-prefixed, because `load_env()` sets any `KEY=VALUE` it finds and
must not collide with something already on the machine. Real environment
variables beat the file. See `.env.example`.

**Surrounding quotes come off the value** (`config._unquote()`), and leaving
them on cost an evening. The door answered

```
EZVIZ_TERMINAL='"iphone"' matched no bound terminal
```

with the setting sitting in `.env` looking exactly right. The quotes are not
a typo: `unlock_dl05_fast.py` — the standalone script the door was ported
from, and the thing people copy their settings out of — documents them that
way, and it reads `.env` through **python-dotenv, which strips them**. So one
file meant two different things to the two programs, and the terminal was
merely where it showed. It is not the only setting it reaches: a quoted
`ENTRY_SECRET` signs every card with a key two characters longer than the one
written down, and a quoted Mongo URI is not a URI at all — both fail in ways
that name something else entirely.

Matching single or double quotes only, and deliberately nothing cleverer:
dotenv also expands `\n` and `\"` inside double quotes, and an Atlas password
containing a backslash is likelier here than a value wanting an escape. An
unbalanced quote is left exactly as written rather than half-removed, `KEY=""`
is empty (so a quoted-empty serial is still "no door", not a two-character
one), and inline `# comments` after a value are still part of the value.
`academy.spec::_read_env` carries the same three lines — that is the
"keep the two in step" duplication below, and `tests/test_bake_env.py` asserts
both sides strip identically.

**One consequence worth knowing before upgrading**: if a `.env` has had
`ENTRY_SECRET="..."` *with* quotes while cards were being printed, those cards
were signed with the quoted string and will stop verifying once this strips
them. Reissuing is the fix, and it is the same one-way cost as changing the
secret.

**`mongo` with no URI raises at startup — it never falls back to SQLite.** A
silent fallback means reception writing a day of attendance into a local
file nobody looks at again.

Two bugs this replaced, both of which would have bitten the moment a second
key lived in `.env`: the file was only read when `ENTRY_SECRET` was unset
(so on a machine where the secret is exported in the shell — which is what
this document tells you to do — every other setting was ignored), and
provisioning a generated secret opened it with mode `"w"`, truncating it.

### There is one `.env`, in the source folder

A packaged build does not read one and cannot write one. `academy.spec`
parses this folder's `.env` at build time and writes the key/values into a
generated `build/baked/_baked_env.py`, which is compiled into the bundle;
`config._baked()` is its only reader, and `load_env()` applies it —
`setdefault`, so a real environment variable still wins — **instead of**
opening a file when `sys.frozen` is set.

Three refusals hold that shape in place, all of them structural rather than
remembered:

| where | what it refuses |
|---|---|
| `academy.spec` | a build with no `.env`, or an empty `ENTRY_SECRET` |
| `config.set_env_value()` | any write to `.env` from a frozen process |
| `server.py`'s startup | provisioning a secret when `sys.frozen` is set |

**Why it had to stop being a file beside the exe.** `app_dir()` is the folder
holding the executable, so a build looked for `.env` in `dist/`, found none,
and `server.py` generated a fresh random `ENTRY_SECRET` into a second file
nobody knew existed. That build then signed cards with a key the source tree
had never seen, and rejected every card the source tree had already printed —
with nothing on screen to suggest it, because provisioning is what a healthy
first run does too.

The consequences, both deliberate: the `.env` parser now exists twice (in
`config.load_env()` and `academy.spec::_read_env`, since the spec runs before
anything of the app is importable — **keep the two in step**, which
`tests/test_bake_env.py` now checks), and every setting in this folder's
`.env` is embedded in any binary built from it, the Mongo URI included. The
two exceptions are the door's `EZVIZ_PASSWORD` and the test suite's
`MB_TEST_MONGO_URI`, each dropped with a printed line saying so — see the CI
note in the Files section for why those two and nothing else, and for why
`EZVIZ_EMAIL` is not among them. A generated module rather than a `datas` entry because
`datas` unpacks to `sys._MEIPASS`, a real directory on disk while the app
runs.

`.github/workflows/build-macos.yml` builds from a checkout, which has no
`.env`, so it writes one from an `ENTRY_SECRET` **repository secret** before
packaging and fails loudly when that is unset. It must match the local one,
or a CI binary rejects every existing card.

`START.bat` and `start.sh` still generate a `.env` when there is none — in
the repo root, which is the one this section is about.

## Testing

```bash
pip install -r requirements-dev.txt
pytest
```

`tests/` replaced three root-level scripts that ran against the live
`academy.db` **and wrote to it**. They also looked their subjects up in it —
"a client holding two cards", "a plan of 12+ sessions not already frozen" —
which made them unrunnable without the academy's own workbooks and meant a
test could pass or fail depending on which term had last been seeded.

`tests/fixtures.py::build_academy()` constructs those shapes on purpose
instead, into a throwaway database per test. It writes with plain SQL rather
than through `access.py`: a fixture built out of the functions under test
cannot fail independently of them.

The `conn` fixture points **config** at the temp file rather than passing a
path around. That is what makes the `api/` layer testable at all — route
handlers call a bare `db.connect()`, so before `config.py` any test touching
one reached for the real business record.

Two things the fixture guards, because both have already bitten:
- neither recurring session series may land on today, or a scan matches
  whichever session is nearer the clock and the suite passes or fails by the
  hour it runs at;
- `sessions.ends_at` must never disagree with the columns it is derived
  from.

`@pytest.mark.sqlite_only` marks the tests that introspect `PRAGMA
table_info` and `sqlite_master`. They describe the backend rather than the
app and do not port to a document store.

## The repository

**The backend is a configuration choice.** `MB_DB_BACKEND=sqlite` (the
default, and what the reception laptop runs) or `mongo`. Nothing outside
`repo/sqlite/` contains SQL -- `access.py`, every router, `seed.py` and the
tests all speak the interface.

Two tiers, with a boundary that is structural rather than a matter of
discipline:

**Tier one, twelve primitives** (`repo/base.py`): `get`, `find`, `find_one`,
`count`, `exists`, `distinct`, `insert`, `insert_many`, `insert_ignore`,
`update`, `update_where`, `delete`, `delete_where`. Single-collection only.
The signatures make a join *impossible to express*, so "anything harder
belongs in a named method" does not depend on anyone remembering it. About
half the app's queries are this shape and need no method of their own.

**A port method is declared on the ABC its implementations inherit**, and
that is now checked rather than assumed. `repo/ports.py` is not one ABC but
nine -- `SessionsPort`, `ClassesPort`, `BookingsPort`, `ClientsPort`,
`AccessPort`, `PlansPort`, `InstructorsPort`, `EventsPort`, `ShopPort` --
and
`repo/mongo/ports.py` mirrors them one class each, while `repo/sqlite/`
answers the lot from one flat class. So an `@abstractmethod` added to the
wrong one of the eight is satisfied by SQLite and leaves **MongoRepo
abstract**, which Python reports only when something constructs it:

```
TypeError: Can't instantiate abstract class MongoRepo without an
implementation for abstract method 'plan_slot_times'
```

Nothing in the ordinary suite constructs it -- the Mongo half is opt-in
behind `MB_TEST_MONGO_URI` and normally skipped -- so the first thing to
notice was a packaged `mongo` binary dying at startup in CI, a whole
PyInstaller build later on a runner billed at 10x.
`tests/test_backends_complete.py` asserts `__abstractmethods__` is empty for
both backends, which needs no database, no URI and no network, and
`build-macos.yml` asks the same question in one line before it packages.
When it fires, the method is usually implemented -- on a class that does not
inherit from the ABC the declaration went on.

**Tier two, named business questions** (`repo/ports.py`): everything that
joins, aggregates, has a computed predicate, or is a compare-and-swap, named
for the question the app actually asks. `repo/sqlite/ports.py` answers them
with joins; `repo/mongo/ports.py` answers the same questions with a few
`$in` fetches joined in Python. **The contract is the dict that comes back,
not the shape of the query** -- `tests/test_parity.py` is what enforces that.

> **The governing rule: the interface is written in the weaker backend's
> vocabulary, and SQLite implements downward into it.** MongoDB cannot do
> `ORDER BY ABS(x - ?)` or a five-table join without becoming unreadable;
> SQLite can do everything MongoDB can. Nothing in the interface quotes SQL.

The filter dialect is deliberately Mongo-shaped: `{"f": v}`,
`{"f": {"lt": x}}`, a top-level `"$or"`. No nesting beyond that, no
field-to-field comparison, no computed values. A question needing one of
those is a port method. That limit is the point -- it is what stops a caller
building a query the other backend cannot answer.

### Three things that are not negotiable

**Integer ids, on both backends.** `tokens.py` packs `client_id` as a
**uint32** into every card already in a client's hands; the client id *is*
the printed member number reception types in when the scanner is down; and
it is in filenames on disk. MongoDB `_id` therefore holds the integer
itself, minted from a `_counters` collection with `$inc`. SQLite's
`AUTOINCREMENT` and that counter agree **only because neither reuses a
number** -- drop `AUTOINCREMENT` and a hard-deleted client's id is reissued
to the next person, and a printed card in a drawer belongs to somebody else.
`tests/test_sqlite_schema.py` asserts the keyword is still there.

**Dates stay exactly as they are.** Epoch integers for moments, ISO
`YYYY-MM-DD` strings for calendar days -- in the documents, on the wire,
everywhere. Not BSON `Date`: this app has no timezone concept (`date.today()`,
`datetime.combine(d, time.min).timestamp()`), and BSON dates are UTC-anchored,
so a freeze entered at 23:30 Cairo would land on the wrong day.

**Null and missing are the same thing in SQLite and different in MongoDB**,
and the differences are silent:

```
{"f": None}                   matches explicit-null AND missing
{"f": {"$ne": None}}          matches neither
{"f": {"$lt": "2026-01-01"}}  MATCHES null      <- no SQL counterpart
```

That last one sits one line from `lift_expired_freezes()`'s
`frozen_until <= today`: on MongoDB it would unfreeze plans that were never
frozen, on one backend only, invisibly. Two things guard it, both structural
rather than remembered:

- `repo/mongo/schema.py` declares every field, and **every insert writes all
  of them, even when null** -- so "missing" is a state that cannot occur. It
  is also the MongoDB counterpart of `db.migrate()`'s `ALTER TABLE ... ADD
  COLUMN`: SQLite backfills a new column at write time, this backfills at
  read time.
- `repo/mongo/filters.py` adds `$ne: None` to any range comparison on a
  nullable field, automatically.

Aggregates always return `0`, never `None`: SQL's `SUM` over no rows is NULL
and MongoDB's is no group at all.

Every sort ends with the primary key as a tiebreak, because SQLite falls back
to rowid order and MongoDB to natural order, and two backends returning equal
rows in different orders would make the parity tests compare lists that were
never promised to match.

### Round trips are the unit of cost

On a local SQLite file an N+1 is invisible. Against Atlas each round trip is
about **100ms measured from a good connection -- but measure it, do not
assume it.** From Alexandria to the eu-central-1 (Frankfurt) cluster the
median was **1,344ms**, with a 16-second connect and a 20-second worst case;
ICMP to the same host averaged 392ms with a 525ms standard deviation. At that
figure a page costing twenty round trips is half a minute, and the only
number that helps is the count.

`access.plan_states()` answers for many plans in **one** query via
`repo.plan_rows()` -- the subscription, its class and its booking counts
together -- and `plan_state()` is a one-element call into it so the two
cannot drift. It was three, which is three round trips even for the single
plan the reception scan path asks about with a client standing at the desk.
`plan_counts_bulk`, `attendance_counts`, `card_counts_bulk`,
`taught_totals_bulk`, `active_plans_for` and `last_session_ts_bulk` exist for
the same reason; `access.refresh_expiries()` is the bulk counterpart of
`refresh_expiry()`, for the paths that delete bookings for many plans at once.
**`tests/test_query_budget.py` asserts that the dashboard, the clients list,
the classes list, a class page, a client profile, an instructor profile, a
reception scan, repeating a term and a bulk delete do not grow a query per
row** -- it is the only thing that stops this regressing. It also holds the
end-of-session event: that a read costs nothing for it at all, that firing
it for one session is a fixed number of calls, and that a backlog does not
grow a query per booking. Its `Counted.excluding()` exists because SQLite's `insert_many`
is documented as N separate INSERTs while MongoDB's is genuinely one round
trip; counting the decomposed inserts would make a batched write look
unbatched on SQLite alone.

`insert_many()` is not a convenience either: it allocates a block of ids with
a single increment, so selling a plan (twelve bookings) or repeating a term
(up to ninety-six sessions) costs one round trip rather than one each.

**The scan path is the one with a person waiting for it**, so it is measured
in whole seconds rather than in round trips. A member-number lookup against
the Frankfurt cluster took **2.1 seconds**; it is **1.1** now, and nothing
about what it decides changed. Four things were wrong with it, and three of
them are the same mistake:

- It asked four port methods -- `client_day_bookings`, `recent_attendance`,
  `next_booked_session` and `client_totals` -- and every one of them re-read
  the same client's bookings and re-joined the same sessions behind them.
  Thirteen round trips to answer four questions about rows already in hand.
  `repo.client_bookings()` is the one read now and `access.py` decides all
  four from the list in Python; on MongoDB it is a single `$lookup`
  pipeline, written the way `plan_rows()` is.
- `active_plan()` was called twice for one scan -- once to build the
  payload, once in `_decide()` to check the plan was not frozen, with the
  same client and the same class both times. `_decide()` is handed the plan
  its caller already has.
- the sweep read the frozen plans, then `lift_expired_freezes()` read them
  again, narrowed. One read, passed in -- which `settle_due_sessions()` still
  does, and it passes them down to every session in a backlog rather than
  re-reading per session.
- `_log()` wrapped its single insert in a transaction, and on a document
  store a commit is its own round trip. A lone statement autocommits, which
  is what this section already says it wants; inside `swap_and_check_in()`'s
  block it still joins that block, because `begin()` is re-entrant.

MongoDB's `settle_absences()` was also reading the id of **every finished
session in the academy** and sending the list back as an `$in`, on a query
that ran before every read that touches attendance -- a payload growing with
the whole history, on the path a client waits through. That whole shape is
gone: `settle_session_absences()` names one session, so it is one
`update_many` with no `$lookup` and nothing that grows at all.

What was left after that was the sweep itself, about a third of the
remaining time, and it is now **zero** on every read rather than cheap on
most: reads settle nothing, because the end-of-session event does it at the
moment it happens. See "A session's no-shows are written off by an event"
above.

### The admin screens, same finding

The scan path was the first place this was measured and not the only place it
was true. Every admin screen paid the same two costs: the sweep at the top of
nine read endpoints (gone entirely now — see the end-of-session event), and
`repo/mongo/ports.py` fetching one `$in` per table it joins to. Measured against the Frankfurt cluster, route functions called
directly:

| screen | was | now |
|---|---|---|
| `/api/dashboard` | 2194ms / 20 trips | 1399ms / 12 |
| `/api/classes/{id}` | 1751ms / 16 | 508ms / 7 |
| `/api/clients/{id}` | 1490ms / 18 | 529ms / 7 |
| `/api/clients` | 1189ms / 8 | 809ms / 4 |
| `/api/sessions` | 1010ms / 8 | 265ms / 1 |
| `/api/classes` | 920ms / 6 | 837ms / 6 |
| `/api/instructors/{id}` | 906ms / 11 | 526ms / 7 |
| `/api/instructors` | 582ms / 6 | 172ms / 2 |
| `/api/sessions/{id}` | 743ms / 10 | 328ms / 6 |

A reception scan is 0.58s, from the 1.1s it was — and there is no longer a
dearer "first scan after a write" case, because the sweep that made one is
gone from that path entirely.

**Those trip counts are now the high-water mark rather than the figure.**
Each of the rows above still paid for the sweep at the time it was measured,
which is four round trips on the first load of every screen. On SQLite,
measured since: dashboard 12, client profile 7, class page 5, instructor
profile 6, reception scan 7. The Mongo column has not been re-measured —
`tests/test_query_budget.py` carries the arithmetic and says which of its
ceilings is measured and which is reasoned.

**The dashboard's figure above is stale in the cheap direction now.** It
gained two round trips with the day-scoped figures (one `plan_slot_times()`,
one `takings()`) and then lost three when the attention list moved to Cards
& renewals: `active_plans_with_clients()`, `plan_rows()` behind
`plan_states()`, and `plan_slot_times()` with it.
`tests/test_query_budget.py`'s ceiling went 19 -> 21 -> 18, and its comment
says which of those is measured and which is arithmetic. The timings have
not been re-measured against Atlas since; the trip counts have, on SQLite.

**Pagination was considered and is the wrong tool.** The academy holds 254
clients, 402 sessions and 1,144 bookings; a page that fetches 402 rows in one
trip is already optimal, and one that fetches 40 in eight trips is not. The
unit of cost is the round trip, which is what this whole section is about.

What changed, beyond the sweep:

- **The client profile read the same client's bookings twice.**
  `client_upcoming` and `client_history` were separate port methods, each a
  fetch of the bookings plus an `$in` per table behind them — eight round
  trips to ask twice about one list. `api/clients.py`'s `get_client` reads
  `repo.client_bookings()` once and derives both, the same split `access.py`
  makes for the scan payload. `client_history` had no other caller and is
  gone; `client_upcoming` stays for `access.delete_client()`.
- **`_decorate_sessions` became `_sessions_decorated`**, a pipeline rather
  than three `$in`s on top of a fetch. It is charged to the timetable, the
  class page and the calendar, and `/api/sessions` is one round trip because
  of it. `not_booked_by` reuses the bookings that pipeline already joins.
- **`_plan_ends` has two ways in on purpose.** `classes_with_counts()` holds
  every session and booking by the time it asks, so the last session per plan
  is arithmetic; `class_students()` holds only one class's, so it gets a
  nested `$lookup` **bounded to the plans that fund that class**. Unbounded
  it walks every plan in the academy, which measured 295ms — most of three
  round trips to answer a question about one class.
- **`recent_events`, `active_plans_with_clients`, `day_attendance_totals`
  and `client_cards`** are each one round trip now instead of two to four.
- **`event_totals` and `joined_counts`** replace pairs of counts over one
  collection — two of the dashboard's figures came from reading the same
  window twice, which is a round trip spent on arithmetic.
- **`_projected()`** is for the whole-collection reads. `classes_with_counts`
  carries every session and every booking to work out who still studies what,
  and at ~220ms a collection most of that was columns no loop there reads. It
  deliberately does *not* go through `schema.normalise()`: that fills in every
  declared field with its default, so a projected document would hand back a
  plausible-looking zero for a field that was never fetched. A field nobody
  asked for is absent, and reading it raises.

`/api/classes` is the one that barely moved and is now the slowest list: it
reads two whole collections to derive class membership from bookings, and
collapsing that into an aggregation needs the nested plan-end walk over every
plan — the 295ms shape above. Left alone on purpose.

**The next lever is concurrency, and it has not been taken.** The reads on a
page are mostly independent, so a thread-pool fan-out would roughly halve
these again. It would also add concurrency to a single-threaded
business-record app, `sqlite3` connections are not thread-safe, and it buys
nothing on SQLite — which is what reception runs. Decide it on purpose.

**Two write paths were the worst offenders and are now batched.**
`access.repeat_sessions()` checks a whole term against the duplicate and
overlap rules in three round trips instead of three per date -- see its
docstring for the three things the per-date loop got for free and it has to
do deliberately, the subtlest being that **sessions created in one batch must
conflict with each other** (each insert used to be visible to the next
`slot_conflict()`). `access.delete_sessions()` is a fixed number of round
trips rather than seven-plus per session, and still refuses a session
carrying attendance by naming it in `blocked` rather than failing the batch.

### MongoDB deployment

**Transactions need a replica set.** Atlas is one; a standalone `mongod` is
not, and `start_transaction` against one fails. The commit is retried only on
`UnknownTransactionCommitResult`, where the outcome is genuinely unknown and
the retry is idempotent. A `TransientTransactionError` is deliberately *not*
retried -- this is a single-user app, so the real causes are network blips,
and silently re-running a POST is worse than telling reception to press the
button again.

**A packaged build carries its own CA bundle, and must.** The Mac binary
died at startup against Atlas with

```
[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed:
unable to get local issuer certificate (_ssl.c:1006)
```

PyInstaller bundles its own Python, and macOS keeps its root certificates in
the Keychain rather than at the OpenSSL paths `ssl` falls back to — which is
why a normal macOS Python install ships an "Install Certificates.command".
There is no such step for a binary someone double-clicks, so the build works
on the machine that made it and fails on every other Mac. **pymongo does not
depend on certifi** (only dnspython), so nothing pulled a bundle in by
accident. `repo/mongo/client.py`'s `ca_file()` passes `certifi.where()` as
`tlsCAFile`, `certifi` is in `requirements.txt` *and* in `academy.spec`'s
hiddenimports (the second is what makes PyInstaller's hook collect
`cacert.pem`), and a URI that names its own bundle still wins — a keyword
argument would otherwise override a deliberate choice.
`tests/test_mongo_tls.py` holds all of that, including that both files still
declare it.

**A failed first connection says what to do, not what happened.** The same
failure arrives from pymongo as several hundred characters of
`ServerDescription` objects, one per replica-set member, each repeating the
same underlying error — and startup is exactly where a dump is worst, because
the window closes and `error.log` is all anyone gets.
`server.py`'s `_connect_or_explain()` names the three real causes separately,
because they need different actions from different people: a certificate that
cannot be checked is a **fault in the build**; a name that cannot be looked up
is the SRV filtering below; and no answer at all is either no internet or an
IP missing from **Atlas → Network Access**, which is per-network, so a machine
that works in one place stops working in another.

**It could not fire, and that is why the wall kept being reported.**
`data.connect()` builds a `MongoClient` and touches no network at all — the
driver connects lazily — so for as long as that function guarded only the
connect, it guarded a call that cannot fail the way it describes. The first
round trip was `starter.init_schema()` on the *next line*, one statement
outside the `try`, and what came out was exactly the eighty-line
`ServerDescription` dump quoted above with the three sentences never printed.
`repo.ping()` is the fix: an admin method on both backends (a `ping` command
on Mongo, `SELECT 1` on SQLite, where `connect()` really has opened the file),
called inside the handler so **the first round trip is one this function
owns**. `tests/test_startup_explains.py` holds that, including that
`init_schema()` is never what finds out.

**Startup explained it and mid-shift did not, which is the same wall one
hour later.** `_connect_or_explain()` only ever guarded the first
connection, so when one Atlas shard stopped resolving during an afternoon
every admin screen returned a bare 500: uvicorn printed the eighty-line
`ServerDescription` dump per request, and the body of a FastAPI 500 is not
even JSON, so `frontend/src/api.js`'s `api()` fell through to its last
resort and every screen read **"Could not load: request failed"**. Nothing
anywhere named the database.

`server.py`'s `_outage_or_raise()` is the boundary, called from inside
`cache_policy` — *not* a middleware of its own, because the reply must
carry the same `no-store` every other response does and wrapping
`call_next` there is what guarantees that without anyone reasoning about
middleware ordering. A browser free to reuse a 503 would go on saying the
database is down after it came back.

**Only an outage is caught, and that is the line.** `repo.outage()` answers
`None` for anything else and the exception goes on exactly as before, so a
genuine bug keeps its traceback — the one thing a handler written to make
failures quieter must never do. It answers **503**, not 500: the server is
up and the database is not, and that difference is actionable in a log
weeks later.

**One body, two readers**, which is deliberate rather than clever: the
admin's `api()` throws `data.error`, and the kiosk's `show()` renders a
verdict out of `granted`/`message`. A reply carrying all three needs no
change on either surface, and a surface that had to special-case an outage
would be a second place to get this wrong. `detail` holds the cause and
`technical` the driver's words — the same split `door.py` makes, and the
console gets both while the screen gets the sentence.

**`repo.outage()` is the single answer to "is this an outage".** There were
two: startup's own chain of string tests, and `MongoRepo._translate()`
recognising one driver class — which is also why `_translate` covered
`insert_many` and nothing else, so every *read* escaped unclassified. Both
now ask the one function, and `repo.PLAIN` is the sentence reception reads.
SQLite always answers `None`, which is a statement and not a gap: it is a
file on the same disk as the process, so there is no unreachable state to
be in, and a failure there is the disk itself.

**A failed SRV lookup is a `ConfigurationError`, not a `ConnectionFailure`,
and that was checked against the driver rather than assumed.**
`mongodb+srv://` resolves its host list before any socket is opened, so
pymongo files a DNS failure outside the family every other unreachable case
belongs to — recognising `ConnectionFailure` alone would have missed
precisely the failure the academy had. The three causes stay apart because
they need different actions from different people. An `OperationFailure`
(not authorised, a bad query) and a non-DNS `ConfigurationError` (a
malformed URI) are deliberately **not** outages: the database answered, so
they are faults in this app or its settings and they keep their tracebacks.

**Two of `tests/test_startup_explains.py`'s cases raised `RuntimeError`**
as a stand-in and passed while asserting on text alone. Now that the cause
is read off the exception's own type they raise the real classes — the same
lesson as `tests/test_door.py`'s `_bare_http_error()`, where a test built
in a shape the library never produces let a bug through two rounds of green
tests.

**The detail is written here, not by `run_app.py`.** That file logs an
unhandled exception to `error.log` beside the binary — but uvicorn *catches* a
lifespan failure, logs "Application startup failed. Exiting." and returns
normally, so nothing above it ever raises and this one case was the one where
the promised file was never written. `_log_startup_failure()` appends the
traceback itself, and the message names the path it actually used.

**And what escapes is deliberately trimmed** — `raise RuntimeError(...) from
None`. uvicorn prints whatever leaves the handler *after* everything the
handler printed, so chaining the pymongo cause would scroll the explanation
off the terminal and leave the dump as the last thing on screen, which is the
whole failure this replaces. The last line is a sentence instead, and the
dump is in `error.log`.

**The first connection gets 20 seconds, not 5, and the 5 was the bug.** The
reasoning behind it was sound — a kiosk with a client at the desk should be
told quickly that the database is unreachable rather than hang for half a
minute — but it was applied to the one moment that is not that. This document
records a **16-second connect** from Alexandria to the Frankfurt cluster with
a 20-second worst case (see the latency note under Known gaps), and five
seconds cannot complete that handshake: no replica-set member ever became
known, and the app refused to start against a database that was working
perfectly, with every server reading `server_type: Unknown`. Nobody is
standing at the desk during startup — the app is not up yet — so a slow start
beats no start. The cost is that a read attempted while the line is genuinely
down waits 20s rather than 5 before saying so, on a path that fails either
way; if that ever needs to be short again, lower it **per read** with
`pymongo.timeout()`, which is also the only direction CSOT allows.
`serverSelectionTimeoutMS` and `connectTimeoutMS` are both set in
`repo/mongo/client.py`, and `tests/test_parity.py`'s teardown client matches
them — a probe that cannot connect leaves a throwaway database behind.

**`mongodb+srv://` needs a DNS SRV lookup that some networks filter.** This
has already bitten: it fails with a DNS timeout that looks nothing like a
configuration problem. The direct form names the hosts instead and is
documented in `.env.example`:

```
mongodb://h1:27017,h2:27017,h3:27017/?replicaSet=...&tls=true&authSource=admin
```

**`seed.py` writes SQLite, always — `MB_DB_BACKEND` does not apply to it.**
It is an importer: it reads the academy's workbooks and rebuilds the database
from them, and its first act is `drop_all()`. Asked through `repo.connect()`
that would be a wipe of the live hosted record with nothing to undo it from,
triggered by an environment variable set for a different reason. So it builds
its own `SqliteRepo` over `config.sqlite_path()` (`seed.py`'s `sqlite_repo()`),
and `migrate_to_mongo.py` is the one thing that writes to Mongo — reading
exactly what the seed produced. The two steps are `python scripts/seed.py
--force` then `python scripts/migrate_to_mongo.py`.

It calls `config.load_env()` as its first statement, above `import db`, like
every other entry point. `start.sh` deliberately does not export `.env` into
the shell — a Mongo URI's `&` does not survive sourcing — and relies on each
process reading the file itself. This was the one that did not, so
`./start.sh --seed` arrived with no `ENTRY_SECRET` and stopped with
"ENTRY_SECRET is not set" against a `.env` that had one in it: the seed
silently did nothing.

**`migrate_to_mongo.py` brings the source's schema up to date before reading
it.** `db.init()` is additive and idempotent -- it is what the app runs on
every start -- and without it the tool cannot read a database older than its
own `ORDER` list. The academy's own file predates the `images` table, so
counting the rows to move died on `no such table: images` before anything had
moved. This was once written down as "start the app once first", which made a
manual step load-bearing; an instruction like that gets skipped exactly when
it matters.

**It also reads the pictures in itself, first, for the same reason.** Rows are
the only thing that travels, so a `photo_path` of `/photos/client_00001.jpg`
would arrive on Atlas as a path to a file on a laptop nobody will ever query
it from. `images.pending_legacy_files()` counts the files, the import runs
before the rows are counted (or the `images` total is the one from before it),
and `--dry-run` reports what it would take in without touching the disk. So
the whole thing is one command:

```bash
python scripts/migrate_to_mongo.py --dry-run   # counts, writes nothing to Mongo
MB_DB_BACKEND=mongo python scripts/migrate_to_mongo.py
```

**It copies by id, replacing, and never deletes.** `insert_many()` would mint
fresh ids from the counters and the ids are the whole point, so the documents
go in with the ones they have -- but a plain insert then fails on the second
run with a duplicate key, half way through, leaving a database that is neither
the old one nor the new one. A migration is something people run more than
once while they get it right, so `copy()` uses `ReplaceOne(upsert=True)` per
id and converges: a re-run ends with MongoDB holding exactly what SQLite
holds. A document under an id the source does not have is **left alone and
counted** -- this tool is not the authority on what else is in that database.
`--force` is therefore "overwrite what shares an id with this source", not
"add to it", and the refusal without it stands so nobody overwrites a database
by accident.

**`settings` is deliberately not in `ORDER`.** It is SQLite bookkeeping -- one
row, `expiry_backfilled`, recording that `db.migrate()`'s one-shot repair has
run -- and `db.migrate()` never runs against MongoDB, so the marker would mean
nothing there. Both backends' `is_empty()` already exclude it for that reason;
having it in the list contradicted them. It is also the one table keyed by
`key` rather than `id`, so `find()` appending its `id` tiebreak made the very
first collection copied fail with `no such column: id` -- on a real run only,
since `--dry-run` returns before `copy()` is ever reached.
`tests/test_migrate_copy.py` drives `copy()` and `main()` against a recording
stand-in for Atlas, which is what now covers that whole path without a server.

**What is left over is a warning, not a refusal**, and the difference matters.
After the import, what can remain is a picture that exists *nowhere*: a photo
never taken, a card whose PNG was deleted or never drawn. No amount of
importing produces those -- only reissuing the card or uploading the photo
does -- so refusing would be a refusal with no way to clear it, which is worse
than a faceless profile. It says which of the two, how many, and what fixes
one; a card with no picture still scans, because the token is in the database
and only the printed image is missing.

**`config.legacy_media_dir()` is the folder holding the SQLite file, and is
deliberately not a function of `MB_DB_BACKEND`.** Those folders only ever sat
beside `academy.db` -- they predate there being a second backend -- and the
migration reads SQLite whatever the backend says. Keying it on the backend was
wrong in the one place it mattered: with `MB_DB_BACKEND=mongo` it answered
`app_dir()` while the pictures sat beside the source file, so the migration
found nothing to read in and carried the paths across instead of the pictures.
Silently. In an ordinary install the two answers are the same.

**`drop_all()` refuses a database whose name does not start with `mbtest_`**
unless `MB_MONGO_ALLOW_DROP` is set. On SQLite it unlinks a local file; on
Atlas it can be a shared remote database.

**Reception should stay on SQLite.** It is the only backend that keeps
working without internet. `MB_DB_BACKEND=mongo` with no `MB_MONGO_URI`
raises at startup rather than falling back, because a silent fallback means a
day of attendance written into a local file nobody looks at again. Do not
build offline queueing or dual-write: reconciling two writers that allocate
from independent integer counters is a genuinely hard distributed-systems
problem, and half of it is worse than none.

## Conventions

- Business rules in `access.py`, never in `server.py` or the frontend.
- Deny messages are written for a receptionist to read aloud in plain language
  ("No session booked today for Flexibility"), not error codes. Technical
  detail goes in `detail`, which the UI does not show.
- **Never use `dangerouslySetInnerHTML`.** JSX escapes interpolated text by
  default — that is what replaced the old `esc()` helper. There is no
  legitimate reason to render raw HTML anywhere in this app.
- Comments explain *why*, not *what*. Most existing ones record a decision.
- **English only.** There are no Arabic fields anywhere — no `name_ar`, no
  second name input, no RTL block. The academy works in English and a
  half-filled translation column was worse than none.
- Colours come from CSS variables in `style.css`. Never hardcode a hex in a view.
- No emoji in code or UI.

## Security notes

- `ENTRY_SECRET` lives in `.env`. Never commit, hardcode, or log it. The server
  refuses to start without it.
- Binds to `127.0.0.1` only. Do not expose on the LAN without adding auth first.
- `academy.db` is the entire business record. Back it up.
- **The door's files grant door access.** `.ezviz_token.json` and
  `.ezviz_token.json.bind` are as sensitive as `ENTRY_SECRET`: anyone
  holding them can unlock the academy's front door from anywhere. Never
  commit them, never paste them into a chat or an issue, and if one leaks,
  change the EZVIZ password — which invalidates the session — rather than
  just deleting the file. `door.py` writes both 0600, and the unlock stays
  outbound so nothing on the network can ask this laptop to open it.
