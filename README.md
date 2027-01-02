# Raspberry Pi Linux

A deployment hub for a headless Raspberry Pi Compute Module 4 running 64-bit Linux. Maintained by [frostmoon-rui](https://github.com/frostmoon-rui).

| Component | Role |
| --- | --- |
| [GMN Bot](projects/gmn_bot) | QQ assistant connected to a local NapCat OneBot WebSocket |
| [CM4 Xiaomi Home and Google Home](projects/cm4-mihome-google-home) | Home Assistant Container, Xiaomi Home setup and Google Home bridge |
| [Pi XiaoAi Gemini Bridge](https://github.com/frostmoon-rui/pi-xiaoai-gemini) | Companion `xiaogpt` fast-interrupt wrapper connecting XiaoAi Pro (LX06) to Gemini |
| [Pi GMN Panel](https://github.com/frostmoon-rui/pi-gmn-panel) | Standalone `aiohttp` operations dashboard, headless QQ Music QR sign-in, and Access-gated Home Assistant and authorized audio controls. Writes require `GMN_PANEL_CONTROLS=1` after loopback and Access verification |
| [GMN Bot Apps](https://github.com/frostmoon-rui/gmn_bot_apps) | Origin-pinned Web, six-target Electron desktop, and Android client shells for Pi GMN Panel |
| [Startup guard](ready.py) | Check the expected account and online status before starting GMN |
| [NapCat watchdog](napcat_watchdog.py) | Bounded recovery when NapCat's internal worker restart drops `-q` quick-login |
| [Health check](health.sh) | Check the service, OneBot TCP connection and Home Assistant HTTP endpoint |

The two Git submodules pin source versions independently. The services can share a host without sharing credentials. This setup grants no device-control permissions to the bot.

## Get the pinned sources

```sh
git clone --recurse-submodules https://github.com/frostmoon-rui/raspberry-pi-linux.git
cd raspberry-pi-linux
git submodule status
python3 -m unittest -q test_ready
```

For an existing checkout run `git submodule update --init --recursive`. Keep the checkout separate from the writable runtime. Do not place live settings or HA data in either submodule.

## Fresh host

Use Debian 13 ARM64 with Python 3.13, python3-venv, systemd, Docker, curl and iproute2. Follow the [CM4 guide](https://github.com/frostmoon-rui/cm4-mihome-google-home#readme) for Home Assistant. Copy its Compose template outside the checkout before starting it. Leave an existing installation in place.

Provide a trusted NapCat installation separately. Publish the WebSocket on host loopback only, at `127.0.0.1:3001`, using string messages. The sample expects a trusted single-user host. Complete the account login privately. Keep the QR, QQ state and WebUI off the public network. Ensure only one bot consumes the account. If needed, provision a separate loopback proxy before starting GMN.

The following example assumes a **new** bot directory and an existing network connection to package repositories. Skip these steps on a running installation.

```sh
set -eu
test ! -e /opt/homelab/gmn_bot
id gmn >/dev/null 2>&1 || sudo useradd --system --home-dir /opt/homelab/gmn_bot --shell /usr/sbin/nologin gmn
sudo install -d -m 700 -o gmn -g gmn /opt/homelab/gmn_bot
git -C projects/gmn_bot archive --output="$PWD/bot-source.tar" HEAD
sudo -u gmn tar -xf - -C /opt/homelab/gmn_bot < bot-source.tar
rm bot-source.tar
sudo python3 -m venv /opt/homelab/gmn-venv
sudo /opt/homelab/gmn-venv/bin/pip install -r projects/gmn_bot/requirements.txt
sudo install -m 600 -o gmn -g gmn projects/gmn_bot/local_settings.example.json /opt/homelab/gmn_bot/local_settings.json
sudo install -Dm 644 ready.py /usr/local/lib/gmn/ready.py
sudo install -m 644 systemd/gmn-bot.service /etc/systemd/system/gmn-bot.service
sudo install -m 600 /dev/null /etc/gmn-bot.env
```

Edit the private settings following the [bot guide](https://github.com/frostmoon-rui/gmn_bot#readme). Set the Gemini key, owner and group account. In `/etc/gmn-bot.env` set `BOT_ACCOUNT` to the bot account number, distinct from the owner. Configure `MODEL_PROXY` for your local endpoint if required. Never commit these values. Optional desktop capture, autonomous development and the food server are disabled in this template.

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now gmn-bot
sh health.sh
```

The service waits for a verified local account, including after a long network outage at boot. It replaces the waiting process with the bot once online. No timer or QQ restart is involved. An active service may still be waiting for login. Run the checker without `--launch` for a bounded check. Inspect logs locally with `sudo journalctl -u gmn-bot -n 40`. HTTP and TCP checks cannot verify a model reply. Confirm with a private message. On a 2 GB board check available memory, power and disk latency during startup.

## Update or roll back

Review changes in each upstream project first. Check out the approved commit in its submodule, run tests and commit the changed gitlink in this repository. To restore a known source pair, check out the corresponding hub commit and run `git submodule update --init --recursive`. Back up private state separately before changing a live deployment. Updating this repository does not deploy to a device.

For v0.4.0 autonomy deployments on CM4 (2 GB RAM), keep `ENABLE_AUTO_EVOLUTION=false` in `systemd/gmn-bot.service` so heavy Antigravity development runs only on Windows workers while the Pi publishes strictly audited anonymous wishes via `GMN_QUEUE_SSH`. The SQLite schema retains `PRAGMA user_version=3` with additive tables/columns, enabling lossless upgrades and clean rollback. Run `python3 check_autonomy.py /opt/homelab/gmn_bot` (read-only, zero network calls) to verify schema compatibility and WAL health.

## Optional Wi-Fi recovery

For a NetworkManager host with wlan0 and a dedicated gmn-napcat container, install 90-gmn-link under /etc/NetworkManager/dispatcher.d with mode 0755, recover.py under /usr/local/lib/gmn and the service under /etc/systemd/system. All three must be root-owned. Set GMN_USER in /etc/gmn-link.conf to the unprivileged bot service account. The local check_account.py must verify both the expected account and its online status, exiting zero only on success. Reload systemd. No timer is required.

A Wi-Fi down/up transition starts a bounded check. Only a matching network logout followed by QR fallback on a running container qualifies for one restart. An unconfirmed attempt blocks further retries until an online check clears the latch. Inspect journalctl -u gmn-link-recover if phone verification is required. This is specific to the observed NapCat log format. Keep the account probe and identifier private.

## Optional NapCat worker watchdog

When an upstream network blip marks QQ offline while `wlan0` stays connected, NetworkManager never fires `90-gmn-link`, and NapCat's internal worker restart can drop its `-q` quick-login flag and stall indefinitely on a QR prompt. Install `napcat_watchdog.py` under `/usr/local/lib/gmn/` and pair `systemd/gmn-napcat-watchdog.service` with `systemd/gmn-napcat-watchdog.timer` (5-minute interval, 1-hour restart cooldown, at most one unconfirmed retry until an online check clears the latch, and automatic lockout on risk-control or phone-verification markers). On hosts running `pi-gmn-panel`, the panel also ships the same bounded watchdog in-process (`GMN_NAPCAT_WATCHDOG=1`) alongside authenticated QR sign-in.

### Optional shared media directory check

If NapCat resets ownership of an existing bind mount at startup, install
`media_permissions.py` under a root-owned directory. Run this after NapCat starts
and before the bot starts, substituting the service account and absolute host path.

```sh
sudo /usr/bin/python3 -I /usr/local/lib/gmn/media_permissions.py gmn /opt/homelab/gmn-napcat/config/gmn-media
```

The check only adjusts the mount directory and its existing `voice` and `tmp`
subdirectories. It refuses symlinks, preserves all files and does not grant
the bot access to the parent configuration directory. NapCat must run as
root or share the bot UID to read these private directories.

## Local diagnostics

Run `check_autonomy.py --warn-wal-mb 64` with an optional runtime directory.
The read-only report includes row counts for `social_reviews` and
`social_memories_v3`, plus `wal_bytes` (zero if absent). The optional threshold
uses MiB. Exceeding it adds a warning without changing the exit status.
`telemetry_details[metric][detail]` sums positive counters over the latest seven
recorded dates, or all rows in undated stores. Missing detail columns yield an
empty object. Only known anonymous codes matching the ASCII label format are
exported. Review new diagnostic codes before extending the allowlists.
When `paid_gemini_usage.sqlite3` is present (or passed via `--paid-db`),
`billing_cycle` reports anonymous Beijing-time paid usage totals for the active
billing cycle (`billing_day` from `GEMINI_PAID_BILLING_DAY`, defaulting to `13`,
excluding suffixed keys such as `/vision`).

`health.sh` also checks an active panel, an enabled voice bridge (printing an
anonymous advisory if recent logs show `[voice]` `login_refresh_failed` or
repeated cooldowns), and—when Docker and a running `homeassistant` container are
present—whether the container `/etc/resolv.conf` nameservers match the host
without printing IP addresses. Recent QUIC timeouts produce an advisory only.

## Optional HTTP/2 tunnel transport

If the tunnel repeatedly times out on UDP, install the drop-in from this
checkout. Restarting interrupts tunnel connections. Keep a local console
available and check that the destination is unused before installing.

~~~sh
sudo install -D -m 0644 systemd/cloudflared-http2.conf /etc/systemd/system/cloudflared.service.d/70-http2.conf
sudo systemctl daemon-reload
sudo systemctl restart cloudflared.service
~~~

To roll back, remove only this drop-in and reload the service.

~~~sh
sudo rm /etc/systemd/system/cloudflared.service.d/70-http2.conf
sudo systemctl daemon-reload
sudo systemctl restart cloudflared.service
~~~
