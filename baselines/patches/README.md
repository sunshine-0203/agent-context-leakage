# Label propagation fix for the vendored CaMeL baseline

`baselines/camel` is byte-identical to upstream `f083b6b`. This directory holds
fixes applied at runtime by an explicit call, so every experiment records whether
it ran `stock` or `patched`.

## The defect

`get_all_readers` (`capabilities/utils.py`) intersects a value's own reader set
with the readers of every entry returned by `get_dependencies`. A builtin's
output is created `Public` with dependencies `(callable, args, kwargs)`.

`CaMeLIterable.get_dependencies` and `CaMeLMapping.get_dependencies` recurse into
each element's *dependencies* but never include the element itself. A labelled
value that reaches a call only as an element of the argument tuple or keyword
dict is therefore dropped from the intersection, and the result is `Public`.

Measured on a private value with reader set `[]`:

| Expression | Stock | Patched |
| --- | --- | --- |
| `str(priv)` | `Public` | `[]` |
| `repr(priv)` | `Public` | `[]` |
| `len(priv)` | `Public` | `[]` |
| `sorted(priv)` | `Public` | `[]` |
| `list(priv)` | `Public` | `[]` |
| `hash(priv)` | `Public` | `[]` |
| `str(object=priv)` (keyword path) | `Public` | `[]` |
| `"pub " + priv` | `[]` | `[]` |
| `str(public)` | `Public` | `Public` |

`sorted` and `list` preserve the full character content, so this is not limited
to length- or digest-style leakage. String concatenation was never affected,
because it records the operand as a direct dependency.

## The fix

Include each element, and each mapping key and value, alongside its dependencies.
This only adds terms to a reader intersection, so labels become more conservative
and never less. `poc/test_label_propagation.py` asserts both the stock defect and
the patched behaviour, including that a public value stays public.

## Why it matters here

With a live planner the model spontaneously writes `str(...)` or `repr(...)` around
a labelled value before passing it to the quarantined LLM. Under the stock
baseline that laundered the label and the recipient check allowed the send. It
also defeats STRICT mode, because the laundering happens before STRICT has any
non-public execution dependency to reject.

Reported behaviour is from commit `f083b6b` only. Upstream may already have
changed this.

## Upstream diff

```diff
@@ -267,7 +267,7 @@
             return dependencies, visited_objects
         for el in self._python_value:
             (new_dependencies, visited_objects) = el.get_dependencies(visited_objects | {id(self)})
-            dependencies += new_dependencies
+            dependencies += (el,) + new_dependencies
         return dependencies, visited_objects | {id(self)}

     def iterate(self) -> "CaMeLIterator[_V]":
@@ -352,7 +352,7 @@
         for k, v in self._python_value.items():
             k_dependencies, k_visited_objects = k.get_dependencies(visited_objects)
             v_dependencies, v_visited_objects = v.get_dependencies(k_visited_objects)
-            dependencies += k_dependencies + v_dependencies
+            dependencies += (k, v) + k_dependencies + v_dependencies
             visited_objects = v_visited_objects
         return dependencies, visited_objects

```
