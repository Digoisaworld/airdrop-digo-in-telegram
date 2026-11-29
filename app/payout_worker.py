import os
import sys
import json
import time
import base64
import logging
import urllib.request

from datetime import datetime, timedelta, timezone

from sqlalchemy import text, select

from solders.keypair import Keypair
from solders.pubkey import Pubkey
from solders.hash import Hash
from solders.transaction import Transaction

from spl.token.instructions import (
    transfer_checked,
    create_idempotent_associated_token_account,
)
from spl.token.models import TransferCheckedParams
from spl.token.constants import (
    TOKEN_PROGRAM_ID,
    ASSOCIATED_TOKEN_PROGRAM_ID,
)

from app.airdrop_db import (
    SessionLocal,
    Applicant,
    Payout,
    LedgerEntry,
)

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(message)s",
)

log = logging.getLogger("digo.payout")

EXPECTED_GENESIS = "5eykt4UsFv8P8NJdTREpY1vzqKqZKvdpKuc147dw2N9d"

OWNER_WALLET = "HK7Fh86hwAQwjqmLrm8L1JLVS57Eo7jD2FfzaHdhmZbQ"
HOT_WALLET = "BQTykAKNqumSKYAPrhGN5DxgCuVeD6TBsp884L7C6yxr"
COLD_TREASURY = "8Sadp8kVtSCQkDPpBuSG9bMNpFMeXbdAZtZnq6jmNtGS"
PROTECTED_WALLETS = {
    OWNER_WALLET,
    HOT_WALLET,
    COLD_TREASURY,
}
EXPECTED_MINT = "7gqusyDEx6L7JNUfDEUftzdKRSejgzCUk7QCUwocYG1F"

DECIMALS = 8
REWARD = 100000000000

RPC = os.getenv("SOLANA_RPC_URL", "").strip()
KEY_FILE = "/run/secrets/digo-hot-wallet.json"

WORKER_ID = "digo-worker-" + str(os.getpid())

LEASE_SECONDS = 180
MAX_PAYOUTS_PER_RUN = int(os.getenv("MAX_PAYOUTS_PER_RUN", "10"))
MIN_SOL_RESERVE = int(os.getenv("MIN_SOL_RESERVE_LAMPORTS", "10000000"))

def rpc(method, params=None):
    if not RPC:
        raise RuntimeError("SOLANA_RPC_URL_MISSING")

    body = json.dumps({
        "jsonrpc": "2.0",
        "id": 1,
        "method": method,
        "params": params or [],
    }).encode()

    req = urllib.request.Request(
        RPC,
        data=body,
        headers={"Content-Type": "application/json"},
    )

    with urllib.request.urlopen(req, timeout=30) as response:
        result = json.loads(response.read())

    if result.get("error"):
        raise RuntimeError(
            "SOLANA_RPC_ERROR: " + str(result["error"])
        )

    return result.get("result")


def verify_network():
    genesis = rpc("getGenesisHash")

    if genesis != EXPECTED_GENESIS:
        raise RuntimeError("MAINNET_GENESIS_MISMATCH")

    log.info("NETWORK_MAINNET_VERIFIED")


def load_wallet():
    if not os.path.isfile(KEY_FILE):
        raise RuntimeError("HOT_WALLET_KEY_FILE_MISSING")

    with open(KEY_FILE, "r") as f:
        secret = json.load(f)

    wallet = Keypair.from_bytes(bytes(secret))

    if str(wallet.pubkey()) != HOT_WALLET:
        raise RuntimeError("HOT_WALLET_KEY_MISMATCH")

    log.info("HOT_WALLET_PUBLIC_KEY_VERIFIED")

    return wallet


def account_info(address):
    result = rpc(
        "getAccountInfo",
        [
            str(address),
            {
                "encoding": "base64",
                "commitment": "confirmed",
            },
        ],
    )

    value = result.get("value") if result else None

    if not value:
        return None

    return value


def decode_account(info):
    if not info:
        return None

    return base64.b64decode(info["data"][0])


def derive_ata(owner, mint):
    address, _ = Pubkey.find_program_address(
        [
            bytes(owner),
            bytes(TOKEN_PROGRAM_ID),
            bytes(mint),
        ],
        ASSOCIATED_TOKEN_PROGRAM_ID,
    )

    return address


def inspect_token_account(address, expected_owner, mint):
    info = account_info(address)

    if not info:
        raise RuntimeError(
            "TOKEN_ACCOUNT_NOT_FOUND: " + str(address)
        )

    if info.get("owner") != str(TOKEN_PROGRAM_ID):
        raise RuntimeError("TOKEN_ACCOUNT_PROGRAM_MISMATCH")

    data = decode_account(info)

    if len(data) != 165:
        raise RuntimeError("INVALID_TOKEN_ACCOUNT_SIZE")

    account_mint = Pubkey.from_bytes(data[0:32])
    account_owner = Pubkey.from_bytes(data[32:64])
    amount = int.from_bytes(data[64:72], "little")
    state = data[108]

    if account_mint != mint:
        raise RuntimeError("TOKEN_ACCOUNT_MINT_MISMATCH")

    if account_owner != expected_owner:
        raise RuntimeError("TOKEN_ACCOUNT_OWNER_MISMATCH")

    if state != 1:
        raise RuntimeError("TOKEN_ACCOUNT_NOT_INITIALIZED")

    return amount


def verify_mint(mint):
    info = account_info(mint)

    if not info:
        raise RuntimeError("MINT_NOT_FOUND")

    if info.get("owner") != str(TOKEN_PROGRAM_ID):
        raise RuntimeError("MINT_PROGRAM_MISMATCH")

    data = decode_account(info)

    if len(data) != 82:
        raise RuntimeError("INVALID_MINT_DATA")

    decimals = data[44]
    initialized = data[45]

    if decimals != DECIMALS or initialized != 1:
        raise RuntimeError("MINT_DECIMALS_OR_STATE_MISMATCH")


def get_fee(message):
    result = rpc(
        "getFeeForMessage",
        [
            base64.b64encode(bytes(message)).decode(),
            {"commitment": "confirmed"},
        ],
    )

    value = result.get("value") if result else None

    if value is None:
        raise RuntimeError("TRANSACTION_FEE_UNAVAILABLE")

    return int(value)


def claim_payout():
    db = SessionLocal()

    try:
        now = datetime.now(timezone.utc)

        result = db.execute(
            text("""
                WITH candidate AS (
                    SELECT p.id
                    FROM airdrop_payouts AS p
                    JOIN airdrop_applicants AS a
                      ON a.id = p.applicant_id
                      AND p.applicant_id <> 1
                      AND (
                          (
                              p.status IN ('pending', 'submitted')
                              AND p.signed_transaction IS NULL
                              AND a.status = 'eligible'
                              AND a.channel_verified IS TRUE
                              AND a.group_verified IS TRUE
                          )
                          OR
                          (
                              p.status = 'submitted'
                              AND p.signed_transaction IS NOT NULL
                          )
                      )
                      AND (
                          p.locked_by IS NULL
                          OR p.lease_expires_at IS NULL
                          OR p.lease_expires_at < :now
                      )
                    ORDER BY p.created_at ASC
                    FOR UPDATE OF p SKIP LOCKED
                    LIMIT 1
                )
                UPDATE airdrop_payouts AS p
                SET locked_by = :worker,
                    lease_expires_at = :lease,
                    updated_at = :now
                FROM candidate
                WHERE p.id = candidate.id
                RETURNING p.id
            """),
            {
                "now": now,
                "worker": WORKER_ID,
                "lease": now + timedelta(seconds=LEASE_SECONDS),
            },
        ).first()

        if not result:
            db.rollback()
            return None

        payout_id = result[0]
        db.commit()

        return payout_id

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()


def release_payout(payout_id):
    db = SessionLocal()

    try:
        db.execute(
            text("""
                UPDATE airdrop_payouts
                SET locked_by = NULL,
                    lease_expires_at = NULL
                WHERE id = :id
                  AND applicant_id <> 1
                  AND locked_by = :worker
            """),
            {
                "id": payout_id,
                "worker": WORKER_ID,
            },
        )
        db.commit()

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()



def mark_review(payout_id, reason):
    db = SessionLocal()
    try:
        payout = db.get(Payout, payout_id)
        if not payout:
            raise RuntimeError("PAYOUT_RECORD_MISSING")
        if payout.applicant_id == 1:
            raise RuntimeError("PROTECTED_TEST_APPLICANT")
        if payout.locked_by != WORKER_ID:
            raise RuntimeError("PAYOUT_LOCK_LOST")
        if payout.status == "confirmed":
            raise RuntimeError("CONFIRMED_PAYOUT_CANNOT_MOVE_TO_REVIEW")

        payout.status = "review"
        payout.last_error = str(reason)[:2000]
        payout.locked_by = None
        payout.lease_expires_at = None
        db.commit()
        log.error("PAYOUT_%s_MOVED_TO_REVIEW", payout_id)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

def mark_confirmed(payout_id, signature):
    db = SessionLocal()
    try:
        payout = db.get(Payout, payout_id)
        if not payout:
            raise RuntimeError("PAYOUT_RECORD_MISSING")
        if payout.locked_by != WORKER_ID:
            raise RuntimeError("PAYOUT_LOCK_LOST")
        if payout.status != "submitted":
            raise RuntimeError("PAYOUT_NOT_SUBMITTED")
        if payout.transaction_signature != signature:
            raise RuntimeError("PAYOUT_SIGNATURE_MISMATCH")

        applicant = db.get(Applicant, payout.applicant_id)
        if not applicant:
            raise RuntimeError("APPLICANT_NOT_FOUND")
        if applicant.id == 1:
            raise RuntimeError("PROTECTED_TEST_APPLICANT")
        if applicant.wallet_address != payout.wallet_address:
            raise RuntimeError("WALLET_MISMATCH")
        if payout.wallet_address in PROTECTED_WALLETS:
            raise RuntimeError("PROTECTED_DESTINATION")
        if payout.mint_address != EXPECTED_MINT:
            raise RuntimeError("MINT_MISMATCH")
        if payout.amount_base_units != REWARD:
            raise RuntimeError("REWARD_AMOUNT_MISMATCH")

        ledger_key = f"digo-airdrop:{applicant.id}:payout-v1"
        ledger = db.scalar(
            select(LedgerEntry).where(
                LedgerEntry.idempotency_key == ledger_key
            )
        )

        if ledger is None:
            db.add(LedgerEntry(
                applicant_id=applicant.id,
                entry_type="reward_payout",
                amount_base_units=payout.amount_base_units,
                reference_type="payout",
                reference_id=str(payout.id),
                idempotency_key=ledger_key,
            ))
        else:
            if (
                ledger.applicant_id != applicant.id
                or ledger.amount_base_units != payout.amount_base_units
                or ledger.reference_type != "payout"
                or ledger.reference_id != str(payout.id)
            ):
                raise RuntimeError("PAYOUT_LEDGER_CONFLICT")

        payout.status = "confirmed"
        payout.confirmed_at = datetime.now(timezone.utc)
        payout.last_error = None
        payout.locked_by = None
        payout.lease_expires_at = None
        applicant.status = "paid"

        db.commit()
        log.info("PAYOUT_%s_CONFIRMED_AND_LEDGERED", payout_id)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
def build_and_persist_transaction(payout_id, wallet):
    db = SessionLocal()

    try:
        payout = db.get(Payout, payout_id)

        if not payout or payout.locked_by != WORKER_ID:
            raise RuntimeError("PAYOUT_LOCK_LOST")

        applicant = db.get(Applicant, payout.applicant_id)

        if not applicant:
            raise RuntimeError("APPLICANT_NOT_FOUND")
        if applicant.status != "eligible":
            raise RuntimeError("APPLICANT_NOT_ELIGIBLE")
        if not applicant.channel_verified or not applicant.group_verified:
            raise RuntimeError("APPLICANT_MEMBERSHIP_NOT_VERIFIED")
        if applicant.id == 1:
            raise RuntimeError("PROTECTED_TEST_APPLICANT")

        if payout.status not in ("pending", "submitted"):
            raise RuntimeError("INVALID_PAYOUT_STATUS")

        if payout.wallet_address != applicant.wallet_address:
            raise RuntimeError("WALLET_MISMATCH")

        if payout.wallet_address in PROTECTED_WALLETS:
            raise RuntimeError("PROTECTED_DESTINATION")

        if payout.mint_address != EXPECTED_MINT:
            raise RuntimeError("MINT_MISMATCH")

        if payout.token_decimals != DECIMALS:
            raise RuntimeError("DECIMALS_MISMATCH")

        if payout.amount_base_units != REWARD:
            raise RuntimeError("REWARD_AMOUNT_MISMATCH")

        if not payout.idempotency_key:
            raise RuntimeError("IDEMPOTENCY_KEY_MISSING")

        if payout.signed_transaction:
            return payout.signed_transaction, payout.transaction_signature

        mint = Pubkey.from_string(EXPECTED_MINT)
        hot = wallet.pubkey()
        destination = Pubkey.from_string(payout.wallet_address)

        verify_mint(mint)

        source_ata = derive_ata(hot, mint)
        destination_ata = derive_ata(destination, mint)

        source_balance = inspect_token_account(
            source_ata, hot, mint
        )

        if source_balance < REWARD:
            raise RuntimeError("INSUFFICIENT_HOT_WALLET_DIGO")

        destination_info = account_info(destination_ata)
        instructions = []
        rent = 0

        if destination_info is None:
            instructions.append(
                create_idempotent_associated_token_account(
                    payer=hot,
                    owner=destination,
                    mint=mint,
                    token_program_id=TOKEN_PROGRAM_ID,
                )
            )
            rent = int(rpc(
                "getMinimumBalanceForRentExemption",
                [165, {"commitment": "confirmed"}],
            ))
        else:
            inspect_token_account(
                destination_ata, destination, mint
            )

        sol_result = rpc(
            "getBalance",
            [str(hot), {"commitment": "confirmed"}],
        )

        sol_balance = int(sol_result["value"])

        latest = rpc(
            "getLatestBlockhash",
            [{"commitment": "confirmed"}],
        )["value"]

        blockhash = Hash.from_string(
            latest["blockhash"]
        )

        transfer_instruction = transfer_checked(
            TransferCheckedParams(
                program_id=TOKEN_PROGRAM_ID,
                source=source_ata,
                mint=mint,
                dest=destination_ata,
                owner=hot,
                amount=REWARD,
                decimals=DECIMALS,
                signers=[],
            )
        )
        instructions.append(transfer_instruction)

        message = Transaction.new_unsigned(
            __import__(
                "solders.message",
                fromlist=["Message"]
            ).Message.new_with_blockhash(
                instructions,
                hot,
                blockhash,
            )
        ).message
        fee = get_fee(message)
        required_sol = rent + fee + MIN_SOL_RESERVE

        if sol_balance < required_sol:
            raise RuntimeError("INSUFFICIENT_SOL_FOR_ATA_FEE_RESERVE")

        tx = Transaction.new_signed_with_payer(
            instructions,
            hot,
            [wallet],
            blockhash,
        )
        signature = str(tx.signatures[0])
        signed = base64.b64encode(bytes(tx)).decode()

        # Persist the signed transaction BEFORE sending it.
        payout.signed_transaction = signed
        payout.transaction_signature = signature
        payout.recent_blockhash = str(blockhash)
        payout.last_valid_block_height = int(
            latest["lastValidBlockHeight"]
        )
        payout.status = "submitted"
        payout.attempts += 1
        payout.last_error = None

        db.commit()

        log.info("PAYOUT_%s_SIGNED_AND_PERSISTED", payout_id)

        return signed, signature

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()


def signature_status(signature):
    result = rpc(
        "getSignatureStatuses",
        [[signature], {"searchTransactionHistory": True}],
    )

    values = result.get("value", [])

    return values[0] if values else None




def verify_finalized_transfer(payout_id, signature):
    db = SessionLocal()
    try:
        payout = db.get(Payout, payout_id)
        if not payout:
            raise RuntimeError("PAYOUT_RECORD_MISSING")
        applicant = db.get(Applicant, payout.applicant_id)
        if not applicant:
            raise RuntimeError("APPLICANT_NOT_FOUND")
        if applicant.id == 1:
            raise RuntimeError("PROTECTED_TEST_APPLICANT")
        if applicant.wallet_address != payout.wallet_address:
            raise RuntimeError("WALLET_MISMATCH")
        if payout.wallet_address in PROTECTED_WALLETS:
            raise RuntimeError("PROTECTED_DESTINATION")
        if payout.mint_address != EXPECTED_MINT:
            raise RuntimeError("MINT_MISMATCH")
        if payout.token_decimals != DECIMALS:
            raise RuntimeError("DECIMALS_MISMATCH")
        if payout.amount_base_units != REWARD:
            raise RuntimeError("REWARD_AMOUNT_MISMATCH")
    finally:
        db.close()

    result = rpc(
        "getTransaction",
        [
            signature,
            {
                "encoding": "jsonParsed",
                "commitment": "finalized",
                "maxSupportedTransactionVersion": 0,
            },
        ],
    )
    if result is None:
        return False
    meta = result.get("meta")
    transaction = result.get("transaction")
    if not meta or not transaction:
        raise RuntimeError("FINALIZED_TRANSACTION_DATA_MISSING")
    if meta.get("err") is not None:
        raise RuntimeError("FINALIZED_TRANSACTION_FAILED")

    signatures = transaction.get("signatures", [])
    if signature not in signatures:
        raise RuntimeError("ON_CHAIN_SIGNATURE_MISMATCH")

    message = transaction.get("message", {})
    keys = message.get("accountKeys", [])
    account_keys = [
        str(k.get("pubkey")) if isinstance(k, dict) else str(k)
        for k in keys
    ]
    hot = Pubkey.from_string(HOT_WALLET)
    mint = Pubkey.from_string(EXPECTED_MINT)
    destination = Pubkey.from_string(payout.wallet_address)
    source_ata = str(derive_ata(hot, mint))
    destination_ata = str(derive_ata(destination, mint))

    instructions = message.get("instructions", [])
    if not isinstance(instructions, list) or len(instructions) not in (1, 2):
        raise RuntimeError(
            "UNEXPECTED_TRANSACTION_INSTRUCTION_COUNT:%d" % len(instructions or [])
        )

    transfer_ix = None
    create_ix = None
    for ix in instructions:
        if not isinstance(ix, dict):
            raise RuntimeError("UNEXPECTED_INSTRUCTION_SHAPE")
        program = ix.get("program")
        parsed = ix.get("parsed") or {}
        ix_type = parsed.get("type") if isinstance(parsed, dict) else None

        if program == "spl-token" and ix_type == "transferChecked":
            if transfer_ix is not None:
                raise RuntimeError("DUPLICATE_TRANSFER_INSTRUCTION")
            transfer_ix = ix
        elif program == "spl-associated-token-account" and ix_type in (
            "createIdempotent",
            "create",
        ):
            if create_ix is not None:
                raise RuntimeError("DUPLICATE_CREATE_ATA_INSTRUCTION")
            create_ix = ix
        else:
            raise RuntimeError(
                "UNEXPECTED_INSTRUCTION:%s:%s" % (program, ix_type)
            )

    if transfer_ix is None:
        raise RuntimeError("TRANSFER_INSTRUCTION_MISSING")

    if create_ix is not None:
        c_info = (create_ix.get("parsed") or {}).get("info") or {}
        # jsonParsed createIdempotent field naming varies across RPC versions:
        # - "account": ATA address (NOT owner)
        # - "wallet": owner (user)
        # - "owner": owner in some versions
        # - "associatedAccount": ATA in some versions
        c_ata = (
            c_info.get("account")
            or c_info.get("associatedAccount")
        )
        c_owner = (
            c_info.get("wallet")
            or c_info.get("owner")
        )
        c_mint = c_info.get("mint")
        if c_owner != payout.wallet_address:
            raise RuntimeError("ON_CHAIN_CREATE_ATA_OWNER_MISMATCH")
        if c_mint != EXPECTED_MINT:
            raise RuntimeError("ON_CHAIN_CREATE_ATA_MINT_MISMATCH")
        if c_ata is not None and c_ata != destination_ata:
            raise RuntimeError("ON_CHAIN_CREATE_ATA_ADDRESS_MISMATCH")

    t_parsed = transfer_ix.get("parsed") or {}
    t_info = t_parsed.get("info") or {}
    t_amount = t_info.get("tokenAmount") or {}
    if t_info.get("source") != source_ata:
        raise RuntimeError("ON_CHAIN_SOURCE_MISMATCH")
    if t_info.get("destination") != destination_ata:
        raise RuntimeError("ON_CHAIN_DESTINATION_MISMATCH")
    if t_info.get("mint") != EXPECTED_MINT:
        raise RuntimeError("ON_CHAIN_MINT_MISMATCH")
    if t_info.get("authority") != HOT_WALLET:
        raise RuntimeError("ON_CHAIN_AUTHORITY_MISMATCH")
    if str(t_amount.get("amount")) != str(REWARD):
        raise RuntimeError("ON_CHAIN_AMOUNT_MISMATCH")
    if int(t_amount.get("decimals", -1)) != DECIMALS:
        raise RuntimeError("ON_CHAIN_DECIMALS_MISMATCH")

    pre = meta.get("preTokenBalances") or []
    post = meta.get("postTokenBalances") or []

    def find_balance(entries, account, owner):
        matches = [
            item for item in entries
            if item.get("mint") == EXPECTED_MINT
            and item.get("owner") == owner
            and 0 <= int(item.get("accountIndex", -1)) < len(account_keys)
            and account_keys[int(item["accountIndex"])] == account
        ]
        if len(matches) > 1:
            raise RuntimeError("ON_CHAIN_TOKEN_BALANCE_AMBIGUOUS")
        if len(matches) == 0:
            return None
        return int(matches[0]["uiTokenAmount"]["amount"])

    source_pre = find_balance(pre, source_ata, HOT_WALLET)
    source_post = find_balance(post, source_ata, HOT_WALLET)
    dest_pre = find_balance(pre, destination_ata, payout.wallet_address)
    dest_post = find_balance(post, destination_ata, payout.wallet_address)

    if source_pre is None or source_post is None:
        raise RuntimeError("ON_CHAIN_SOURCE_BALANCE_MISSING")
    if source_pre - source_post != REWARD:
        raise RuntimeError("ON_CHAIN_SOURCE_DELTA_MISMATCH")

    if dest_post is None:
        raise RuntimeError("ON_CHAIN_DESTINATION_BALANCE_MISSING")
    dest_pre_effective = dest_pre if dest_pre is not None else 0
    if dest_post - dest_pre_effective != REWARD:
        raise RuntimeError("ON_CHAIN_DESTINATION_DELTA_MISMATCH")

    return True

def send_or_reconcile(payout_id, signed, signature):
    if not signed or not signature:
        raise RuntimeError("SIGNED_TRANSACTION_OR_SIGNATURE_MISSING")

    def check_status():
        status = signature_status(signature)
        if not status:
            return "missing"
        if status.get("err") is not None:
            mark_review(
                payout_id,
                "ON_CHAIN_TRANSACTION_ERROR: " + str(status["err"]),
            )
            return "review"
        if status.get("confirmationStatus") == "finalized":
            if verify_finalized_transfer(payout_id, signature):
                mark_confirmed(payout_id, signature)
                return "confirmed"
            return "awaiting_transaction_data"
        return "pending"

    state = check_status()
    if state in ("review", "confirmed"):
        return

    db = SessionLocal()
    try:
        payout = db.get(Payout, payout_id)
        if not payout:
            raise RuntimeError("PAYOUT_MISSING")
        if payout.locked_by != WORKER_ID:
            raise RuntimeError("PAYOUT_LOCK_LOST")

        if state == "missing":
            if not payout.recent_blockhash or payout.last_valid_block_height is None:
                mark_review(payout_id, "BLOCKHASH_METADATA_MISSING")
                return

            current_height = int(
                rpc("getBlockHeight", [{"commitment": "confirmed"}])
            )
            if current_height > payout.last_valid_block_height:
                mark_review(
                    payout_id,
                    "BLOCKHASH_EXPIRED_SIGNATURE_NOT_CONFIRMED",
                )
                return

            result = rpc(
                "sendTransaction",
                [
                    signed,
                    {
                        "encoding": "base64",
                        "skipPreflight": False,
                        "preflightCommitment": "confirmed",
                        "maxRetries": 3,
                    },
                ],
            )
            if result != signature:
                raise RuntimeError("RPC_SIGNATURE_MISMATCH")
            log.info("PAYOUT_%s_TRANSACTION_SUBMITTED", payout_id)
    finally:
        db.close()

    deadline = time.time() + 30
    while time.time() < deadline:
        state = check_status()
        if state in ("review", "confirmed"):
            return
        time.sleep(3)

    log.warning(
        "PAYOUT_%s_STILL_PENDING_SIGNATURE=%s",
        payout_id,
        signature,
    )

def process_one(payout_id, wallet):
    try:
        db = SessionLocal()
        try:
            payout = db.get(Payout, payout_id)
            if not payout:
                raise RuntimeError("PAYOUT_NOT_FOUND")
            if payout.applicant_id == 1:
                raise RuntimeError("PROTECTED_TEST_APPLICANT")
            if payout.locked_by != WORKER_ID:
                raise RuntimeError("PAYOUT_LOCK_LOST")
            signed = payout.signed_transaction
            signature = payout.transaction_signature
        finally:
            db.close()

        if signed:
            if not signature:
                mark_review(
                    payout_id,
                    "PERSISTED_SIGNED_WITHOUT_SIGNATURE",
                )
                return
            send_or_reconcile(payout_id, signed, signature)
            return

        signed, signature = build_and_persist_transaction(
            payout_id,
            wallet,
        )
        send_or_reconcile(payout_id, signed, signature)

    except Exception as exc:
        log.exception("PAYOUT_%s_FAILED", payout_id)
        db = SessionLocal()
        try:
            payout = db.get(Payout, payout_id)
            if payout and payout.applicant_id == 1:
                db.rollback()
                log.error("PROTECTED_TEST_APPLICANT_UNCHANGED")
            elif payout and payout.locked_by == WORKER_ID:
                payout.last_error = str(exc)[:2000]
                payout.locked_by = None
                payout.lease_expires_at = None

                if not payout.signed_transaction:
                    payout.status = "review"

                db.commit()
            else:
                db.rollback()
        except Exception:
            db.rollback()
            log.exception("PAYOUT_ERROR_STATE_SAVE_FAILED")
        finally:
            db.close()
def main():
    enabled = os.getenv(
        "AIRDROP_PAYOUT_ENABLED", "false"
    ).strip().lower() == "true"

    acknowledgement = os.getenv(
        "AIRDROP_MAINNET_ACK", ""
    ).strip()

    if not enabled:
        log.info("PAYOUT_DISABLED_PREFLIGHT_ONLY")
        verify_network()
        return

    if acknowledgement != "I_UNDERSTAND_MAINNET_PAYOUTS":
        raise RuntimeError("MAINNET_ACK_REQUIRED")

    verify_network()

    wallet = load_wallet()

    mint = Pubkey.from_string(EXPECTED_MINT)

    verify_mint(mint)

    log.info("LIVE_PAYOUT_WORKER_READY")

    processed = 0

    while processed < MAX_PAYOUTS_PER_RUN:
        payout_id = claim_payout()

        if payout_id is None:
            break

        process_one(payout_id, wallet)

        release_payout(payout_id)

        processed += 1

    log.info("PAYOUT_RUN_FINISHED PROCESSED=%s", processed)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log.exception("PAYOUT_WORKER_STOPPED")
        sys.exit(1)
