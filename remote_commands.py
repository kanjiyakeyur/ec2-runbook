"""
remote_commands.py - Run shell commands on a server over SSH (paramiko).

How it works:
    your laptop ──SSH, port 22, your .pem key──► ONE shell on the server ──► output comes back live

All commands of a server are typed into the SAME shell, one after another, like in a terminal.
So "cd", "export" and "source venv/bin/activate" carry over to the next command.

Security:
    * The private key (.pem) stays outside this project, readable only by you (chmod 400).
    * ~/.ssh/known_hosts remembers each server's identity (its host key). This stops a fake server
      from pretending to be yours (a "man-in-the-middle"):
        - NEW server, not in the list yet -> trusted and saved, like typing "yes" in ssh.
        - KNOWN server whose identity CHANGED -> refused. That is the real warning sign.
"""

import base64
import codecs
import hashlib
import os
import re
import shlex
import time
import uuid

import paramiko

KNOWN_HOSTS = os.path.expanduser("~/.ssh/known_hosts")

# git asks this "credential helper" for the login. It reads it from 2 variables that exist only in this
# run's shell on the server (see RemoteShell.set_git_login): never in a command, a file or the output.
GIT_LOGIN_HELPER = '!f() { test "$1" = get || return 0; echo "username=$RB_GIT_USER"; echo "password=$RB_GIT_TOKEN"; }; f'


def with_git_login(command: str) -> str:
    """'sudo git pull origin main' -> the same git command, told to take the login from our helper.
    "credential.helper=" (empty) first switches off any helper saved on the server, so nothing gets stored.
    sudo normally drops the shell's variables: --preserve-env hands just these two to root's git."""
    options = f"-c credential.helper= -c {shlex.quote('credential.helper=' + GIT_LOGIN_HELPER)}"
    if command.startswith("sudo git "):
        return f"sudo --preserve-env=RB_GIT_USER,RB_GIT_TOKEN git {options} {command[len('sudo git '):]}"
    return f"git {options} {command[len('git '):]}"  # config_loader only allows "git ..." or "sudo git ..."


class TrustNewServer(paramiko.MissingHostKeyPolicy):
    """Type "yes" for us the first time we see a server (what ssh calls StrictHostKeyChecking=accept-new).

    paramiko only asks this for a server with NO entry in known_hosts. A known server whose key
    changed never gets here: paramiko refuses it with BadHostKeyException (see main.py).
    """

    def missing_host_key(self, client, hostname, key):
        _append_line(KNOWN_HOSTS, f"{hostname} {key.get_name()} {key.get_base64()}\n")
        client.get_host_keys().add(hostname, key.get_name(), key)
        sha256 = base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip("=")
        print(f"New server   : first connection, so it's trusted and saved to ~/.ssh/known_hosts "
              f"(like typing \"yes\")\n               fingerprint {key.get_name()} SHA256:{sha256}")


def _append_line(path: str, line: str) -> None:
    """Add one line at the end of the file. The rest of the file is left exactly as it is."""
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    with open(os.open(path, os.O_RDWR | os.O_CREAT, 0o600), "r+b") as f:  # a NEW file gets 600 (only you)
        f.seek(0, os.SEEK_END)
        if f.tell() > 0:
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                f.write(b"\n")  # the last line had no line break: add one, so we don't glue onto it
        f.write(line.encode())


def connect(host: str, user: str, key_path: str) -> paramiko.SSHClient:
    """Open ONE SSH connection to the server. key_path is a full path (config_loader expands "~")."""
    client = paramiko.SSHClient()
    client.load_system_host_keys()                          # servers you trust: ~/.ssh/known_hosts
    client.set_missing_host_key_policy(TrustNewServer())    # new server -> "yes"; changed server -> refused
    client.connect(
        hostname=host,
        username=user,
        key_filename=key_path,
        look_for_keys=False,  # use ONLY the key we give, not every key in ~/.ssh
        allow_agent=False,
        timeout=10,           # seconds to wait for the server to answer
    )
    return client


class RemoteShell:
    """One shell on the server that stays open between commands, like a terminal window."""

    def __init__(self, client: paramiko.SSHClient):
        self.channel = client.get_transport().open_session()
        self.channel.set_combine_stderr(True)  # errors appear in order with the output, like a terminal
        self.channel.exec_command("bash")      # start bash; we then "type" each command into it
        self.decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        # A random "done" marker. After each command the shell prints it with the exit code,
        # so we know exactly when the command finished and whether it worked.
        self.marker = f"__DONE_{uuid.uuid4().hex}__"
        self.secrets = []  # text that must never be shown: replaced by **** in the output

    def set_git_login(self, username: str, token: str) -> None:
        """Give this shell the git login WITHOUT it appearing in any command, file or output.
        bash reads each value as the next line of its input (like answering a question) into a variable,
        which lives only as long as this connection. Only "git_login": true commands use it."""
        self.secrets.append(token)
        self.channel.sendall(f"IFS= read -r RB_GIT_USER\n{username}\nIFS= read -r RB_GIT_TOKEN\n{token}\n"
                             f"export RB_GIT_USER RB_GIT_TOKEN\necho \"{self.marker} $?\"\n".encode())
        if self._print_output_until_done(idle_timeout=30) != 0:
            raise RuntimeError("Couldn't hand the git login to the server's shell.")

    def run(self, command: str, stream_seconds: int | None = None, idle_timeout: int = 60) -> int:
        """Run ONE command, print its output live, wait until it finishes.
        Returns the exit code: 0 = worked, anything else = failed.

        stream_seconds: for never-ending commands (like "journalctl -f"): stop them with
        Ctrl+C after that many seconds. They run in a sub-shell, which still starts in the
        current folder and sees exported variables.
        """
        if stream_seconds:
            # The server's "timeout" tool presses Ctrl+C (SIGINT) after N seconds,
            # and force-stops the command 5 seconds later if it ignored Ctrl+C.
            command = f"timeout --signal=INT --kill-after=5 {stream_seconds} bash -c {shlex.quote(command)}"
            idle_timeout = stream_seconds + 30  # safety net only; "timeout" stops it long before

        # "Type" the command, then print the marker with the exit code ($?).
        # "< /dev/null": a command that asks for keyboard input gets none and fails, instead of hanging.
        # "2>&1": errors go into the same stream as the output, so they show up in the right order.
        self.channel.sendall(f"{{ {command}\n}} < /dev/null 2>&1\necho \"{self.marker} $?\"\n".encode())
        exit_code = self._print_output_until_done(idle_timeout)

        if stream_seconds and exit_code in (124, 137):  # the exit codes "timeout" uses when it stopped it
            print(f"\n(time is up: Ctrl+C sent after {stream_seconds} seconds, command stopped)")
            return 0  # stopped on purpose = success
        return exit_code

    def _print_output_until_done(self, idle_timeout: int) -> int:
        """Print output as it arrives, until the "done" marker shows up. Returns the exit code."""
        done = re.compile(re.escape(self.marker) + r" (\d+)\n")
        buffer, last_output = "", time.monotonic()

        while True:
            if self.channel.recv_ready():
                buffer += self.decoder.decode(self.channel.recv(4096))
                last_output = time.monotonic()
                if match := done.search(buffer):
                    self._show(buffer[:match.start()])  # the last bit of output
                    return int(match.group(1))
                # Print the complete lines now; keep a half-finished line until the rest arrives.
                complete = buffer.rfind("\n") + 1
                self._show(buffer[:complete])
                buffer = buffer[complete:]
            elif self.channel.exit_status_ready():
                self._show(buffer + "\n")
                print("(the shell on the server closed, e.g. because a command ran 'exit')")
                return -1
            elif time.monotonic() - last_output > idle_timeout:
                self._show(buffer + "\n")
                print(f"(no output for {idle_timeout} seconds, stopped waiting)")
                return -1
            else:
                time.sleep(0.1)

    def _show(self, text: str) -> None:
        """Print the server's output live, with any secret (the git token) replaced by ****."""
        for secret in self.secrets:
            text = text.replace(secret, "****")
        print(text, end="", flush=True)
