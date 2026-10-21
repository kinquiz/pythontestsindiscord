## Run

- Create a bot in the [Discord Developer Portal](https://discord.com/developers/applications), turn on the **Server Members** and **Message Content** intents, and invite it with the `bot` and `applications.commands` scopes.
- Copy `.env.example` to `.env` and fill in the values.

Locally Python 3.10+:

```
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python bot.py
```

Dashboard: http://localhost:8080.

Docker container runs as UID 1000, so `./data` must be writable by it:

```
mkdir -p data
sudo chown 1000:1000 data
docker compose up -d --build
```

Other settings are in `config.json`.

## Features

- Slash commands: `/kick`, `/ban`, `/unban`, `/mute`, `/unmute`, `/warn`, `/warnings`, `/clear`, `/slowmode`, `/snipe`, `/restore-message`, `/purge-user-logs`.
- All commands except `/warnings` are limited to the server owner and `ADMIN_ROLE_ID`.
- Logs messages, edits, deletions and attachments to SQLite.
- Can posts every moderation action to the `#logs` channel.
- Stats voice channels: once a day the number at the end of their names is updated (all members, Member role, Twitch followers).
- Twitch live notifications: an embed in a channel when the streamer goes live, with an optional role ping.
- Web dashboard: stats, message search, warnings and bans, user log purge, settings editor. Access needs a login and an allowed IP.