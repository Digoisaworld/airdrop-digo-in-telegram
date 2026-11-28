import logging
import os
from telegram import Update, ReplyKeyboardMarkup, KeyboardButton
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from app.airdrop_db import Applicant, SessionLocal
from app.solana_wallet import is_valid_solana_address

log = logging.getLogger("digo.airdrop.bot")
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
CHANNEL = os.getenv("TELEGRAM_CHANNEL_ID", "@Digoisaworld").strip()
GROUP = os.getenv("TELEGRAM_GROUP_ID", "@Digocryptocoin").strip()
CHANNEL_URL = "https://t.me/Digoisaworld"
GROUP_URL = "https://t.me/Digocryptocoin"
WALLET_PROMPT = "عضویت شما تأیید شد. حالا آدرس عمومی کیف پول Solana خود را ارسال کنید. فقط آدرس عمومی؛ هرگز عبارت بازیابی یا کلید خصوصی را ارسال نکنید."

def member_ok(member):
    return member.status in ("member", "administrator", "creator")

async def check_membership(bot, user_id: int):
    try:
        c = await bot.get_chat_member(CHANNEL, user_id)
        g = await bot.get_chat_member(GROUP, user_id)
        return member_ok(c), member_ok(g)
    except Exception:
        log.exception("Telegram membership check failed")
        return False, False

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user or not update.message:
        return
    channel_ok, group_ok = await check_membership(context.bot, user.id)
    if not channel_ok or not group_ok:
        await update.message.reply_text(
            "برای شرکت در ایردراپ DIGO ابتدا عضو هر دو کانال شوید و سپس /start را دوباره بزنید.\n"
            f"کانال: {CHANNEL_URL}\nگروه: {GROUP_URL}\n\n"
            "پس از عضویت، ربات عضویت شما را بررسی می‌کند."
        )
        return
    context.user_data["membership_verified"] = True
    await update.message.reply_text(WALLET_PROMPT)

async def wallet_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user or not update.message or not update.message.text:
        return
    wallet = update.message.text.strip()
    if not is_valid_solana_address(wallet):
        await update.message.reply_text("آدرس معتبر Solana نیست. لطفاً فقط آدرس عمومی کیف پول را ارسال کنید.")
        return
    channel_ok, group_ok = await check_membership(context.bot, user.id)
    if not (channel_ok and group_ok):
        context.user_data["membership_verified"] = False
        await update.message.reply_text("عضویت شما در کانال و گروه تأیید نشد. ابتدا عضو هر دو شوید و دوباره /start را بزنید.")
        return
    db = SessionLocal()
    try:
        existing = db.scalar(select(Applicant).where(Applicant.telegram_id == user.id))
        if existing:
            await update.message.reply_text(f"شما قبلاً ثبت‌نام کرده‌اید. وضعیت: {existing.status}\nپاداش تخصیص‌یافته: {existing.reward_digo} DIGO")
            return
        wallet_owner = db.scalar(select(Applicant).where(Applicant.wallet_address == wallet))
        if wallet_owner:
            await update.message.reply_text("این کیف پول قبلاً برای یک حساب ثبت شده است. هر کیف پول فقط یک‌بار پذیرفته می‌شود.")
            return
        applicant = Applicant(
            telegram_id=user.id,
            telegram_username=user.username or "",
            first_name=user.first_name or "",
            wallet_address=wallet,
            status="eligible",
            reward_digo=int(os.getenv("AIRDROP_REWARD_DIGО", os.getenv("AIRDROP_REWARD_DIGO", "1000"))),
            channel_verified=True,
            group_verified=True,
        )
        db.add(applicant)
        db.commit()
        await update.message.reply_text(
            "ثبت‌نام شما با موفقیت انجام شد! 🎉\n"
            f"پاداش تخصیص‌یافته: {applicant.reward_digo:,} DIGO\n"
            "وضعیت: واجد شرایط — در انتظار پرداخت\n"
            "پرداخت خودکار هنوز فعال نشده و پس از اعلام رسمی انجام خواهد شد."
        )
    except IntegrityError:
        db.rollback()
        await update.message.reply_text("این حساب یا کیف پول قبلاً ثبت شده است.")
    except Exception:
        db.rollback()
        log.exception("Applicant registration failed")
        await update.message.reply_text("در ثبت‌نام خطایی رخ داد. کمی بعد دوباره تلاش کنید.")
    finally:
        db.close()

async def status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user or not update.message:
        return
    db = SessionLocal()
    try:
        row = db.scalar(select(Applicant).where(Applicant.telegram_id == user.id))
        if not row:
            await update.message.reply_text("هنوز ثبت‌نام نکرده‌اید. دستور /start را اجرا کنید.")
        else:
            await update.message.reply_text(f"وضعیت: {row.status}\nپاداش: {row.reward_digo} DIGO\nکیف پول: {row.wallet_address}")
    finally:
        db.close()

def build_application():
    if not TOKEN:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is not configured")
    proxy_url = os.getenv("TELEGRAM_PROXY_URL", "").strip()
    builder = Application.builder().token(TOKEN)
    if proxy_url:
        # Keep Telegram traffic on the dedicated proxy; do not proxy API/DB traffic.
        builder = builder.proxy(proxy_url).get_updates_proxy(proxy_url)
    app = builder.build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("status", status))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, wallet_message))
    return app

def run_bot():
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    build_application().run_polling(drop_pending_updates=False)
