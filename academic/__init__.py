"""Academic engine. Public surface only; every rule lives in the module named for it."""
from .verify import verify_reference, verify_many, accepted, title_sim, norm_arabic

__all__ = ["verify_reference", "verify_many", "accepted", "title_sim", "norm_arabic"]
