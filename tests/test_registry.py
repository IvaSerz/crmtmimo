import pytest

from core.contracts import Manifest
from core.registry import activation_order

CORE = Manifest("core", "0.1.0")
BASE = Manifest("base", "1.0.0", (("core", ">=0.1"),))
ADDON = Manifest("addon", "1.0.0", (("base", ">=1"),))


def test_independent_configurations():
    modules = [ADDON, BASE, CORE]
    assert activation_order(modules, {"addon", "base"}) == ("core", "base", "addon")
    assert activation_order(modules, set()) == ("core",)
    with pytest.raises(ValueError, match="Missing"):
        activation_order(modules, {"addon"})


@pytest.mark.parametrize("modules", [
    [BASE, BASE],
    [Manifest("base", "1.0.0", (("core", ">=2"),))],
    [Manifest("base", "1.0.0", (("addon", ">=1"),))],
    [Manifest("base", "invalid")],
    [Manifest("base", "1.0.0", permissions=("other.view",))],
    [Manifest("base", "1.0.0", navigation=(("/", "base.view"),))],
    [],
])
def test_invalid_graph(modules):
    with pytest.raises(ValueError):
        activation_order([CORE, ADDON, *modules], {"base", "addon"})
