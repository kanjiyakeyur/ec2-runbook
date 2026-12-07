# server_update

> **New here?** 1) Set up once: **[PREREQUISITES.md](PREREQUISITES.md)** → 2) Use it: **[HOW_TO_USE.md](HOW_TO_USE.md)**.
> This README is the full reference.

Run a list of shell commands on each server of a product, one server after another,
waiting for each command's result. There are **no secrets in this project**:
AWS keys stay in `~/.aws`, SSH keys stay in `~/.ssh` (or wherever your config points).

```
python main.py acme-beta
   │
   ├─ config_loader.py   read .server_config/acme-beta.json and check every field
   ├─ aws_connect.py     boto3: find each server's DNS name (AWS keys from ~/.aws)
   └─ remote_commands.py paramiko: SSH in with the .pem, run that server's commands in order
```

| File                     | Job                                                                         |
|--------------------------|-----------------------------------------------------------------------------|
| `main.py`                | Entry point: goes through the servers one by one, stops at the first failure. |
| `config_loader.py`       | Reads one config file and checks it **before** anything connects.            |
| `aws_connect.py`         | `get_session()` connects to AWS, `get_instance()` returns a server's details. |
| `remote_commands.py`     | `connect()` opens SSH, `RemoteShell` keeps one shell open and runs each command in it. |
| `.server_config/*.json`  | One file per product + environment: its servers and their commands.          |
| `web_app.py` + `templates/index.html` | Optional web page: see all products, run them, watch the output live. |

---

## One-time setup

### 1. Secure the AWS account
- Turn on **MFA for the root user** (AWS Console → top-right account menu → Security credentials).
- **Never create access keys for root.** Use a separate IAM user (next step).

### 2. Create an IAM user that can only *view* servers
AWS Console → **IAM → Users → Create user**
1. Name: `server-update-bot`. Leave "console access" **unchecked**.
2. Permissions: choose **Attach policies directly**, create nothing yet, click **Next → Create user**.
3. Open the user → **Add permissions → Create inline policy → JSON**, then paste this
   (change `ap-south-1` to your region):

   ```json
   {
     "Version": "2012-10-17",
     "Statement": [
       {
         "Sid": "ViewServers",
         "Effect": "Allow",
         "Action": "ec2:DescribeInstances",
         "Resource": "*",
         "Condition": { "StringEquals": { "aws:RequestedRegion": "ap-south-1" } }
       }
     ]
   }
   ```
   AWS is only used to *look up* servers. The commands go over SSH, so this user can't change anything.

4. Open the user → **Security credentials → Create access key** → choose **Local code**.
   Keep the page open for the next step. **Don't download the CSV, email it, or paste it anywhere.**

### 3. Store the AWS keys in `~/.aws` (outside the project)
```bash
brew install awscli
aws configure --profile server-update
#   AWS Access Key ID:     <paste>
#   AWS Secret Access Key: <paste>
#   Default region name:   ap-south-1      <- your servers' region
#   Default output format: json

chmod 600 ~/.aws/credentials ~/.aws/config     # only you can read them
```

**Servers in another AWS account?** No need to set anything up again. Do step 2 in that account,
then save its keys under a **second profile name**:
```bash
aws configure --profile server-update-acct2
aws sts get-caller-identity --profile server-update-acct2   # "Account" must be the other account's number
```
Then put `"aws_profile": "server-update-acct2"` in the configs of that account's servers (see below).

### 4. SSH setup (once per server)

**a) Find two things about the server.** EC2 → Instances → select it → **Details** tab:
- **Key pair assigned at launch**: tells you which `.pem` it needs.
- **Platform details / AMI name**: tells you the login user (`ubuntu` for Ubuntu, `ec2-user` for Amazon Linux).

**b) Keep the `.pem` safe**, ideally in `~/.ssh`, which never syncs to iCloud:
```bash
mv ~/Downloads/my-key.pem ~/.ssh/my-key.pem
chmod 400 ~/.ssh/my-key.pem          # only you can read it
```

**c) Port 22 must be open to your IP**: the server's security group needs an inbound rule
`SSH, port 22, source: My IP`. If you can already SSH into the server, this is done.

**d) First connection: nothing to do.** When you `ssh` to a server for the first time, SSH asks
`yes/no` to trust it. The script answers that for you: the first time it meets a server, it saves the
server's identity (**fingerprint**) in `~/.ssh/known_hosts` and prints
```
New server   : first connection, so it's trusted and saved to ~/.ssh/known_hosts (like typing "yes")
               fingerprint ssh-ed25519 SHA256:...
```
From then on, if that server ever shows a **different** identity, the script refuses to connect,
so a fake server can't trick it. After a stop/start the server gets a new DNS name, which counts as a new server.

> To check the fingerprint is really your server's: EC2 → select the server → **Actions → Monitor and
> troubleshoot → Get system log**, then search for `SSH HOST KEY FINGERPRINTS`.

---

## Server configs (`.server_config/`)

One JSON file **per product + environment**: `acme-beta.json`, `acme-prod.json`, `demo-prod.json`, ...
Start by copying the example: `cp .server_config/example-beta.json .server_config/acme-beta.json`

```json
{
  "product": "Acme",
  "environment": "beta",
  "aws_profile": "server-update",
  "ssh_key_path": "~/.ssh/my-key.pem",
  "ssh_user": "ubuntu",
  "instances": [
    {
      "instance_id": "i-0123456789abcdef0",
      "name": "backend 1",
      "commands": [
        { "command": "cd /app && git pull" },
        { "command": "sudo systemctl restart gunicorn" },
        { "command": "sudo journalctl -u gunicorn -f", "stream_seconds": 60 }
      ]
    },
    {
      "instance_id": "i-0fedcba9876543210",
      "name": "worker 1",
      "commands": [
        { "command": "sudo systemctl restart celery" }
      ]
    }
  ]
}
```

| Field | Required | Meaning |
|---|---|---|
| `product`, `environment` | yes | Shown in the output. `environment: "prod"` makes the script ask you to confirm. |
| `aws_profile` | no | The `~/.aws` profile, i.e. **which AWS account** these servers are in. Left out: `AWS_PROFILE` if set, else `server-update`. Each config can use a different account, also in the web UI. |
| `ssh_key_path` | yes | Path to the `.pem`. `~` means your home folder, so the file works on any laptop. |
| `ssh_user` | yes | Login user, **lowercase** (`ubuntu`, `ec2-user`). |
| `instances` | yes | The servers, run **in this order**. |
| `instance_id` | yes | From EC2 → Instances. |
| `name` | no | A label for you, shown in the output. |
| `commands` | yes | That server's **own** commands, run in this order. |
| `git_login` (top) | no | `{ "username": "...", "token": "..." }`: the login for `git pull` over https, used only by commands marked `"git_login": true`. Use a GitHub **fine-grained token**, read-only, for that one repo. The file is gitignored; keep it private (`chmod 600`). |
| `git_login` (command) | no | `true` on a command starting with `git ` or `sudo git ` (e.g. `"sudo git pull origin main"`): git gets the login above instead of asking for it. The token is never printed (`****`), never written in the command, and not saved on the server. |
| `stream_seconds` | no | Leave it out for normal commands (the script waits until they finish). Set it for never-ending commands like `journalctl -f` or `tail -f`: the script shows the output live for that many seconds, then presses **Ctrl+C**. |

Rules:
- The whole file is checked **before** anything connects. A typo like `stream_second` is reported, never ignored.
- All commands of a server run in **one shell**, like typing them in a terminal: `cd`, `export` and
  `source venv/bin/activate` carry over to the next command. Each server starts in its login user's home folder.
- Inside one command, `a && b` runs `b` only if `a` worked. `a; b` runs `b` even if `a` failed.
- Commands get no keyboard input. One that asks a question (password, `[y/N]`) fails instead of hanging,
  so use non-interactive flags like `apt-get -y`.
- `stream_seconds` commands run in a sub-shell. It starts in the current folder and sees `export`ed
  variables, but its own `cd` doesn't carry over.
- Commands run as `ssh_user` (not root). Use `sudo` for admin work.
- **Never put passwords or tokens in commands**: every command is printed, and each line runs as its own
  command, so a "password line" is not typed into a prompt. For `git pull` use `git_login` (above);
  keep other secrets on the server, e.g. in the app's own `.env` there.

---

## Run it
```bash
source venv/bin/activate
pip install -r requirements.txt

python main.py acme-beta --dry-run     # show what would run on which server (numbered); connects to nothing
python main.py acme-beta               # run it. Manual (default): asks "continue with the next server? [y/N]"
python main.py acme-beta --auto        # all servers one after another, no questions
python main.py acme-beta --only 2      # only server 2. --only 1,3 = servers 1 and 3 (numbers from --dry-run)
```

- Servers run **one after another**, in the order of the file.
- If any command fails (exit code not 0), the script **stops**: the remaining commands and servers aren't touched,
  and it lists which servers were skipped.
- `prod` / `production` configs ask you to type the config name before anything runs.
- Press **Ctrl+C** on your laptop to stop at any time. The SSH connection is closed cleanly.

Example output:
```
Config       : acme-beta (Acme, beta), 2 server(s)
Connected as : arn:aws:iam::123456789012:user/server-update-bot  (AWS profile: server-update)

===== Server 1/2: backend 1 =====
Server       : i-0123456789abcdef0 (backend_Beta) - running
SSH          : ubuntu@ec2-203-0-113-10.ap-south-1.compute.amazonaws.com  (server expects key pair: my-key)

[1/3] $ cd /app && git pull
Already up to date.

[2/3] $ sudo systemctl restart gunicorn

[3/3] $ sudo journalctl -u gunicorn -f
(showing live output for 60 seconds, then pressing Ctrl+C)
... live log lines ...
^C
(time is up: Ctrl+C sent after 60 seconds, command stopped)

Disconnected from ec2-203-0-113-10.ap-south-1.compute.amazonaws.com.

===== Server 2/2: worker 1 =====
...
All 2 server(s) finished successfully.
```

---

## Web UI (optional)
```bash
python web_app.py          # opens http://127.0.0.1:8765 in your browser. Ctrl+C in the terminal to quit.
```
- **Screen 1, choose a product:** one card per config in `.server_config/`. A broken config shows its error.
- **Screen 2, the product:**
  - **Sidebar:** **Run mode**, **Dry run** / **Run**, and the server list. Each server shows its name,
    instance id and status: ○ Waiting → ● Running → ✓ Completed (or ✗ Failed / Not run / Not selected).
  - **Right:** the live output.
- **Choose servers:** tick the servers to run (all are ticked at first, and **All** / **None** are shortcuts).
  Run and Dry run only use the ticked servers, in config order. The button shows how many, e.g. "Run 2 of 3 servers".
- **Run mode:**
  - **Manual (default):** after each server, the sidebar asks "Continue with the next server?".
    **Continue** goes on, **Stop here** ends the run, and the remaining servers aren't touched.
  - **Auto:** all ticked servers one after another (stops at the first failure).
- **Prod** configs ask you to type the config name first, just like the terminal does.
- **Stop** works like Ctrl+C: the remaining commands and servers don't run, and SSH closes cleanly.
  Closing the browser tab mid-run (even while it's waiting for your answer) stops the run the same way.
- Only one run at a time. **Refresh** reloads the configs after you edit them.
- After changing the code, restart `python web_app.py` to see the changes.

Security: the page only listens on `127.0.0.1`, so other computers on your Wi-Fi can't open it.
Every action needs a secret token that's new each time you start the app, so other websites
open in your browser can't press "Run". Never change it to listen on `0.0.0.0`.

---

## Troubleshooting

| Message                                   | Fix                                                                          |
|-------------------------------------------|------------------------------------------------------------------------------|
| `Config problem: ...`                     | The message names the file, server # and command # to fix.                   |
| `No AWS credentials found for profile ...` | Step 3 with that exact profile name, or fix a typo in `aws_profile` (`aws configure list-profiles`). |
| `InvalidInstanceID.NotFound`              | Wrong `instance_id`, the server is in a different region, or `aws_profile` points at the wrong account. |
| `Can't reach the server on port 22`       | Step 4c: security group doesn't allow your IP, or the server has no public IP. |
| `SSH login refused`                       | Wrong `ssh_user`, or `ssh_key_path` isn't this server's key (compare with "server expects key pair"). |
| `doesn't match the identity ...`          | Server rebuilt/replaced, or its DNS name now belongs to another server? `ssh-keygen -R <host>`, then run again. Otherwise **stop** and ask. |
| `-- No entries --` from journalctl        | The service has a different name. Check with `systemctl list-units \| grep -i gunicorn`. |

---

## Security rules
1. **AWS keys live only in `~/.aws/credentials`. `.pem` files stay outside the project** (`chmod 400`).
   Never in code, configs, `.env`, Git, chat or screenshots. (`.gitignore` blocks `*.pem` as a safety net.)
2. **Least privilege.** The AWS user here can only *view* servers.
3. **A server's identity must never change.** New servers are trusted on first connection (step 4d), but a known
   server with a different identity is always refused. Don't delete its `known_hosts` entry until you know why it changed.
4. **Keep port 22 limited to your IP**, never `0.0.0.0/0` (the whole internet).
5. **Try on beta first**, and use `--dry-run` before every prod run.
6. **Rotate** the AWS access key every ~90 days. **If a key leaks:** IAM → user → Security credentials →
   **Deactivate** it, then delete it. A leaked `.pem` means you need a new key pair for the server.
