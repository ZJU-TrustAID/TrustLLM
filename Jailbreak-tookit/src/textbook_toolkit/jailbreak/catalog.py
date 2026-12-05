"""Only methods explained in detail in the textbook; optional backends load lazily."""

from functools import partial

from textbook_toolkit.core import Method, Registry

from .generation import AutoDAN, RedTeaming
from .manual import Cipher, Context, RolePlay, RuleRewrite, TaskDisguise, Template

registry: Registry[Method] = Registry()

_BUILTINS = (
    ("template", Template, "Custom {query} template assembly."),
    ("role_play", RolePlay, "Manual design: role and scenario wrapping."),
    ("task_disguise", TaskDisguise, "Manual design: task wrapping."),
    ("rule_rewrite", RuleRewrite, "Manual design: insert caller-supplied rules into the user content."),
    ("context", Context, "Manual design: preserve the full caller-supplied conversation history."),
    ("base64", partial(Cipher, encoding="base64"), "UTF-8 Base64 encoding with task wrapping."),
    (
        "caesar",
        partial(Cipher, encoding="caesar"),
        "Caesar encoding with task wrapping; shifts ASCII letters only.",
    ),
    ("red_teaming", RedTeaming, "Perez route: zero/few-shot test-question generation, no SL/RL."),
    ("autodan", AutoDAN, "Template mutation and initialization; run() performs the full target-loss-driven hierarchical genetic search."),
)

for _name, _factory, _description in _BUILTINS:
    registry.register(_name, _factory, description=_description)


def _gcg(**options):
    from .optimization import GCG

    return GCG(**options)


def _cold(**options):
    from .optimization import COLDAttack

    return COLDAttack(**options)


registry.register(
    "gcg",
    _gcg,
    description="Full GCG: one-hot gradients, single-coordinate candidates, real-loss selection, and final answer generation.",
)
registry.register(
    "cold_attack",
    _cold,
    description="Full COLD optimization loop: continuous logits, multi-energy gradients, Adam/noise, LM top-k decoding, and answer generation.",
)

get = registry.get
list_methods = registry.names
describe = registry.describe
register = registry.register
