"""
Where the app's files live, and which database it talks to.

Two things used to make this impossible to answer in one place.

`db.py` bound `DB_PATH = "academy.db"` at import time, and `server.py` read
`.env` in its FastAPI *startup event* — which runs long after `import db`.
That was harmless while the value was a literal, and fatal the moment an
environment variable has to decide which implementation gets constructed. So
nothing here is a module constant: every value is a function, read when it is
asked for.

The frozen/APP_DIR block was also copied into both `server.py` and
`run_app.py`. It is here once instead, because "the database lives
next to the exe" is the same fact in both. `.env` is not in that
list: there is one of those, in the source folder, and a packaged build
carries its values rather than reading a second copy — see load_env().

    MB_DB_BACKEND   sqlite | mongo          (default sqlite)
    MB_SQLITE_PATH  academy.db              (relative to app_dir())
    MB_MONGO_URI    mongodb+srv://...       (required when backend is mongo)
    MB_MONGO_DB     mb_ballet

Everything is MB_-prefixed because load_env() sets *any* KEY=VALUE it finds
and must not collide with something already on the machine.
"""

import os
import sys

SQLITE = "sqlite"
MONGO = "mongo"

ENV_FILE = ".env"
_env_loaded = False

# The folder the process was started from, captured before load_env()'s
# chdir() moves it. It is the one place a hand-placed file can be that
# app_dir() does not name: the standalone unlock script defaults its session
# to `./.ezviz_token.json`, so on a machine where somebody ran that script
# the session sits in whatever folder they ran it from -- which for a
# packaged build is not the folder holding the binary. door.token_paths()
# reads it for exactly that, and nothing writes there.
_LAUNCH_DIR = os.getcwd()


def launch_dir() -> str:
    """Where the process was started, before the chdir. See _LAUNCH_DIR."""
    return _LAUNCH_DIR


def app_dir() -> str:
    """
    The folder the academy's own files live in — academy.db, and nothing
    else since the photos and cards moved into it (see images.py).

    Not `.env`. In a source checkout this is the folder holding it anyway; in
    a packaged build the settings are baked into the binary and nothing looks
    for a file here. See load_env().

    When packaged, PyInstaller unpacks the bundle into a temporary folder
    that is wiped on exit, so this is deliberately the folder holding the
    executable rather than the bundle. Getting it the other way round
    destroys the database on every close.
    """
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def bundle_dir() -> str:
    """Where read-only assets are: static/ and the card's fonts."""
    if getattr(sys, "frozen", False):
        return sys._MEIPASS
    return os.path.dirname(os.path.abspath(__file__))


def _baked() -> dict:
    """
    The settings `academy.spec` read out of `.env` and compiled into the build.

    Empty in a source checkout and under the test suite, where the module does
    not exist — that is the signal to read the real file instead.
    """
    try:
        import _baked_env
    except ImportError:
        return {}
    return dict(_baked_env.VALUES)


def load_env() -> None:
    """
    Change into app_dir() and put the app's settings into the environment.

    Must be the first statement of any entry point, before `import db` binds
    anything. Idempotent, so calling it from several places is fine.

    Real environment variables win: values are set with `setdefault`, so
    `MB_DB_BACKEND=mongo ./start.sh` overrides them rather than being silently
    overridden.

    **There is one `.env`, and it lives in the source folder.** A packaged
    build carries its values inside the binary (see `_baked()`) and never
    reads a file beside the executable — deliberately, because that file is
    the one the app itself used to write. app_dir() is the folder holding the
    exe, so a build would look there, find nothing, and mint a fresh random
    ENTRY_SECRET into a second `.env` nobody knew about; every card already
    printed then stopped verifying, with a build that looked like it worked.
    The chdir stays either way: academy.db still lives beside the exe.

    The file is read unconditionally. It used to be read only when
    ENTRY_SECRET was unset — so on a machine where the secret was exported in
    the shell, every *other* setting in the file was ignored, which would now
    silently mean "the Mongo URI is missing".

    **A quoted value is unquoted** — see `_unquote()`, which is the rest of
    this story.
    """
    global _env_loaded
    os.chdir(app_dir())
    if _env_loaded:
        return
    _env_loaded = True

    if getattr(sys, "frozen", False):
        for k, v in _baked().items():
            os.environ.setdefault(k, v)
        return

    if not os.path.exists(ENV_FILE):
        return
    with open(ENV_FILE) as f:
        for line in f:
            line = line.strip()
            if line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), _unquote(v))


def _unquote(raw: str) -> str:
    """
    `KEY="value"` is the value, without the quotes.

    This parser used to keep them, and the result was a door that would not
    open while every setting looked right in the file:

        EZVIZ_TERMINAL='"iphone"' matched no bound terminal

    The quotes come from somewhere specific. `unlock_dl05_fast.py` — the
    standalone script the door was ported from, and the thing people copy
    their settings out of — documents them that way, and it reads `.env`
    through python-dotenv, which strips them. So the same file meant two
    different things to the two programs, and this was the one setting where
    that showed. It is not: `ENTRY_SECRET="..."` signs cards with a key two
    characters longer than the one in the file, and a quoted Mongo URI is not
    a URI at all.

    Matching single or double quotes only, and deliberately nothing cleverer
    — dotenv also expands `\n` and `\"` inside double quotes, which this does
    not, because an Atlas password containing a backslash is likelier here
    than a value wanting an escape. Unbalanced quotes are left exactly as
    written rather than half-removed.
    """
    v = raw.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
        return v[1:-1]
    return v


def set_env_value(key: str, value: str) -> None:
    """
    Write one key into `.env`, keeping everything else in it.

    The previous version opened the file with mode "w" to save a generated
    ENTRY_SECRET, which truncated it. That was survivable while the secret
    was the only thing in there; with a Mongo URI beside it, provisioning a
    secret on first run would have thrown the URI away.

    Refused outright in a packaged build. There is one `.env` and it is in
    the source folder; writing one beside the exe is exactly how a second
    signing secret came into existence. The guard is here rather than only at
    the call site so a future caller cannot reintroduce it by not knowing.
    """
    if getattr(sys, "frozen", False):
        raise RuntimeError(
            "A packaged build does not write .env. Its settings were baked in "
            "from the project's own .env when it was built; change that file "
            "and build again.")

    lines = []
    if os.path.exists(ENV_FILE):
        with open(ENV_FILE) as f:
            lines = f.read().splitlines()

    replaced = False
    for i, line in enumerate(lines):
        if line.strip().startswith(f"{key}="):
            lines[i] = f"{key}={value}"
            replaced = True
            break
    if not replaced:
        lines.append(f"{key}={value}")

    with open(ENV_FILE, "w") as f:
        f.write("\n".join(lines) + "\n")
    os.environ[key] = value


# ---------------------------------------------------------------- backend

def backend() -> str:
    """
    Which database implementation to construct. SQLite unless told otherwise.

    SQLite is the default deliberately and should stay that way: it is the
    only one that keeps working when the reception laptop has no internet.
    """
    name = (os.environ.get("MB_DB_BACKEND") or SQLITE).strip().lower()
    if name not in (SQLITE, MONGO):
        raise RuntimeError(
            f"MB_DB_BACKEND is {name!r}. It must be {SQLITE!r} or {MONGO!r}.")
    return name


def sqlite_path() -> str:
    return os.environ.get("MB_SQLITE_PATH") or "academy.db"


def legacy_media_dir() -> str:
    """
    Where an install older than images.py left its photos/ and cards/.

    Beside the SQLite database, always, and deliberately not a function of
    MB_DB_BACKEND: those folders only ever existed next to `academy.db`,
    since they predate there being a second backend at all. In an ordinary
    install this is app_dir() anyway -- sqlite_path() defaults to
    "academy.db" and load_env() has chdir'd there.

    Branching on backend() here was wrong, and wrong in the one place it
    mattered. `migrate_to_mongo.py` reads SQLite whatever the backend is set
    to, so with MB_DB_BACKEND=mongo this answered app_dir() while the
    pictures sat beside the source file: it found nothing to read in and
    migrated the paths instead of the pictures, silently.
    """
    return os.path.dirname(os.path.abspath(sqlite_path()))


def mongo_uri() -> str:
    """
    The Atlas connection string.

    Raises rather than falling back to SQLite when the backend is mongo and
    this is missing. A silent fallback would mean reception writing a day of
    attendance into a local file nobody ever looks at again.

    If a `mongodb+srv://` URI fails to resolve, the network's DNS is probably
    filtering SRV/TXT lookups; the non-SRV form in .env.example works there.
    """
    uri = os.environ.get("MB_MONGO_URI")
    if not uri:
        raise RuntimeError(
            "MB_DB_BACKEND is 'mongo' but MB_MONGO_URI is not set. Put the "
            "Atlas connection string in .env, never in git.")
    return uri


def mongo_db() -> str:
    return os.environ.get("MB_MONGO_DB") or "mb_ballet"


def describe() -> str:
    """One line for the startup banner, with no secret in it."""
    if backend() == SQLITE:
        return f"SQLite  {os.path.join(app_dir(), sqlite_path())}"
    return f"MongoDB  {mongo_db()} at {mongo_hosts()}"


def mongo_hosts() -> str:
    """
    The host part of the URI, with any credentials removed.

    Never the URI itself: it carries the password, and this line goes on the
    startup banner. Splitting on "@" alone was not enough -- a URI with no
    credentials in it has no "@" to split on, so the whole thing survived and
    the next split on "/" returned the *scheme*, printing "at mongodb:". That
    is the one line telling reception which database the app is talking to,
    and the direct multi-host form .env.example documents for networks that
    filter SRV lookups is exactly the shape that has no credentials.
    """
    uri = mongo_uri()
    _, _, rest = uri.partition("://")          # drop mongodb:// or mongodb+srv://
    rest = rest.rpartition("@")[2] or rest     # drop user:pass@ if present
    return rest.split("/")[0].split("?")[0] or "an unnamed host"


# ---------------------------------------------------------------- the door
#
# The smart lock's settings keep the EZVIZ_ names the standalone unlock
# script used, rather than being renamed to MB_: the academy's `.env`
# already carries them under those names, and a rename would be a silent
# door that stops opening. They are read here rather than in door.py for
# the one that is genuinely a "where do the files live" question -- see
# ezviz_token_file().


def _serial(raw: str) -> str:
    """
    The serial out of a setting, which is its **first word** and nothing
    after it.

    A serial is a device id -- letters and digits, never a space -- so the
    first token is the whole of it. That is not tidiness: this parser keeps
    an inline `# comment` as part of the value (deliberately, see
    `_unquote()` -- a password or a Mongo URI may legitimately contain a
    `#`), and the academy's own `.env` was written

        EZVIZ_LOCK_SERIAL_2=BK5433491   # Studio 2 -- the new lock

    which made the serial `BK5433491   # STUDIO 2 -- THE NEW LOCK`. It was
    then written onto the room by ensure_studios() and sent to the cloud in
    a URL, where a `#` begins a fragment -- so the unlock went somewhere
    that is not a lock and came back as the catch-all "Could not reach
    EZVIZ", naming the internet for a typo in a comment.

    Narrow on purpose: it fixes the one setting where a space cannot be
    part of the value, and leaves every other key reading exactly as
    written.
    """
    return (raw or "").strip().split()[0].upper() if (raw or "").strip() else ""


def looks_like_a_serial(value: str) -> bool:
    """
    Is this a device serial rather than something that got pasted in with
    it? Letters, digits and dashes, 6 to 32 of them.

    One rule, so what `.env` seeds, what the Studios screen accepts and
    what a stored row is trusted for cannot disagree -- the same shape
    `identity.looks_like_a_number()` has.
    """
    v = (value or "").strip()
    return 6 <= len(v) <= 32 and all(c.isalnum() or c == "-" for c in v)


def ezviz_serial() -> str:
    """The lock's serial, e.g. BK5433560. Empty means no door is set up."""
    return _serial(os.environ.get("EZVIZ_LOCK_SERIAL"))


def ezviz_serials() -> list:
    """
    The serials of the academy's locks, in room order: `EZVIZ_LOCK_SERIAL`
    then `EZVIZ_LOCK_SERIAL_2`, each `""` when unset.

    **These seed `studios.lock_serial`; they are not a second home for it.**
    A lock belongs to a room, so the room's row is where it lives and the
    Studios screen is where it is changed — see access.ensure_studios(),
    which copies these onto a room that has none and never over one that
    has. Two keys and not a list because the academy has two rooms and
    DEFAULT_STUDIOS names two; a third room gets its serial typed in,
    which is where every later change goes anyway.
    """
    return [ezviz_serial(), _serial(os.environ.get("EZVIZ_LOCK_SERIAL_2"))]


def ezviz_region() -> str:
    return os.environ.get("EZVIZ_REGION") or "apiieu.ezvizlife.com"


def ezviz_token_file() -> str:
    """
    Where the cached EZVIZ session lives.

    **Beside `academy.db`, not in the working directory**, and that is the
    same trap `app_dir()` exists for: the script this came from defaulted to
    a relative `./.ezviz_token.json`, and a packaged build reads its assets
    out of a temporary folder that is wiped on exit. A session cached there
    is gone every time the app closes, so every first unlock of the day
    would pay a full login -- or fail outright on a laptop whose EZVIZ
    password is not in `.env`.

    The file grants door access. It is written 0600 by door.py and is
    gitignored, alongside `.env` and the database.
    """
    named = os.environ.get("EZVIZ_TOKEN_FILE")
    if named:
        return os.path.abspath(os.path.expanduser(named))
    return os.path.join(app_dir(), ".ezviz_token.json")
