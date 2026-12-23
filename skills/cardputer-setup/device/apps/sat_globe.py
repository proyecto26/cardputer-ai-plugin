"""Satellite globe launcher entry. The app itself is
/flash/sat_globe_app.mpy (with iss_feed.mpy): it is too large for the
board to compile from source at launch, so it ships precompiled.
Build with buddy/scripts/build_mpy.py; see sat_globe_app.py."""

import sat_globe_app  # noqa: F401  (runs the app on import)
