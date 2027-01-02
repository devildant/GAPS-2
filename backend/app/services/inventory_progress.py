"""Report only pages already read by the media adapter. No extra count requests."""

from contextlib import contextmanager
from contextvars import ContextVar

_observer = ContextVar('inventory_observer', default=None)
_reservation = ContextVar('inventory_reservation', default=None)


class Cancelled(Exception):
    pass


@contextmanager
def observe(callback):
    token = _observer.set(callback)
    try:
        yield
    finally:
        _observer.reset(token)


@contextmanager
def reserve(tracker, generation):
    token = _reservation.set((tracker, generation))
    try:
        yield
    finally:
        _reservation.reset(token)


def check(tracker, generation):
    reservation = _reservation.get()
    if reservation and reservation[0] is tracker and generation != reservation[1]:
        raise Cancelled()


@contextmanager
def library(name, index, count, kind, callback=None):
    if callback is None:
        reservation = _reservation.get()
        if not reservation:
            yield
            return
        tracker, generation = reservation

        def callback(**values):
            if not tracker.update(generation, **values):
                raise Cancelled()

    processed = 0

    def update(size, total):
        nonlocal processed
        processed += size
        callback(phase='inventory', library=name, library_index=index, library_count=count,
                 inventory_kind=kind, processed=processed, total=total or 0)

    update(0, None)
    with observe(update):
        yield


def page(size, total):
    observer = _observer.get()
    if observer:
        observer(size, total)
