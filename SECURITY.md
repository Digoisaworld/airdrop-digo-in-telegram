# Security notes

- Never commit `.env`, `.env.airdrop`, Telegram bot tokens, database passwords, admin tokens, RPC credentials, wallet seed phrases, or private keys.
- If a Telegram bot token or proxy credential was exposed, rotate it at its provider and update only the airdrop bot's VPS configuration.
- Only public Solana wallet addresses may be collected from participants.
- Keep the airdrop PostgreSQL database and volume separate from DIGO game and Social Manager data.
- Restrict admin API access at the reverse proxy/firewall as well as with the admin token. Use HTTPS for any remote admin access.
- Avoid logging full applicant wallet addresses or Telegram identifiers unless operationally necessary.
- Back up the airdrop database and periodically test restore.
- Keep payout disabled until the payout release gate in `docs/PAYOUT_IMPLEMENTATION_PLAN.md` is satisfied.
