"""
Every backend implements every port method.

CLAUDE.md says of `repo/base.py`: "An ABC: a backend missing one fails at
construction rather than at reception." That was true and it was not being
*checked*, which is a different thing — and the gap had teeth, because
`MongoRepo` is only ever constructed when `MB_DB_BACKEND=mongo`. The whole
SQLite suite passes with a half-implemented Mongo backend, the Mongo half
is opt-in behind `MB_TEST_MONGO_URI` and normally skipped, so the first
thing to notice was a **packaged binary** dying at startup on a reception
Mac with

    TypeError: Can't instantiate abstract class MongoRepo without an
    implementation for abstract method 'plan_slot_times'

The method had been implemented on `MongoPlans` while its `@abstractmethod`
was declared on `ClientsPort` — SQLite has one flat class and so satisfied
both, and the mismatch was invisible until a real Mongo build ran.

Python already knows the answer: an ABC collects what is still unimplemented
into `__abstractmethods__`. It needs no database, no URI and no network, so
this runs in the ordinary suite rather than the opt-in half — which is the
whole point, since the opt-in half is exactly what nobody runs before a
build.
"""

import pytest

pytestmark = pytest.mark.sqlite_only    # about the classes, not about data


def _backends():
    from repo.sqlite import SqliteRepo
    out = [SqliteRepo]
    try:
        from repo.mongo import MongoRepo
    except ImportError:          # pragma: no cover - no pymongo installed
        pass
    else:
        out.append(MongoRepo)
    return out


def test_every_backend_implements_every_port_method():
    """
    A name here means a port method with no implementation on that backend.
    Either write it, or the abstract declaration is on the wrong ABC and the
    implementation landed on a class that does not inherit from it.
    """
    for repo_class in _backends():
        missing = sorted(repo_class.__abstractmethods__)
        assert not missing, (
            f"{repo_class.__name__} cannot be constructed — no implementation "
            f"for {', '.join(missing)}")


def test_the_mongo_backend_is_actually_being_checked():
    """
    The test above quietly passes on a machine with no pymongo, which is the
    machine most likely to add a port method without a Mongo half. It is
    worth knowing which of the two happened, so this fails only where the
    backend could have been checked and was not imported.
    """
    names = [c.__name__ for c in _backends()]
    if "MongoRepo" not in names:
        pytest.skip("pymongo is not installed, so only SQLite was checked")
    assert names == ["SqliteRepo", "MongoRepo"]


def test_the_two_backends_agree_on_a_class_s_default_colour():
    """
    **Two switches for one fact, which is the shape this repo keeps getting
    caught by.** A class's colour has a default in three places -- SQLite's
    column, MongoDB's schema, and the API's pydantic model -- and they only
    ever agree because somebody remembers. When the brand moved from purple
    to black, the frontend fallbacks were found and these were not: a class
    created with no colour would have come out purple on one backend and
    black on the screen that made it.
    """
    import re

    import db
    from api.classes import ClassIn
    from repo.mongo import schema

    sqlite_default = re.search(r"colour\s+TEXT NOT NULL DEFAULT '([^']+)'",
                               db.SCHEMA).group(1)
    mongo_default = schema.FIELDS["classes"]["colour"]
    api_default = ClassIn.model_fields["colour"].default

    assert sqlite_default == mongo_default == api_default, {
        "sqlite": sqlite_default, "mongo": mongo_default, "api": api_default}


def test_the_studio_rename_script_stays_backend_neutral():
    """
    `scripts/rename_studios.py` has to run against whichever database the
    academy is on -- it was written for SQLite and the academy moved to
    MongoDB -- so it may only speak the twelve primitives plus the
    transaction boundary. A port method added to it would work on SQLite
    and raise on Mongo, which is the half of the suite nobody runs.

    Checked by reading the script rather than by running it, so this needs
    no database, no URI and no network -- the same reasoning as the test
    above it.
    """
    import ast
    import os

    import repo.base as base

    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "scripts", "rename_studios.py")
    tree = ast.parse(open(path, encoding="utf-8").read())

    # Read off repo/base.py rather than listed here: tier one is exactly
    # what that ABC declares, and a hand-kept copy would be one more pair
    # of switches for one fact. A port method lives on repo/ports.py and
    # so is absent from this set by construction.
    allowed = {n for n, o in vars(base.Repo).items()
               if getattr(o, "__isabstractmethod__", False)}
    used = {n.func.attr
            for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and isinstance(n.func.value, ast.Name) and n.func.value.id == "repo"}

    assert used, "found no repo calls at all -- has the script been renamed?"
    assert used <= allowed, f"not a primitive: {sorted(used - allowed)}"
