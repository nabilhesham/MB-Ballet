"""
SQLite answers to the named questions in repo/ports.py.

These keep their joins. The Mongo implementations will look quite different
— a few `$in` fetches joined in Python rather than a `$lookup` pipeline —
and that is fine: the contract is the dict that comes back, which the parity
tests check directly.
"""

import db
import identity

from ..ports import (AccessPort, BookingsPort, ClassesPort, ClientsPort,
                     EventsPort, InstructorsPort, PlansPort, SessionsPort,
                     ShopPort)


def _marks(values):
    return ",".join("?" * len(values))


class SqliteSessions(SessionsPort):

    def sessions_in_range(self, start=None, end=None, class_id=None,
                          not_booked_by=None):
        sql = ("SELECT s.*, c.name AS class_name, c.colour,"
               "       i.name AS instructor_name, st.name AS studio_name,"
               "  (SELECT COUNT(*) FROM bookings b WHERE b.session_id=s.id) AS booked,"
               "  (SELECT COUNT(*) FROM bookings b WHERE b.session_id=s.id"
               "     AND b.status='present') AS attended"
               "  FROM sessions s JOIN classes c ON c.id=s.class_id"
               "  LEFT JOIN instructors i ON i.id=s.instructor_id"
               "  LEFT JOIN studios st ON st.id=s.studio_id"
               " WHERE 1=1")
        params = []
        # A bound left out is left off the query — see the note on the port.
        if start is not None:
            sql += " AND s.starts_at >= ?"
            params.append(start)
        if end is not None:
            sql += " AND s.starts_at < ?"
            params.append(end)
        if class_id:
            sql += " AND s.class_id = ?"
            params.append(class_id)
        if not_booked_by:
            sql += (" AND NOT EXISTS (SELECT 1 FROM bookings b"
                    "   WHERE b.session_id = s.id AND b.client_id = ?)")
            params.append(not_booked_by)
        sql += " ORDER BY s.starts_at, s.id"
        return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def slot_conflict(self, starts_at, ends_at, studio_id, exclude_id=None):
        sql = ("SELECT s.id, s.starts_at, s.duration_hours, c.name AS class_name,"
               "       st.name AS studio_name"
               "  FROM sessions s JOIN classes c ON c.id = s.class_id"
               "  LEFT JOIN studios st ON st.id = s.studio_id"
               " WHERE s.status != 'cancelled'"
               "   AND s.starts_at < ? AND s.ends_at > ?")
        params = [ends_at, starts_at]
        # One room at a time. `IS NULL`, not `= NULL`, so an unplaced
        # session is its own room rather than matching nothing -- see
        # access.slot_conflict() for why that state should not arise.
        if studio_id is None:
            sql += " AND s.studio_id IS NULL"
        else:
            sql += " AND s.studio_id = ?"
            params.append(studio_id)
        if exclude_id is not None:
            sql += " AND s.id != ?"
            params.append(exclude_id)
        row = self.conn.execute(
            sql + " ORDER BY s.starts_at, s.id LIMIT 1", params).fetchone()
        return dict(row) if row else None

    def due_sessions(self, now):
        # Either write still outstanding counts as due: the status, or a slot
        # nobody has settled. A session somebody marked `completed` by hand
        # from the session page can still hold `booked` slots, and with only
        # the status tested those slots would sit there for ever.
        return [dict(r) for r in self.conn.execute(
            "SELECT s.id, s.ends_at FROM sessions s"
            " WHERE s.status != 'cancelled'"
            "   AND s.ends_at IS NOT NULL AND s.ends_at < ?"
            "   AND (s.status = 'scheduled'"
            "        OR EXISTS (SELECT 1 FROM bookings b"
            "                    WHERE b.session_id = s.id"
            "                      AND b.status = 'booked'))"
            " ORDER BY s.ends_at, s.id", (now,)).fetchall()]

    def next_session_end(self, now):
        return self.conn.execute(
            "SELECT MIN(ends_at) t FROM sessions"
            " WHERE ends_at >= ? AND status != 'cancelled'", (now,)).fetchone()["t"]

    def session_detail(self, session_id):
        row = self.conn.execute(
            "SELECT s.*, c.name AS class_name, c.colour, i.name AS instructor_name,"
            "       st.name AS studio_name"
            "  FROM sessions s JOIN classes c ON c.id=s.class_id"
            "  LEFT JOIN instructors i ON i.id=s.instructor_id"
            "  LEFT JOIN studios st ON st.id=s.studio_id WHERE s.id=?",
            (session_id,)).fetchone()
        return dict(row) if row else None


class SqliteClasses(ClassesPort):

    # The last day each plan covers: the later of its own expires_on and the
    # last session it pays for. Shared by the two membership queries below,
    # which must agree about who is still a student -- see ports.py.
    # access.plan_end() is the same rule for one plan, in Python.
    _PLAN_END = (
        " WITH plan_end AS ("
        "   SELECT sub.id AS sub_id,"
        "          MAX(COALESCE(sub.expires_on, ''),"
        "              COALESCE((SELECT MAX(date(s2.starts_at,'unixepoch','localtime'))"
        "                          FROM bookings b2"
        "                          JOIN sessions s2 ON s2.id = b2.session_id"
        "                         WHERE b2.subscription_id = sub.id), '')) AS ends"
        "     FROM subscriptions sub)")

    # A booking's end: its plan's, or -- with no plan behind it (older rows,
    # subscription_id NULL) -- its own session's day, the same fallback
    # _decide() makes. Kept as one string so the two queries cannot drift.
    _BOOKING_END = ("COALESCE(NULLIF(pe.ends, ''),"
                    " date(s.starts_at,'unixepoch','localtime'))")

    def classes_with_counts(self, active, lapsed_before):
        return [dict(r) for r in self.conn.execute(
            self._PLAN_END +
            " SELECT c.*, i.name AS instructor_name, st.name AS studio_name,"
            "  (SELECT COUNT(*) FROM sessions s WHERE s.class_id=c.id"
            "     AND s.starts_at > ? AND s.status='scheduled') AS upcoming,"
            "  (SELECT COUNT(*) FROM ("
            "     SELECT b.client_id FROM bookings b"
            "       JOIN sessions s ON s.id=b.session_id"
            # The client, only so that an archived one is left out. This is
            # the join class_students() has had all along and this count had
            # not, which is exactly how the card read one more than the page
            # it opens: archiving a client takes them off the roster and was
            # leaving them in the number beside it.
            "       JOIN clients cl ON cl.id=b.client_id AND cl.active=1"
            "       LEFT JOIN subscriptions sub ON sub.id = b.subscription_id"
            "       LEFT JOIN plan_end pe ON pe.sub_id = b.subscription_id"
            "      WHERE s.class_id=c.id"
            f"       AND {self._FUNDS_THIS_CLASS % 'c.id'}"
            "      GROUP BY b.client_id"
            f"     HAVING MAX({self._BOOKING_END}) >= ?)) AS students"
            " FROM classes c LEFT JOIN instructors i ON i.id = c.instructor_id"
            "  LEFT JOIN studios st ON st.id = c.studio_id"
            " WHERE c.active=? ORDER BY c.name, c.id",
            (db.now(), lapsed_before, active)).fetchall()]

    def class_sessions(self, class_id, limit):
        return [dict(r) for r in self.conn.execute(
            "SELECT s.*, i.name AS instructor_name, st.name AS studio_name,"
            "  (SELECT COUNT(*) FROM bookings b WHERE b.session_id=s.id) AS booked,"
            "  (SELECT COUNT(*) FROM bookings b WHERE b.session_id=s.id"
            "     AND b.status='present') AS attended"
            "  FROM sessions s LEFT JOIN instructors i ON i.id = s.instructor_id"
            "  LEFT JOIN studios st ON st.id = s.studio_id"
            " WHERE s.class_id=? ORDER BY s.starts_at DESC, s.id DESC LIMIT ?",
            (class_id, limit)).fetchall()]

    # Membership is the booking's *plan's* class, not the session's -- see
    # ports.py's class_students(). One string so the roster and the Classes
    # list's count cannot drift; `?` is this class, twice.
    _FUNDS_THIS_CLASS = "(b.subscription_id IS NULL OR sub.class_id = %s)"

    def class_students(self, class_id, lapsed_before):
        return [dict(r) for r in self.conn.execute(
            self._PLAN_END +
            " SELECT cl.id, cl.name_en, cl.phone, cl.photo_path, cl.notes,"
            "       COUNT(b.id) AS slots,"
            "       SUM(CASE WHEN b.status='present' THEN 1 ELSE 0 END) AS attended"
            "  FROM bookings b JOIN sessions s ON s.id=b.session_id"
            "  JOIN clients cl ON cl.id=b.client_id"
            "  LEFT JOIN subscriptions sub ON sub.id = b.subscription_id"
            "  LEFT JOIN plan_end pe ON pe.sub_id = b.subscription_id"
            " WHERE s.class_id=? AND cl.active=1"
            f"   AND {self._FUNDS_THIS_CLASS % '?'}"
            " GROUP BY cl.id"
            f" HAVING MAX({self._BOOKING_END}) >= ?"
            " ORDER BY cl.name_en, cl.id",
            (class_id, class_id, lapsed_before)).fetchall()]


class SqliteShop(ShopPort):

    # One join, three sets of columns -- the same idiom the three booking
    # lists use. A sale names a product and a buyer; which of the two the
    # caller already knows is the only difference between the questions.
    _SALE_JOIN = ("  FROM product_sales ps"
                  "  JOIN products p ON p.id = ps.product_id"
                  "  JOIN clients c ON c.id = ps.client_id")

    # The line total. NULL unit_price is unpriced, not zero, so it has to
    # drop out of the sum rather than add nothing to it -- COALESCE(SUM(..))
    # over no rows is what makes the answer a number either way.
    _LINE = "ps.qty * ps.unit_price"

    def shop_takings(self, day_from, day_to):
        r = self.conn.execute(
            f"SELECT COALESCE(SUM({self._LINE}),0) paid,"
            "       COALESCE(SUM(ps.qty),0) items,"
            "       COUNT(*) sales,"
            "       SUM(CASE WHEN ps.unit_price IS NULL THEN 1 ELSE 0 END) unpriced"
            "  FROM product_sales ps JOIN clients c ON c.id = ps.client_id"
            " WHERE c.active=1 AND ps.paid_on >= ? AND ps.paid_on < ?",
            (day_from, day_to)).fetchone()
        return {"paid": r["paid"] or 0, "items": r["items"] or 0,
                "sales": r["sales"] or 0, "unpriced": r["unpriced"] or 0}

    def purchases_between(self, day_from, day_to):
        return [dict(r) for r in self.conn.execute(
            "SELECT ps.id, ps.qty, ps.unit_price, ps.size, ps.paid_on, ps.notes,"
            "       ps.product_id, ps.client_id,"
            "       p.name AS product_name, c.name_en AS client_name"
            + self._SALE_JOIN +
            " WHERE c.active=1 AND ps.paid_on >= ? AND ps.paid_on < ?"
            " ORDER BY c.name_en, ps.id", (day_from, day_to)).fetchall()]

    def plans_paid_between(self, day_from, day_to):
        return [dict(r) for r in self.conn.execute(
            "SELECT s.id, s.plan, s.price, s.paid_on, s.sessions_total,"
            "       s.client_id, c.name_en AS client_name,"
            "       cl.name AS class_name, cl.colour"
            "  FROM subscriptions s JOIN clients c ON c.id = s.client_id"
            "  LEFT JOIN classes cl ON cl.id = s.class_id"
            " WHERE c.active=1 AND s.paid_on >= ? AND s.paid_on < ?"
            " ORDER BY c.name_en, s.id", (day_from, day_to)).fetchall()]

    def client_purchases(self, client_id):
        return [dict(r) for r in self.conn.execute(
            "SELECT ps.id, ps.qty, ps.unit_price, ps.size, ps.paid_on, ps.notes,"
            "       ps.created_at, ps.product_id,"
            "       p.name AS product_name, p.photo_path"
            + self._SALE_JOIN +
            " WHERE ps.client_id=?"
            " ORDER BY ps.created_at DESC, ps.id DESC", (client_id,)).fetchall()]

    def product_buyers(self, product_id):
        return [dict(r) for r in self.conn.execute(
            "SELECT ps.id, ps.qty, ps.unit_price, ps.size, ps.paid_on, ps.notes,"
            "       ps.created_at, ps.client_id,"
            "       c.name_en AS client_name, c.phone, c.photo_path"
            + self._SALE_JOIN +
            " WHERE ps.product_id=?"
            " ORDER BY ps.created_at DESC, ps.id DESC", (product_id,)).fetchall()]


class SqliteBookings(BookingsPort):

    def plan_counts(self, sub_id):
        return self.plan_counts_bulk([sub_id])[sub_id]

    def plan_counts_bulk(self, sub_ids):
        out = {s: {"assigned": 0, "present": 0, "absent": 0} for s in sub_ids}
        if not sub_ids:
            return out
        rows = self.conn.execute(
            "SELECT subscription_id AS sub, COUNT(*) assigned,"
            "       SUM(CASE WHEN status='present' THEN 1 ELSE 0 END) present,"
            "       SUM(CASE WHEN status='absent'  THEN 1 ELSE 0 END) absent"
            f"  FROM bookings WHERE subscription_id IN ({_marks(sub_ids)})"
            "  GROUP BY subscription_id", tuple(sub_ids)).fetchall()
        for r in rows:
            out[r["sub"]] = {"assigned": r["assigned"] or 0,
                             "present": r["present"] or 0,
                             "absent": r["absent"] or 0}
        return out

    def attendance_counts(self, session_ids):
        out = {s: {"booked": 0, "attended": 0} for s in session_ids}
        if not session_ids:
            return out
        rows = self.conn.execute(
            "SELECT session_id AS sid, COUNT(*) booked,"
            "       SUM(CASE WHEN status='present' THEN 1 ELSE 0 END) attended"
            f"  FROM bookings WHERE session_id IN ({_marks(session_ids)})"
            "  GROUP BY session_id", tuple(session_ids)).fetchall()
        for r in rows:
            out[r["sid"]] = {"booked": r["booked"] or 0,
                             "attended": r["attended"] or 0}
        return out

    def check_in_booking(self, booking_id, at):
        return self.conn.execute(
            "UPDATE bookings SET status='present', checked_in_at=?,"
            "       checked_in_by='kiosk'"
            " WHERE id=? AND status != 'present'", (at, booking_id)).rowcount > 0

    def settle_session_absences(self, session_id, now, frozen_sub_ids):
        # One session named directly: no join onto sessions and no time
        # comparison, because the caller running at all is the answer to
        # "has it finished". See the port.
        # settled_at records that *this* is what wrote the row off, and when.
        # An absence has no other timestamp -- checked_in_at stays NULL --
        # so without it there is no way to tell an absence written at the
        # session's own end from one written by hand an hour earlier.
        sql = ("UPDATE bookings SET status='absent', settled_at=?"
               " WHERE status='booked' AND session_id=?")
        params = [now, session_id]
        if frozen_sub_ids:
            sql += (f" AND (subscription_id IS NULL"
                    f"      OR subscription_id NOT IN ({_marks(frozen_sub_ids)}))")
            params.extend(frozen_sub_ids)
        return self.conn.execute(sql, params).rowcount


class SqliteClients(ClientsPort):

    # The three booking lists share a join but not their columns, so they
    # stay three named questions rather than one method with flags. Widening
    # them into a single superset would change what the profile receives.
    _BOOKING_JOIN = (
        "  FROM bookings b JOIN sessions s ON s.id = b.session_id"
        "  JOIN classes cl ON cl.id = s.class_id"
        "  LEFT JOIN instructors i ON i.id = s.instructor_id")

    def search_clients(self, active, q):
        # The plain match is against the stored text, which is whatever was
        # written down. identity.search_needle() is the second needle that
        # reconciles the three shapes one mobile arrives in -- see there --
        # and is None for anything not worth treating as a number, so an
        # ordinary search is the query it always was.
        like = f"%{q}%"
        key = identity.search_needle(q)
        bykey = f"%{key}%" if key else like
        return [dict(r) for r in self.conn.execute(
            "SELECT c.* FROM clients c"
            " WHERE c.active = ? AND (? = '' OR c.name_en LIKE ? OR c.phone LIKE ?"
            "   OR c.school LIKE ? OR c.phone LIKE ?)"
            " ORDER BY c.name_en, c.id",
            (active, q, like, like, like, bykey)).fetchall()]

    def clients_by_phone_key(self, key):
        # The comparison is the last ten digits, which no index can answer:
        # a stored number may carry spaces, dashes or a +20, so a suffix LIKE
        # over the raw text would miss the very duplicates this exists to
        # catch. Reading the numbers and comparing in Python is what both
        # backends do, and it happens only when a client is created or their
        # number edited — never on a page reception waits for.
        rows = self.conn.execute(
            "SELECT id, name_en, phone, active FROM clients"
            " WHERE phone IS NOT NULL AND phone != '' ORDER BY id").fetchall()
        return [dict(r) for r in rows if identity.phone_key(r["phone"]) == key]

    def card_counts_bulk(self, client_ids):
        out = {c: 0 for c in client_ids}
        if not client_ids:
            return out
        rows = self.conn.execute(
            "SELECT client_id, COUNT(*) n FROM credentials"
            f" WHERE revoked_at IS NULL AND client_id IN ({_marks(client_ids)})"
            " GROUP BY client_id", tuple(client_ids)).fetchall()
        for r in rows:
            out[r["client_id"]] = r["n"]
        return out

    def client_cards(self, client_id):
        return [dict(r) for r in self.conn.execute(
            "SELECT cr.id, cr.token, cr.class_id, cr.issued_at,"
            "       cl.name AS class_name, cl.colour"
            "  FROM credentials cr LEFT JOIN classes cl ON cl.id = cr.class_id"
            " WHERE cr.client_id=? AND cr.revoked_at IS NULL"
            " ORDER BY cl.name, cr.id", (client_id,)).fetchall()]

    def client_upcoming(self, client_id, now):
        return [dict(r) for r in self.conn.execute(
            "SELECT b.id AS booking_id, b.status, s.id AS session_id, s.starts_at,"
            "       s.duration_hours, s.class_id, cl.name AS class_name, cl.colour,"
            "       i.name AS instructor_name"
            + self._BOOKING_JOIN +
            " WHERE b.client_id=? AND s.starts_at >= ? AND s.status != 'cancelled'"
            " ORDER BY s.starts_at, s.id", (client_id, now)).fetchall()]

    def merge_client_facts(self, client_id, **facts):
        joined = facts.pop("joined_on", None)
        sets = [f"{k}=COALESCE({k},?)" for k in facts]
        params = list(facts.values())
        if joined is not None:
            # MIN() with two arguments is the scalar form, not the aggregate.
            sets.append("joined_on=MIN(joined_on,?)")
            params.append(joined)
        if not sets:
            return
        self.conn.execute(
            f"UPDATE clients SET {', '.join(sets)} WHERE id=?",
            (*params, client_id))

    def takings(self, date_field, month_from, month_to):
        # Interpolated into the SQL below, so the whitelist is the thing that
        # keeps it safe -- never a caller's string. "joined_on" is the
        # client's column; the other two are the plan's. A NULL paid_on fails
        # both comparisons and drops out, which is what an unpaid plan should
        # do to a figure about money that arrived.
        assert date_field in ("joined_on", "starts_on", "paid_on"), date_field
        col = f"c.{date_field}" if date_field == "joined_on" else f"s.{date_field}"
        r = self.conn.execute(
            "SELECT COALESCE(SUM(s.price),0) paid,"
            "       SUM(CASE WHEN s.price IS NULL THEN 1 ELSE 0 END) unpriced,"
            "       COUNT(*) plans"
            "  FROM subscriptions s JOIN clients c ON c.id=s.client_id"
            f" WHERE c.active=1 AND {col} >= ? AND {col} < ?",
            (month_from, month_to)).fetchone()
        return {"paid": r["paid"] or 0, "unpriced": r["unpriced"] or 0,
                "plans": r["plans"] or 0}

    def plan_slot_times(self, sub_ids):
        out = {}
        if not sub_ids:
            return out
        for r in self.conn.execute(
                "SELECT b.subscription_id sid, s.starts_at t FROM bookings b"
                "  JOIN sessions s ON s.id=b.session_id"
                f" WHERE b.subscription_id IN ({_marks(sub_ids)})"
                "   AND s.status != 'cancelled'"
                " ORDER BY b.subscription_id, s.starts_at", tuple(sub_ids)):
            out.setdefault(r["sid"], []).append(r["t"])
        return out

    def joined_counts(self, windows):
        if not windows:
            return []
        sums = ", ".join(
            "SUM(CASE WHEN joined_on >= ? AND joined_on < ? THEN 1 ELSE 0 END)"
            for _ in windows)
        params = [x for w in windows for x in w]
        r = self.conn.execute(
            f"SELECT {sums} FROM clients WHERE active=1", params).fetchone()
        return [r[i] or 0 for i in range(len(windows))]

    def plan_sessions(self, client_id, sub_id):
        return [dict(r) for r in self.conn.execute(
            "SELECT b.status, b.checked_in_at, s.id AS session_id, s.starts_at,"
            "       s.duration_hours, cl.name AS class_name, cl.colour,"
            "       i.name AS instructor_name"
            + self._BOOKING_JOIN +
            " WHERE b.client_id=? AND b.subscription_id=?"
            " ORDER BY s.starts_at, s.id", (client_id, sub_id)).fetchall()]


class SqliteAccess(AccessPort):

    def credential_by_token(self, token):
        row = self.conn.execute(
            "SELECT cr.*, c.name AS class_name, c.colour FROM credentials cr"
            "  LEFT JOIN classes c ON c.id = cr.class_id"
            " WHERE cr.token=?", (token,)).fetchone()
        return dict(row) if row else None

    def client_bookings(self, client_id):
        return [dict(r) for r in self.conn.execute(
            "SELECT b.id AS booking_id, b.status, b.checked_in_at,"
            "       b.subscription_id, s.id AS session_id, s.starts_at,"
            "       s.duration_hours, s.status AS session_status,"
            "       s.class_id AS session_class_id,"
            "       c.name AS class_name, c.colour,"
            "       i.name AS instructor_name,"
            "       sub.class_id AS plan_class_id"
            "  FROM bookings b JOIN sessions s ON s.id = b.session_id"
            "  JOIN classes c ON c.id = s.class_id"
            "  LEFT JOIN subscriptions sub ON sub.id = b.subscription_id"
            "  LEFT JOIN instructors i ON i.id = s.instructor_id"
            " WHERE b.client_id = ?"
            " ORDER BY s.starts_at, s.id", (client_id,)).fetchall()]

    def giveable_slots(self, client_id, now):
        return [dict(r) for r in self.conn.execute(
            "SELECT b.session_id, b.status, s.starts_at, c.name AS class_name,"
            "       c.colour, sub.plan AS plan_name, pc.name AS plan_class"
            "  FROM bookings b JOIN sessions s ON s.id = b.session_id"
            "  JOIN classes c ON c.id = s.class_id"
            "  LEFT JOIN subscriptions sub ON sub.id = b.subscription_id"
            "  LEFT JOIN classes pc ON pc.id = sub.class_id"
            " WHERE b.client_id = ? AND s.status != 'cancelled'"
            "   AND ((b.status = 'booked' AND s.starts_at > ?) OR b.status = 'absent')"
            " ORDER BY s.starts_at, s.id", (client_id, now)).fetchall()]

    def session_roster(self, session_id):
        return [dict(r) for r in self.conn.execute(
            "SELECT b.id AS booking_id, b.status, b.checked_in_at,"
            "       b.checked_in_by, b.settled_at,"
            "       cl.id, cl.name_en, cl.phone, cl.photo_path, cl.notes"
            "  FROM bookings b JOIN clients cl ON cl.id = b.client_id"
            " WHERE b.session_id = ? ORDER BY cl.name_en, cl.id",
            (session_id,)).fetchall()]

    def day_attendance_totals(self, start, end):
        r = self.conn.execute(
            "SELECT COUNT(*) expected,"
            "       SUM(CASE WHEN b.status='present' THEN 1 ELSE 0 END) arrived,"
            "       SUM(CASE WHEN b.status='absent'  THEN 1 ELSE 0 END) absent"
            "  FROM bookings b JOIN sessions s ON s.id = b.session_id"
            " WHERE s.starts_at >= ? AND s.starts_at < ? AND s.status != 'cancelled'",
            (start, end)).fetchone()
        return {"expected": r["expected"] or 0, "arrived": r["arrived"] or 0,
                "absent": r["absent"] or 0}


class SqlitePlans(PlansPort):

    def active_plans_with_clients(self):
        return [dict(r) for r in self.conn.execute(
            "SELECT c.id, c.name_en, c.phone, s.id AS sub_id, s.plan"
            "  FROM clients c JOIN subscriptions s ON s.client_id=c.id AND s.active=1"
            " WHERE c.active=1 ORDER BY s.id").fetchall()]

    def last_session_ts(self, sub_id):
        return self.conn.execute(
            "SELECT MAX(s.starts_at) t FROM bookings b"
            "  JOIN sessions s ON s.id=b.session_id"
            " WHERE b.subscription_id=?", (sub_id,)).fetchone()["t"]

    def last_session_ts_bulk(self, sub_ids):
        if not sub_ids:
            return {}
        return {r["sid"]: r["t"] for r in self.conn.execute(
            "SELECT b.subscription_id sid, MAX(s.starts_at) t FROM bookings b"
            "  JOIN sessions s ON s.id=b.session_id"
            f" WHERE b.subscription_id IN ({_marks(sub_ids)})"
            " GROUP BY b.subscription_id", tuple(sub_ids)).fetchall()
            if r["t"] is not None}

    def max_starts_at(self, session_ids):
        if not session_ids:
            return None
        return self.conn.execute(
            f"SELECT MAX(starts_at) t FROM sessions WHERE id IN ({_marks(session_ids)})",
            tuple(session_ids)).fetchone()["t"]

    def plan_rows(self, sub_ids):
        if not sub_ids:
            return {}
        return {r["id"]: dict(r) for r in self.conn.execute(
            "SELECT s.*, c.name AS class_name, c.colour AS class_colour,"
            "  (SELECT COUNT(*) FROM bookings b"
            "     WHERE b.subscription_id=s.id) AS assigned,"
            "  (SELECT COUNT(*) FROM bookings b WHERE b.subscription_id=s.id"
            "     AND b.status='present') AS present,"
            "  (SELECT COUNT(*) FROM bookings b WHERE b.subscription_id=s.id"
            "     AND b.status='absent') AS absent"
            "  FROM subscriptions s LEFT JOIN classes c ON c.id = s.class_id"
            f" WHERE s.id IN ({_marks(sub_ids)})", tuple(sub_ids)).fetchall()}

    def active_plans_for(self, client_ids):
        if not client_ids:
            return {}
        rows = self.conn.execute(
            "SELECT * FROM subscriptions"
            f" WHERE active=1 AND client_id IN ({_marks(client_ids)})"
            " ORDER BY expires_on ASC, id ASC", tuple(client_ids)).fetchall()
        out = {}
        for r in rows:
            # ORDER BY expires_on ASC, so the first seen for a client is the
            # soonest to expire -- the one needing attention.
            out.setdefault(r["client_id"], dict(r))
        return out

    def classes_for(self, client_ids):
        if not client_ids:
            return {}
        rows = self.conn.execute(
            "SELECT s.client_id, cl.id, cl.name, cl.colour"
            "  FROM subscriptions s JOIN classes cl ON cl.id = s.class_id"
            f" WHERE s.active=1 AND s.client_id IN ({_marks(client_ids)})"
            " ORDER BY cl.name, cl.id", tuple(client_ids)).fetchall()
        out = {}
        for r in rows:
            mine = out.setdefault(r["client_id"], [])
            # One plan per class per client is the invariant (see
            # active_plan()), but two live plans in one class is a state the
            # database can hold, and the same class twice in a cell would
            # read as a fault in the screen rather than in the data.
            if not any(c["id"] == r["id"] for c in mine):
                mine.append({"id": r["id"], "name": r["name"],
                             "colour": r["colour"]})
        return out


class SqliteInstructors(InstructorsPort):

    def taught_totals_bulk(self, instructor_ids, start=None, end=None,
                           status="completed"):
        out = {i: {"sessions": 0, "hours": 0.0} for i in instructor_ids}
        if not instructor_ids:
            return out
        sql = ("SELECT instructor_id AS iid, COUNT(*) n,"
               "       COALESCE(SUM(duration_hours),0) h FROM sessions"
               f" WHERE instructor_id IN ({_marks(instructor_ids)})")
        params = list(instructor_ids)
        if status:
            sql += " AND status = ?"
            params.append(status)
        if start is not None:
            sql += " AND starts_at >= ?"
            params.append(start)
        if end is not None:
            sql += " AND starts_at < ?"
            params.append(end)
        sql += " GROUP BY instructor_id"
        for r in self.conn.execute(sql, params).fetchall():
            out[r["iid"]] = {"sessions": r["n"], "hours": round(r["h"] or 0, 2)}
        return out

    def salary_hours(self, instructor_id, period_from, period_to):
        r = self.conn.execute(
            "SELECT COALESCE(SUM(hours),0) h, COUNT(*) days,"
            "       MIN(work_date) a, MAX(work_date) b"
            " FROM instructor_hours WHERE instructor_id=?"
            "   AND work_date >= ? AND work_date <= ?",
            (instructor_id, period_from, period_to)).fetchone()
        return {"hours": round(r["h"] or 0, 2), "days": r["days"],
                "from": r["a"], "to": r["b"]}

    def adjustments_sum(self, instructor_id, period_from, period_to):
        r = self.conn.execute(
            "SELECT COALESCE(SUM(delta_hours),0) d FROM instructor_hour_adjustments"
            " WHERE instructor_id=? AND adjustment_date >= ? AND adjustment_date <= ?",
            (instructor_id, period_from, period_to)).fetchone()
        return round(r["d"] or 0, 2)

    def instructor_sessions(self, instructor_id, start, end, limit):
        return [dict(r) for r in self.conn.execute(
            "SELECT s.id, s.starts_at, s.duration_hours, s.status,"
            "       c.name AS class_name, c.colour, st.name AS studio_name,"
            "  (SELECT COUNT(*) FROM bookings b WHERE b.session_id=s.id"
            "     AND b.status='present') AS attended"
            "  FROM sessions s JOIN classes c ON c.id = s.class_id"
            "  LEFT JOIN studios st ON st.id = s.studio_id"
            " WHERE s.instructor_id = ? AND s.starts_at >= ? AND s.starts_at < ?"
            " ORDER BY s.starts_at DESC, s.id DESC LIMIT ?",
            (instructor_id, start, end, limit)).fetchall()]


class SqliteEvents(EventsPort):

    def recent_events(self, since, limit):
        return [dict(r) for r in self.conn.execute(
            "SELECT e.id, e.scanned_at, e.decision, e.reason, e.confirmed_at,"
            "       c.name_en, cl.name AS class_name"
            "  FROM access_events e LEFT JOIN clients c ON c.id=e.client_id"
            "  LEFT JOIN sessions s ON s.id=e.session_id"
            "  LEFT JOIN classes cl ON cl.id=s.class_id"
            " WHERE e.scanned_at >= ? ORDER BY e.scanned_at DESC, e.id DESC"
            " LIMIT ?", (since, limit)).fetchall()]

    def event_totals(self, since):
        r = self.conn.execute(
            "SELECT SUM(CASE WHEN source='scan' THEN 1 ELSE 0 END) scans,"
            "       SUM(CASE WHEN decision='deny' THEN 1 ELSE 0 END) denied"
            "  FROM access_events WHERE scanned_at >= ?", (since,)).fetchone()
        return {"scans": r["scans"] or 0, "denied": r["denied"] or 0}
