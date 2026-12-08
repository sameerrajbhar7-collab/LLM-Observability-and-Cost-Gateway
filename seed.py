"""Root seed entrypoint so `python seed.py` initializes and seeds SQLite."""
from app.seed import seed_database

if __name__ == "__main__":
    seed_database(reset_logs=True)
