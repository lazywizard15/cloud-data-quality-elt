import logging
import time
from .db import engine_for, initialize
from .storage import storage_from_env
from .jobs import process_one

def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    engine = engine_for()
    initialize(engine)
    storage = storage_from_env()
    while True:
        try:
            if not process_one(engine, storage):
                time.sleep(1)
        except Exception as exc:
            logging.warning("queue unavailable type=%s", type(exc).__name__)
            time.sleep(5)

if __name__ == "__main__":
    main()
