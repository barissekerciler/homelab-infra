# codeview

Shows what went to a GitHub repository as a change of its design: one page for
the last 20 pushes, or for one pull request. Our own program
([repository](https://github.com/barissekerciler/codeview)), at
https://codeview.bariss.dev, from everywhere, after a GitHub sign-in.

- Addresses: the box on the first page takes a public repository or the link of
  a pull request, and leads to `/gh/<owner>/<repository>` or
  `/gh/<owner>/<repository>/pull/<number>`. An address stays the same; its page
  is made anew when GitHub has a newer commit.
- Making a page: a process of its own clones the repository from GitHub without
  a working tree and without signing in, reads the code and writes one HTML
  file. It runs nothing of the repository, and limits on its time, memory and
  disk end it, not the site. Two are made at a time.
- Sign-in: an oauth2-proxy of its own (`release.yaml`) stands in front of the
  site, and nothing else reaches it. Its cookie is for this host alone and
  signed with a secret of its own, so guests can be let in here and get no
  further. Who may read stands in OpenBao, not in Git; a change counts within 10
  minutes, for somebody who is signed in after a day at most:

  ```sh
  bao kv put secret/codeview/oauth2-proxy-users github-users=<name>,<name>
  ```

  It signs in with the home sign-in's GitHub App, which needs
  `https://codeview.bariss.dev/oauth2/callback` as a callback URL. The host is a
  proxied CNAME to the tunnel in Cloudflare's DNS
  ([Network](../../../docs/gitops.md#network)).
- The code of strangers: the pod runs under
  [gVisor](../../../infrastructure/agent-sandbox/README.md#isolation), with a
  read-only root filesystem and without a ServiceAccount token.
  `networkpolicy.yaml` lets in the sign-in only, and lets out DNS and port 443 of the
  internet, nothing on the LAN or in the cluster. A finished page is sandboxed in
  the browser, away from the site.
- Data: none to keep. A clone is deleted when its page is done, and the pages
  are in an `emptyDir`: after a restart they are made again when someone asks.
- GitHub answers 60 questions an hour without a sign-in. Only the title and the
  text of a pull request need one; without an answer the page has the commits'
  words alone.
- Image: Jenkins checks every branch and builds `main` of the repository
  (`ghcr.io/barissekerciler/codeview:main-<commit time>-<commit>`, a private
  package, [CI](../../../docs/gitops.md#ci)), image automation deploys the
  newest. The pod pulls it with `ghcr-pull` (OpenBao `secret/shared/ghcr-pull`).
