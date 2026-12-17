"""The currency label for the company being looked at.

Business Central stores each company's amounts in that company's own currency, so
nothing here converts anything: this only decides whether a figure is written as
ALL or EUR. The server sets it once per request, before the analysis runs.

It is held per request (a context variable), not for the whole process: a read of an Albanian company and one of
the Kosovo company at the same moment wrote each other's label (audit R07, 17 Dec 2026). A new thread starts with
ALL; server.in_parallel carries the request's label into its pool.
"""
import contextvars

_current = contextvars.ContextVar("currency", default="ALL")


def set_current(code):
    _current.set((code or "ALL").upper())


def code():
    return _current.get()


def money(value, decimals=0):
    return f"{value:,.{decimals}f} {_current.get()}"
