# 13 — Production deployment (Hetzner CPX41 / Ashburn)

> **Status as of 2026-05-03 EOD.** Server provisioned, OS bootstrapped,
> repo cloned via deploy key, GitHub auth verified. **Stopped at: send
> the `.env` file from Mac → server, then `docker compose build` +
> launch.** See §3 for the exact resume checklist.

This doc is the canonical deploy reference: the hosting choice + the
exact sequence of commands run to provision the box + what's left to
finish + how to operate it once it's live + what scripts should exist
so the next deploy isn't this manual.

---

## §1 Hosting choice — Hetzner CPX41 in Ashburn

### 1.1 The decision

| Field | Value |
|---|---|
| Provider | Hetzner Cloud (https://console.hetzner.cloud) |
| Region | Ashburn, VA (`us-east`, datacenter `ash`) |
| Image | Ubuntu 24.04 LTS |
| Type | Shared Resources / Regular Performance / **CPX41** (AMD) |
| Specs | 8 vCPU AMD EPYC, 16 GB RAM, 240 GB NVMe SSD, 4 TB egress |
| Cost | $46.49/mo + $0.60/mo IPv4 = **$47.09/mo** (US Ashburn pricing) |
| Server name | `bloom-bot-1` |

### 1.2 Why this provider + tier (vs the alternatives we evaluated)

The single most important axis for this workload is **dedicated vs
shared CPU consistency**. STT (whisper.cpp) and MT (NLLB int8 via
ctranslate2) are pure CPU inference; steal-time spikes on a noisy
shared host turn predictable 1.5 s STT calls into 5 s+ outliers,
which cascades into the optimistic-mode semaphore queue and produces
user-visible delay. Region (US-east, for a US-leaning audience) and
billing flexibility (hourly vs prepay) were the next two filters.

|  | Hetzner CPX41 | Hetzner CCX33 (ded) | Netcup RS 2000 G11 | Hostinger KVM 8 | Vultr High Freq 8/16 |
|---|---|---|---|---|---|
| vCPU | 8 shared AMD | 8 **dedicated** AMD | 8 ded AMD | 8 **shared** Xeon | 8 ded Xeon 3.8+ GHz |
| RAM | 16 GB | 32 GB | 32 GB | 32 GB | 16 GB |
| Disk | 240 GB NVMe | 240 GB NVMe | 256 GB NVMe | 400 GB NVMe | 256 GB NVMe |
| Egress | 4 TB | 30 TB | 80 TB | 32 TB | 5 TB |
| US DC | ✅ Ashburn / Hillsboro | ✅ same | ❌ DE/AT only | ✅ multi | ✅ 32 global |
| Price | **$47/mo** | $79/mo | $28/mo + €15 setup | $23/mo (24-mo lock) / ~$60 m2m | $96/mo |
| Billing | Hourly, no commit | Hourly | Monthly + setup fee | 24/48-mo prepay trap | Hourly |

**Ruled out:**
- **Hostinger KVM 8** — shared CPU is the dealbreaker for inference;
  the headline price requires 24-48 month prepay; renewal at retail is
  ~3× the intro price.
- **Vultr High Frequency** — dedicated cores at premium tier, but
  ~2× Hetzner cost for similar compute. Their value is global edge
  + premium SLA, neither of which we need for one bot in one region.
- **Netcup RS 2000** — competitive on raw price/perf, but **EU-only
  DCs**. Adding ~100 ms of latency between Discord (US) and the bot
  hurts a perceived-latency-sensitive workload. Also: monthly
  commitment + setup fee + clunkier API.
- **Hetzner CCX33** ($79/mo) — would have been the *more correct*
  choice for predictable inference latency, but the +$32/mo delta
  wasn't worth it for v1. **In-place resize CPX41 → CCX33 is a
  5-minute operation** (Hetzner shuts the VM, swaps the underlying
  size, restarts), so we can upgrade reactively if production reveals
  steal-time issues.
- **Hetzner CPX31** ($25/mo, 4 vCPU 8 GB) — would have forced us to
  undo every tier-1 prod config bump (`MT_INTRA_THREADS`, `MT_INTER_THREADS`,
  `WHISPER_THREADS`, `ACTIX_WORKERS`, `OPTIMISTIC_MT_CONCURRENCY`).
  Effectively running the dev profile in the cloud. Skip.

### 1.3 Future resize paths

If production reveals problems, all of these are in-place rescales (5 min
downtime, no data loss — Hetzner shuts down, swaps the underlying VM
size, restarts):

| Symptom | Upgrade |
|---|---|
| Steal-time / inference latency variance | **CCX33** (8 ded vCPU, 32 GB, $79/mo) |
| OOM during model load or burst | **CCX33** (RAM 16 → 32) |
| Many parallel guilds | **CPX51** (16 vCPU, 32 GB, ~$83/mo) |

---

## §2 What was done — the actual sequence (2026-05-02 / 2026-05-03)

Anyone could reproduce the deploy from this section + a fresh Hetzner
account.

### 2.1 Hetzner web console

In https://console.hetzner.cloud after signup + ID verification:

1. Created project (default project; rename to taste — `wikisub-captions` or similar).
2. **Security → SSH Keys → Add SSH Key.** Pasted contents of local Mac
   `~/.ssh/id_ed25519.pub`. Named `bruno-mac`.
3. **Servers → Add Server.** Settings:
   - Location: **Ashburn, VA**
   - Image: **Ubuntu 24.04**
   - Type: tab "Shared Resources" → **CPX41** (8 vCPU AMD, 16 GB)
   - Networking: **Public IPv4** + **Public IPv6** (both ticked, no private network)
   - SSH keys: ☑ `bruno-mac`
   - Volumes: none
   - Firewalls: skipped (UFW on the box)
   - Backups: skipped (free on-demand snapshots are sufficient)
   - Placement groups, Labels, Cloud config: all skipped
   - Name: `bloom-bot-1`
4. Clicked **Create & Buy now**. Server provisioned in ~30 seconds.
   Public IPv4 visible on the server detail page.

### 2.2 First SSH + system bootstrap (run as root)

```bash
ssh root@<server-ip>          # accept host fingerprint with `yes`

apt update && apt upgrade -y

timedatectl set-timezone UTC

apt install -y htop ncdu git tmux ufw

# Docker engine + Compose v2 plugin (single script, official)
curl -fsSL https://get.docker.com | sh
docker --version          # 29.4.2 at deploy time
docker compose version    # v5.1.3 at deploy time

# 4 GB swap. CPX41 has 16 GB RAM but the NLLB-200 ctranslate2
# conversion step during `docker build` briefly spikes ~6 GB. Cheap
# insurance now; expensive when it OOM-kills mid-build.
fallocate -l 4G /swapfile
chmod 600 /swapfile
mkswap /swapfile
swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab

# Firewall: only inbound SSH. Everything our stack needs is outbound
# (Discord WS/REST). Healthz port 9091 stays internal to docker's
# bridge network; we don't expose it on the public IP.
ufw default deny incoming
ufw default allow outgoing
ufw allow 22/tcp
ufw --force enable
```

After this: `docker --version` works, `ufw status` shows only `22/tcp ALLOW`,
`free -h` shows ~15 Gi RAM + 4 Gi swap.

### 2.3 GitHub deploy key + clone

We pushed the repo to a fresh private GitHub repo
(`brunogarciagonzalez/bloom-bot`) and gave the server a per-repo
read-only deploy key. Alternatives were `rsync` (no GitHub) or
`git bundle + scp`; we picked deploy-key for the
`git pull` redeploy ergonomics.

**On Mac:**

```bash
cd /Users/bruno/Projects/discord-live-translator
git remote add origin git@github.com:brunogarciagonzalez/bloom-bot.git
git push -u origin vc-captions-mvp
# Then merged vc-captions-mvp into main on GitHub web UI so both
# branches converge at 9d3022c. main is the default branch on GitHub.
```

**On server:**

```bash
# Generate per-repo deploy key (read-only — server doesn't push)
ssh-keygen -t ed25519 -f /root/.ssh/github-bloom-bot -N "" -C "captions-prod-ash-deploy"
cat /root/.ssh/github-bloom-bot.pub

# Pasted public key into GitHub at:
#   https://github.com/brunogarciagonzalez/bloom-bot/settings/keys
# Title: captions-prod-ash. "Allow write access" was NOT checked.

# SSH config so git auth uses the deploy key for github.com
nano /root/.ssh/config
# (paste the 5 lines below)
chmod 600 /root/.ssh/config
```

The five-line `~/.ssh/config`:

```
Host github.com
    HostName github.com
    User git
    IdentityFile /root/.ssh/github-bloom-bot
    IdentitiesOnly yes
```

```bash
# Verify auth works (accept host fingerprint when prompted)
ssh -T git@github.com
# Expect: "Hi brunogarciagonzalez/bloom-bot! You've successfully authenticated..."

# Clone
mkdir -p /opt
cd /opt
git clone git@github.com:brunogarciagonzalez/bloom-bot.git
cd bloom-bot

git log --oneline -1
# 9d3022c stt + prod compose: tier-1 config bumps for CPX41 production
```

---

## §3 What's left — resume checklist

Pick up here next session. Every step is in §3.x of this doc.

- [ ] **3.1** scp `voice-recv/.env` from Mac → `/opt/bloom-bot/voice-recv/.env`
- [ ] **3.2** `docker compose -f docker-compose.prod.yml build` (15-30 min)
- [ ] **3.3** `docker compose -f docker-compose.prod.yml up -d` + verify logs
- [ ] **3.4** `/captions on target:<lang>` in a Discord guild + verify captions appear

### 3.1 Send the `.env` file (Mac → server)

`voice-recv/.env` is gitignored (BOT_TOKEN). Send directly:

```bash
# From Mac, fresh terminal (not the SSH session):
scp /Users/bruno/Projects/discord-live-translator/voice-recv/.env \
    root@<server-ip>:/opt/bloom-bot/voice-recv/.env
```

Then on the server:

```bash
chmod 600 /opt/bloom-bot/voice-recv/.env
ls -la /opt/bloom-bot/voice-recv/.env
# Should show ~600 bytes, mode 600
```

The file should contain at minimum: `BOT_TOKEN=...`. Anything else
(`GUILD_ID`, `CAPTION_UX_MODE`, `PACKET_GAP_MS`, etc.) will override
defaults — but **`ENV=production` is forced by `docker-compose.prod.yml`
itself**, not by the `.env` file, so the tier-1 bumps activate
automatically regardless of what's in `.env`.

### 3.2 Build the production stack

```bash
cd /opt/bloom-bot
docker compose -f docker-compose.prod.yml build
```

**This takes 15-30 minutes the first time.** Breakdown:
- `mt` image (~10-15 min): clones HuggingFace repo, downloads
  NLLB-200-distilled-1.3B (~3 GB), runs the ctranslate2 int8 conversion
  (CPU-bound, briefly spikes ~6 GB RAM — the swap helps).
- `stt` image (~5-10 min): Rust release build (`cargo build --release`
  with whisper-rs is slow), downloads whisper-large-v3-turbo (~3 GB).
- `bot` image (~3-5 min): pip install discord.py + voice-recv + DAVE
  patch deps. Faster.

Subsequent rebuilds are much faster — only changed layers rebuild,
typically just the `bot` image (~30 s) for code-only changes.

### 3.3 Launch + verify

```bash
docker compose -f docker-compose.prod.yml up -d
docker compose -f docker-compose.prod.yml ps     # all 4 services should be Up
docker compose -f docker-compose.prod.yml logs -f bot
```

**What to look for in `bot` logs:**
1. `dave_patch applied` (within first second)
2. `starting captions bot | stt=... mt=... redis=...`
3. `gateway ready user=<bot-name> guilds=N`

**`stt` logs should show:**
- `pre-warming whisper model + initial state...`
- `whisper warm in N.Ns`
- `Starting server at http://0.0.0.0:8000 (workers=4, whisper_threads=8)`

**`mt` logs should show:**
- FastAPI/uvicorn startup banner
- Healthcheck endpoint hits returning 200

### 3.4 Verify in Discord

1. In a guild where the bot is installed and you're in a VC:
   `/captions on target:spanish` (or `arabic`, `sorani`, `kurmanji`)
2. Bot joins the VC, posts an activation marker in the captions channel.
3. Talk in the VC — captions should appear within 2-4 seconds (sync mode)
   or ~1.5 s for the placeholder + edit-on-MT-complete (optimistic mode).

If anything misbehaves:
```bash
docker compose -f docker-compose.prod.yml logs --tail=200 bot
docker compose -f docker-compose.prod.yml logs --tail=200 stt
docker compose -f docker-compose.prod.yml logs --tail=200 mt
```

---

## §4 Operations

### 4.1 SSH access

```bash
ssh root@<server-ip>
```

The IP is on the server detail page in https://console.hetzner.cloud
(don't commit it to the repo). Auth is by SSH key only — password
auth is not configured. Your local `~/.ssh/id_ed25519` is the
authorized key on the box (added at server-create time).

### 4.2 Redeploy after a code change

**Mac:**
```bash
# (commit your changes first)
git push origin main
```

**Server:**
```bash
cd /opt/bloom-bot
git pull origin main

# For code-only changes (most common — touches `bot` only):
docker compose -f docker-compose.prod.yml build bot
docker compose -f docker-compose.prod.yml up -d bot

# For changes that touch stt/, mt/, or compose itself:
docker compose -f docker-compose.prod.yml build
docker compose -f docker-compose.prod.yml up -d
```

`up -d` recreates only changed services; unchanged ones keep running.

### 4.3 Snapshots before risky changes

Hetzner snapshots are free + on-demand. Take one before:
- OS major upgrades
- Trying a model swap
- Resizing the VM

Console → Server → **Snapshots** → "Create snapshot". Restore: shut
down server, restore from snapshot, restart. ~5 min.

### 4.4 Resizing the server

Console → Server → **Rescale**. Pick new tier. Hetzner shuts down,
resizes, restarts. ~5 min downtime.

CPX → CCX (e.g., CPX41 → CCX33) is a same-family upgrade — same
architecture, different cost/cores/RAM. Going to a larger CPX or
to CCX is fine; downsize is fine if smaller's RAM/disk fits.

### 4.5 Monitoring (TODO)

Not set up yet. Options when we want it:

- **Hetzner Cloud Monitoring** — built-in, free, basic CPU / RAM /
  disk graphs. No alerting. One-click enable in console. Lowest effort.
- **Uptime Kuma** — self-host on the same box (~50 MB), pings the
  healthz endpoint, alerts via Discord webhook / email. Cleanest if
  we want alerting.
- **healthchecks.io** — external pinger. Requires either exposing
  port 9091 publicly with a token, or a small cron on the box that
  hits localhost:9091/healthz and pings out.

### 4.6 Log rotation (TODO)

Docker keeps container logs in `/var/lib/docker/containers/<id>/<id>-json.log`.
With our config they grow unbounded — fine on the 240 GB disk for now,
but we should add log rotation eventually. Add to each service in
`docker-compose.prod.yml`:

```yaml
logging:
  driver: "json-file"
  options:
    max-size: "100m"
    max-file: "5"
```

Not blocking for v1.

---

## §5 Future automation (the scripts that don't exist yet)

This deploy was almost entirely manual. The next deploy (or rebuild)
should not be. Outline of what should land in `scripts/` over time:

### 5.1 `scripts/bootstrap-server.sh`

Single script for §2.2. Run as root on a fresh Ubuntu 24.04 Hetzner
box. Idempotent.

```bash
#!/usr/bin/env bash
# Usage: curl -fsSL https://raw.githubusercontent.com/brunogarciagonzalez/bloom-bot/main/scripts/bootstrap-server.sh | bash
set -euo pipefail

apt update && apt upgrade -y
timedatectl set-timezone UTC
apt install -y htop ncdu git tmux ufw curl ca-certificates

curl -fsSL https://get.docker.com | sh

# Swap (idempotent — skip if already present)
if [[ ! -f /swapfile ]]; then
    fallocate -l 4G /swapfile
    chmod 600 /swapfile
    mkswap /swapfile
    swapon /swapfile
    grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

# Firewall (idempotent — UFW won't double-add rules)
ufw default deny incoming
ufw default allow outgoing
ufw allow 22/tcp
ufw --force enable

echo "✓ bootstrap done. Next: run scripts/setup-deploy-key.sh, paste the printed key into GitHub, then clone."
```

### 5.2 `scripts/setup-deploy-key.sh`

Generates the GitHub deploy key + writes `~/.ssh/config` + prints
the public key for the operator to paste into GitHub's Deploy Keys
page. Idempotent (re-running doesn't regenerate the key).

### 5.3 `scripts/deploy.sh`

One-shot remote deploy from operator's Mac:

```bash
#!/usr/bin/env bash
# Usage: scripts/deploy.sh root@<server-ip>
HOST="${1:?usage: deploy.sh root@host}"
ssh "$HOST" 'cd /opt/bloom-bot && \
    git pull origin main && \
    docker compose -f docker-compose.prod.yml build && \
    docker compose -f docker-compose.prod.yml up -d && \
    docker compose -f docker-compose.prod.yml ps'
```

### 5.4 `scripts/send-env.sh`

Wraps the §3.1 scp + chmod step.

```bash
#!/usr/bin/env bash
# Usage: scripts/send-env.sh root@<server-ip>
HOST="${1:?usage: send-env.sh root@host}"
scp voice-recv/.env "$HOST:/opt/bloom-bot/voice-recv/.env"
ssh "$HOST" 'chmod 600 /opt/bloom-bot/voice-recv/.env'
```

### 5.5 Eventually: Terraform + cloud-init

Hetzner has a full REST API + a Terraform provider. End-state:
- `terraform apply` provisions the server with cloud-init that runs
  `bootstrap-server.sh` automatically on first boot.
- Operator runs `setup-deploy-key.sh` once + pastes one key into GitHub.
- `deploy.sh` does the rest.

For v1 we don't need this. Note for later.

---

## §6 Snapshot of where we stopped (2026-05-03 EOD)

- Server `bloom-bot-1` provisioned in Ashburn (CPX41, $47/mo).
- System bootstrapped: Docker 29.4.2 + Compose v5.1.3, UFW (22/tcp only),
  4 GB swap, UTC timezone.
- Repo cloned at `/opt/bloom-bot`, branch `main`, commit `9d3022c`.
- GitHub deploy key (`/root/.ssh/github-bloom-bot`) generated +
  registered on GitHub + verified working.
- **Resume point:** §3.1 (scp the `.env` file), then §3.2 (build),
  §3.3 (launch), §3.4 (verify in Discord).
