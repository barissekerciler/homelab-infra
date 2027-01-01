# Keycloak

One account for the homelab's apps, at https://id.bariss.dev. Apps sign people in
through it with OpenID Connect ([Sign-in](../../../docs/gitops.md#sign-in)).

- `infrastructure/keycloak-operator`: Keycloak's own Helm chart. It installs the
  operator, which watches only this namespace, and makes the Namespace.
- `keycloak.yaml`: the server, one pod. Its data is in the database `keycloak` of the
  main PostgreSQL cluster and is backed up with it; the pod keeps nothing.
- `realm.yaml`: the realm `homelab`, with the role `admin` and the first user, `baris`.
  Imported once. Later changes to the realm are made in Keycloak. The role everybody has
  is called `default-roles-home` in the running realm, and `default-roles-homelab` in a
  new one.
- `ingress.yaml`, `public-route.yaml`, `admin-host.yaml`: [the two hosts](#hosts).
- `<app>-client.yaml`: one client per app that speaks OpenID Connect itself; those of the
  admin pages are in `../sign-in`. The operator makes them. Change them in Git only: it
  does not see a change made in Keycloak's pages, and writes over it later.

The server runs the operator's version, so a chart release upgrades both. The
database cannot go back to an older version: undoing an upgrade means restoring it
([PostgreSQL](../postgresql/README.md)).

## First sign-in

```sh
kubectl -n keycloak get secret keycloak-first-password -o jsonpath='{.data.password}' | base64 -d
```

Sign in as `baris` with it at https://id.bariss.dev/realms/homelab/account.
Keycloak asks for a new password (12 characters or more), the email address and the
name. The first password is worth nothing after that.

This account opens the admin pages too, but manages nothing in Keycloak. A second factor
is an authenticator app, on the same site under Account security, Signing in.

## Hosts

| Host | From | What |
| --- | --- | --- |
| `id.bariss.dev` | Everywhere | `/realms/homelab/` and `/resources/`: the sign-in, the tokens and everybody's own account page. Everything else answers 404 |
| `id.home.bariss.dev` | LAN and Tailscale | Everything: the admin console and the realm `master`, which manages Keycloak |

From the internet `id.bariss.dev` comes through the Cloudflare tunnel; on the LAN and over
Tailscale AdGuard sends it straight to Traefik, with the same pages.

The realm `master` has the admin host as its Frontend URL, or the admin console stays
blank. That setting is in the database: the Job in `admin-host.yaml` writes it. After
restoring an older database run it again: delete it, and Flux makes it anew.

Strangers can try passwords, and after 30 wrong ones Keycloak locks that account for a
while (`bruteForceProtected`), also for its owner.

## People

Keycloak itself is managed with an account in the realm `master`, at
https://id.home.bariss.dev (LAN and Tailscale only): choose the realm `homelab`, then
Users, Add user. A new account opens none of the pages behind a sign-in (`../sign-in`
and the tenant's).

To let somebody open one of them: Users, the person, Role mapping, Assign role, Client
roles, then `access` of `<app>-sign-in`. Taking it back is the same page; a session that is
open goes on for up to 24 hours. The role opens the whole app: Frigate, Goldilocks,
Jenkins and the screen of the AI box's browser give everybody who gets in all rights
there, and Jenkins builds what the cluster runs. OpenBao and Umami still ask for their own
sign-in. Tahta has two roles, of the client `tahta`: `user`, and `admin`, who lets people in
and out and deletes projects. The realm's role `admin` opens all of these pages, Grafana and
Tahta, there as an admin; do not give it to guests.

The roles come from Git with the clients. Removing one there takes it from everybody who
had it.

The apps keep their own sign-in beside the button for Keycloak, for people without an
account here and for the times Keycloak is down. Which account of the app the button
opens:

| App | Account |
| --- | --- |
| Grafana | Made at the first sign-in, only with the role `admin` |
| Vikunja | The linked one: sign in with the password once, then Settings, Linked accounts. Without that the button makes a new, empty account |
| Immich | The linked one: sign in with the password once, then Account Settings, OAuth. Without that the button opens nothing |
| Nextcloud | The one whose user ID is the name in Keycloak; there is nothing to link. It makes no accounts |
| OpenBao | Only `baris` ([OpenBao](../openbao/README.md#sign-in-with-keycloak)) |
| Tahta | The one whose login on the page People is the name in Keycloak, or a new one at the first sign-in; only with a role of the client `tahta` or the realm's `admin`. The owner's is `baris` ([Tahta](../tahta/README.md)) |

So a name in Keycloak is worth as much as the password of the Nextcloud and the Tahta
account with that name. Only somebody who manages the realm can choose or change one.

## Connect an app

For an app that speaks OpenID Connect itself. One without a sign-in gets an oauth2-proxy
in front instead ([Sign-in](../../../docs/gitops.md#sign-in)).

1. Generate its secret: a PushSecret in
   `../postgresql/databases/keycloak/generated-secrets.yaml`.
2. Here, an ExternalSecret with the label
   `operator.keycloak.org/kind: KeycloakOIDCClient`, and a `KeycloakOIDCClient` with
   the app's redirect address, like the two files for `oauth2-proxy`.
3. In the app's namespace, an ExternalSecret for the same OpenBao key. The issuer is
   `https://id.bariss.dev/realms/homelab`, the client ID the object's name.

```sh
kubectl -n keycloak get keycloaks,keycloakrealmimports,keycloakoidcclients
kubectl -n keycloak get keycloakoidcclient <app> -o jsonpath='{.status.conditions}'
```

## Secrets

All are generated (`../postgresql/databases/keycloak`); nobody types one in.

| OpenBao key | What |
| --- | --- |
| `secret/postgresql/keycloak-db` | The database role's password |
| `secret/postgresql/keycloak-admin` | The operator's account in the realm `master`. Read only when the database is empty: a new value locks the operator out |
| `secret/postgresql/keycloak-first-password` | `baris`'s password until the first sign-in |
| `secret/postgresql/keycloak-oauth2-proxy` | The shared sign-in's client secret |
| `secret/postgresql/keycloak-<app>-sign-in` | The client secret of an admin page's sign-in; its cookie's key is made from it |
| `secret/postgresql/keycloak-<app>` | The client secret of Grafana, Vikunja, Immich, Nextcloud, Jenkins, OpenBao and Tahta |

## Lost access

The account in the realm `master` sets a new password for anybody in `homelab`.

With an empty database the operator makes that account, `temp-admin`, with the password
in the Secret `keycloak-initial-admin`. It is meant for the first sign-in: make one of
your own in `master` with the role `admin`, then delete it. When no account in `master`
works any more, Keycloak's
[recovery command](https://www.keycloak.org/server/bootstrap-admin-recovery) makes a
new one.
