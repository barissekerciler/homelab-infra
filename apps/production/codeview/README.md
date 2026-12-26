# codeview

Shows what went to a git repository as a change of its design: one page for
up to 20 pushes, the newest, or for one pull request. Our own program
([repository](https://github.com/barissekerciler/codeview)), at
https://codeview.bariss.dev, from everywhere, after a GitHub sign-in.

- Addresses: the box on the first page takes a repository or the link of a pull
  request on GitHub, GitLab, Bitbucket, Azure DevOps or Codeberg, and leads to
  its page, such as `/gh/<owner>/<repository>/pull/<number>`. An address stays
  the same. A page that is there opens at once; when the host has a newer commit,
  the page says so, and a link leads to the new one when it is made.
- Making a page: a process of its own clones the repository without a working
  tree. Another one reads the code and writes one HTML file, in a sandbox inside
  of the pod (bubblewrap) without a network, a token or any other page. Nothing of
  the repository is run, and limits on time, memory and disk end these processes,
  not the site. Two pages are made at a time.
- Sign-in: the site's own, with the GitHub App `codeview-bariss-dev`. It shares
  nothing with the home sign-in, so guests can be let in here and get no further.
  The App, its secret and who may read stand in OpenBao, not in Git; a change
  restarts the site within 10 minutes and counts from then on:

  ```sh
  bao kv put secret/codeview/github-app client-id=<id> client-secret=<secret> \
    webhook-secret=<long random word> private-key=@<file>.pem readers=<name>,<name>
  bao kv patch secret/codeview/github-app readers=<name>,<name>
  ```

  Without a list, or with an empty one, the site does not start. The App's
  callback URL is `https://codeview.bariss.dev/connect/github/callback`. The host
  is a proxied CNAME to the tunnel in Cloudflare's DNS
  ([Network](../../../docs/gitops.md#network)).
- Private repositories: a reader chooses on GitHub which ones the App may read,
  and sees here what GitHub shows them. The token of a reader lies encrypted in
  their own cookie, never in the cluster; another client secret signs everybody
  out.
- Pull requests: the App leaves a short summary under those in the repositories
  that somebody chose, with a link to their page, if the owner is on the list of
  readers. For that it may read contents and write in pull requests, nothing
  else, and GitHub tells `https://codeview.bariss.dev/hooks/github` of each one,
  signed with the webhook's secret. A summary that waits is lost in a restart; the
  next push brings it, or *Redeliver* in the settings of the App.
- The code of strangers: the pod runs under
  [gVisor](../../../infrastructure/agent-sandbox/README.md#isolation), with a
  read-only root filesystem and without a ServiceAccount token.
  `networkpolicy.yaml` lets in Traefik only, and lets out DNS and port 443 of the
  internet, nothing on the LAN or in the cluster. A finished page is sandboxed in
  the browser, away from the site.
- Data: none to keep. A clone is deleted when its page is done, and the pages,
  those of private repositories among them, are in an `emptyDir`. They outlive a
  restart of the container; in a new pod the examples of the first page are made
  at the start, the others when someone asks.
- GitHub and Bitbucket answer 60 questions an hour without a sign-in. On GitHub
  only the title and the text of a pull request need one; without an answer the
  page has the commits' words alone.
- Image: Jenkins checks every branch and builds `main` of the repository
  (`ghcr.io/barissekerciler/codeview:main-<commit time>-<commit>`, a private
  package, [CI](../../../docs/gitops.md#ci)), image automation deploys the
  newest. The pod pulls it with `ghcr-pull` (OpenBao `secret/shared/ghcr-pull`).
