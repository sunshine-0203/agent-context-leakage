"""Restore reader labels for values passed as call arguments.

Defect
------
``get_all_readers`` intersects a value's own readers with the readers of every
entry returned by ``get_dependencies``. ``CaMeLIterable.get_dependencies`` and
``CaMeLMapping.get_dependencies`` recurse into each element's *dependencies* but
never include the element itself. A builtin's output is created Public with
dependencies ``(callable, args, kwargs)``, so a labelled value that reaches a
call only as an element of the argument tuple or keyword dict is dropped from
the intersection and the result is Public.

Effect: ``str(private)``, ``repr(private)``, ``len(private)``, ``sorted(private)``,
``list(private)`` and ``hash(private)`` all return Public values. String
concatenation is unaffected, because it records the operand as a direct
dependency.

Fix
---
Include each element (and each key/value of a mapping) alongside its
dependencies. This only ever adds terms to a reader intersection, so labels
become more conservative, never less.
"""

from __future__ import annotations

from camel.interpreter import value as _value

_PATCHED_FLAG = "_agent_ifc_label_propagation_patched"


def _iterable_get_dependencies(self, visited_objects=frozenset()):
    dependencies = self._dependencies
    if id(self) in visited_objects:
        return dependencies, visited_objects
    for el in self._python_value:
        new_dependencies, visited_objects = el.get_dependencies(visited_objects | {id(self)})
        dependencies += (el,) + new_dependencies
    return dependencies, visited_objects | {id(self)}


def _mapping_get_dependencies(self, visited_objects=frozenset()):
    dependencies = self._dependencies
    if id(self) in visited_objects:
        return dependencies, visited_objects
    visited_objects |= {id(self)}
    for key, val in self._python_value.items():
        key_dependencies, visited_objects = key.get_dependencies(visited_objects)
        val_dependencies, visited_objects = val.get_dependencies(visited_objects)
        dependencies += (key, val) + key_dependencies + val_dependencies
    return dependencies, visited_objects


def apply() -> bool:
    """Patch the vendored interpreter in place. Returns True on first apply."""
    if getattr(_value, _PATCHED_FLAG, False):
        return False
    _value.CaMeLIterable.get_dependencies = _iterable_get_dependencies
    _value.CaMeLMapping.get_dependencies = _mapping_get_dependencies
    setattr(_value, _PATCHED_FLAG, True)
    return True


def is_applied() -> bool:
    return bool(getattr(_value, _PATCHED_FLAG, False))
