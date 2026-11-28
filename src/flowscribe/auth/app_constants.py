"""Identifiers flowscribe needs from Wispr Flow, read at run time and never stored in the repository.

The desktop app carries two public identifiers for its legacy Supabase login backend (the project URL and
its public "anon" key). WorkOS, the current login provider, identifies the app by a client ID, which the
app keeps in its own session file after signing in. These values ship with every copy of the app, but
the repository does not copy them: flowscribe reads them from the local install, and each can be set by
an environment variable on machines without the app.

| Value | Read from | Override |
|---|---|---|
| `supabase_url` | main bundle | `FLOWSCRIBE_SUPABASE_URL` |
| `supabase_anon_key` | main bundle | `FLOWSCRIBE_SUPABASE_ANON_KEY` |
| `workos_client_id` | app session file | `FLOWSCRIBE_WORKOS_CLIENT_ID` |

flowscribe's own sign-in does not need the WorkOS client ID from here: every WorkOS access token carries it
in its `client_id` claim. The value is read here so `tools/check_tree.py` can refuse it in the repository.
"""

from __future__ import annotations

import json
import os
import re

from flowscribe.appbundle import AppNotFound, DesktopApp
from flowscribe.auth.paths import app_support_dir

_SUPABASE = re.compile(
    r'="(https://[a-z0-9]{20}\.supabase\.co)",\w{1,3}="(eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)"'
)


def read_app_constants(app: DesktopApp | None = None) -> dict[str, str | None]:
    """Return the identifiers, preferring environment overrides, then the installed app."""
    values: dict[str, str | None] = {
        "supabase_url": os.environ.get("FLOWSCRIBE_SUPABASE_URL"),
        "supabase_anon_key": os.environ.get("FLOWSCRIBE_SUPABASE_ANON_KEY"),
        "workos_client_id": os.environ.get("FLOWSCRIBE_WORKOS_CLIENT_ID"),
    }
    if not (values["supabase_url"] and values["supabase_anon_key"]):
        try:
            bundle = (app or DesktopApp.locate()).main_bundle
        except (AppNotFound, FileNotFoundError, ValueError):
            bundle = ""
        match = _SUPABASE.search(bundle)
        if match:
            values["supabase_url"] = values["supabase_url"] or match.group(1)
            values["supabase_anon_key"] = values["supabase_anon_key"] or match.group(2)
    if not values["workos_client_id"]:
        try:
            session = json.loads((app_support_dir() / "session.json").read_text())
            values["workos_client_id"] = (session.get("workosSession") or {}).get("clientId")
        except (OSError, ValueError):
            pass
    return values
