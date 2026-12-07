"""
config_loader.py - Read and check one server config file from the .server_config folder.

One JSON file per product + environment, e.g. .server_config/acme-beta.json:

    {
      "product": "Acme",
      "environment": "beta",                        <- "prod" asks you to confirm before running
      "aws_profile": "server-update",               <- optional: the ~/.aws profile = AWS account of these servers
      "git_login": { "username": "me", "token": "..." },  <- optional: for commands marked "git_login": true
      "ssh_key_path": "~/.ssh/my-key.pem",          <- ~ means your home folder
      "ssh_user": "ubuntu",
      "instances": [
        {
          "instance_id": "i-0123456789abcdef0",
          "name": "backend 1",                      <- optional, just a label for you
          "commands": [
            { "command": "echo hello" },                                          <- wait until it ends
            { "command": "sudo git pull origin main", "git_login": true },        <- logs in with git_login
            { "command": "sudo journalctl -u gunicorn -f", "stream_seconds": 60 } <- live 60 s, then Ctrl+C
          ]
        }
      ]
    }

Each server has its OWN list of commands, run in the order written, all in ONE shell:
so a "cd" (or "export", "source venv/bin/activate") carries over to the next command.
The whole file is checked BEFORE anything connects, so a typo can't stop a run halfway.
"""

import json
import os
from pathlib import Path

CONFIG_DIR = Path(__file__).parent / ".server_config"


class ConfigError(Exception):
    """The config file is missing or has a mistake. The message says what to fix."""


def load_config(name: str) -> dict:
    """Load .server_config/<name>.json, check every field, and return it as a dict."""
    path = CONFIG_DIR / f"{name}.json"
    if not path.is_file():
        available = ", ".join(sorted(p.stem for p in CONFIG_DIR.glob("*.json"))) or "none yet"
        raise ConfigError(f"No config named '{name}' in {CONFIG_DIR.name}/. Available: {available}")

    try:
        config = json.loads(path.read_text())
    except json.JSONDecodeError as e:
        raise ConfigError(f"{path.name} is not valid JSON: {e.msg} (line {e.lineno}, column {e.colno})")

    # Top level
    where = path.name
    _check_fields(config, where, required={"product", "environment", "ssh_key_path", "ssh_user", "instances"},
                  optional={"aws_profile", "git_login"})
    for field in ("product", "environment", "ssh_key_path", "ssh_user"):
        _check_text(config, field, where)
    if "aws_profile" in config:  # left out = AWS_PROFILE, else "server-update" (see aws_connect.py)
        _check_text(config, "aws_profile", where)
    if "git_login" in config:  # the login for "git pull" over https. Messages never show the values.
        where_login = f"{where} → git_login"
        _check_fields(config["git_login"], where_login, required={"username", "token"})
        for field in ("username", "token"):
            _check_text(config["git_login"], field, where_login)
            if any(ch.isspace() for ch in config["git_login"][field]):
                raise ConfigError(f"{where_login}: {field} can't contain spaces or line breaks")
    if config["ssh_user"] != config["ssh_user"].lower():
        raise ConfigError(f'{where}: ssh_user must be lowercase, e.g. "ubuntu" (Linux usernames are case-sensitive)')

    config["ssh_key_path"] = os.path.expanduser(config["ssh_key_path"])  # "~/..." -> "/Users/you/..."
    if not os.path.isfile(config["ssh_key_path"]):
        raise ConfigError(f"{where}: key file not found: {config['ssh_key_path']}")

    # Each server
    _check_list(config, "instances", where)
    for i, server in enumerate(config["instances"], start=1):
        where_server = f"{where} → instances #{i}"
        _check_fields(server, where_server, required={"instance_id", "commands"}, optional={"name"})
        _check_text(server, "instance_id", where_server)
        if not server["instance_id"].startswith("i-"):
            raise ConfigError(f"{where_server}: instance_id should look like i-0123456789abcdef0")

        # Each command of that server
        _check_list(server, "commands", where_server)
        for j, step in enumerate(server["commands"], start=1):
            where_step = f"{where_server} → commands #{j}"
            _check_fields(step, where_step, required={"command"}, optional={"stream_seconds", "git_login"})
            _check_text(step, "command", where_step)
            if step.setdefault("git_login", False) is not False:  # left out = no login
                if step["git_login"] is not True:
                    raise ConfigError(f"{where_step}: git_login must be true, or left out")
                if "git_login" not in config:
                    raise ConfigError(f'{where_step}: uses git_login, but the file has no "git_login": '
                                      '{ "username": ..., "token": ... } at the top')
                if not step["command"].startswith(("git ", "sudo git ")):
                    raise ConfigError(f'{where_step}: git_login only works on a command that starts with '
                                      '"git " or "sudo git ", e.g. "sudo git pull origin main"')
            seconds = step.setdefault("stream_seconds", None)  # left out = wait until it finishes
            if seconds is not None and (type(seconds) is not int or seconds <= 0):
                raise ConfigError(f"{where_step}: stream_seconds must be a whole number above 0, or left out")

    return config


def _check_fields(obj, where: str, required: set, optional: set = frozenset()) -> None:
    """The object must have every `required` field and nothing unknown (this catches typos)."""
    if not isinstance(obj, dict):
        raise ConfigError(f"{where}: must be an object {{ ... }}")
    if missing := required - obj.keys():
        raise ConfigError(f"{where}: missing field {', '.join(sorted(missing))}")
    if unknown := obj.keys() - required - optional:
        raise ConfigError(f"{where}: unknown field {', '.join(sorted(unknown))} (typo?)")


def _check_text(obj: dict, field: str, where: str) -> None:
    if not isinstance(obj[field], str) or not obj[field].strip():
        raise ConfigError(f"{where}: {field} must be non-empty text")


def _check_list(obj: dict, field: str, where: str) -> None:
    if not isinstance(obj[field], list) or not obj[field]:
        raise ConfigError(f"{where}: {field} must be a list with at least one item")
