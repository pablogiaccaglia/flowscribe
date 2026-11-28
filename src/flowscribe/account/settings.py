"""The account settings a dictation request carries, read from the API.

The desktop app fills each dictation's `Preferences` from the account: the languages the person speaks,
their personal dictionary, replacements and snippets, and the writing style and cleanup level. flowscribe
reads the same settings from the API, so it needs no desktop app to dictate:

| Setting | Endpoint | Field |
|---|---|---|
| user UUID | `GET /api/v1/user/profile` | `user_id` |
| languages | `GET /api/v1/user/preferences` | `preferences.output_languages` |
| cleanup level | same | `preferences.auto_cleanup_level` |
| writing styles | same | `preferences.personalization_styles` (1) |
| dictionary and snippets | `GET /api/v1/dictionary/personal` | `word`, `replacement`, `is_snippet` |

(1) Used only when `personalizationOnboardingCompleted` is true, as in the app.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from flowscribe.transport.rest import RestClient


@dataclass
class DictationSettings:
    user_id: str
    first_name: str = ""
    last_name: str = ""
    email: str = ""
    languages: list[str] = field(default_factory=list)
    cleanup_level: str = ""
    styles: dict[str, str] = field(default_factory=dict)
    use_styles: bool = False
    dictionary: list[str] = field(default_factory=list)
    starred: list[str] = field(default_factory=list)
    replacements: dict[str, str] = field(default_factory=dict)
    snippets: dict[str, str] = field(default_factory=dict)


def load_settings(rest: RestClient) -> DictationSettings:
    profile = rest.get("/api/v1/user/profile") or {}
    prefs_doc = rest.get("/api/v1/user/preferences") or {}
    prefs = prefs_doc.get("preferences") or {}
    entries = rest.get("/api/v1/dictionary/personal") or []
    settings = DictationSettings(
        user_id=profile.get("user_id") or prefs_doc.get("user_id") or "",
        first_name=profile.get("first_name") or "",
        last_name=profile.get("last_name") or "",
        email=profile.get("email") or "",
        languages=list(prefs.get("output_languages") or []),
        cleanup_level=str(prefs.get("auto_cleanup_level") or ""),
        styles=dict(prefs.get("personalization_styles") or {}),
        use_styles=bool(prefs.get("personalizationOnboardingCompleted")),
    )
    ranked = sorted(
        (e for e in entries if not e.get("is_deleted")), key=lambda e: -(e.get("frequency_used") or 0)
    )
    for entry in ranked:
        word, replacement = entry.get("word") or "", entry.get("replacement")
        if not word:
            continue
        if entry.get("is_snippet") and replacement:
            settings.snippets[word] = replacement
        elif replacement:
            settings.replacements[word] = replacement
        elif entry.get("is_starred"):
            settings.starred.append(word)
        else:
            settings.dictionary.append(word)
    return settings
