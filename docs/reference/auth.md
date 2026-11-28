# Sign-in and tokens

Every call to Wispr Flow carries a short-lived access token. A token is a JSON Web Token issued by WorkOS,
the sign-in provider the app uses today, or by Supabase, the provider it used before. A token is valid for
about 24 hours. This page describes where tokens come from, how they are renewed, and why flowscribe never
renews the desktop app's own token. Observed on app version 1.6.1655 and live on 28 Nov 2026.

## The desktop app's session

The app keeps its session in `session.json` in its data folder (`~/Library/Application Support/Wispr Flow`
on macOS, `%APPDATA%\Wispr Flow` on Windows).

| Field | Meaning |
|---|---|
| `authProviderId` | `workos` or `supabase`: which provider issued the current tokens |
| `workosSession.accessToken`, `.refreshToken`, `.expiresAt`, `.clientId`, `.userId` | The WorkOS session |
| `sb-<project>-auth-token` | The legacy Supabase session, a JSON string with `access_token` and `refresh_token` |

The account's preferences sit in `config.json` in the same folder. The dictation stream needs two values
from there, `prefs.user.uuid` and `prefs.sessionId`. Both are also available from the API (see
[dictation-stream.md](dictation-stream.md#account-settings)).

WorkOS rotates refresh tokens: each refresh returns a new refresh token and invalidates the old one. A
program that refreshed the app's session from outside would therefore leave the app holding a dead refresh
token, and the app would sign out. flowscribe only reads this file. When the token has expired, opening the
app renews it within a minute.

## The device-code sign-in

The app signs in through the browser with a device code. Any client can run the same flow to get a session
of its own, separate from the app's. flowscribe does this in `flowscribe auth login`
(`src/flowscribe/auth/login.py`).

1. The client makes a random UUID, the device code. The app's codes live 15 minutes.
2. The person opens `https://wisprflow.ai/login?device_code=<code>&auto_signin=false&workos_capable=true`
   and signs in there. The app also adds `skip_default_trial=true&grant_weekly_bonus=true`, promotional
   parameters that are not needed to sign in an existing account. flowscribe leaves them out.
3. The client polls `GET https://api.wisprflow.ai/device/poll?device_code=<code>` without authentication.
   The app polls every 10 seconds, and also listens on `GET /device/stream?device_code=<code>` for
   server-sent events. It gives up after 5 minutes. While the person has not finished, the answer has no
   tokens.
4. The final answer is `{status: "complete", access_token, refresh_token, provider, first_name,
   last_name, ...}`, where `provider` is `workos` or `supabase`.

Live on 28 Nov 2026, a session made this way had its own WorkOS session id (`sid` claim), belonged to the
same account as the app's, and worked for REST and dictation. The app's `session.json` was byte-for-byte
unchanged afterwards, and the app's token kept working.

## Refreshing a token

**WorkOS.** The refresh is
`POST https://api.workos.com/user_management/authenticate` with
`{"grant_type": "refresh_token", "client_id": <id>, "refresh_token": <token>}`. It is a public client, so no
secret is sent. The app sends `User-Agent: wispr-desktop-main/<version>`. The client ID is the access
token's own `client_id` claim; the bundle's fallback value for it is empty. The answer carries a new access
token and a new refresh token, and both must be saved at once. Live on 28 Nov 2026, a refresh of
flowscribe's session rotated both.

**Supabase (legacy).** `POST <project URL>/auth/v1/token?grant_type=refresh_token` with
`{"refresh_token": <token>}` and the project's public key in the `apikey` header. The project URL and the
key ship inside the app. flowscribe reads them from the installed app instead of copying them
(`src/flowscribe/auth/app_constants.py`).

The app also has a migration path from Supabase to WorkOS sessions (`POST /api/v1/auth/sessions/migrate`
and the `x-wispr-migration-attempt-id` header). It was not exercised.

## Recovery

If the desktop app ever shows itself signed out, sign in again in the app. `flowscribe auth
backup-app-session` copies the app's session file into `~/.config/flowscribe/backup/` (readable only by
you). To restore that copy, quit the app, copy the file back, then start the app.
