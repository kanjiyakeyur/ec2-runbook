"""
main.py - Entry point: run each server's commands, one server after another.

Usage:
    python main.py <config-name>              e.g. python main.py acme-beta
                                              (manual: asks before moving on to each next server)
    python main.py <config-name> --auto       don't ask: all servers one after another
    python main.py <config-name> --only 2,3   run only servers 2 and 3 (numbers as shown by --dry-run)
    python main.py <config-name> --dry-run    show what would run, without connecting

<config-name> is a file in .server_config/ (without ".json"). The format is in config_loader.py.
"""

import argparse
import json
import sys

import paramiko
from botocore.exceptions import ClientError, NoCredentialsError, ProfileNotFound

from aws_connect import choose_profile, get_instance, get_session
from config_loader import ConfigError, load_config
from remote_commands import RemoteShell, connect, with_git_login

# Friendly hints for common AWS errors.
HINTS = {
    "InvalidInstanceID.NotFound": "Wrong instance_id in the config, or the server is in a different region.",
    "InvalidInstanceID.Malformed": "An instance_id in the config isn't valid. It looks like i-0123456789abcdef0.",
    "UnauthorizedOperation": "Your IAM user is missing a permission (see README IAM policy).",
}

SEND_EVENTS = False  # turned on by --events: web_app.py reads these lines to update the page


def main() -> None:
    global SEND_EVENTS
    parser = argparse.ArgumentParser(description="Run commands on a product's EC2 servers over SSH.")
    parser.add_argument("config", help="config name in .server_config/, e.g. acme-beta")
    parser.add_argument("--dry-run", action="store_true", help="only show what would run, connect to nothing")
    parser.add_argument("--auto", action="store_true",
                        help="don't ask between servers (default: ask before moving on to each next server)")
    parser.add_argument("--only", metavar="N,N", help="run only these servers, by number (e.g. 1,3; see --dry-run)")
    parser.add_argument("--events", action="store_true", help=argparse.SUPPRESS)  # only for web_app.py
    args = parser.parse_args()
    SEND_EVENTS = args.events

    # 1) Read and check the WHOLE config first, before connecting anywhere.
    config = load_config(args.config)
    servers = config["instances"]
    try:
        selected = pick_servers(servers, args.only)  # [(index, server), ...] in config order
    except ValueError as e:
        parser.error(str(e))
    print(f"Config       : {args.config} ({config['product']}, {config['environment']}), "
          f"{len(servers)} server(s)")
    print(f"Servers      : {len(selected)} of {len(servers)}: "
          + ", ".join(f"{i + 1}. {s.get('name', s['instance_id'])}" for i, s in selected))

    if args.dry_run:
        print_plan(config, selected)
        return
    print(f"Mode         : {'auto' if args.auto else 'manual (asks before each next server)'}")

    # 2) Production safety: you must confirm on purpose.
    if config["environment"].lower() in ("prod", "production"):
        answer = ask(f"This is PRODUCTION. Type '{args.config}' to continue: ", kind="prod", expected=args.config)
        if answer != args.config:
            sys.exit("Cancelled. Nothing was run.")

    # 3) Connect to AWS once, then go through the servers one by one. Stop at the first failure.
    session = get_session(config.get("aws_profile"))
    print(f"Connected as : {session.client('sts').get_caller_identity()['Arn']}  "
          f"(AWS profile: {session.profile_name})")

    for position, (index, server) in enumerate(selected):
        label = server.get("name", server["instance_id"])

        # Manual mode (the default): before every next server, ask you whether to go on.
        if not args.auto and position > 0:
            previous = selected[position - 1][0]
            answer = ask(f"\nServer {previous + 1} is done. Continue with server {index + 1}: "
                         f"{label} ({server['instance_id']})? [y/N]: ", kind="next", server=index, previous=previous)
            if answer.lower() not in ("y", "yes"):
                stop_run(selected[position:], "Stopped by you")

        print(f"\n===== Server {index + 1}/{len(servers)}: {label} =====")
        event(type="server", index=index, status="running")
        ok = run_on_server(session, config, server)
        event(type="server", index=index, status="done" if ok else "failed")
        if not ok:
            stop_run(selected[position + 1:], "Stopped")

    print(f"\nAll {len(selected)} server(s) finished successfully.")


def pick_servers(servers: list, only: str | None) -> list[tuple[int, dict]]:
    """The servers to run, as (index, server) pairs: all of them, or only the numbers given with --only."""
    if not only:
        return list(enumerate(servers))
    try:
        numbers = sorted({int(n) for n in only.split(",")})  # config order, no duplicates
    except ValueError:
        raise ValueError(f"--only needs server numbers like 1,3 (got '{only}')")
    if numbers[0] < 1 or numbers[-1] > len(servers):
        raise ValueError(f"--only: this config has servers 1 to {len(servers)} (see --dry-run)")
    return [(n - 1, servers[n - 1]) for n in numbers]


def stop_run(servers_left: list, reason: str) -> None:
    """End the run, listing the (index, server) pairs that were not touched."""
    names = ", ".join(s["instance_id"] for _, s in servers_left) or "none"
    sys.exit(f"\n{reason}. Servers not touched: {names}")


def ask(prompt: str, **event_info) -> str:
    """Ask a question: typed in the terminal, or answered from the web page (which types it for you)."""
    event(type="ask", **event_info)
    try:
        answer = input(prompt)
    except EOFError:  # no one can answer (input closed) -> treat as "no"
        answer = ""
    if not sys.stdin.isatty():
        print(answer)  # the web page doesn't show typing, so show the answer in the output
    return answer.strip()


def event(**data) -> None:
    """A machine-readable status line for the web page. Only printed with --events."""
    if SEND_EVENTS:
        print("@@event " + json.dumps(data), flush=True)


def run_on_server(session, config: dict, server: dict) -> bool:
    """Find one server, SSH in, run ITS commands in order. Returns False if anything failed."""
    instance = get_instance(session, server["instance_id"])
    tags = {t["Key"]: t["Value"] for t in instance.get("Tags", [])}
    state = instance["State"]["Name"]
    print(f"Server       : {server['instance_id']} ({tags.get('Name', 'no name')}) - {state}")
    if state != "running":
        print("The server is not running, so it can't run commands.")
        return False

    # Use the DNS name (the same address you use with "ssh"), so ~/.ssh/known_hosts recognises it.
    host = instance.get("PublicDnsName") or instance.get("PublicIpAddress") or instance["PrivateIpAddress"]
    print(f"SSH          : {config['ssh_user']}@{host}  "
          f"(server expects key pair: {instance.get('KeyName', 'none')})\n")

    steps = server["commands"]
    with connect(host, config["ssh_user"], config["ssh_key_path"]) as ssh:
        shell = RemoteShell(ssh)  # ONE shell for all of this server's commands, so "cd" carries over
        if any(step["git_login"] for step in steps):
            shell.set_git_login(config["git_login"]["username"], config["git_login"]["token"])

        for number, step in enumerate(steps, start=1):
            command, seconds = step["command"], step["stream_seconds"]
            print(f"[{number}/{len(steps)}] $ {command}{login_note(config, step)}")  # never shows the token
            if seconds:
                print(f"(showing live output for {seconds} seconds, then pressing Ctrl+C)")

            if step["git_login"]:
                command = with_git_login(command)  # same git command, plus "take the login from git_login"
            exit_code = shell.run(command, stream_seconds=seconds)  # prints the output live

            if exit_code != 0:
                print(f"FAILED (exit code {exit_code})")
                if step["git_login"]:
                    print("Login problem? Check git_login in the config: the username, and that the token "
                          "is valid and can read this repo.\n'not allowed to preserve the environment' = "
                          "sudo on this server doesn't allow it.")
                return False  # leaving the "with" block still closes the SSH connection
            print()

    # Leaving the "with" block closed the SSH connection = "exit" from the server.
    print(f"Disconnected from {host}.")
    return True


def print_plan(config: dict, selected: list) -> None:
    """Dry run: show which commands would run on which server. Connects to nothing."""
    print(f"AWS profile  : {choose_profile(config.get('aws_profile'))}")
    print(f"SSH          : user '{config['ssh_user']}', key {config['ssh_key_path']}")
    print("DRY RUN: nothing will connect or run.\n")
    for index, server in selected:
        label = f" ({server['name']})" if "name" in server else ""
        print(f"Server {index + 1}: {server['instance_id']}{label}")
        for step in server["commands"]:
            live = f"    <- live for {step['stream_seconds']} s, then Ctrl+C" if step["stream_seconds"] else ""
            print(f"    $ {step['command']}{login_note(config, step)}{live}")


def login_note(config: dict, step: dict) -> str:
    """Shown next to a "git_login": true command. Only the username, never the token."""
    return f"   (git login: {config['git_login']['username']})" if step["git_login"] else ""


if __name__ == "__main__":
    try:
        main()
    except ConfigError as e:
        sys.exit(f"Config problem: {e}")
    except KeyboardInterrupt:
        sys.exit("\nStopped by you (Ctrl+C). The SSH connection was closed.")
    except (RuntimeError, ProfileNotFound, NoCredentialsError) as e:
        sys.exit(str(e))
    except ClientError as e:
        err = e.response["Error"]
        sys.exit(f"AWS error: {err['Code']} - {err['Message']}\n{HINTS.get(err['Code'], '')}".strip())
    except paramiko.AuthenticationException:
        sys.exit("SSH login refused. In the config, check ssh_user and that ssh_key_path is this server's key.")
    except paramiko.BadHostKeyException as e:
        sys.exit(f"WARNING: {e.hostname} doesn't match the identity saved in ~/.ssh/known_hosts.\n"
                 f"If the server was rebuilt or replaced: ssh-keygen -R {e.hostname}, "
                 "then run again (it will trust the new identity).\n"
                 "Otherwise STOP: something may be pretending to be your server.")
    except paramiko.SSHException as e:
        sys.exit(f"SSH error: {e}\nTo see more, try the same login from your terminal: ssh -i <key> <user>@<host>")
    except OSError as e:
        sys.exit(f"Can't reach the server on port 22: {e}\n"
                 "Check the security group allows SSH (port 22) from your IP.")
