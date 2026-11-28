# DIGO Telegram Airdrop

Repository for the isolated DIGO community airdrop registration service.

- VPS directory: `/opt/airdrop-digo-in-telegram`
- Compose file: `docker-compose.airdrop.yml`
- API bind: `127.0.0.1:8098`
- Dedicated PostgreSQL database and volume; never reuse the DIGO game or Social Manager database.

## Current registration flow

1. A user starts the Telegram bot.
2. The bot verifies membership in `@Digoisaworld` and `@Digocryptocoin`.
3. The user submits a public Solana wallet address. Never request a seed phrase or private key.
4. Database uniqueness constraints prevent duplicate Telegram IDs and wallet addresses.
5. The eligible applicant is assigned the configured reward (currently 1,000 DIGO) and waits for payout.
6. `/status` displays the applicant status.

The bot must be an administrator in both Telegram destinations for membership checks to work.

## Telegram network isolation

The bot optionally reads `TELEGRAM_PROXY_URL`. On the production VPS this is intended to point to the dedicated local SOCKS5 endpoint. Only the bot receives this variable. Do not configure proxy variables for the API, PostgreSQL, game, or other production services.

Install SOCKS support with `python-telegram-bot[socks]`.

## Configuration

Keep secrets only in the VPS `.env.airdrop`; never commit real values:
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_PROXY_URL` (optional; bot only)
- `AIRDROP_DB_PASSWORD`
- `AIRDROP_ADMIN_TOKEN`
- `AIRDROP_DATABASE_URL`
- `DIGO_MINT_ADDRESS`
- `DIGO_TOKEN_DECIMALS=8`
- `AIRDROP_REWARD_DIGO=1000`
- `AIRDROP_PAYOUT_ENABLED=false`

## API

- `GET /health`
- `GET /admin/airdrop/summary` with `X-Admin-Token`
- `GET /admin/airdrop/applicants` with `X-Admin-Token`

## Payout safety status

On-chain payouts are **not implemented or enabled** in this repository yet. Do not enable automatic payout by changing an environment flag alone. A production payout implementation must include a dedicated hot-wallet signer stored outside source control, token-account and mint validation, decimals-safe integer accounting, idempotent payment records, transaction confirmation/reconciliation, rate limits, balance/reserve checks, admin audit logs, and testnet/devnet plus small mainnet verification. The signer must never be exposed to Telegram users, the API response, logs, or GitHub.

## Deployment safety

Use the explicitly named Compose project `digo-airdrop`. During bot-only code changes, build and recreate only `airdrop-bot` with `--no-deps`. Never run `down -v`; never reset or delete the airdrop database volume. Keep the existing Social Manager and game stacks untouched.

## Outstanding release checks

- Rotate the Telegram bot token if it has ever appeared in terminal output or chat.
- Verify the bot is an administrator in both Telegram destinations.
- Test membership edge cases, duplicate registrations, and DB recovery.
- Implement and audit the payout workflow before announcing payments.
- Back up the dedicated database and test restoration.

## Repository modules and separation

This repository also contains DIGO AI social-publishing modules (`ai_engine.py`, `news_collector.py`, `publishers.py`, `scheduler.py`, and `service.py`). They belong to the separate Social Manager workflow and use their own `DATABASE_URL` and credentials. The airdrop Compose file must launch only the airdrop API and bot; do not attach the Social Manager scheduler or database to the airdrop stack.

## Continuous integration

GitHub Actions compiles the Python modules, runs unit tests, and builds the Docker image on pushes and pull requests to `main`. CI does not deploy to the VPS and does not access production secrets.
