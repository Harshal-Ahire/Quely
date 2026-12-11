"""Background work. Documents are processed in parallel by a small worker pool."""
import logging
from concurrent.futures import ThreadPoolExecutor

from .. import config

log = logging.getLogger("quely.jobs")
_pool = ThreadPoolExecutor(max_workers=config.INGEST_WORKERS, thread_name_prefix="ingest")


def submit(fn, *args) -> None:
    def run():
        try:
            fn(*args)
        except Exception:  # the job itself reports failures on its document
            log.exception("background job crashed")

    _pool.submit(run)
