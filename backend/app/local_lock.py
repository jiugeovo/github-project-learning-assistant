"""Lock a local data file for the lifetime of its owning runtime."""
import os


def lock_file(stream):
    if os.name == 'nt':
        from msvcrt import LK_NBLCK, locking
        locking(stream.fileno(), LK_NBLCK, 1)
    else:
        from fcntl import LOCK_EX, LOCK_NB, flock
        flock(stream, LOCK_EX | LOCK_NB)
