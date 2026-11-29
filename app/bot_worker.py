from app.airdrop_db import init_db
from app.airdrop_bot import run_bot

if __name__ == "__main__":
    init_db()
    run_bot()
