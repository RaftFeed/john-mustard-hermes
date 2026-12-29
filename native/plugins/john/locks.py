"""Nonblocking OS locks; concurrent business maintenance retries through native cron."""

from contextlib import contextmanager
import os
import time


@contextmanager
def exclusive_lock(path, *, wait=0):
    """Refuse an occupied lock at once, or retry acquiring it for up to `wait` seconds."""
    deadline = time.monotonic() + wait
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(descriptor, 'r+b') as stream:
        if os.name == 'nt':
            import msvcrt
            stream.seek(0, os.SEEK_END)
            if stream.tell() == 0:
                stream.write(b'0')
                stream.flush()
        else:
            import fcntl
        while True:
            try:
                if os.name == 'nt':
                    stream.seek(0)
                    try:
                        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                    except PermissionError as error:  # Windows reports an occupied lock this way.
                        raise BlockingIOError(error.errno, 'Lock is held elsewhere.') from error
                else:
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.02)
        try:
            yield
        finally:
            if os.name == 'nt':
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_UN)
