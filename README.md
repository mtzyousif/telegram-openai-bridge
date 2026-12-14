# Telegram OpenAI Bridge

**English** · [العربية (مصري)](README.ar-EG.md)

Use a Telegram assistant bot as if it were an OpenAI model, and chat with it from a web app you can install on your phone.

[![Python](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12%20%7C%203.13-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![Tests](https://img.shields.io/badge/tests-123%20passing-2ea44f)](tests)
[![Docker](https://img.shields.io/badge/docker-ready-2496ED?logo=docker&logoColor=white)](Dockerfile)
[![API](https://img.shields.io/badge/API-OpenAI--compatible-412991?logo=openai&logoColor=white)](#api)
[![Licence](https://img.shields.io/badge/licence-MIT-blue)](LICENSE)

<p align="center">
  <img src=".github/assets/chat-desktop.png" alt="Chat window on a desktop browser" width="720">
</p>

> [!WARNING]
> **This can get your Telegram account banned, and it may break the terms of the
> assistant bot you point it at.**
>
> Automating a user account is against Telegram's rules in many situations, and
> a service that offers a chat bot may treat a scripted client as abuse. Use a
> spare Telegram account, not your main one. You run this at your own risk: the
> author takes no responsibility for a ban, a lost account, or anything a bot
> replies through it.

## What it is

Telegram bots only speak Telegram. This is a small program that runs on your own
computer, logs in to Telegram as **you** (a normal user account, not a bot
token), sends each prompt to the assistant bot as an ordinary chat message,
waits for the full answer, and hands it back as a normal HTTP response:

- `GET /v1/models` and `POST /v1/chat/completions`, so any OpenAI client can use it.
- The same thing in a chat web app at `http://127.0.0.1:8788/`, installable on a
  phone and a desktop browser (a PWA: manifest plus service worker, no app
  store, no build step).
- Nothing listens on your network by default, and no secret ever goes through a
  chat window.

<p align="center">
  <img src=".github/assets/chat-phone.png" alt="Chat window at phone width" width="300">
</p>

### What it does not do

- No tool calling, no function calling, no vision. A Telegram bot chat is text in,
  text out.
- No multi-user server. One Telegram session, one conversation, one prompt at a
  time. A second request while one is waiting gets `429`.
- It does not create or run a bot. You bring an existing bot you already talk to.
- It does not store your conversations on disk. The browser keeps the visible
  chat locally; the bot keeps its own history on Telegram's side.

## Requirements

- Python 3.10 or newer (or Docker, if you prefer).
- A Telegram account you are willing to risk. A spare number is the sane choice.
- `api_id` and `api_hash` from <https://my.telegram.org> → **API development tools**.
  They are free, and they are per account, so make them with the spare account.
- The bot must already answer that account: open the bot in Telegram, press
  **Start**, and send it one message by hand first.

## Quick start (no Docker)

```bash
git clone https://github.com/mtzyousif/telegram-openai-bridge.git
cd telegram-openai-bridge && ./install.sh
./run.sh
```

On Windows:

```powershell
git clone https://github.com/mtzyousif/telegram-openai-bridge.git
cd telegram-openai-bridge
powershell -ExecutionPolicy Bypass -File .\install.ps1
.\run.ps1
```

Then open <http://127.0.0.1:8788/>.

## Beginner guide, step by step

New to a terminal? Follow these in order. It takes about 20 minutes, once.

**1. Prepare the Telegram account.** Log in to the spare account in the Telegram
app. Open the assistant bot you want to use, press **Start**, send it `hello`,
and wait for a reply. If it does not answer here, it will not answer the bridge.

**2. Get your API keys.** Go to <https://my.telegram.org>, enter the spare
account's phone number with the country code, and confirm the code Telegram sends
inside the app. Click **API development tools**, fill in any app title and short
name, choose **Desktop**, and press **Create application**. Keep the page open:
you need **App api_id** (a number) and **App api_hash** (a long string).

**3. Run the installer.** In a terminal:

```bash
cd telegram-openai-bridge
./install.sh
```

It creates a Python environment, installs the two dependencies, and asks for the
`api_id`, `api_hash`, phone number, and bot username. The answers go into `.env`
on your computer only, with permissions `600`. Nothing is uploaded, and nothing
is printed back to you.

**4. Log in once.** The installer then asks Telegram to send you a login code
inside the Telegram app. Type it in the terminal. If the account has two-step
verification, it asks for that password too. Telegram saves a session file in
`data/session.session`; that file is a key to the account, so it is git-ignored
and should be treated like a password.

**5. Start it.** `./run.sh`, then open <http://127.0.0.1:8788/>. Type a message.
It goes to the bot, and the reply appears.

**6. Use it from other programs.** Point any OpenAI client at
`http://127.0.0.1:8788/v1` with the model `telegram-bot` (see [API](#api)).

## Run it on your phone

Three ways, easiest first.

**A. Same Wi-Fi, from the phone's browser.** By default the gateway only listens
on `127.0.0.1`, so your phone cannot reach it. To allow that, edit `.env`:

```ini
HOST=0.0.0.0
TG_TOKEN=paste-a-long-random-string-here
ALLOWED_HOSTS=192.168.1.42
```

`TG_TOKEN` is required as soon as `HOST` is not loopback, and `ALLOWED_HOSTS`
must contain the computer's LAN address (find it with `ip addr` on Linux,
`ipconfig getifaddr en0` on macOS, `ipconfig` on Windows). Then open
`http://192.168.1.42:8788/` on the phone, tap the settings icon, and paste the
same token. Make a token with `python -m tgbridge token`.

**B. Tailscale (recommended if you leave the house).** Install Tailscale on both
devices, then set `HOST=0.0.0.0`, `TG_TOKEN=...`, and
`ALLOWED_HOSTS=<tailscale-name>`. The gateway is reachable on your private
tailnet and nowhere else. No port forwarding, nothing public.

**C. On the phone itself, with Termux (Android).** Install Termux and Python
inside it, clone the repo, run `./install.sh`, then `./run.sh`. Because the phone
talks to `127.0.0.1`, no token is needed. The session lives on the phone.

**Install it as an app.** Open the page, then:

- **iPhone / iPad (Safari):** Share → *Add to Home Screen*.
- **Android (Chrome):** menu → *Install app* (or *Add to Home screen*).
- **Desktop (Chrome / Edge):** the install icon in the address bar.

It opens full screen, keeps its own icon, and still opens when the gateway is
off (it shows the last conversation and an offline banner).

## Docker

```bash
cp .env.example .env        # fill in api_id, api_hash, phone, bot
docker compose run --rm -it gateway python -m tgbridge login
docker compose up -d
```

`docker compose` publishes the port on `127.0.0.1` only, and the session is kept
in the `bridge-data` volume, so restarting does not log the account out. Logs:
`docker compose logs -f`. Or run the installer with `./install.sh --docker`.

## API

Base URL: `http://127.0.0.1:8788/v1`. If `TG_TOKEN` is set, send
`Authorization: Bearer <token>`. The key can be any non-empty string when no
token is configured.

### `GET /v1/models`

```json
{"object":"list","data":[{"id":"telegram-bot","object":"model","created":1765000000,"owned_by":"telegram-bridge"}]}
```

### `POST /v1/chat/completions`

```bash
curl -s http://127.0.0.1:8788/v1/chat/completions \
  -H 'content-type: application/json' \
  -d '{"model":"telegram-bot","messages":[{"role":"user","content":"hello"}]}'
```

`stream: true` returns server-sent events, ending with `data: [DONE]`. Because
Telegram delivers a finished message rather than tokens, the deltas are the
finished reply sliced up; clients that expect deltas work, but nothing arrives
before the bot has answered.

With the official client:

```python
from openai import OpenAI

client = OpenAI(base_url="http://127.0.0.1:8788/v1", api_key="not-needed")
print(client.chat.completions.create(
    model="telegram-bot",
    messages=[{"role": "user", "content": "hello"}],
).choices[0].message.content)
```

Only the newest user message is sent to Telegram by default, because the bot
already remembers the conversation. Set `PROMPT_MODE=transcript` to send the
whole message list instead (useful after the bot's own session was cleared).

### The chat app's own endpoint

`POST /api/chat` with `{"message": "..."}` returns
`{"reply": "...", "elapsed_ms": 2140, "message_ids": [12, 13], "edited": false}`.
`GET /api/status` reports whether a token is required and whether Telegram is
connected. `GET /healthz` is for Docker and monitoring.

### Errors

| Status | When |
| --- | --- |
| 400 | Body is not JSON, no user message, empty message |
| 401 | Token required and missing or wrong |
| 403 | `Host` header is not one this gateway answers for |
| 413 | Body over 256 KiB |
| 415 | `POST` without `content-type: application/json` |
| 429 | Another request is still waiting for its Telegram reply |
| 502 | Telegram could not be reached, or the bot sent nothing usable |
| 504 | No reply inside `FIRST_REPLY_TIMEOUT`, or still arriving at `TOTAL_TIMEOUT` |

All errors use the OpenAI shape: `{"error":{"message":...,"type":...,"code":...}}`.

## How it works

```
OpenAI client / chat PWA
        │  HTTP on 127.0.0.1
        ▼
  FastAPI gateway ── security middleware (Host, JSON only, token)
        │
        ▼
  TelegramBridge  ── one prompt at a time, per-chat lock
        │
        ├─ send the prompt ─────────────► Telegram user session (Telethon)
        │                                        │
        └─ collect events ◄──────────────────────┘
             new message, edit, delete, typing
```

Telegram gives no "the bot finished" signal, so the reply is assembled from
events and finished by a quiet gap:

- **Several messages** become one answer, joined with a blank line, in arrival order.
- **Edits** replace the text of the message they belong to, and restart the wait.
- **Deletes** remove that message from the answer.
- **Typing** keeps the reply open while the bot is still writing; a typing signal
  that never stops expires after a few seconds so the request cannot hang.
- **Duplicates** are dropped: the same message id twice, or identical text
  arriving twice within a few seconds (Telethon can replay after a reconnect).
- **Old messages** already in the chat are ignored, so the previous answer is
  never mistaken for this one.
- **Flood wait** (`FLOOD_WAIT_X`) is respected: the send sleeps and retries, up
  to three attempts.

## Configuration

Everything lives in `.env` next to the code (see `.env.example`).

| Key | Default | Meaning |
| --- | --- | --- |
| `TG_API_ID` | — | From my.telegram.org |
| `TG_API_HASH` | — | From my.telegram.org. Never logged. |
| `TG_PHONE` | — | The account's number, in international format |
| `TG_BOT` | `instinct_telegram_bot` | Bot username to talk to |
| `HOST` | `127.0.0.1` | Bind address. Anything else requires `TG_TOKEN` |
| `PORT` | `8788` | Port |
| `TG_TOKEN` | empty | Bearer token for `/v1` and `/api` |
| `ALLOWED_HOSTS` | empty | Extra `Host` values to accept, comma separated |
| `PROMPT_MODE` | `last` | `last` or `transcript` |
| `QUIET_GAP` | `2.0` | Seconds of silence that end a reply |
| `FIRST_REPLY_TIMEOUT` | `90` | Seconds to wait for the first message |
| `TOTAL_TIMEOUT` | `240` | Hard limit for one reply |
| `SESSION_PATH` | `data/session` | Where the Telegram session file goes |
| `LOG_LEVEL` | `info` | Log level |

Useful commands:

```bash
python -m tgbridge setup     # ask for credentials, write .env, log in
python -m tgbridge login     # log in again (new session file)
python -m tgbridge serve     # start it
python -m tgbridge demo      # start with local fake replies, no Telegram
python -m tgbridge doctor    # show the effective config, secrets masked
python -m tgbridge token     # print a fresh random bearer token
```

`demo` mode is there so you can look at the interface and try the API before you
touch a real account.

## Security

- **Loopback by default.** `HOST=127.0.0.1` means only this computer can connect.
  A non-loopback `HOST` refuses to start without a token of at least 16 characters.
- **Host header allowlist.** Requests whose `Host` is not the bind address,
  `localhost`, `127.0.0.1`, `::1`, or a name in `ALLOWED_HOSTS` get `403`. That
  blocks DNS-rebinding tricks from a web page you happen to have open.
- **JSON only.** `POST` with a form content type is refused with `415`; bodies
  over 256 KiB with `413`. There is no CORS header, so a foreign page cannot read
  responses.
- **Optional bearer token** on `/v1` and `/api`, compared in constant time.
  `/healthz` and `/api/status` stay open so the app can show its own state.
- **Secrets stay local.** `api_hash` and the token are asked for in the terminal
  and written to `.env` with mode `600`. They are never printed, and a logging
  filter scrubs them, the phone number, and the token from every log line.
- **The session file is a credential.** `data/` and `*.session` are git-ignored.
  If it leaks, revoke it in Telegram: *Settings → Devices → Terminate session*.
- **No secrets in chat.** Nothing in this project ever asks you to paste a
  credential into a message; the setup prompts run in your own terminal.

## Tests

```bash
python -m pytest -q      # 123 tests, no network, no Telegram account
```

Covered by tests, with a fake transport written for the purpose:

- Reply assembly: single and multi-part replies, edits, deletes, typing that
  stops and typing that never stops, duplicate ids and duplicate text, messages
  from before the request, both timeouts.
- The bridge: serialisation, the busy `429`, prompt validation, send failures,
  baseline filtering, flood-wait backoff and its attempt limit.
- The HTTP layer: `/v1/models`, JSON and streaming completions, `/api/chat`,
  `/api/status`, `/healthz`, every error status above, the Host check, the JSON
  content-type check, the body size limit, token auth, and the security headers.
- Prompt building for both modes, multimodal content parts, token estimates, SSE
  frames rebuilding the exact reply.
- Configuration parsing and every refusal to start, plus log redaction.
- The installable-app files: manifest validity, icon sizes, service worker, page
  wiring.

**Not covered, and needing your first real login:**

- The Telethon transport itself: connecting, resolving the bot entity, and
  converting Telegram's real events (including the typing update's exact class
  name, which differs between Telethon versions) into bridge events. It is
  written defensively and cannot be exercised without an account.
- The interactive login prompts (`Telethon.start`), which need a real phone code.
- Real flood-wait timing and how a particular bot formats its replies.

The API surface was also smoke-tested with the official `openai` Python client
(models list, JSON completion, streamed completion) against `demo` mode.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `Configuration problem: TG_API_ID is missing` | Run `python -m tgbridge setup` |
| `The Telegram session is not logged in` | Run `python -m tgbridge login` |
| `Host header is not allowed` (403) | Add the address you typed to `ALLOWED_HOSTS` |
| 401 in the browser | Settings → paste the same `TG_TOKEN` |
| 504 every time | The bot did not answer. Open Telegram, send it a message by hand; check `TG_BOT` |
| 429 | One request at a time. Wait for the current one |
| Phone cannot connect | `HOST=0.0.0.0`, token set, `ALLOWED_HOSTS` has the LAN IP, same Wi-Fi |
| `FLOOD_WAIT` in the log | Normal: it waits and retries. Lower your request rate |
| Bot replies are cut short | Raise `QUIET_GAP` (slow bots pause mid-answer) |
| Bot replies are too slow to finish | Raise `TOTAL_TIMEOUT` |

## Uninstall

1. Stop it: `Ctrl+C`, or `docker compose down`.
2. Log the session out properly: Telegram → *Settings → Devices* → terminate the
   session named after this machine.
3. Delete the folder, which removes `.env` and the session file with it.
4. Delete the repository on GitHub if you do not want to keep the code.

Nothing is installed outside the project folder, except the Python packages in
`.venv/` (removed with the folder) and the Docker image (remove with
`docker image rm telegram-openai-bridge:latest`).

## Project layout

```
src/tgbridge/
  config.py         .env parsing, validation, masked summaries
  redact.py         log scrubbing for api_hash, token, phone
  events.py         the three events the bridge understands
  assembler.py      reply assembly: multi-part, edits, typing, dedupe, timeouts
  bridge.py         one prompt at a time, error mapping, the reply loop
  transport.py      Telethon transport (real) and the fake one (tests, demo)
  openai_compat.py  request parsing, prompt building, OpenAI payloads, SSE
  security.py       Host check, JSON-only, body limit, bearer token
  server.py         FastAPI app, endpoints, static files
  cli.py            setup, login, serve, demo, doctor, token
  static/           the chat PWA: index.html, app.js, styles.css, sw.js, manifest, icons
tests/              123 tests, fake transport, no network
install.sh / install.ps1, run.sh / run.ps1, Dockerfile, docker-compose.yml
```

## Credits

The idea came from [instinct-opencode-gateway](https://github.com/SecFathy/instinct-opencode-gateway).
That project has no licence, so none of its code was used here: this is an
independent implementation, written from scratch, with its own structure, tests,
and a different front end. Its README was read for the approach only.

MIT licence. See [LICENSE](LICENSE).
