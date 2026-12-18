"""The rows of a period as a stream from the local file (R05, 18 Dec 2026).

A year to date and the same dates last year are some 360,000 purchase value entries: held as Python lists they took
the Purchasing tower past its 300 MB and Docker restarted it (HTTP 502). Rows stands in for such a list: each pass
over it reads the period from SQLite a batch at a time (localdb.stream), cut to the locations of the read in the
query itself, so what stays in memory is what the builders keep (their sums by item, location, day, document), not
the entries. The month chunks are read in the order period_rows() gave them, each oldest entry first, so the order
the builders see is the one they saw before.
"""
import localdb


class Rows:
    def __init__(self, kind, company, chunks, locations=None, pred=None):
        self.kind, self.company, self.chunks = kind, company, list(chunks)       # [(from ISO, to ISO)]
        self.locations = None if locations is None else {str(x).strip().upper() for x in locations}
        self.pred = pred                                                         # a further test, in Python

    def __iter__(self):
        for a, b in self.chunks:
            for r in localdb.stream(self.kind, self.company, a, b, self.locations):
                if self.pred is None or self.pred(r):
                    yield r

    def where(self, pred=None, locations=None):
        """The same period cut further (a location set in SQL, a test in Python): a new stream, nothing read."""
        L = self.locations
        if locations is not None:
            want = {str(x).strip().upper() for x in locations}
            L = want if L is None else (L & want)
        if pred is not None and self.pred is not None:
            p1, p2 = self.pred, pred
            pred = lambda r: p1(r) and p2(r)
        return Rows(self.kind, self.company, self.chunks, L, pred or self.pred)

    def __add__(self, other):
        return Chain(self, other)

    def __len__(self):
        if self.pred is not None:
            return sum(1 for _ in self)
        return sum(localdb.aggregate(self.kind, self.company, a, b, "COUNT(*)", locations=self.locations)[0][0] for a, b in self.chunks)

    def __bool__(self):
        return any(True for _ in self)

    def aggregate(self, select, group_by=""):
        if not self.chunks:
            return [(None,) * (select.count(",") + 1)]
        a, b = self.chunks[0][0], self.chunks[-1][1]
        return localdb.aggregate(self.kind, self.company, a, b, select, group_by, self.locations)

    def entry_range(self):
        """(lowest, highest) Entry_No of the period, asked of SQLite (None, None when empty)."""
        if self.pred is not None:
            lo = hi = None
            for r in self:
                e = r.get("Entry_No") or 0
                lo, hi = (e if lo is None else min(lo, e)), (e if hi is None else max(hi, e))
            return lo, hi
        lo, hi = self.aggregate("MIN(entry_no), MAX(entry_no)")[0]
        return lo, hi


class Chain:
    """Two streams one after the other (rows + rows)."""
    def __init__(self, *parts):
        self.parts = parts

    def __iter__(self):
        for p in self.parts:
            yield from p

    def __add__(self, other):
        return Chain(*self.parts, other)


class ListRows(list):
    """A list of rows that answers as Rows does (where, entry_range): the short reads and the tests hand lists to the
    same builders."""
    def where(self, pred=None, locations=None):
        want = None if locations is None else {str(x).strip().upper() for x in locations}
        return ListRows(r for r in self
                        if (want is None or str(r.get("Location_Code") or "").strip().upper() in want)
                        and (pred is None or pred(r)))

    def entry_range(self):
        nos = [r.get("Entry_No") or 0 for r in self]
        return (min(nos), max(nos)) if nos else (None, None)
