"""Restore only the three existing NapCat media directories at service startup."""
import os
from pathlib import Path
import pwd
import stat
import sys
from contextlib import ExitStack


def repair(root, uid, gid):
    if not root.is_absolute() or ".." in root.parts or root.name != "gmn-media":
        raise ValueError("Expected an absolute gmn-media path")
    with ExitStack() as stack:
        def directory(name, parent=None):
            fd = os.open(name, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent)
            stack.callback(os.close, fd)
            return fd

        parent = directory("/")
        for part in root.parts[1:]:
            parent = directory(part, parent)
        targets = [parent, directory("voice", parent), directory("tmp", parent)]
        for fd in targets:
            if os.fstat(fd).st_uid not in (0, uid):
                raise PermissionError("Unexpected media directory owner")
        for fd in targets:
            info = os.fstat(fd)
            if (info.st_uid, info.st_gid) != (uid, gid):
                os.fchown(fd, uid, gid)
            if stat.S_IMODE(os.fstat(fd).st_mode) != 0o700:
                os.fchmod(fd, 0o700)


if __name__ == "__main__":
    user = pwd.getpwnam(sys.argv[1])
    repair(Path(sys.argv[2]), user.pw_uid, user.pw_gid)
