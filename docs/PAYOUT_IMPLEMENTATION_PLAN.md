# Payout implementation and release gate

## Current state

The registration service records eligible applicants and an integer reward amount. It does **not** implement SPL-token transfers. Keep `AIRDROP_PAYOUT_ENABLED=false`. A boolean environment flag must never be treated as a payment implementation.

## Required architecture before mainnet payouts

1. **Dedicated signer:** use a dedicated, low-balance Solana hot wallet. Store its secret in a VPS-only secret manager or a root-owned, permission-restricted mounted secret file. Never store it in Git, Docker image layers, Telegram messages, API responses, logs, or ordinary environment examples. Never request a seed phrase/private key in chat.
2. **Mint verification:** fetch the mint account from the intended Solana cluster and verify the exact configured mint, token program, decimals (expected DIGO decimals: 8), and freeze/mint authorities as applicable. Do not rely solely on values in `.env`.
3. **Recipient accounts:** derive the recipient associated token account (ATA), validate ownership/mint/program, and create it idempotently when appropriate. Handle legacy SPL Token vs Token-2022 explicitly; do not guess.
4. **Integer accounting:** store rewards and transfer amounts as integer base units. Convert display DIGO to base units using the verified decimals without floating-point arithmetic.
5. **Idempotency:** add a payout ledger with a unique applicant/payment key, immutable amount and destination snapshots, a reservation/locking transaction before submission, and unique transaction signatures. Concurrent workers must not pay the same applicant twice.
6. **State machine:** track at least queued, reserved, submitted, confirmed, failed, and needs_reconciliation. Persist the transaction signature before confirmation polling. A timeout is not proof of failure; reconcile the signature and chain state before retrying.
7. **Controls:** require authenticated admin approval, bounded batch sizes, rate limits, balance/reserve checks, daily limits, audit records, and a global emergency stop. Never expose a public endpoint that triggers transfers.
8. **User status:** distinguish eligible, queued, submitted, paid/confirmed, and failed. Show a Solana explorer transaction link only after a real signature exists.
9. **Testing:** unit-test arithmetic, ATA handling, duplicate/concurrent reservations, retries, and confirmation reconciliation. Test on devnet first, then a tiny reviewed mainnet transfer. Back up the DB and rehearse recovery.

## Release gate

Automatic payout remains disabled until all items above are implemented, reviewed, tested, and explicitly approved. Do not send funds based only on the current applicant table.
