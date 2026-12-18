# Mailu

[Mailu](https://mailu.io) through its official Helm chart (`release.yaml`):
front (nginx for SMTP, a Dovecot proxy for IMAP, submission and ManageSieve,
the admin UI on HTTP), admin, Postfix, Dovecot, Rspamd and Redis. Roundcube
(`../roundcube`) is the webmail; the chart's own webmail, ClamAV, Tika,
oletools, WebDAV and Fetchmail are off.

Mailu runs beside Stalwart (`../stalwart`), which still holds the tunnel, the
client routes and the mailbox until the cutover.

## Data

- Mailu's settings (domains, users, aliases) are in database `mailu` on the
  CloudNativePG cluster `postgres`, backed up with it
  ([PostgreSQL](../../postgresql/README.md)).
- Each component keeps its files on its own pinned iSCSI volume (`pv.yaml`,
  `pvc.yaml`): admin (DKIM keys), Postfix (queue), Dovecot (the Maildir),
  Rspamd and Redis (Rspamd's statistics, rate limits). The chart's single
  shared volume would need ReadWriteMany, and democratic-csi's NFS shares
  squash root, which Mailu's containers need.
- **The Maildir is not backed up.** No TrueNAS snapshot or Cloud Sync task
  covers the democratic-csi volumes ([Backups](../../../../docs/gitops.md#backups-and-disaster-recovery)).

## Access

- Admin UI: `https://mailu.home.bariss.dev`, behind the GitHub sign-in and
  then Mailu's own login (a mail account with the global admin flag).
- Front's certificate for `mx.bariss.dev` comes from cert-manager
  (`certificate.yaml`, DNS-01); front reloads it on renewal.
- NetworkPolicies (`networkpolicy.yaml`): Mailu's pods admit only each other,
  because Postfix relays for and trusts XCLIENT from the whole pod network,
  front reads the client address from a PROXY header on port 25, and Redis has
  no password. Front also admits Traefik (80, 465, 993) and Roundcube (465,
  993, 4190). Postfix reaches only DNS and Mailu's pods, so it sends no mail
  until the tunnel is in its pod.

## Secrets

`secret/mail/mailu-secret` in OpenBao, keys `secret-key` (Mailu's session and
cookie key) and `wireguard-private-key` (the tunnel's key). The database
password is generated into `secret/postgresql/mailu-db`.

## Commands

```sh
kubectl -n mail exec deploy/mailu-admin -- flask mailu config-export --dns
kubectl -n mail exec deploy/mailu-postfix -- postqueue -p
```
