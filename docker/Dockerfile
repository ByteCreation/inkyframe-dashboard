# inkyframe-dev development container
#
# Build context: this docker/ directory only — the repo itself is bind-mounted
# at runtime (see compose.yaml), never COPYed, so image builds stay fast and
# the working tree always matches the checkout.
#
# Before the first build: ./prepare-build.sh
#   (places the herdr bootstrap binary into bin/ — gitignored — and creates the
#    host state dirs under /mnt/data/inkyframe)
FROM debian:bookworm-slim

ARG DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      git openssh-client openssh-server curl ca-certificates unzip \
      python3 python3-venv \
      ffmpeg v4l-utils \
      procps iproute2 nano less jq \
    && rm -rf /var/lib/apt/lists/*

# mpremote (frame flashing over USB serial) in a venv — bookworm pip is
# PEP 668 externally-managed. The renderer uses the apt python3 + PIL/numpy.
RUN python3 -m venv /opt/venv \
 && /opt/venv/bin/pip install --no-cache-dir mpremote pillow numpy

# Non-root dev user (uid 1000 == host user, so bind-mounted files stay
# writable). GID 20/44 mirror the host dialout/video groups so --device
# passthrough of /dev/ttyACM0 (166:20) and /dev/video0 (81:44) works.
# The sed unlocks the account: useradd leaves the password LOCKED ('!' in
# shadow) and sshd with UsePAM=no rejects publickey auth for locked accounts.
RUN groupadd -g 20 dialout 2>/dev/null || true \
 && groupadd -g 44 video 2>/dev/null || true \
 && useradd -m -s /bin/bash -u 1000 dev \
 && usermod -aG dialout,video dev \
 && sed -i 's|^dev:!|dev:*|' /etc/shadow

# Login shells (/etc/profile) reset PATH — put opencode + venv back on it
# (downlink-dev ships the equivalent /etc/profile.d entry; without it
# `bash -lc` loses opencode and herdr panes fail with "exec: opencode: not found").
# Must run as root (before USER dev): /etc/profile.d is root-owned. The $PATH
# stays literal and expands at login, not build time.
RUN printf '%s\n' 'export PATH="/opt/venv/bin:/home/dev/.opencode/bin:$PATH"' > /etc/profile.d/inkyframe.sh \
 && chmod 0644 /etc/profile.d/inkyframe.sh

# Symlinks onto the default PATH so tools resolve in EVERY shell context
# (non-interactive ssh commands get sshd's env, not ~/.bashrc). Root-owned
# dir → must run before USER dev. Targets may not exist yet at build time;
# ln -sf is fine with that (resolution happens at use).
RUN ln -sf /home/dev/.opencode/bin/opencode /usr/local/bin/opencode \
 && ln -sf /opt/venv/bin/mpremote /usr/local/bin/mpremote

ENV PATH="/opt/venv/bin:${PATH}"

USER dev
WORKDIR /home/dev

# Pre-create dirs that runtime bind-mounts will overlay. If they DON'T exist
# in the image, docker creates the mount parents ROOT-owned and the dev user
# then gets EACCES on opencode's log dirs (observed 2026-12-30).
RUN mkdir -p .local/state/opencode .local/share/opencode/log .ssh \
 && chmod 700 .ssh

# herdr — terminal workspace tool. Bootstrap binary from the host install
# (docker/prepare-build.sh); executable bit is preserved by COPY.
COPY --chown=dev:dev bin/herdr /usr/local/bin/herdr

# In-container sshd front (laptop `ssh inkyframe-dev` = dev shell HERE, not a
# sidecar; owner directive 2026-12-30). Config is key-only, port 2222.
COPY sshd_config /etc/ssh/sshd_config

# opencode — current release line (host batoubot runs 2.7.x)
RUN curl -fsSL https://opencode.ai/install | bash
ENV PATH="/home/dev/.opencode/bin:${PATH}"
# Same PATH fix for interactive shells (~/.bashrc; reached by login shells too)
RUN printf '%s\n' 'export PATH="/opt/venv/bin:/home/dev/.opencode/bin:${PATH}"' >> ~/.bashrc

# git identity (public-repo deploy key wired once the repo exists)
RUN git config --global user.name "batoubot-adam" \
 && git config --global user.email "adam@batoubot.local" \
 && git config --global init.defaultBranch main \
 && git config --global core.sshCommand 'ssh -i /run/secrets/inkyframe-keys/id_ed25519 -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new'

# OpenCode config: llama-local provider -> batoubot orchestrator on the host
COPY --chown=dev:dev opencode.jsonc /home/dev/.config/opencode/opencode.jsonc

# herdr <-> opencode integration (agent status + session restore within the
# container's own herdr). Baked at build time so it survives recreation.
RUN herdr integration install opencode

# Build-time verification: fail LOUDLY if anything the project needs is missing
# from the image. 2026-12-30: a rebuild silently produced an image without
# ffmpeg/v4l2-ctl (and a user shell hit "opencode: not found"); this gate makes
# that impossible to ship again.
RUN command -v opencode >/dev/null \
 && command -v mpremote >/dev/null \
 && command -v ffmpeg >/dev/null \
 && command -v v4l2-ctl >/dev/null \
 && python3 -c "import PIL, numpy" \
 && echo BUILD-CHECKS-OK

# Entrypoint: guarded herdr server start + dashboard supervisor (P3).
COPY --chown=root:root --chmod=755 entrypoint.sh /usr/local/bin/entrypoint.sh

WORKDIR /workspace/inkyframe
CMD ["/usr/local/bin/entrypoint.sh"]