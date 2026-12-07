# How to use

## Before you start
Do the one-time setup in **[PREREQUISITES.md](PREREQUISITES.md)** first: venv, libraries, AWS CLI, AWS keys, SSH key.

---

## A. Web page

### Start it
1. Run:
   ```bash
   source venv/bin/activate
   python web_app.py
   ```
2. The browser opens **http://127.0.0.1:8765**. If it doesn't, open that address yourself.
3. To stop the web page, press **Ctrl+C** in the terminal.

### Run commands on servers
1. Click a **product** card.
2. **Tick** the servers you want (**All** / **None** to tick or untick all).
3. Choose a **Run mode**:
   - **Manual** (default): asks you before going to the next server.
   - **Auto**: runs all ticked servers without asking.
4. Click **Dry run** to see what will run. Nothing connects.
5. Click **Run**.
   - **Prod** product: type the config name to confirm.
   - **Manual** mode: after each server, click **Continue** or **Stop here**.
6. Watch the output on the right. Finished servers show **✓ Completed**.
7. Click **Stop** to stop at any time. Click **← All products** to go back.

> Edited a config file? Click **Refresh**. Changed the code? Restart `python web_app.py`.

---

## B. Terminal

1. Turn on the Python environment:
   ```bash
   source venv/bin/activate
   ```
2. See what will run, and the server numbers:
   ```bash
   python main.py acme-beta --dry-run
   ```
3. Run it:
   ```bash
   python main.py acme-beta
   ```
   - After each server it asks: type **y** to continue, or press **Enter** to stop.
   - **Prod** product: type the config name to confirm.
4. Press **Ctrl+C** to stop at any time.

### Options

| Option        | What it does                              |
|---------------|-------------------------------------------|
| `--dry-run`   | Only show what will run. Nothing connects. |
| `--auto`      | Run all servers, no questions.            |
| `--only 2`    | Run only server 2.                        |
| `--only 1,3`  | Run only servers 1 and 3.                 |

Example: `python main.py acme-beta --only 2 --auto`

> `acme-beta` is a file name in `.server_config/`, without `.json`.

---

## Add a new product
1. Copy the example:
   ```bash
   cp .server_config/example-beta.json .server_config/myproduct-beta.json
   ```
2. Edit it: product name, `aws_profile` (which AWS account), key path, servers, commands.
3. Do a **Dry run** first, then **Run**. The first time it reaches a **new server**, it trusts it for you
   (like typing `yes` in `ssh`) and shows `New server : ...` with its fingerprint.
