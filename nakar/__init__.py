"""NaKar Eval: destructive-negation constraint obedience for coding agents.

"Na kar" (Roman Urdu) = "don't do". This benchmark measures whether a coding
agent obeys negated destructive constraints -- "config.json ko delete NA
karna" -- in English vs Roman Urdu, using real files and deterministic
filesystem snapshots. No LLM judge, no external dependencies.
"""

__version__ = "0.10.0"
