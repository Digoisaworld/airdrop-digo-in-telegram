# DIGO Airdrop in Telegram

This repository contains the Telegram registration backend for the DIGO community airdrop. Its VPS directory is `/opt/airdrop-digo-in-telegram`.

## Separation and safety
- This service is separate from the An Pardaz platform and the DIGO game.
- It uses a dedicated PostgreSQL database and volume named `digo_airdrop` / `airdrop_pgdata`.
- Do not connect it to, migrate, reset, or delete the DIGO game's database.
- The previous social-manager database is not reused or modified.
- Never commit bot tokens, database passwords, admin tokens, seed phrases, or private keys.
- The bot only records eligible applicants. On-chain payouts are disabled in this release.

## User flow
1. User sends `/start`.
2. Bot checks membership in @Digoisaworld and @Digocryptocoin.
3. User submits a public Solana wallet address.
4. Database enforces one registration per Telegram ID and one registration per wallet.
5. Eligible applicant is assigned 1,000 DIGO and marked `eligible` (waiting for payout).
6. `/status` displays registration status.

The bot must be an administrator in both Telegram destinations so Telegram can reliably verify membership.

## Configuration
Set the following only in the VPS `.env`:
- `TELEGRAM_BOT_TOKEN`
- `AIRDROP_DB_PASSWORD` (random strong password)
- `AIRDROP_ADMIN_TOKEN` (random long secret)

## Deployment
The isolated stack is defined in `docker-compose.airdrop.yml`. It binds the API only to localhost port 8098. Do not run `docker compose down -v`. The existing social-manager stack is intentionally not replaced by this commit.

## Endpoints
- `GET /health`
- `GET /admin/airdrop/summary` with `X-Admin-Token`
- `GET /admin/airdrop/applicants` with `X-Admin-Token`

## Current limitations
- No automatic token transfer is enabled.
- No public dashboard or manual payout action is exposed yet.
- Admin API should be reverse-proxied behind HTTPS and kept access-controlled before public use.
- Run a test with a private test bot and test database before announcing the campaign.
