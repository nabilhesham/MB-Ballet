"""
Which implementation the app talks to.

The one public entry point. `config.backend()` decides, lazily — never at
import time, since .env is read after the first import of anything (see
config.py).

    repo = data.connect()
    try:
        ...
    finally:
        repo.close()

The Mongo implementation is imported only when it is asked for. A SQLite-only
install has no pymongo, and the reception laptop must not fail to start
because a wheel did not download.
"""

import config

from .base import Repo
from .errors import DuplicateKey, RepoError, Unavailable
from .filters import FilterError

__all__ = ["connect", "Repo", "RepoError", "DuplicateKey", "Unavailable",
           "FilterError", "outage", "PLAIN"]


# What reception reads, the same for all three causes below: standing at the
# counter there is nothing to choose between them, and the one thing to do is
# the same. The cause goes to the console, which is where it is acted on --
# the same split door.py makes between `detail` and `technical`.
PLAIN = ("The database cannot be reached, so nothing can be read or saved "
         "right now. Write it down on paper and try again in a minute.")


def outage(exc) -> str | None:
    """
    What to do about a database that cannot be reached, or None.

    Backend-neutral, so the HTTP boundary never learns what a pymongo
    exception is. SQLite always answers None, and that is a statement rather
    than a gap: it is a file on the same disk as the process, so there is no
    "unreachable" state to be in -- a failure there is the disk or the file
    itself, which is a different emergency and not one a sentence about the
    internet helps with.
    """
    if config.backend() != config.MONGO:
        return None
    from .mongo import outage as mongo_outage
    return mongo_outage(exc)


def connect(path: str = None) -> Repo:
    backend = config.backend()
    if backend == config.SQLITE:
        import db
        from .sqlite import SqliteRepo
        return SqliteRepo(db.connect(path))

    from .mongo import MongoRepo          # noqa: F401  -- built in phase 4
    return MongoRepo(config.mongo_uri(), config.mongo_db())
