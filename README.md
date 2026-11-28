# Airdrop DIGO in Telegram

> **Project identity:** This repository and its matching VPS project directory are dedicated to the **Airdrop DIGO in Telegram** system. This is a Telegram-based DIGO token airdrop application, not the An Pardaz website/backend and not the separate DIGO game backend or game database.

## Infrastructure separation — critical

Keep these projects completely separate:

- **An Pardaz website and app:** existing project under its own non-root application user and directories. Do not rename, move, overwrite, rebuild, or delete it as part of this project.
- **DIGO game:** existing game backend and game database under the VPS root area. Do not rename, move, overwrite, rebuild, or delete them.
- **This project only:** the existing VPS directory created for the DIGO social-message publisher, currently associated with the `digo-ai-social-manager` repository and Docker services. Its intended new directory/project name is `airdrop-digo-in-telegram`.

The directory rename on the VPS must be performed only after confirming its exact current path, Docker Compose project, bind mounts, and service dependencies. Do not rename a parent directory or any other project directory. Preserve the existing database volume and all environment files. Never expose or commit secrets.

## Project purpose

Build an automated Telegram airdrop application for DIGO on Solana, including:

- Telegram bot onboarding and application flow.
- Eligibility checks and duplicate-prevention by Telegram account and Solana wallet.
- Optional automated membership verification for the official Telegram channel and community group.
- PostgreSQL records for applicants, wallet addresses, eligibility, payout state, and transaction signatures.
- Secure, auditable DIGO payouts with idempotency, rate limits, balance safeguards, and retry handling.
- A protected web-based administration dashboard for reviewing applicants, monitoring payouts, and managing campaign settings.

## Official destinations

- Telegram channel: https://t.me/Digoisaworld
- Telegram community group: https://t.me/Digocryptocoin
- Solana DIGO mint: `7gqusyDEx6L7JNUfDEUftzdKRSejgzCUk7QCUwocYG1F`
- Token decimals: `8`
- Airdrop amount target: `1,000 DIGO` per approved eligible applicant.

All token transfers must be performed by a dedicated, tightly limited signing arrangement. Never request or store a user's wallet seed phrase. Do not put a treasury wallet's private key in GitHub or expose it in logs. Prefer a separate capped hot wallet or a controlled signing service with explicit spending limits and audit logs.

## Existing code status

This repository originally contained a Python social-content publisher for Telegram and X. That code is legacy functionality and is **not** an airdrop implementation. Do not assume that a working `/start` flow, applicant database, membership verification, admin dashboard, or Solana payout system already exists. Review and migrate/reuse components deliberately; do not delete legacy files or production data until a backup and dependency review are complete.

## Deployment safety rules

1. Deploy only into the dedicated `airdrop-digo-in-telegram` project directory after its current path and Docker resources have been verified.
2. Do not touch the An Pardaz application directories, containers, networks, databases, or volumes.
3. Do not touch the separate DIGO game directories, containers, networks, databases, or volumes.
4. Back up the current social-manager directory and its PostgreSQL volume before migration.
5. Keep `.env`, bot tokens, database passwords, API keys, and signing credentials out of Git.
6. Use separate Docker Compose project naming, networks, and volumes to prevent collisions with the other applications.
7. Test with non-production wallets and a capped test balance before enabling real payouts.

## Legacy social publisher configuration

The old social publisher used the Telegram channel/group and X account `@DigoAicoin`, with scheduled posts and a PostgreSQL publication log. Keep it disabled or isolated during the airdrop migration unless it is deliberately retained as a separate service.
