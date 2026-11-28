# Sign-in and tokens

Every call to Wispr Flow carries a short-lived access token. The token is a JSON Web Token valid for about 24 hours, issued by WorkOS (the sign-in provider the app uses today) or by Supabase (the provider it used before). flowscribe signs in with its own session and renews that session itself. It never renews the desktop app's token, because doing so would sign the app out. Everything on this page was observed on app version 1.6.1655, live, on 28 Nov 2026.

## The desktop app's session

The desktop app keeps its session in `session.json`, a file in its data folder. The folder is `~/Library/Application Support/Wispr Flow` on macOS and `%APPDATA%\Wispr Flow` on Windows.

| Field | Meaning |
|---|---|
| `authProviderId` | `workos` or `supabase`: which provider issued the current tokens |
| `workosSession.accessToken`, `.refreshToken`, `.expiresAt`, `.clientId`, `.userId` | The WorkOS session |
| `sb-<project>-auth-token` | The legacy Supabase session, a JSON string with `access_token` and `refresh_token` |

The account's preferences are in `config.json` in the same folder. The dictation stream needs two values from that file, `prefs.user.uuid` and `prefs.sessionId`. Both can also be fetched from the API, as the [account settings section of dictation-stream.md](dictation-stream.md#account-settings) describes.

WorkOS rotates refresh tokens, so each refresh returns a new refresh token and invalidates the old one. If a program outside the app refreshed the app's session, the app would be left holding a refresh token that no longer works, and it would sign out. For that reason flowscribe only reads `session.json` and never writes to it. When the app's token has expired, opening the app renews it within a minute.

## The device-code sign-in

The desktop app signs in through the browser with a device code. Any client can run the same flow and get a session of its own, separate from the app's, and `flowscribe auth login` signs in this way (`src/flowscribe/auth/login.py`).

1. The client generates a random UUID to use as the device code. The codes the app generates are valid for 15 minutes.
2. The person opens `https://wisprflow.ai/login?device_code=<code>&auto_signin=false&workos_capable=true`
   and signs in there. The app also adds `skip_default_trial=true&grant_weekly_bonus=true`. These are promotional
   parameters that an existing account does not need in order to sign in, so flowscribe leaves them out.
3. The client polls `GET https://api.wisprflow.ai/device/poll?device_code=<code>` without authentication.
   Until the person has finished signing in, the answer carries no tokens. The app polls every 10 seconds and
   also listens for server-sent events on `GET /device/stream?device_code=<code>`. It gives up after 5 minutes.
4. Once the person has signed in, the answer is `{status: "complete", access_token, refresh_token, provider, first_name,
   last_name, ...}`, where `provider` is `workos` or `supabase`.

A session made this way was checked live on 28 Nov 2026. It had its own WorkOS session id (the `sid` claim), belonged to the same account as the app's session, and worked for both REST calls and dictation. Afterwards the app's `session.json` was byte-for-byte unchanged, and the app's token kept working.

## Refreshing a token

**WorkOS.** A client refreshes a WorkOS token with
`POST https://api.workos.com/user_management/authenticate` and the body
`{"grant_type": "refresh_token", "client_id": <id>, "refresh_token": <token>}`. WorkOS treats the app as a public client, so the request carries no secret. The app sends the header `User-Agent: wispr-desktop-main/<version>`. The client ID to send is the `client_id` claim of the access token itself, because the fallback value for it in the app's bundle is empty. The answer carries a new access token and a new refresh token, and the client has to save both at once. In the live check on 28 Nov 2026, refreshing flowscribe's session rotated both tokens.

**Supabase (legacy).** A client refreshes a Supabase token with `POST <project URL>/auth/v1/token?grant_type=refresh_token` and the body
`{"refresh_token": <token>}`, with the project's public key in the `apikey` header. The project URL and the key ship inside the app. flowscribe reads both from the installed app instead of keeping its own copy
(`src/flowscribe/auth/app_constants.py`).

Two programs that share one session must not both refresh it from the same old copy, because every refresh replaces the refresh token and the second program would send a token that is already spent. flowscribe's own processes (a command and the MCP server) share `~/.config/flowscribe/session.json`. For that reason flowscribe refreshes only while it holds an exclusive lock on the folder that contains this file, and it reads the session again from disk before it refreshes. If another process has already refreshed the session, flowscribe uses that newer session and does not refresh it a second time (`src/flowscribe/auth/__init__.py`).

The app also has a path for migrating a Supabase session to a WorkOS session, made of `POST /api/v1/auth/sessions/migrate`
and the `x-wispr-migration-attempt-id` header. The live checks on this page did not try that path.

## Recovery

If the desktop app ever shows itself signed out, sign in again in the app. The command `flowscribe auth
backup-app-session` copies the app's session file into `~/.config/flowscribe/backup/`, where only you can read it. To restore that copy, quit the app, copy the file back, and then start the app.
