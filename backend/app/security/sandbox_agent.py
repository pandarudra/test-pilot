"""Runs INSIDE the browser sandbox (see sandbox.py and docs/SECURE_BROWSER_NETWORKING.md). Standard library only.

The host starts this under `unshare --user --net --pid --mount ...`, so when it begins it is root-equivalent inside
fresh namespaces and sees the host filesystem. It then:

  1. builds a new, nearly empty root (read-only system directories, private /tmp, /dev, /proc) and pivots into it, so
     the host's home directory, .env files, docker.sock, ssh-agent and every other socket file are gone;
  2. brings up the namespace's own loopback, plus a dummy interface that leads nowhere (see network_up);
  3. applies resource limits and drops every capability for good;
  4. serves two things: a relay from 127.0.0.1:<relay port> to the host's egress proxy (the browser's only way out),
     and a control socket on which the host runs `agent-browser` commands and passes files in and out.

Nothing in here can write to a host directory. The one shared directory (the sockets) is remounted read-only before
the first request is served, so a compromised browser cannot plant a symlink for the host to follow, or fill the
host's disk. Files cross the boundary only as bytes in control-socket messages.

Nothing here decides what the browser may reach; that is the proxy's job. This file makes sure the browser can reach
NOTHING ELSE, even if it is fully compromised or its proxy flags are stripped.
"""

import asyncio
import base64
import contextlib
import ctypes
import fcntl
import json
import os
import platform
import resource
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

MS_RDONLY, MS_NOSUID, MS_NODEV, MS_NOEXEC, MS_REMOUNT, MS_BIND = 1, 2, 4, 8, 32, 4096
MS_REC, MS_PRIVATE = 16384, 1 << 18
MNT_DETACH = 2
_SYSCALL = {"x86_64": {"pivot_root": 155, "capset": 126}, "aarch64": {"pivot_root": 41, "capset": 91}}[platform.machine()]
ALLOWED_ENV_PREFIX = "AGENT_BROWSER_"
MAX_OUTPUT = 16 * 1024 * 1024
MAX_FILE = 40 * 1024 * 1024  # largest screenshot, PDF or document passed over the control socket
MAX_MESSAGE = 64 * 1024 * 1024
FILES = "/tmp/files"  # inside the sandbox's own bounded tmpfs
DUMMY = "tp0"

libc = ctypes.CDLL(None, use_errno=True)


def _check(rc: int, what: str) -> None:
    if rc != 0:
        err = ctypes.get_errno()
        raise OSError(err, f"{what}: {os.strerror(err)}")


def mount(src: str | None, dst: str, fstype: str | None, flags: int, data: str = "") -> None:
    _check(
        libc.mount(src.encode() if src else None, dst.encode(), fstype.encode() if fstype else None, ctypes.c_ulong(flags), data.encode() if data else None),
        f"mount {src or fstype} -> {dst}",
    )


def _inherited_flags(path: str) -> int:
    """A read-only remount must repeat the flags the source mount already has, or the kernel refuses it in a userns."""
    f = os.statvfs(path).f_flag
    return (MS_NOSUID if f & os.ST_NOSUID else 0) | (MS_NODEV if f & os.ST_NODEV else 0) | (MS_NOEXEC if f & os.ST_NOEXEC else 0)


def bind(root: str, path: str, *, rw: bool = False, to: str | None = None) -> None:
    if not os.path.lexists(path):
        return
    dst = root + (to or path)
    if os.path.islink(path) and not to:  # merged /usr: /bin -> usr/bin
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        os.symlink(os.readlink(path), dst)
        return
    if os.path.isdir(path):
        os.makedirs(dst, exist_ok=True)
    else:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        open(dst, "a").close()
    mount(path, dst, None, MS_BIND | MS_REC)
    if not rw:
        mount(None, dst, None, MS_BIND | MS_REMOUNT | MS_RDONLY | _inherited_flags(path))


def build_root(cfg: dict) -> None:
    root, uid, gid = cfg["root"], cfg["uid"], cfg["gid"]
    mount(None, "/", None, MS_REC | MS_PRIVATE)  # nothing we mount may propagate back to the host
    mount("tmpfs", root, "tmpfs", MS_NOSUID | MS_NODEV, "mode=0755,size=4m")
    for p in cfg["ro_binds"]:
        bind(root, p)
    # devices: only the harmless ones
    os.makedirs(root + "/dev")
    mount("tmpfs", root + "/dev", "tmpfs", MS_NOSUID | MS_NOEXEC, "mode=0755,size=1m")
    for n in ("null", "zero", "full", "random", "urandom"):
        bind(root, "/dev/" + n, rw=True)
    os.makedirs(root + "/dev/shm")
    mount("tmpfs", root + "/dev/shm", "tmpfs", MS_NOSUID | MS_NODEV | MS_NOEXEC, f"mode=1777,size={cfg['shm_mb']}m")
    os.makedirs(root + "/proc")
    mount("proc", root + "/proc", "proc", MS_NOSUID | MS_NODEV | MS_NOEXEC)  # only this sandbox's own processes
    os.makedirs(root + "/tmp")
    mount("tmpfs", root + "/tmp", "tmpfs", MS_NOSUID | MS_NODEV, f"mode=0700,uid={uid},gid={gid},size={cfg['tmp_mb']}m")
    bind(root, cfg["run_dir"], rw=True, to="/run/tp")  # writable only until the control socket exists, see main()
    os.makedirs(root + "/.old")
    _check(libc.syscall(_SYSCALL["pivot_root"], root.encode(), (root + "/.old").encode()), "pivot_root")
    os.chdir("/")
    _check(libc.umount2(b"/.old", MNT_DETACH), "umount old root")
    os.rmdir("/.old")
    # The new root itself is read-only too: nothing can be created next to /usr or in /etc. Only /tmp and /dev/shm
    # (private, size-bounded tmpfs mounts) stay writable.
    mount(None, "/", None, MS_BIND | MS_REMOUNT | MS_RDONLY | MS_NOSUID | MS_NODEV)


def network_up() -> None:
    """Loopback for the relay, and a dummy interface so the browser knows it is "online".

    With loopback alone Chrome reports navigator.onLine = false and sites cover themselves with an offline screen, so
    every result would be about the sandbox instead of the site. A dummy device drops whatever it is given; with a
    /32 documentation address and no route, connecting anywhere still fails with "Network is unreachable".
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    with contextlib.closing(s):
        fcntl.ioctl(s, 0x8914, struct.pack("16sH14s", b"lo", 0x1 | 0x40, b""))  # SIOCSIFFLAGS: IFF_UP | IFF_RUNNING
    for args in (("link", "add", DUMMY, "type", "dummy"), ("addr", "add", "192.0.2.1/32", "dev", DUMMY), ("link", "set", DUMMY, "up")):
        done = subprocess.run(["ip", *args], check=False, capture_output=True, text=True, timeout=10, env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin"})
        if done.returncode:
            raise OSError(f"ip {' '.join(args)}: {done.stderr.strip()} (needs iproute2 and the kernel's dummy module)")


def lock_down(cfg: dict) -> None:
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_NOFILE, (cfg["nofile"], cfg["nofile"]))
    fsize = cfg["file_mb"] * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_FSIZE, (fsize, fsize))
    _check(libc.prctl(38, 1, 0, 0, 0), "no_new_privs")  # PR_SET_NO_NEW_PRIVS
    libc.prctl(47, 4, 0, 0, 0)  # PR_CAP_AMBIENT_CLEAR_ALL
    for cap in range(64):
        libc.prctl(24, cap, 0, 0, 0)  # PR_CAPBSET_DROP (EINVAL past the last real capability is fine)
    header = struct.pack("Ii", 0x20080522, 0)  # _LINUX_CAPABILITY_VERSION_3, this process
    data = bytes(24)  # two sets of effective/permitted/inheritable, all zero
    _check(libc.syscall(_SYSCALL["capset"], ctypes.c_char_p(header), ctypes.c_char_p(data)), "capset")
    if "CapEff:\t0000000000000000" not in Path("/proc/self/status").read_text():
        raise SystemExit("sandbox: capabilities were not dropped")


# ---------- serving ----------


class Agent:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.started = self.last_activity = time.monotonic()
        self.relays = 0
        self.env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/tmp/home", "LANG": "C.UTF-8", "TMPDIR": "/tmp"}

    def touch(self) -> None:
        self.last_activity = time.monotonic()

    async def relay(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.relays += 1
        try:
            up_r, up_w = await asyncio.open_unix_connection("/run/tp/proxy.sock")
        except OSError:
            writer.close()
            self.relays -= 1
            return

        async def pump(src, dst):
            try:
                while data := await src.read(65536):
                    self.touch()
                    dst.write(data)
                    await dst.drain()
            except (ConnectionError, OSError, RuntimeError):
                pass
            finally:
                with contextlib.suppress(Exception):
                    dst.close()

        try:
            await asyncio.gather(pump(reader, up_w), pump(up_r, writer))
        finally:
            self.relays -= 1

    @staticmethod
    def transfer(req: dict) -> dict:
        """{"put": name, "data": b64} writes a file for the browser; {"fetch": name} returns one and deletes it."""
        path = f"{FILES}/{os.path.basename(str(req.get('put') or req.get('fetch')))}"
        if "put" in req:
            with open(path, "wb") as f:
                f.write(base64.b64decode(req["data"]))
            return {"rc": 0, "out": "", "err": "", "path": path}
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with open(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError(f"{path} is not a regular file")
            data = f.read(MAX_FILE + 1)
        os.unlink(path)
        if len(data) > MAX_FILE:
            raise OSError(f"{path} is larger than {MAX_FILE} bytes")
        return {"rc": 0, "out": base64.b64encode(data).decode(), "err": ""}

    async def execute(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.touch()
        try:
            req = json.loads(await reader.readline())
            if "put" in req or "fetch" in req:
                return await self.reply(writer, self.transfer(req))
            argv = [str(a) for a in req["argv"]]
            if not self.cfg["allow_raw"]:
                argv = [self.cfg["ab_bin"], *argv]  # the host chooses arguments, never the program
            env = dict(self.env)
            env.update({k: v for k, v in req.get("env", {}).items() if k.startswith(ALLOWED_ENV_PREFIX)})
            stdin = req.get("stdin")
            # /dev/shm, not /tmp: a browser that fills /tmp must not also be able to break the control channel
            with tempfile.TemporaryFile(dir="/dev/shm") as out_f, tempfile.TemporaryFile(dir="/dev/shm") as err_f:
                proc = await asyncio.create_subprocess_exec(
                    *argv, stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
                    stdout=out_f, stderr=err_f, env=env, cwd="/tmp",
                )
                try:
                    if stdin is not None and proc.stdin:
                        proc.stdin.write(stdin.encode())
                        await proc.stdin.drain()
                        proc.stdin.close()
                    await asyncio.wait_for(proc.wait(), float(req.get("timeout", 45)))
                    rc = proc.returncode
                except TimeoutError:
                    with contextlib.suppress(ProcessLookupError):
                        proc.kill()
                    await proc.wait()
                    rc = -9
                out_f.seek(0)
                err_f.seek(0)
                reply = {"rc": rc, "out": base64.b64encode(out_f.read(MAX_OUTPUT)).decode(), "err": base64.b64encode(err_f.read(MAX_OUTPUT)).decode()}
        except Exception as exc:  # noqa: BLE001  report to the host; one bad request must never crash the agent
            reply = {"rc": -1, "out": "", "err": base64.b64encode(f"agent error: {type(exc).__name__}: {exc}".encode()).decode()}
        await self.reply(writer, reply)

    async def reply(self, writer: asyncio.StreamWriter, reply: dict) -> None:
        writer.write((json.dumps(reply) + "\n").encode())
        with contextlib.suppress(Exception):
            await writer.drain()
        writer.close()
        self.touch()

    async def watchdog(self) -> None:
        while True:
            await asyncio.sleep(5)
            now = time.monotonic()
            if now - self.started > self.cfg["max_seconds"] or (not self.relays and now - self.last_activity > self.cfg["idle_seconds"]):
                os._exit(0)  # pid 1 of the namespace: the kernel kills everything else in it

    async def serve(self, ctl_sock: socket.socket) -> None:
        os.makedirs(self.env["HOME"], exist_ok=True)
        os.makedirs(FILES, exist_ok=True)
        ctl = await asyncio.start_unix_server(self.execute, sock=ctl_sock, limit=MAX_MESSAGE)
        relay = await asyncio.start_server(self.relay, "127.0.0.1", self.cfg["relay_port"])
        asyncio.create_task(self.watchdog())
        async with ctl, relay:
            await asyncio.gather(ctl.serve_forever(), relay.serve_forever())


def main() -> None:
    cfg = json.loads(sys.argv[1])
    try:
        build_root(cfg)
        network_up()
        ctl = socket.socket(socket.AF_UNIX)
        ctl.bind("/run/tp/ctl.sock")
        os.chmod("/run/tp/ctl.sock", 0o600)
        ctl.listen(64)
        Path("/run/tp/ready").write_text("ok")  # requests queue on the socket until serve() starts, after lock_down
        # Last use of our capabilities: from here on nothing in the sandbox can change what the host sees.
        mount(None, "/run/tp", None, MS_BIND | MS_REMOUNT | MS_RDONLY | _inherited_flags("/run/tp"))
        lock_down(cfg)
    except Exception as exc:
        for path in ("/run/tp/failed", cfg["run_dir"] + "/failed"):  # the first works after the pivot, the second before
            with contextlib.suppress(OSError):
                Path(path).write_text(f"{type(exc).__name__}: {exc}")
                break
        raise
    asyncio.run(Agent(cfg).serve(ctl))


if __name__ == "__main__":
    main()
