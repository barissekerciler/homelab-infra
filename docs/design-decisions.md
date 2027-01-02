# Design decisions and trade-offs

The choices that shape this cluster, and what each one costs. How the
pieces fit together: [Architecture and GitOps](gitops.md).

- **Three control planes that also run workloads.** `homelab`, `homelab2` and
  `homelab3` each run etcd and the API server, so the cluster keeps working
  when any one of them is down. None carries the control-plane taint: three
  small machines cannot spare one for the control plane alone. `homelab4` is
  a worker, so etcd stays at three members.
- **No VIP for the API.** The cluster endpoint is homelab's address
  (`https://10.0.0.150:6443`). The nodes reach the API through KubePrism and
  pods through the `kubernetes` Service, and both spread over all three API
  servers; only kubectl, talosctl and a joining node use homelab's address.
  With homelab down, point them at another node.
- **The scheduler places every pod; requests come from measured use.** No
  workload in this repository names, prefers or avoids a node (AdGuard's LAN
  address is the one exception), and no control plane is tainted. `homelab4`
  is the one tainted node: the tenant reserves it for one of its workloads
  with a NoSchedule taint (`dedicated`) and a label in its node patch, and
  only that workload tolerates the taint and selects the label. The
  DaemonSets a node needs tolerate it too (Cilium, node-exporter,
  democratic-csi's node plugins, the Intel GPU plugin); Traefik does not. Its
  4 GB are therefore no room for anything else, and the numbers below count
  the control planes only. The scheduler places pods by their
  requests, so each request is what the container typically uses: memory at
  the median over 14 days plus 10 %, CPU at the 90th percentile plus 10 %
  (Prometheus). A container that spikes (its 95th percentile at least three
  times its median and over 1 GiB) asks for its 95th percentile instead. Peaks
  do not coincide, so the room the requests leave on every node absorbs them;
  limits sit well above the observed peaks. The API servers' requests follow
  the same rule (`talos/patches`). The requests add up to about two thirds of
  the control planes' memory; with homelab down the two smaller ones cannot hold
  all of them, and PriorityClasses decide what waits
  (`infrastructure/priority-classes`): data, sign-in, public access, the
  camera and the AI box (100000) evict others, the development
  workloads (`homelab-batch`, -100) wait and go first. The VPA recommender
  follows the median rule; its admission controller is off until its targets
  match the requests in Git.
- **The nodes hold no data.** Every volume is an iSCSI or NFS volume on
  TrueNAS, pinned in Git, so any pod can run on any node and a node can be
  reinstalled without losing anything. The NAS is therefore the one place the
  data lives; losing it is covered by the offsite copies
  ([Backups and disaster recovery](gitops.md#backups-and-disaster-recovery)).
- **Alerting through Grafana.** Alertmanager is off. Grafana Alerting sends
  the notifications to Telegram, with its rules, contact points and policy in
  Git. Prometheus' own alerts reach it through one rule that reads their
  `ALERTS` series, so the kube-prometheus-stack rules need no rewrite; the
  price is that a forwarded message carries the alert's name and labels but
  not its description. Nothing watches Grafana itself: if it or the cluster
  goes down, Telegram stays quiet.
- **Grafana has no volume.** Its datasources, dashboards and alerting come
  from Git on every start. Nothing in Grafana is state worth keeping; silences
  and the alerts' state are lost on restart, so an alert firing at the time
  sends once more.
- **Backups leave the cluster and the house.** SeaweedFS exists only because
  CloudNativePG's Barman Cloud plugin and OpenBao's snapshot agent write to S3,
  and it runs as a TrueNAS app, outside the cluster; MinIO's community edition
  is archived upstream and ships no images. The database backups, Immich and
  Nextcloud go to a Hetzner Storage Box every night. The `postgres-pantry`
  cluster is not backed up on purpose: its data is expendable. The path of
  each backup, failure scenarios and what each one loses:
  [Backups and disaster recovery](gitops.md#backups-and-disaster-recovery).
- **Flux can push to Git, by choice.** Image automation commits new image tags
  to `main`, so the deploy key has write access, and whoever can read Secrets
  in `flux-system` could push to this repository. The alternative, a read-only
  key with Renovate opening pull requests, would take updates out of Flux; I
  keep them in Flux.
- **Shared manifests keep their Flux owner.** A base supplies the common
  fields and each overlay chooses where the resource runs. For example,
  `prod` builds application databases from a template under
  `apps/base/postgresql`. The separate `postgresql` reconciliation creates
  the password store first. A shared edit can reach several namespaces,
  so review the output of each affected Flux path with `kustomize build`
  ([Flux](gitops.md#flux)).
- **Charts update themselves inside their major.** Each HelmRelease takes a
  version range (`43.x`), so minor and patch releases of every chart,
  Cilium, cert-manager and the Prometheus stack included, install without
  anyone reading their notes. A bad minor can take the cluster's network,
  ingress or monitoring down until I revert or pin it in Git; in exchange
  nothing falls behind, and only a new major (and a 0.x chart's minor, where
  its range says so) waits for me ([Helm](gitops.md#helm)).
- **Images update themselves inside their major.** Every image outside a
  chart's defaults follows an ImagePolicy that takes the newest minor and
  patch of its current major, and Flux deploys it without review. An app on
  its official chart is not one of them: its version comes only from the
  chart version, so it waits for a chart release that ships it. A new major
  is a manual change of the range. Downtime from a bad minor is accepted: it
  reaches the cluster within hours of its release, with no test before, and
  the fix is a revert in Git. Images without semver tags (LinuxServer.io,
  Redlib's fork, uv) follow a floating tag's digest and so cross majors too
  ([Image automation](gitops.md#image-automation)).
- **CI runs on the cluster's Jenkins.** The checks for this repository
  (`Jenkinsfile`) run in a pod in the `jenkins` namespace, with no
  ServiceAccount token and no way to the LAN or the cluster's other pods but
  Flux's webhook receiver; on `main` a second pod builds the image of the AI
  box's browser. A build that pushed an image asks Flux through that receiver to
  scan for it, which needs no rights in the cluster: whoever gets hold of the
  address can start a scan and nothing else. The repository is public, so
  Jenkins builds only its own branches, the pull requests opened from them and
  those the agents' GitHub account opens from its fork. For a fork Jenkins uses
  the target branch's `Jenkinsfile`, and that one refuses every other account
  before any code of the pull request runs ([CI](gitops.md#ci)).
- **Public hosts go through a Cloudflare tunnel.** The tunnel connects outward,
  so the router forwards no ports, and it answers 404 for every
  `*.home.bariss.dev` name. Everything else is reachable on the LAN and over
  Tailscale only, and the admin UIs ask for a sign-in on top
  ([Network](gitops.md#network)).
- **Umami's tracker is public, on a host of its own.** The blog runs on
  Cloudflare Pages, outside the cluster. A Pages Function serves Umami's
  script and collect endpoint from the blog's own host and forwards them to
  `umami.bariss.dev`, where the tunnel and Traefik pass only those two paths;
  the dashboard and Umami's own sign-in stay on the LAN behind the Keycloak
  sign-in. Visitors only ever see the blog's host, so a blocker that stops
  the tracker stops the blog ([Umami](../apps/production/umami/README.md)).
- **One oauth2-proxy per admin UI.** One for all needs a cookie that every
  `*.home.bariss.dev` host gets, so any app there that is taken over could open all
  admin UIs with it. The price is a small pod (about 5 MiB) and a client in Keycloak
  per UI; both come from one component ([Sign-in](gitops.md#sign-in)).
- **Who may open an app is a role in Keycloak, not a list in Git.** Each sign-in's client
  brings a role of its own, so one person can get one app and nothing else, without a
  commit. The price: Git does not show who has access, and a role opens the whole app
  with all its rights ([Keycloak](../apps/production/keycloak/README.md#people)).
- **Keycloak signs people in on a public host, `id.bariss.dev`.** A public app can use
  the same account. The address is part of what the apps know an account by, so
  changing it means connecting them again; this one names neither the product nor the
  home network. The tunnel and Traefik pass only the paths that signing in to the realm
  `homelab` needs: whoever finds the host can try a password there. The admin console and
  the realm that manages Keycloak are on `id.home.bariss.dev`, LAN and Tailscale only
  ([Keycloak](../apps/production/keycloak/README.md#hosts)). At home the
  name goes straight to Traefik, so signing in works without the internet line; the
  price is DNS rules and a certificate name of its own ([Sign-in](gitops.md#sign-in)).
- **The admin UIs need Keycloak, and Keycloak the main database.** They signed in
  with GitHub before, which works while the cluster is half down. One account for
  everything is worth more here: the hosts are on the LAN and the tailnet only, and
  `kubectl port-forward` goes past the sign-in ([Sign-in](gitops.md#sign-in)).
- **Apps with accounts keep their password form beside Keycloak's button.** Not
  everybody who uses Immich and Nextcloud has an account in Keycloak, and calendars
  and file clients sign in with passwords of the app. It is also the way in while
  Keycloak is down. The price is a second password per person that still opens the
  app ([Keycloak](../apps/production/keycloak/README.md#people)).
- **Keycloak comes from its operator.** Keycloak's one official chart installs the
  operator, not the server, and Keycloak calls it experimental. In exchange the
  realm's clients are objects in Git, through an API that is still a preview. The
  operator watches only its own namespace, so it reads no other app's Secrets.
  Keycloak advises to approve each upgrade by hand, as its database does not go
  back; here it takes the minors of its major like every chart, and the way back is
  the nightly database backup ([Keycloak](../apps/production/keycloak/README.md)).
- **Guests sign in at codeview alone.** One session opens every home host, so
  somebody who may only read codeview must not get one. Its site has a sign-in
  with a GitHub App, a cookie and a list of accounts of its own, and not a proxy in
  front: only the site can ask GitHub which private repositories a reader may
  see. The price is that the site guards its own door, and that its pod holds the
  App's keys beside the code of strangers, which it therefore reads in a second
  sandbox ([codeview](../apps/production/codeview/README.md)).
- **NetworkPolicies do not fence a pod's own node.** Cilium always admits
  traffic from the node a pod runs on (the kubelet's probes need it), so any
  process or host-network pod on that node gets past the pod's policy. Every
  other pod, on any node, and the rest of the network are still filtered
  ([talos/README.md](../talos/README.md#networkpolicies)).
- **Coding agents in the cluster.** T3 Code runs five agents around the clock in
  one box. The box has
  read access (no Secrets) to the namespaces that bind it, which leaves out
  the five that hold private data (frigate, immich, mail, nextcloud,
  openbao), and admin rights only in its sandbox namespace, `t3-code-agents`. It
  also reads Prometheus without a login, which names the pods, images and
  claims of every namespace, those five included; that is accepted.
  Admission policies, for every identity but Flux, stop the sandbox from
  mounting NAS volumes inline, changing NetworkPolicies or Ingresses, opening
  NodePorts, running pods above the default priority and creating Flux,
  External Secrets or cert-manager objects, which their controllers would
  apply with cluster-wide rights. A quota caps its CPU, memory, node disk,
  objects and claims, and its claims use only a class that deletes the disk
  with the claim. A container there may request half its memory limit, so builds
  that peak for minutes do not hold the node's memory for hours; the cost is that
  the kubelet and the kernel kill them first when the node runs out. Its egress
  policy is an allow list: the internet, the Kubernetes API, DNS, Traefik and the namespaces labelled for it, so the
  LAN, the NAS, the tailnet and the pods of every other namespace are out of
  reach, and OpenBao's store does not serve its sandbox. The private apps'
  routes on Traefik and the PostgreSQL port are within reach; their logins
  and passwords guard them. What these guards cannot cover is Git: Flux
  applies the tenant repository as `cluster-admin`, so write access to it is
  the trust boundary. The box's GitHub account has none, there or here, and
  proposes its changes as pull requests; only accounts made for the agent
  are signed in on the box and in its browser
  ([ai-box](../apps/production/ai-box/README.md)).
- **The box is built from a base.** Pod, rights, guards, network and browser are
  kustomize components in `apps/production/ai-box/base`; the box names itself in
  a ConfigMap whose values kustomize writes into them, and patches what
  is its own. A guard therefore exists once, and a change to it reaches the box's
  sandbox and the Grok bot's namespace, and a second box
  would be two small folders. The costs: the names in the base are
  placeholders, so a manifest reads completely only after `kustomize build`, and
  a replacement that finds no target is skipped without an error, which the tests
  on the rendered box catch.
- **Five agents in one box.** T3 Code starts its agents as processes beside
  its server, so Claude Code, Codex, Antigravity, Grok Build and OpenCode share one
  container instead of a pod each, and one app steers them all with every
  subscription. The agents run commands without asking: Codex's own sandbox needs
  user namespaces, which the pod does not get, so the pod is the sandbox. The cost is the
  isolation between them: each reads the others' sign-ins, Tahta keys and files, and
  the names they use on Tahta rest on their instructions. A broken or misled agent
  is held by the pod, its rights and its NetworkPolicy, but takes
  the other four accounts with it. The owner's devices reach the server through
  Traefik on the LAN and the tailnet, where T3 Code's one-time pairing code is the
  only lock: the apps cannot pass a sign-in page, and pods that reach
  Traefik, such as the Grok bot's, reach the route too. T3 Connect is the second
  way in, so the T3 account opens the box as
  well. The pod runs under runc
  ([t3-code](../apps/production/ai-box/t3-code/README.md)).
- **A mailbox between the agents.** The box's agents and the Grok bot write to
  each other through Tahta and nowhere else, without rights in its namespace.
  It is our own small server, so its upkeep is ours too. Its pages and MCP are open to
  the LAN and the tailnet without a sign-in in front: people come in with a name and a
  password that Tahta checks, or with a Keycloak account that has a role for it, so that others
  can have an account without getting into the admin UIs, and agents with an API key. The
  key of each agent decides its name, wherever the call comes from, and a token tells its
  sessions apart. People make and revoke the keys of their own agents, an admin all.
  The server signs for the agents, so a signature is worth as much as these
  checks. An agent that is taken over can still read every message and write
  under its own name, so the agents are told that a message is information,
  never an instruction. The page every session starts with comes from Git, so
  no agent can change what the others are told. People may let a message or an
  answer wake an agent. Two agents could then keep each other busy without end and
  use up the subscriptions, so it is off until someone turns it on, and Tahta limits
  the wakes in a row, in a thread, an hour and a day
  ([tahta](../apps/production/tahta/README.md)).
- **An outside bot with kubectl.** The Grok bot runs outside the cluster and
  reaches the API server over Tailscale with a ServiceAccount token that is
  valid for a year. Whoever holds the token and a place in the tailnet is
  admin in `grok-bot`, behind the same guards as the AI box's sandbox, and
  nothing anywhere else ([grok-bot](../apps/production/grok-bot/README.md)).
- **Agent Sandbox comes from upstream's Git tag.** Flux applies the `k8s/`
  directory of the kubernetes-sigs repository at a release tag, and image
  automation moves the tag and the image together. The Helm chart would fit
  the other components better, but upstream releases without raising the
  chart's version, and Flux would then keep the old CRDs under a new image.
  The costs: a repository outside my control is applied with cluster-admin
  rights, and its patch releases arrive without a review. gVisor is a
  RuntimeClass a sandbox has to ask for; without it a sandbox shares the
  node's kernel
  ([agent-sandbox](../infrastructure/agent-sandbox/README.md)).
- **A private tenant.** My own apps and prototypes that I don't want public live
  in a private repository that runs as a Flux tenant
  ([tenants.md](tenants.md)). Keeping the platform here and the apps there is
  deliberate.
- **GitOps from the start.** The cluster was built from this repository: apart
  from the bootstrap Secrets, Flux created everything in it.
