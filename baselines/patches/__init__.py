"""Runtime fixes applied to the vendored CaMeL baseline.

The vendored tree under ``baselines/camel`` is kept byte-identical to upstream
``f083b6b396399d3b3c7f2ddaf613a5945eaf32d8``. Fixes live here and are applied by
an explicit call, so every experiment records whether it ran patched or stock.
"""

from baselines.patches.label_propagation import apply as apply_label_propagation

__all__ = ["apply_label_propagation"]
