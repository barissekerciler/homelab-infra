# Mailu

[Mailu](https://mailu.io) through its official Helm chart (`release.yaml`):
front (nginx for SMTP, a Dovecot proxy for IMAP, submission and ManageSieve,
the admin UI on HTTP), admin, Postfix, Dovecot, Rspamd and Redis. Roundcube
(`../roundcube`) is the webmail; the chart's own webmail, ClamAV, Tika,
oletools, WebDAV and Fetchmail are off. Dovecot's full-text search indexes
the text of each mail but not its attachments, which would need Tika.

## Tunnel

The public address 185.182.51.25 (`mx.bariss.dev`) is rented from a
provider and reaches the cluster through one WireGuard tunnel, which lives in
Postfix's pod: the init container `wireguard` (`release.yaml`,
`postfix.initContainers`) runs `wg-quick up` with `wg0.conf`, which the
ExternalSecret `mailu-secret` renders from the ConfigMap
`mailu-wireguard-template` (`wireguard-configmap.yaml`) and the key in
OpenBao.

- Inbound: the provider forwards port 25 into `wg0`. The pod redirects it to
  HAProxy (`smtp-proxy`, `smtp-proxy-configmap.yaml`) on port 2500, which
  passes it to front's port 25 with a PROXY header, so front, Postfix and
  Rspamd see the sender's address. `wg0` accepts nothing else.
- Outbound: Postfix sends from 185.182.51.25 (`smtp_bind_address`, over IPv4
  only), which SPF lists, and only traffic from that address goes through
  `wg0`. Postfix's NetworkPolicy admits nothing else to the internet, so no
  mail leaves from the nodes' own addresses.
- DKIM: Mailu signs with selector `dkim` (`dkim._domainkey.bariss.dev` in
  Cloudflare); the key is on the admin volume.

## DMARC reports

Rspamd records the DMARC results of incoming mail in Redis, and the CronJob
`mailu-dmarc-report` (`dmarc-report.yaml`) sends yesterday's aggregate
reports at 02:30 to the addresses the senders' DMARC records name, through
Postfix and the tunnel, signed like any other outgoing mail. Each report
also goes as a Bcc copy to the sender address, an alias to a mailbox, which
also receives the reports' bounces. Both read
`dmarc.conf` from the Secret `mailu-dmarc` (`mailu-dmarc-secret.yaml`):
Rspamd through `rspamd.overrides` (`valuesFrom` in `release.yaml`), the job
as a mounted file. The job carries Mailu's instance label, so Mailu's pods
admit it.

## Data

- Mailu's settings (domains, users, aliases) are in database `mailu` on the
  CloudNativePG cluster `postgres`, backed up with it
  ([PostgreSQL](../../postgresql/README.md)).
- Each component keeps its files on its own pinned iSCSI volume (`pv.yaml`,
  `pvc.yaml`): admin (DKIM keys), Postfix (queue), Dovecot (the Maildir),
  Rspamd and Redis (Rspamd's statistics, rate limits). The chart's single
  shared volume would need ReadWriteMany, and democratic-csi's NFS shares
  squash root, which Mailu's containers need.
- The Maildir is backed up every night ([Backup](#backup)); the other
  volumes hold nothing that is not rebuilt or relearned.

## Backup

The container `backup` in Dovecot's pod (`release.yaml`,
`dovecot.initContainers`, a sidecar on the chart's own Dovecot version) runs
`backup.sh` (`backup-configmap.yaml`): at 00:15 Berlin time it packs the
Maildir into one gzip-compressed tar, encrypts it with AES-256 (`openssl enc`,
PBKDF2, the password from `mailu-backup`) and writes
`mail/mail-<date>.tar.gz.enc` on the TrueNAS share `pool1/apps/db-dumps`
(`db-dumps.yaml`), keeping 14 days. The Cloud Sync task "Hetzner: database
dumps" uploads the share, rclone-encrypted once more, at 00:45
([Backups](../../../../docs/gitops.md#backups-and-disaster-recovery)). The
container reads the Maildir as root and writes as 999:999, the share's owner.
A failed copy is only logged (`kubectl -n mail logs deploy/mailu-dovecot -c
backup`) and tried again the next night, since a stopped container would take
Dovecot out of service; no alert watches it.

A copy now, and a restore:

```sh
kubectl -n mail exec deploy/mailu-dovecot -c backup -- sh /scripts/backup.sh once
openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -in mail-<date>.tar.gz.enc | tar -xzf - -C <dir>
```

The restored tree is Dovecot's `/mail` (one directory per address, owned by
8:12); copy it back with Dovecot stopped.

## Access

- Mail clients on the LAN and the tailnet: `mx.home.bariss.dev`, 465
  (submissions) and 993 (IMAPS) through Traefik (`private-client-routes.yaml`),
  which checks front's `mx.bariss.dev` certificate.
- Roundcube talks to front directly: IMAPS 993, submissions 465 and
  ManageSieve 4190 (`mailu-front-ext`, the Service that has 4190), or 10143,
  10025 and 14190 after a [sign-in](#sign-in) with Keycloak.
- Admin UI: `https://mail.home.bariss.dev/admin` (`../sign-in/ingress.yaml`;
  Roundcube has the rest of the host), for a mail account with the global admin
  flag ([Sign-in](#sign-in)).
- Front's certificate for `mx.bariss.dev` comes from cert-manager
  (`certificate.yaml`, DNS-01); front reloads it on renewal.
- NetworkPolicies (`networkpolicy.yaml`): Mailu's pods admit only each other,
  because Postfix relays for and trusts XCLIENT from the whole pod network,
  front reads the client address from a PROXY header on port 25, and Redis has
  no password.

## Sign-in

Mailu's web pages have a sign-in with Keycloak of their own, the oauth2-proxy in
`../sign-in`. The shared one would not do: its cookie goes to every
`*.home.bariss.dev` host, so whoever took over one of them could read the mail with
it. The cookie of this one, `__Host-mail`, stays on `mail.home.bariss.dev`.

One mailbox belongs to a Keycloak account, the owner's: `sign-in.conf`
(`mailu-agent-secret.yaml`), nginx locations in front, turns the name the sign-in
reports into its address and hands it to Mailu
([header authentication](https://mailu.io/2024.06/configuration.html#header-authentication-using-an-external-proxy)).
Mailu believes that header, so front's port 80 admits only the sign-in
(`networkpolicy.yaml`).

- `/admin` opens as that mailbox. Another mail account with the global admin flag
  signs in at `https://mail.home.bariss.dev/sso/login?noproxyauth`.
- Roundcube has a button for Keycloak below its own form. It leads to
  `/sso/webmail`, where front asks Mailu who it is, then hands
  Roundcube the address and a token instead of a password. The plugin
  `../roundcube/keycloak/keycloak.php` signs in with them; Mailu takes such a token
  only on ports 10143, 10025 and 14190. It ends with the Mailu session, a day after
  the last visit to `/sso/webmail` or `/admin`.
- Any other name in Keycloak gets Mailu's own form. Every other mailbox, and everybody
  while Keycloak is down, uses Roundcube's own form.
- Mail clients keep the mailbox's password or a token made in the admin UI: Mailu
  offers no OAuth for IMAP and SMTP.

## Agent account

The mailbox `agent` belongs to an AI agent and can write to one address only.
Postfix ties the rule to the login, not to the sender address
(`postfix.overrides` in `release.yaml`): whoever logs in as `agent` gets
`554 5.7.1 Access denied` for every other recipient, aliases and local
mailboxes included. The address comes from the Secret `mailu-agent`
(`mailu-agent-secret.yaml`), so neither the account's password nor the admin UI
changes the rule. A Sieve script of the account cannot send outside either:
Dovecot hands its mail to front's port 25 without a login, which does not relay.

## Secrets

`secret/mail/mailu-secret` in OpenBao, keys `secret-key` (Mailu's session and
cookie key) and `wireguard-private-key` (the tunnel's key);
`secret/mail/mailu-dmarc`, key `sender` (the address DMARC reports come
from); `secret/mail/mailu-backup`, key `password` (the Maildir backup's
encryption password, also kept outside the house, or the copies cannot be
read); `secret/mail/mailu-agent`, key `recipient` (the owner's mailbox: the one
address the agent account may write to, and the one Keycloak opens). The database password is generated into
`secret/postgresql/mailu-db`.

## Commands

```sh
kubectl -n mail exec deploy/mailu-admin -- flask mailu config-export --dns
kubectl -n mail exec deploy/mailu-postfix -- postqueue -p
```
