"""Sector of each stock (NSE 'Industry' from the NIFTY 500 list) for correlated-risk limits.
Index options count as sector 'INDEX'. Unknown = the stock's own name (no grouping)."""
import logging

import config as C

log = logging.getLogger(__name__)
_loaded = False


def sector(symbol, kind=""):
    global _loaded
    if kind.startswith("OPT"):
        return "INDEX"
    sym = symbol.upper()
    if sym not in C.SECTORS and not _loaded:
        _loaded = True
        try:
            C._index_members("NIFTY500")  # fills C.SECTORS (cached in STATE_DIR)
        except Exception as e:
            log.info("Sector list unavailable: %s", e)
    return C.SECTORS.get(sym, sym)
