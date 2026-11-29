import logging
import os

from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters,
)
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.airdrop_db import (
    Applicant,
    Payout,
    LedgerEntry,
    AuditEvent,
    SessionLocal,
)
from app.solana_wallet import is_valid_solana_address

log = logging.getLogger("digo.airdrop.bot")

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
CHANNEL = os.getenv("TELEGRAM_CHANNEL_ID", "@Digoisaworld").strip()
GROUP = os.getenv("TELEGRAM_GROUP_ID", "@Digocryptocoin").strip()

CHANNEL_URL = "https://t.me/Digoisaworld"
GROUP_URL = "https://t.me/Digocryptocoin"

OWNER_WALLET = "HK7Fh86hwAQwjqmLrm8L1JLVS57Eo7jD2FfzaHdhmZbQ"
HOT_WALLET = "BQTykAKNqumSKYAPrhGN5DxgCuVeD6TBsp884L7C6yxr"
DIGO_MINT = "7gqusyDEx6L7JNUfDEUftzdKRSejgzCUk7QCUwocYG1F"
DIGO_DECIMALS = 8
REWARD_DIG0 = 1000
REWARD_BASE_UNITS = 100000000000

WALLET_PROMPT = (
    "Welcome to the DIGO Airdrop! 🎉\n\n"
    "Your membership has been verified.\n"
    "Please send your public Solana wallet address.\n\n"
    "⚠️ Never share your private key or recovery phrase."
)


def member_ok(member):
    return member.status in ("member", "administrator", "creator")


async def check_membership(bot, user_id):
    try:
        channel = await bot.get_chat_member(CHANNEL, user_id)
        group = await bot.get_chat_member(GROUP, user_id)
        return member_ok(channel), member_ok(group)
    except Exception:
        log.exception("Telegram membership check failed")
        return False, False


def add_audit(db, actor, action, applicant, details=None):
    db.add(AuditEvent(
        actor=str(actor),
        action=action,
        entity_type="applicant",
        entity_id=str(applicant.id),
        details=details or {},
    ))


def create_reward_records(db, applicant):
    payout = db.scalar(
        select(Payout).where(Payout.applicant_id == applicant.id)
    )

    if payout is None:
        payout = Payout(
            applicant_id=applicant.id,
            wallet_address=applicant.wallet_address,
            mint_address=DIGO_MINT,
            token_decimals=DIGO_DECIMALS,
            amount_base_units=REWARD_BASE_UNITS,
            status="pending",
            idempotency_key=f"digo-airdrop:{applicant.id}:reward-v1",
        )
        db.add(payout)
    elif payout.status == "pending":
        payout.wallet_address = applicant.wallet_address
    else:
        raise ValueError(
            "Payout has already entered processing; wallet cannot be changed."
        )

    ledger_key = f"digo-airdrop:{applicant.id}:allocation-v1"

    ledger = db.scalar(
        select(LedgerEntry).where(
            LedgerEntry.idempotency_key == ledger_key
        )
    )

    if ledger is None:
        db.add(LedgerEntry(
            applicant_id=applicant.id,
            entry_type="reward_allocation",
            amount_base_units=REWARD_BASE_UNITS,
            reference_type="airdrop",
            reference_id=str(applicant.id),
            idempotency_key=ledger_key,
        ))


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user or not update.message:
        return

    channel_ok, group_ok = await check_membership(context.bot, user.id)

    if not (channel_ok and group_ok):
        await update.message.reply_text(
            "Welcome to the DIGO Airdrop! 🎁\n\n"
            "To participate, please join both our official Telegram communities:\n\n"
            f"📢 Channel: {CHANNEL_URL}\n"
            f"👥 Community: {GROUP_URL}\n\n"
            "After joining both, press /start again."
        )
        return

    db = SessionLocal()
    try:
        applicant = db.scalar(
            select(Applicant).where(Applicant.telegram_id == user.id)
        )

        if applicant:
            await update.message.reply_text(
                "You are already registered. ✅\n\n"
                "Check your application: /status\n"
                "Update your wallet: /change_wallet"
            )
            return

        context.user_data.pop("wallet_stage", None)
        context.user_data.pop("candidate_wallet", None)

        await update.message.reply_text(WALLET_PROMPT)

    finally:
        db.close()


async def change_wallet(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user or not update.message:
        return

    channel_ok, group_ok = await check_membership(context.bot, user.id)

    if not (channel_ok and group_ok):
        await update.message.reply_text(
            "Membership verification failed. Please join both the channel "
            "and the community group before continuing."
        )
        return

    db = SessionLocal()
    try:
        applicant = db.scalar(
            select(Applicant).where(Applicant.telegram_id == user.id)
        )

        if not applicant:
            await update.message.reply_text(
                "You are not registered yet. Please use /start first."
            )
            return

        payout = db.scalar(
            select(Payout).where(Payout.applicant_id == applicant.id)
        )

        if payout and payout.status != "pending":
            await update.message.reply_text(
                "Your payout has already entered processing. "
                "Wallet changes are no longer available."
            )
            return

        context.user_data["wallet_stage"] = "awaiting_new_wallet"
        context.user_data.pop("candidate_wallet", None)

        await update.message.reply_text(
            "Please send your new public Solana wallet address.\n\n"
            "Only submit a public address. Never share your private key "
            "or recovery phrase.\n\n"
            "To cancel, use /cancel."
        )

    finally:
        db.close()


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("wallet_stage", None)
    context.user_data.pop("candidate_wallet", None)

    await update.message.reply_text("Operation cancelled.")


async def wallet_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user

    if not user or not update.message or not update.message.text:
        return

    wallet = update.message.text.strip()
    stage = context.user_data.get("wallet_stage")

    if stage == "awaiting_confirmation":
        if wallet != "CONFIRM":
            await update.message.reply_text(
                "To confirm this wallet, send exactly: CONFIRM\n"
                "To cancel, use /cancel."
            )
            return

        candidate = context.user_data.get("candidate_wallet")

        if not candidate:
            await cancel(update, context)
            return

        channel_ok, group_ok = await check_membership(context.bot, user.id)

        if not (channel_ok and group_ok):
            await update.message.reply_text(
                "Membership verification failed. Wallet update cancelled."
            )
            await cancel(update, context)
            return

        db = SessionLocal()
        try:
            applicant = db.scalar(
                select(Applicant)
                .where(Applicant.telegram_id == user.id)
                .with_for_update()
            )

            if not applicant:
                await update.message.reply_text(
                    "Your registration could not be found."
                )
                return

            if candidate in {OWNER_WALLET, HOT_WALLET}:
                await update.message.reply_text(
                    "The project treasury wallet cannot be used "
                    "as an airdrop recipient."
                )
                return

            duplicate = db.scalar(
                select(Applicant).where(
                    Applicant.wallet_address == candidate,
                    Applicant.id != applicant.id,
                )
            )

            if duplicate:
                await update.message.reply_text(
                    "This wallet is already registered to another account."
                )
                return

            payout = db.scalar(
                select(Payout)
                .where(Payout.applicant_id == applicant.id)
                .with_for_update()
            )

            if payout and payout.status != "pending":
                await update.message.reply_text(
                    "Your payout is already being processed. "
                    "The wallet cannot be changed."
                )
                return

            old_wallet = applicant.wallet_address
            applicant.wallet_address = candidate

            create_reward_records(db, applicant)

            add_audit(
                db,
                f"telegram:{user.id}",
                "wallet_changed",
                applicant,
                {"old_wallet": old_wallet, "new_wallet": candidate},
            )

            db.commit()

            context.user_data.pop("wallet_stage", None)
            context.user_data.pop("candidate_wallet", None)

            await update.message.reply_text(
                "Your wallet has been successfully updated. ✅\n\n"
                "Reward: 1,000 DIGO\n"
                "Payout status: Pending\n\n"
                "No blockchain transaction has been sent."
            )

        except IntegrityError:
            db.rollback()
            await update.message.reply_text(
                "This wallet is already registered."
            )

        except Exception:
            db.rollback()
            log.exception("Wallet update failed")
            await update.message.reply_text(
                "Unable to update your wallet right now. Please try again later."
            )

        finally:
            db.close()

        return

    if stage == "awaiting_new_wallet":
        if not is_valid_solana_address(wallet):
            await update.message.reply_text(
                "Invalid Solana address. Please check it and try again."
            )
            return

        if wallet in {OWNER_WALLET, HOT_WALLET}:
            await update.message.reply_text(
                "The project treasury wallet cannot receive an airdrop reward."
            )
            return

        context.user_data["candidate_wallet"] = wallet
        context.user_data["wallet_stage"] = "awaiting_confirmation"

        await update.message.reply_text(
            "Please review your wallet address:\n\n"
            f"{wallet}\n\n"
            "If this is your own wallet, send CONFIRM to continue.\n"
            "To cancel, use /cancel."
        )
        return

    channel_ok, group_ok = await check_membership(context.bot, user.id)

    if not (channel_ok and group_ok):
        await update.message.reply_text(
            "Membership verification failed. Please use /start "
            "after joining both communities."
        )
        return

    if not is_valid_solana_address(wallet):
        await update.message.reply_text(
            "Invalid Solana wallet address. Please send a valid public address."
        )
        return

    if wallet in {OWNER_WALLET, HOT_WALLET}:
        await update.message.reply_text(
            "The project treasury wallet cannot be used as a recipient wallet."
        )
        return

    db = SessionLocal()
    try:
        existing = db.scalar(
            select(Applicant).where(Applicant.telegram_id == user.id)
        )

        if existing:
            await update.message.reply_text(
                "You are already registered. Use /change_wallet "
                "if you need to update your wallet."
            )
            return

        wallet_owner = db.scalar(
            select(Applicant).where(Applicant.wallet_address == wallet)
        )

        if wallet_owner:
            await update.message.reply_text(
                "This wallet is already registered. Each wallet can only "
                "be used once."
            )
            return

        applicant = Applicant(
            telegram_id=user.id,
            telegram_username=user.username or "",
            first_name=user.first_name or "",
            wallet_address=wallet,
            status="eligible",
            reward_digo=REWARD_DIG0,
            channel_verified=True,
            group_verified=True,
        )

        db.add(applicant)
        db.flush()

        create_reward_records(db, applicant)

        add_audit(
            db,
            f"telegram:{user.id}",
            "airdrop_registered_and_reward_queued",
            applicant,
            {
                "reward_digo": REWARD_DIG0,
                "mint": DIGO_MINT,
                "payout_status": "pending",
            },
        )

        db.commit()

        await update.message.reply_text(
            "Registration successful! 🎉\n\n"
            "Reward allocated: 1,000 DIGO\n"
            "Eligibility: Verified\n"
            "Payout status: Pending\n\n"
            "Your reward has been added to the payout queue. "
            "No blockchain transaction has been sent yet.\n\n"
            "Use /status to check your application."
        )

    except IntegrityError:
        db.rollback()
        await update.message.reply_text(
            "This account or wallet has already been registered."
        )

    except Exception:
        db.rollback()
        log.exception("Applicant registration failed")
        await update.message.reply_text(
            "Registration failed due to a temporary error. "
            "Please try again later."
        )

    finally:
        db.close()


async def status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user

    if not user or not update.message:
        return

    db = SessionLocal()
    try:
        applicant = db.scalar(
            select(Applicant).where(Applicant.telegram_id == user.id)
        )

        if not applicant:
            await update.message.reply_text(
                "You are not registered yet. Use /start to begin."
            )
            return

        payout = db.scalar(
            select(Payout).where(Payout.applicant_id == applicant.id)
        )

        payout_status = payout.status if payout else "not_queued"

        await update.message.reply_text(
            "DIGO Airdrop — Application Status\n\n"
            f"Eligibility: {applicant.status}\n"
            f"Reward: {applicant.reward_digo:,} DIGO\n"
            f"Payout: {payout_status}\n"
            f"Solana wallet: {applicant.wallet_address}\n\n"
            "Commands:\n"
            "/change_wallet — Update your wallet\n"
            "/cancel — Cancel an ongoing operation"
        )

    finally:
        db.close()


def build_application():
    if not TOKEN:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is not configured")

    proxy_url = os.getenv("TELEGRAM_PROXY_URL", "").strip()
    builder = Application.builder().token(TOKEN)

    if proxy_url:
        builder = builder.proxy(proxy_url).get_updates_proxy(proxy_url)

    app = builder.build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("status", status))
    app.add_handler(CommandHandler("change_wallet", change_wallet))
    app.add_handler(CommandHandler("cancel", cancel))

    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            wallet_message,
        )
    )

    return app


def run_bot():
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    build_application().run_polling(drop_pending_updates=False)
