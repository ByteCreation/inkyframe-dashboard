# inkyframe-ssh sidecar: sshd front for `herdr --remote inkyframe-dev` from the
# laptop. Shares the herdr state dir (unix socket) with the main container via
# /mnt/data/inkyframe/herdr — the downlink-ssh/gt-ssh pattern. Key-only, no PAM.
FROM alpine:3.20

RUN apk add --no-cache openssh iproute2

# uid 1000 == main-container dev user + host user (shared socket permissions).
# MUST exist before the COPY --chown=dev:dev line below (name resolution).
# The sed unlocks the account: busybox adduser -D leaves the password LOCKED
# ('!' in shadow) and sshd with UsePAM=no rejects publickey auth for locked
# accounts (debug log: "invalid user dev"); '*' = "no password" is accepted.
RUN adduser -D -u 1000 dev \
 && mkdir -p /home/dev/.ssh /home/dev/.config/herdr /etc/ssh/host-keys /run/sshd \
 && chown -R dev:dev /home/dev \
 && chmod 700 /home/dev/.ssh \
 && sed -i 's|^dev:!|dev:*|' /etc/shadow

# herdr client binary (bootstrap: ../prepare-build.sh -> bin/herdr, gitignored)
COPY --chown=dev:dev bin/herdr /usr/local/bin/herdr

COPY sshd_config /etc/ssh/sshd_config
COPY --chown=root:root --chmod=755 sshd-entrypoint.sh /usr/local/bin/sshd-entrypoint.sh

# No USER directive on purpose: sshd master runs as root, user sessions drop
# to dev. `docker exec inkyframe-ssh ...` defaults to root (admin checks).
ENTRYPOINT ["/usr/local/bin/sshd-entrypoint.sh"]