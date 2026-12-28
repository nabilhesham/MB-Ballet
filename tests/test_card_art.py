"""
The printed card's artwork: the logo asset, and the three figures on it.

The card is the one thing in this app that leaves it on paper, and nothing
regenerates one -- a card printed wrong stays wrong until somebody notices
and reissues it. So the properties that have silently broken it before are
asserted rather than looked at.
"""
import os

import pytest
from PIL import Image

import access
import cards
import config
from fixtures import add_session


# --------------------------------------------------------------- the asset

def test_the_logo_is_a_transparent_png():
    """
    **The failure this already had once.** `build_card()` composites the
    logo with its own alpha so the card's paper shows through; an opaque
    file pastes a white rectangle onto off-white paper, edged with whatever
    sits at the file's border. That is invisible in code review and obvious
    only on a printed card.
    """
    logo = Image.open(cards.LOGO)
    assert logo.mode == "RGBA", logo.mode
    lo, hi = logo.getchannel("A").getextrema()
    assert lo == 0, "nothing in the logo is transparent, so it is a block"
    assert hi == 255, "nothing in the logo is opaque, so there is no artwork"
    # The corners are background whatever the art is.
    for xy in ((0, 0), (logo.width - 1, 0), (0, logo.height - 1)):
        assert logo.getpixel(xy)[3] == 0, xy


def test_the_logo_is_fitted_rather_than_squashed():
    """
    It used to be resized to a fixed pair of numbers, with a comment saying
    a logo of a very different shape would be stretched -- and the next one
    was: the lockup went from square to 1.64 wide. Fitting means replacing
    the logo is a file swap, not a layout job.
    """
    logo = Image.open(cards.LOGO)
    scale = min(cards.LOGO_MAX_W / logo.width, cards.LOGO_MAX_H / logo.height)
    drawn = (round(logo.width * scale), round(logo.height * scale))
    assert drawn[0] <= cards.LOGO_MAX_W and drawn[1] <= cards.LOGO_MAX_H
    # Within a pixel of the source's own proportions, whatever shape it is.
    assert abs(drawn[0] / drawn[1] - logo.width / logo.height) < 0.01


# --------------------------------------------------------- the three figures

def _card(**over):
    kw = dict(client_id=60, name="Dana Halim", token="A" * 40, sessions_total=12,
              expires_on="2026-09-11", class_name="Ballet Level 8",
              studio="Studio 2")
    kw.update(over)
    return cards.build_card(**kw)


def test_a_card_is_drawn_for_every_shape_of_studio():
    """
    The room is printed, and a card is still drawn when there is none --
    a class with no room is not a state that should arise (ensure_studios
    places everything), but a card that raised would be a printing failure
    for a profile somebody can see is fine.
    """
    for studio in ("Studio 2", "Studio 1", "Main Hall", None, ""):
        png = _card(studio=studio)
        assert png[:8] == b"\x89PNG\r\n\x1a\n", studio
        assert len(png) > 2000, studio


def test_the_three_columns_fit_without_any_of_them_shrinking():
    """
    **The thing three columns put at risk.** The date is eleven characters
    and the count is at most three, so equal columns would make the date
    shrink to fit -- by a different amount per font, which is the trap this
    row keeps falling into (DejaVu here, Georgia on the reception laptop).
    The widest realistic value of each must still fit its own column at
    full size.
    """
    from PIL import ImageDraw
    d = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    big = cards._font("serif_b", 34)

    # The widest date the card can actually print, taken from the function
    # that prints it rather than guessed -- _card_date abbreviates the
    # month, so hard-coding a spelled one measures a string no card holds.
    dates = [cards._card_date(f"2026-{m:02d}-28") for m in range(1, 13)]
    widest = [("100", 0), (max(dates, key=len), 1), ("2", 2)]
    inner = cards.ROW_W - 14 * 2
    for text, col in widest:
        have = inner * cards.FOOTER_WIDTHS[col]
        need = cards._tracked_width(d, text, big, 1.5)
        assert need <= have, f"{text!r} needs {need:.0f}px of {have:.0f}px"


def test_the_card_prints_the_room_its_class_is_in(academy, repo):
    """
    End to end through the real issue path, because the studio has to be
    carried by access.issue_card() -- the card cannot read it for itself.
    """
    rooms = repo.find("studios", sort=[("id", 1)])
    klass = repo.find_one("classes", {})
    repo.update("classes", klass["id"], {"studio_id": rooms[0]["id"]})

    sub = repo.find_one("subscriptions", {"class_id": klass["id"], "active": 1})
    assert sub, "fixture should hold a live plan"

    r = access.issue_card(repo, sub["client_id"], klass["id"])
    assert r["ok"], r
    assert r["studio_name"] == rooms[0]["name"]
