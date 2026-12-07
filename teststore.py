"""teststore: point every module that holds a store reference at one fake.

A suite that stubs only bot.store leaves crm.store pointing at the real store. In CI there is no local store
directory, so crm._next_no raises "id allocation failed" and the suite fails for a reason that has nothing to do
with the code under test (it cost us t_signup_gate and t_batchrobust). install() walks the modules that are
already imported and swaps every reference to store.store, so a new suite cannot miss one.
"""
import sys
import store as _store


def install(fake):
    """Point every imported module's store reference at `fake`. Returns the names that were swapped."""
    hit = []
    for name, mod in list(sys.modules.items()):
        if mod is None:
            continue
        for attr in ("store", "S"):
            try:
                if getattr(mod, attr, None) is _store:
                    setattr(mod, attr, fake)
                    hit.append(name + "." + attr)
            except Exception:
                pass
    return hit
