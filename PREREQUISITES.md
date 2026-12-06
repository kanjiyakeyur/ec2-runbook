# Prerequisites

Do these steps **once**, before anything else. Then go to **[HOW_TO_USE.md](HOW_TO_USE.md)**.

**You need:**
- A Mac with [Homebrew](https://brew.sh)
- Python **3.10 or newer**. Check with `python3 --version`. If it's missing, run `brew install python`.
- Your own AWS IAM user (your login to the AWS Console)
- The server's `.pem` key file

---

## Step 1. Create the Python environment (venv)
A venv is a private box for this project's Python libraries, so they don't mix with other projects.

1. Open a terminal in the project folder.
2. Create it (only once):
   ```bash
   python3 -m venv venv
   ```
3. Turn it on (every time you open a new terminal):
   ```bash
   source venv/bin/activate
   ```
   You'll see `(venv)` at the start of the line.

## Step 2. Install the Python libraries
```bash
pip install -r requirements.txt
```
This installs:
- **boto3**: talks to AWS
- **paramiko**: logs in to servers over SSH
- **flask**: runs the web page

## Step 3. Install the AWS CLI
```bash
brew install awscli
aws --version          # check that it worked
```

## Step 4. Get your AWS access keys
1. Log in to the **AWS Console**.
2. Go to **IAM → Users →** click **your user name**.
3. Open the **Security credentials** tab.
4. Under **Access keys**, click **Create access key**.
5. Choose **Command Line Interface (CLI)**, tick the confirmation box, then click **Next → Create access key**.
6. You'll see two values. Keep the page open for Step 5:
   - **Access key ID** (starts with `AKIA...`)
   - **Secret access key** (shown **only once**)

> ⚠️ Never put these keys in code, Git, chat or screenshots, and don't download the CSV.
> Each person uses their **own** keys. Never share them.
>
> Your user needs permission to **view EC2 servers** (`ec2:DescribeInstances`).
> If you get `UnauthorizedOperation`, ask your AWS admin (see README step 2).

## Step 5. Save the keys on your laptop
```bash
aws configure --profile server-update
```
Fill in:
```
AWS Access Key ID [None]:     <your Access key ID>
AWS Secret Access Key [None]: <your Secret access key>
Default region name [None]:   ap-south-1
Default output format [None]: json
```
- `ap-south-1` (Mumbai) is the region your servers are in. You can see it at the top right of the EC2 console.
- `json` only changes how the `aws` command prints results. The script doesn't use it.
- The keys are saved in `~/.aws/credentials`, **outside** this project, so they can never end up in Git.

Make the key files private, so only you can read them:
```bash
chmod 600 ~/.aws/credentials ~/.aws/config
```
Check that it worked (free, and it changes nothing):
```bash
aws sts get-caller-identity --profile server-update
```
✅ If it shows your user name, you're done.

## Step 6. Set up the SSH key (.pem)
1. Keep the `.pem` file in a safe place and lock it:
   ```bash
   mv ~/Downloads/my-key.pem ~/.ssh/my-key.pem
   chmod 400 ~/.ssh/my-key.pem
   ```
   Put this path in the config's `ssh_key_path`.
2. Log in to **each server once** from the terminal and type `yes`, then `exit`.
   Use the **Public IPv4 DNS** from EC2 → Instances → your server:
   ```bash
   ssh -i ~/.ssh/my-key.pem ubuntu@<public-dns>
   ```
   Now the script trusts this server.

---

## How it all fits together

```
     You run:  python web_app.py   or   python main.py acme-beta
                                   │
                                   ▼
  ┌────────────────────────────────────────────────────────────────┐
  │ 1. Python starts the script from the venv            Steps 1-2 │
  │    using boto3, paramiko and flask                             │
  └────────────────────────────────────────────────────────────────┘
                                   │
                                   ▼
  ┌────────────────────────────────────────────────────────────────┐
  │ 2. Reads .server_config/acme-beta.json                         │
  │    Which servers? Which commands, in what order?               │
  └────────────────────────────────────────────────────────────────┘
                                   │
                                   ▼
  ┌────────────────────────────────────────────────────────────────┐
  │ 3. boto3 asks AWS: "Where is server i-0123...?"      Steps 3-5 │
  │    Your AWS keys (~/.aws) prove who you are                    │
  │    AWS replies with the server's address (Public DNS)          │
  └────────────────────────────────────────────────────────────────┘
                                   │
                                   ▼
  ┌────────────────────────────────────────────────────────────────┐
  │ 4. paramiko logs in to that address over SSH            Step 6 │
  │    Your .pem key proves who you are                            │
  │    known_hosts proves it's the real server                     │
  └────────────────────────────────────────────────────────────────┘
                                   │
                                   ▼
  ┌────────────────────────────────────────────────────────────────┐
  │ 5. The server runs the commands, one by one                    │
  │    Output comes back live: in the terminal or the web page     │
  └────────────────────────────────────────────────────────────────┘
```

**Two keys, two jobs:**
- **AWS keys** ask AWS *where* the server is. They can only look, never change anything.
- **The .pem key** *logs in* to the server and runs the commands.

| Piece | Why we need it | Where it's used |
|---|---|---|
| **venv** | Keeps this project's libraries separate | Every run (`source venv/bin/activate`) |
| **boto3** | Asks AWS for the server's address | `aws_connect.py` |
| **paramiko** | Logs in to the server with SSH and runs the commands | `remote_commands.py` |
| **flask** | Runs the local web page | `web_app.py` |
| **AWS CLI** | Saves your AWS keys safely in `~/.aws` | Only at setup (`aws configure`). The script never calls it. |
| **AWS access keys** | Your ID card for AWS | boto3 reads them from `~/.aws/credentials` |
| **.pem key** | Your ID card for the server | `ssh_key_path` in `.server_config/*.json` |
| **known_hosts** | The server's ID card, so a fake server can't trick you | Saved by your first `ssh` login (Step 6) |
