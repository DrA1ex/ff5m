# Telegram Bot Setup

The [Moonraker Telegram Bot](https://github.com/nlef/moonraker-telegram-bot) provides remote printer control, print notifications, camera access, and timelapse videos.

Due to the limited hardware resources of the AD5M, the bot should run on an external server rather than on the printer. It can connect directly over the local network or through a reverse SSH tunnel.

If you only need timelapse videos, use Forge-X's [built-in timelapse feature](CAMERA.md#timelapse) instead.

## Bot Registration

1. Open [BotFather](https://t.me/BotFather) in Telegram and run `/newbot`.
2. Choose a name and a username ending in `bot` (e.g. `ff5m_super_bot`).
3. Save the generated bot token. Keep it private.

<a id="host-configuration"></a>

## Server setup

### Automatic Setup

The installation script supports Ubuntu and Debian. It installs Docker, creates a dedicated user, and guides you through the bot configuration.

> [!IMPORTANT]
> The script upgrades system packages and may replace existing Docker packages. Review the [installation script](/telegram/telegram.sh) before running it on a server with existing workloads.

Run the following commands on the server:

```bash
sudo su
apt update && apt install wget -y
bash <(wget --cache=off -q -O - https://raw.githubusercontent.com/DrA1ex/ff5m/refs/heads/main/telegram/telegram.sh)
```

Follow the on-screen instructions. Once finished, configure the connection to your printer as described below.

### Manual setup

Run the setup commands on the server with the necessary permissions (use a root shell if required).

1. <a id="1-install-requirements"></a> Install Docker and Docker Compose using the [official documentation](https://docs.docker.com/engine/install/ubuntu/#install-using-the-repository).

2. <a id="2-create-directory-for-bot"></a><a id="3-create-required-additional-directories"></a> Create the bot directory:

   ```bash
   mkdir -p /opt/telegram-moonraker-bot
   cd /opt/telegram-moonraker-bot

   mkdir -p config log timelapse_finished timelapse
   chmod 777 config log timelapse_finished timelapse
   ```

3. <a id="4-download-docker-composeyml"></a><a id="5-download-telegramconf"></a> Download the configuration files:

   ```bash
   wget --cache=off -q -O docker-compose.yml https://raw.githubusercontent.com/DrA1ex/ff5m/refs/heads/main/telegram/docker-compose.yml

   wget --cache=off -q -O config/telegram.conf https://raw.githubusercontent.com/DrA1ex/ff5m/refs/heads/main/telegram/telegram.conf
   ```

4. Review `docker-compose.yml`, set your timezone, and configure `telegram.conf` with your bot token and printer connection settings as described below.

5. <a id="6-set-up-container-and-run"></a> Start the bot:

   ```bash
   docker compose up -d
   ```

6. Open the bot in Telegram. It will report an unauthorized access attempt containing your chat ID. Enter this ID in `telegram.conf` and restart the bot:

   ```bash
   docker compose restart
   ```

<a id="ssh-tunnel-setup"></a>

## Connecting the server to the printer

<a id="local-network-setup"></a>

### Local network

If the printer and server are on the same local network, no SSH tunnel is required.

Set the printer's IP address in [telegram.conf](/telegram/telegram.conf):

```ini
[bot]
server: PRINTER_IP:7125

[camera]
host: http://PRINTER_IP:8080/?action=stream
host_snapshot: http://PRINTER_IP:8080/?action=snapshot
```

Replace `PRINTER_IP` with the actual printer address and restart the bot.

Use this configuration only on a trusted network. Do not expose Moonraker or the camera directly to the Internet.

<a id="remote-host-setup"></a>

### Remote server through SSH tunnel

Forge-X can establish a reverse SSH tunnel from the printer to a remote server, forwarding Moonraker and camera connections.

#### Server configuration

Forge-X automatically generates an SSH key pair. The printer's public key is available in Fluidd or Mainsail:

**Configuration → mod_data → ssh.pub.txt**

<a id="7-create-a-new-user"></a>

If you used the automatic installer, the `ff5m` user already exists. Otherwise, create it on the server:

```bash
sudo useradd -m -s /bin/bash -G docker ff5m
```

<a id="8-switch-to-the-new-user"></a>
<a id="9-configure-ssh-access"></a>

Switch to this user and configure SSH access:

```bash
sudo -iu ff5m
mkdir -p ~/.ssh
chmod 700 ~/.ssh
cat >> ~/.ssh/authorized_keys
```

Paste the contents of `ssh.pub.txt`, press `Ctrl+D`, and set the file permissions:

```bash
chmod 600 ~/.ssh/authorized_keys
```

#### Printer configuration

Open **Configuration → mod_data → ssh.conf** in Fluidd or Mainsail.

```bash
# Remote SSH server
SSH_SERVER=your_server_host

# SSH server port
SSH_PORT=22

# Server username
SSH_USER=ff5m

# Camera port on the remote server
VIDEO_PORT=8080

# Moonraker port on the remote server
MOON_PORT=7125

# Optional command to run when the tunnel is established
REMOTE_RUN=""
```

<a id="printer-configuration-1"></a>
<a id="enable-the-ssh-tunnel-remote-server-only"></a>

Enable the SSH tunnel from the Klipper console:

```gcode
SET_MOD PARAM="zssh" VALUE=1
```

Forge-X automatically maintains the connection and restarts the tunnel if it disconnects.

#### Bot configuration

Configure the bot to use the forwarded ports in `telegram.conf`:

```ini
[bot]
server: 127.0.0.1:7125

[camera]
host: http://127.0.0.1:8080/?action=stream
host_snapshot: http://127.0.0.1:8080/?action=snapshot
```

If you changed `MOON_PORT` or `VIDEO_PORT`, use the corresponding values here.

Keep the forwarded ports accessible only from the remote server itself.

#### Automatic bot restart (optional)

You can restart the bot automatically whenever the SSH tunnel is established by setting `REMOTE_RUN` in `ssh.conf`:

```bash
REMOTE_RUN="docker restart <container_id>"
```

Use `docker ps` on the server to find the container ID or name.

<a id="telegram-bot-confuguration"></a>

## Telegram bot configuration

See the [Moonraker Telegram Bot documentation](https://github.com/nlef/moonraker-telegram-bot) for notification settings, custom commands, camera options, timelapse recording, and other features.
