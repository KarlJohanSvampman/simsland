"""core/events.py -- the name some modules import emit() under: emit(event_type, data, world=None). The module didn't exist
until 2026-12-28, and each of them swallowed the error: being walked in on, blushing, a birth, a child's milestones never
reached anyone."""

from core import event_bus


def emit(event_type, data=None, world=None):
    event_bus.emit(event_type, data)
