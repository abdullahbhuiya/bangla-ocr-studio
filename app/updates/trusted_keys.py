"""Public keys whose signatures this program accepts.

The matching private keys are never part of the program or its source code. The
first one stays with the publisher, offline. The second one is a secret of the
GitHub repository and signs the weekly automatic updates. If it ever leaks,
an application update that no longer lists it, signed with the first key, shuts
it out. To change keys, ship an application update that lists both the old and
the new key, then sign with the new one.
"""

TRUSTED_KEYS: dict[str, str] = {
    "c9908c40492a0410": "yCUaDSlMGaR/rI9jhDUovMG4tBJA/Gedv5g0PgdzZ/I=",
    "96a5536839fcaf21": "S2/kyhhVNAhbUGrx6byLnm+10hwvQjbV+hFYX5fdRV0=",
}
