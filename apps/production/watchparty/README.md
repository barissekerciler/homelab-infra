# WatchParty

Watching videos together in sync:
[WatchParty](https://github.com/howardchung/watchparty) on
`https://watch.home.bariss.dev`, open to everyone on the LAN and the tailnet
without a sign-in, so guests on the tailnet join directly; like every
`*.home` host it never reaches the internet. The NetworkPolicy admits only
Traefik and lets the pod reach the internet and cluster DNS, nothing on the
LAN or in the cluster. A room plays a video URL, YouTube, a magnet link or
an HLS stream on every viewer's side, or carries one viewer's screen or file
to the others.

## Image

Upstream publishes no image and no Helm chart. The Jenkins job `watchparty`
(`Jenkinsfile`, defined in `apps/production/jenkins/jcasc.yaml`) polls
upstream master at night and, when it moved, builds it into
`ghcr.io/barissekerciler/watchparty:master-<commit time>-<commit>`, a private
package. The `Dockerfile` here is upstream's with `npm install` in place of
`npm ci`, as upstream's CI builds its releases: upstream's `npm ci` fails
because its `package-lock.json` misses packages. Image automation deploys
the newest build ([CI](../../../docs/gitops.md#ci)); the pod pulls it with
`ghcr-pull` (OpenBao `secret/shared/ghcr-pull`).

The build copies `.env.example` to `.env`, as upstream's README says. That
file leaves `VITE_FIREBASE_CONFIG` empty, so the UI has no Firebase sign-in
and talks to nothing of watchparty.me.

## What is off

Every optional part of upstream's setup is left out:

- **No accounts** (Firebase): anyone who reaches the host joins any room
  whose link they have, and what needs a WatchParty account is missing
  (locking a room, room owners, permanent rooms).
- **No PostgreSQL**: rooms live in the pod's memory, so a restart or a new
  build empties them. New builds arrive at night.
- **No Redis**: uploading a subtitle file fails ("subtitle storage is not
  available").
- **No TURN server** (`CUSTOM_TURN_URL` empty, upstream's default is
  watchparty.me's own): screen and file sharing go browser to browser over
  WebRTC with only STUN, so a viewer whose network blocks a direct connection
  sees nothing of them.
- **No YouTube API key**: the search box finds nothing; a pasted YouTube link
  plays.
- **No virtual browser**: it needs VMs at a cloud provider.
