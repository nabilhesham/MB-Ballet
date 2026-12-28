"""
Printable member card.

Design notes, so the next person does not undo them by accident:

  - The client's name is the headline and is fitted to the full inner width of
    the card. A card is read across a counter at arm's length; the one thing
    that must be legible from there is who it belongs to. Long names wrap to a
    second line rather than shrinking below the point where the academy title
    out-ranks them.
  - Serif throughout for the names, mono only for the token and labels. An art
    academy card should not look like a gym receipt.
  - Fonts ship with the app, in static/fonts/. Cards are generated wherever
    the app runs, and a card set in a different typeface per machine is three
    different cards for one academy — so the fonts travel with it rather than
    being looked for on the machine. See the note above _SERIF.
  - The member number is printed large and clearly. Reception types it in when
    the scanner and camera are both unavailable, so it has to be readable
    across a counter, not hidden in small print. The same goes for the two
    figures under the QR — the session count and the end date are what a
    client asks about while standing there.
  - Dates are printed with the month spelled (11 Sep 2026). The rest of the
    app speaks ISO, which sorts and cannot be misread; a card is read by a
    person, and this is the one place a date leaves the system on paper. A
    numbered month is the one thing a card must not print — it reads as
    September to half the world and November to the other half. See
    _card_date.
"""

import io
import os
import sys

import qrcode
from PIL import Image, ImageDraw, ImageFont

# ---------------------------------------------------------------- canvas
CARD_W = 660          # height follows the content; see build_card
MARGIN = 58
FRAME = 26
ROW_W = CARD_W - MARGIN * 2

PAPER = "#FCFAFD"
INK = "#121212"
MUTE = "#8B8090"
RULE = "#E7DEEA"
ACCENT = "#141414"          # the black of the logo

# Where the card's own assets live. A packaged build unpacks them into a
# temporary folder, the same place server.py reads its static files from —
# see the paths note at the top of server.py for why that folder and the
# working directory are deliberately not the same.
_BASE = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(_BASE, "static")

LOGO = os.path.join(STATIC, "logo.png")
# The box the logo is **fitted inside**, not the size it is forced to.
# It used to be one fixed pair of numbers, with a comment saying a logo of a
# very different shape would be stretched -- and the next logo was: the new
# lockup is 1.64 wide to 1 tall where the old one was square, so the fixed
# resize would have squashed it to 56% of its width. The height is what the
# rest of the card's vertical rhythm is built on, so that is held and the
# width follows the art.
LOGO_MAX_W, LOGO_MAX_H = 300, 178

# The three footer columns, as fractions of the row between the gutters:
# sessions, valid until, studio. Module level so the fit can be asserted
# against the widest value each can actually hold -- see tests/test_card_art.
FOOTER_WIDTHS = (0.20, 0.56, 0.24)

# ---------------------------------------------------------------- fonts
#
# The card ships its own fonts, in static/fonts/, and reaches for a machine's
# own only if those are missing.
#
# It did not used to. Each role fell back through a list of Linux, Windows
# and macOS paths, so the card was set in DejaVu on a developer's Linux box,
# Georgia on Windows and Georgia or Menlo on a Mac — three different cards
# for the same client, and every typographic decision (what fits a column,
# what has to shrink, how the two footer figures line up) silently retuned by
# whichever machine happened to print it. A card is a printed artefact of one
# academy; it should look the same wherever it comes out.
#
# DejaVu, because it is what the design was drawn against and its licence
# (static/fonts/LICENSE.txt) allows redistribution. The system paths below it
# are a safety net for a checkout with the folder missing, not a choice.
_BUNDLED = os.path.join(STATIC, "fonts")
_SERIF = [
    os.path.join(_BUNDLED, "DejaVuSerif.ttf"),
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    "C:/Windows/Fonts/georgia.ttf",
    "/System/Library/Fonts/Supplemental/Georgia.ttf",
]
_SERIF_B = [
    os.path.join(_BUNDLED, "DejaVuSerif-Bold.ttf"),
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
    "C:/Windows/Fonts/georgiab.ttf",
    "/System/Library/Fonts/Supplemental/Georgia Bold.ttf",
]
_MONO = [
    os.path.join(_BUNDLED, "DejaVuSansMono.ttf"),
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "C:/Windows/Fonts/consola.ttf",
    "/System/Library/Fonts/Menlo.ttc",
]
_cache = {}


def _font(role, size):
    key = (role, size)
    if key in _cache:
        return _cache[key]
    for path in {"serif": _SERIF, "serif_b": _SERIF_B, "mono": _MONO}[role]:
        if os.path.exists(path):
            try:
                _cache[key] = ImageFont.truetype(path, size)
                return _cache[key]
            except Exception:
                continue
    _cache[key] = ImageFont.load_default()
    return _cache[key]


# ---------------------------------------------------------------- text helpers
def _tracked_width(draw, text, font, track):
    if not text:
        return 0
    return sum(draw.textlength(c, font=font) for c in text) + track * (len(text) - 1)


def _draw_tracked(draw, xy, text, font, fill, track):
    """Letter-spaced text. PIL has no tracking, so characters are placed one
    at a time — worth it for the academy line, which is the card's masthead."""
    x, y = xy
    for c in text:
        draw.text((x, y), c, font=font, fill=fill)
        x += draw.textlength(c, font=font) + track


def _centre_tracked(draw, x0, width, y, text, font, fill, track):
    """Letter-spaced text, centred in a column rather than set against its
    left edge. The three footer figures are different lengths, so left-set
    they read as three ragged starts; centred they read as a row."""
    w = _tracked_width(draw, text, font, track)
    _draw_tracked(draw, (x0 + (width - w) / 2, y), text, font, fill, track)


def _fit(draw, text, width, role="serif_b", start=56, minimum=22):
    size = start
    while size > minimum:
        f = _font(role, size)
        if draw.textlength(text, font=f) <= width:
            return f
        size -= 1
    return _font(role, minimum)


def _fit_name(draw, name, width, start=64, floor=32):
    """
    Fit the client's name to the full inner width — growing a short name as
    well as shrinking a long one, so every card looks deliberate rather than
    having "Ali Sami" adrift in white space.

    Past the floor it wraps to two lines instead of shrinking further; below
    that size the academy title starts out-ranking the person, which inverts
    the hierarchy the card exists to express.
    """
    f = _fit(draw, name, width, start=start, minimum=floor)
    if draw.textlength(name, font=f) <= width:
        return [name], f

    words = name.split()
    if len(words) < 2:
        return [name], _fit(draw, name, width, start=floor, minimum=18)

    best, best_gap = 1, None
    for i in range(1, len(words)):
        gap = abs(len(" ".join(words[:i])) - len(" ".join(words[i:])))
        if best_gap is None or gap < best_gap:
            best, best_gap = i, gap
    lines = [" ".join(words[:best]), " ".join(words[best:])]

    size = start
    while size > 20:
        f = _font("serif_b", size)
        if max(draw.textlength(l, font=f) for l in lines) <= width:
            return lines, f
        size -= 1
    return lines, _font("serif_b", 20)


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
           "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _card_date(iso: str) -> str:
    """
    2026-09-11 -> 11 Sep 2026.

    The database and every screen in the app speak ISO, which sorts and never
    reads ambiguously. A printed card is read by a person at a counter, so
    the conversion happens here, at the one place a date leaves the system on
    paper, and nowhere earlier.

    The month is spelled, not numbered: 11-09-2026 is read as September to
    half the world and as November to the other half, and a card is exactly
    the artefact that gets handed to someone who does not know which
    convention it was printed under. Abbreviated rather than written out in
    full because the card prints it beside the session count at the same
    size, and "11 September 2026" only fits there by shrinking to the point
    where the two columns stop matching.

    Anything that is not a plain ISO date is printed exactly as given.
    """
    parts = (iso or "").split("-")
    if len(parts) == 3 and len(parts[0]) == 4 and all(p.isdigit() for p in parts):
        y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
        if 1 <= m <= 12:
            return f"{d} {_MONTHS[m - 1]} {y}"
    return iso or ""


def _centre(draw, y, text, font, fill):
    w = draw.textlength(text, font=font)
    draw.text(((CARD_W - w) / 2, y), text, font=font, fill=fill)


# ---------------------------------------------------------------- the card
def class_slug(class_name: str = None) -> str:
    """
    Which of a client's cards this is.

    A client holds one card per class, so the class has to be part of how a
    card is addressed. This used to be part of a filename; it is now the
    `variant` of a stored image. Derived here and nowhere else: the profile
    offers the card for download and print, and a second copy of the rule
    drifting from this one is a dead link on the one screen that has to work.
    """
    return "".join(ch.lower() if ch.isalnum() else "-" for ch in (class_name or "all"))


def build_card(client_id: int, name: str, token: str, sessions_total: int,
               expires_on: str, class_name: str = None,
               colour: str = None, studio: str = None) -> bytes:
    """
    Draw the card and hand back the PNG bytes.

    Bytes rather than a path: the card is stored in the database with the
    photos now (see images.py), so the only thing on disk was a copy that
    a backup of the database did not include. Nothing here writes a file.

    A client holds one card per class, so the class name is printed
    prominently and the accent takes that class's colour — at the desk the
    two cards must be tellable apart at a glance.
    """
    name = (name or "").strip()
    accent = colour or ACCENT

    probe = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    lines, name_font = _fit_name(probe, name, ROW_W)

    # Names now scale up as well as down, so the finished height depends on the
    # content. Draw onto a generous canvas, note where the content ends, then
    # crop and add the frame. Computing the height up front means maintaining
    # the same layout arithmetic in two places, and it drifts.
    card = Image.new("RGB", (CARD_W, 2000), PAPER)
    d = ImageDraw.Draw(card)

    y = 62

    # --- the academy logo, in place of a typeset masthead ---------------
    if os.path.exists(LOGO):
        logo = Image.open(LOGO).convert("RGBA")
        # Fitted to the box, keeping the art's own proportions, so replacing
        # the logo with one of another shape is a file swap and not a layout
        # job. Whichever side binds, the other comes out smaller.
        scale = min(LOGO_MAX_W / logo.width, LOGO_MAX_H / logo.height)
        logo = logo.resize((max(1, round(logo.width * scale)),
                            max(1, round(logo.height * scale))), Image.LANCZOS)
        # Composite rather than paste, so the logo's transparent background
        # picks up the card's paper instead of a white block. That needs the
        # asset itself to carry an alpha channel: static/logo.png did not
        # until it was knocked out by hand, and this line quietly pasted an
        # opaque white rectangle onto off-white paper the whole time, edged
        # with the black scan lines along the file's top and bottom. If the
        # logo is ever replaced, replace it with a transparent PNG.
        card.paste(logo, ((CARD_W - logo.width) // 2, y), logo)
        y += logo.height + 16
    else:
        f = _font("serif_b", 25)
        _centre(d, y, "MB BALLET ACADEMY", f, accent)
        y += 46

    # Which card this is. A client taking two classes carries two cards, and
    # the difference has to be obvious before it is scanned.
    if class_name:
        cf = _fit(d, class_name.upper(), ROW_W, role="serif_b", start=20, minimum=13)
        cw = _tracked_width(d, class_name.upper(), cf, 3.0)
        _draw_tracked(d, ((CARD_W - cw) / 2, y), class_name.upper(), cf, accent, 3.0)
        y += cf.size + 12

    d.line([(CARD_W - 46) / 2, y, (CARD_W + 46) / 2, y], fill=accent, width=2)
    y += 26

    # --- the name, full width -----------------------------------------
    for line in lines:
        _centre(d, y, line, name_font, INK)
        y += name_font.size + 10

    # --- member number, printed to be read and typed --------------------
    y += 16
    lab = _font("serif", 12)
    lw = _tracked_width(d, "MEMBER NUMBER", lab, 2.2)
    _draw_tracked(d, ((CARD_W - lw) / 2, y), "MEMBER NUMBER", lab, MUTE, 2.2)
    y += 20

    num_font = _font("mono", 40)
    num = f"{client_id:05d}"
    nw = _tracked_width(d, num, num_font, 5)
    _draw_tracked(d, ((CARD_W - nw) / 2, y), num, num_font, accent, 5)
    y += 54

    # --- QR on its own tile -------------------------------------------
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,
                       box_size=10, border=1)
    qr.add_data(token)
    qr.make(fit=True)
    qr_img = qr.make_image(fill_color=INK, back_color="#FFFFFF").convert("RGB")
    QR = 520
    qr_img = qr_img.resize((QR, QR), Image.NEAREST)

    pad = 20
    tile = [(CARD_W - QR) // 2 - pad, y, (CARD_W + QR) // 2 + pad, y + QR + pad * 2]
    d.rectangle(tile, fill="#FFFFFF", outline=RULE, width=1)
    card.paste(qr_img, ((CARD_W - QR) // 2, y + pad))
    y = tile[3] + 40

    # --- details ------------------------------------------------------
    d.line([MARGIN, y, CARD_W - MARGIN, y], fill=RULE, width=1)
    y += 24

    label = _font("serif", 12)

    # **Three figures across the bottom, each centred in its own column.**
    # It was two (SESSIONS, VALID UNTIL) set hard left against an unequal
    # rule; the room a class is in is the third thing a client asks at the
    # desk, and on a card that now names two studios it is not guessable.
    #
    # The columns are unequal on purpose, the same reasoning the old pair
    # used: a spelled date is eleven characters and a count is at most
    # three, so equal thirds would leave the date shrinking to fit beside
    # two half-empty columns -- and shrinking by a different amount per
    # font, since the serif is DejaVu here and Georgia on the reception
    # laptop. The width goes where the content is.
    VAL = 34
    VAL_TRACK = 1.5           # see the member number: same treatment, gentler
    big = _font("serif_b", VAL)

    # **The word after the number is gone, and that is what makes three fit.**
    # The count used to be drawn as "12" plus a smaller "SESSIONS" beside
    # it -- which the label directly above already says. Two columns had the
    # room for the repetition; three do not, and dropping it keeps the
    # figure at full size, which was the whole point of splitting it off a
    # fitted "12 SESSIONS" string in the first place.
    GUTTER = 14
    # sessions, valid until, studio. Measured against the widest value each
    # can actually hold -- "100", the longest date _card_date produces, and
    # a room number -- with about a tenth spare for a font wider than the
    # one here (Georgia on the reception laptop, DejaVu in the repo).
    widths = FOOTER_WIDTHS
    inner = ROW_W - GUTTER * 2
    cols, x = [], MARGIN
    for w in widths:
        cols.append((x, inner * w))
        x += inner * w + GUTTER

    # A room keeps its own name on the card, minus the word the label is
    # already carrying -- "Studio 2" under STUDIO prints as "2". A room
    # renamed to something else prints in full, because then the label is
    # the only thing saying what kind of thing it is.
    room = (studio or "").strip()
    if room.lower().startswith("studio "):
        room = room[7:].strip()
    when = _card_date(expires_on)      # spelled month -- see _card_date
    cells = [(str(sessions_total), "SESSION" if sessions_total == 1 else "SESSIONS"),
             (when, "VALID UNTIL"),
             (room or "\u2014", "STUDIO")]

    for (x0, w), (_value, cap) in zip(cols, cells):
        _centre_tracked(d, x0, w, y, cap, label, MUTE, 2.2)
    y += 22

    for (x0, w), (value, _cap) in zip(cols, cells):
        # Fitted only as a floor, for a font wider than the ones measured
        # against. Letter-spaced the way the member number above is set:
        # same treatment, not the same font or colour, so the card's figures
        # read as one family rather than a footer bolted on.
        f = _fit(d, value, w - VAL_TRACK * len(value), start=VAL, minimum=18)
        _centre_tracked(d, x0, w, y, value, f, INK, VAL_TRACK)
    y += 58

    # subtle dividers between the three columns
    for x0, w in cols[:-1]:
        rule_x = x0 + w + GUTTER / 2
        d.line([rule_x, tile[3] + 40 + 8, rule_x, y - 6], fill=RULE, width=1)

    d.line([MARGIN, y, CARD_W - MARGIN, y], fill=RULE, width=1)
    y += 20

    # --- token, quietly ------------------------------------------------
    tok_font = _font("serif", 12)
    _centre(d, y, token[:20], tok_font, "#B3ABA0")
    _centre(d, y + 17, token[20:], tok_font, "#B3ABA0")
    y += 46

    _centre(d, y, "Lost this card? We can revoke it and issue a new one.",
            _font("serif", 12), MUTE)
    y += 18

    # --- crop to the content, then frame it ----------------------------
    height = y + FRAME + 26
    card = card.crop((0, 0, CARD_W, height))
    d = ImageDraw.Draw(card)

    # A thin double rule. Reads as a certificate rather than a receipt.
    d.rectangle([FRAME, FRAME, CARD_W - FRAME - 1, height - FRAME - 1],
                outline=RULE, width=1)
    d.rectangle([FRAME + 5, FRAME + 5, CARD_W - FRAME - 6, height - FRAME - 6],
                outline=RULE, width=1)
    d.rectangle([FRAME + 5, height - FRAME - 11, CARD_W - FRAME - 6, height - FRAME - 6],
                fill=accent)

    out = io.BytesIO()
    card.save(out, "PNG", dpi=(300, 300))
    return out.getvalue()


def issue(repo, client_id: int, class_id: int) -> dict:
    """
    Mint this class's card for this client and store the picture: the
    credential, the PNG, and the stamped URL the screens link to.

    Both places that issue one go through here -- the client profile's
    Issue/Reissue button, and the renewal at the reception desk. It is the
    same three steps either way, and two copies of them would drift on the
    detail that is easiest to forget: the `?v=` stamp. `card_path()` gives
    one stable address per client per class, deliberately, so a reissue
    overwrites what the browser already holds and an edited end date comes
    out right in the file and wrong on the screen. Stamping it with the
    issue time changes the URL exactly when the bytes change.

    Deliberately here rather than in access.py: drawing a PNG is
    presentation. access.issue_card() below still owns the rule -- who may
    hold a card, and revoking the one it replaces.

    Raises whatever access.issue_card() refused with, as {"ok": False, ...};
    the caller turns that into its own kind of refusal.
    """
    import access
    import db
    import images

    r = access.issue_card(repo, client_id, class_id)
    if not r["ok"]:
        return r
    png = build_card(client_id, r["client_name"], r["token"],
                     r["sessions_total"], r["expires_on"],
                     class_name=r["class_name"], colour=r["class_colour"],
                     studio=r.get("studio_name"))
    now = db.now()
    slug = class_slug(r["class_name"])
    images.store(repo, images.CARD, client_id, png, "image/png",
                 variant=slug, now=now)
    return {"ok": True, "token": r["token"], "revoked": r["revoked"],
            "card_url": images.url(images.CARD, client_id, variant=slug,
                                   stamp=now)}
