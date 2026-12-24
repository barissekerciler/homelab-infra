# Talos

homelab (10.0.0.150), homelab2 (10.0.0.151) and homelab3 (10.0.0.152) are
control planes that also run workloads; homelab4 (10.0.0.153) is a worker the
tenant reserves for one of its workloads ([homelab4](#homelab4)). They run
Talos Linux 1.14 with Kubernetes 1.36, at the patch releases in
`infrastructure/tuppr/upgrades/` ([Upgrades](#upgrades)). The nodes have no
SSH and no package manager: `talosctl` configures them, and Flux builds
everything else from Git (`docs/gitops.md`).

| File | Content |
| --- | --- |
| `schematic.yaml` | Image Factory extensions: i915, intel-ucode, iscsi-tools, util-linux-tools, tailscale, gvisor |
| `patches/common.yaml` | Every node: inotify, user namespaces (Talos default 0; Jenkins and gVisor need them), iSCSI disk timeout (udev), kubelet (1.5 GiB reserved for etcd and the Talos services; homelab4's node patch lowers it), nameservers, pod/service CIDRs, workload isolation off |
| `patches/controlplane.yaml` | The three control planes: no control-plane taint, certSANs, privileged Pod Security default, no Talos CNI and no kube-proxy: Cilium replaces both (see [NetworkPolicies](#networkpolicies)) |
| node patches | Hostname, install disk, static address by MAC, the node's address and name in the certSANs, and homelab's Tailscale address there too; homelab4's also holds its label, its taint and its kubelet reservation. They are kept in the private tenant repository (`talos/nodes/`), not here |
| `patches/tailscale.yaml` | Tailscale extension settings (no auth key, see below) |

The `talosctl gen secrets` bundle (cluster CA, etcd, Kubernetes and OS keys, tokens)
is not in Git: it is the attachment `talos-secrets.yaml` of the Bitwarden item
"Talos secrets bundle". `talosctl` regenerates the client config and the kubeconfig
from it, so it is the one thing a rebuild needs besides this directory.

Talos 1.14 splits the machine config into typed documents (`HostnameConfig`,
`ResolverConfig`, `KubeletConfig`, `KubeNodeConfig`, ...). A v1alpha1 field and
the document that replaces it may not both be set; the patches use the
documents wherever `talosctl validate` asks for them.

Workload isolation (`SecurityProfileConfig`) is off: it moves the kubelet and
pods into their own PID and mount namespace, and democratic-csi runs
`iscsiadm` by entering PID 1's namespaces.

Schematic ID `95c107080f9c0747e949eea7ec05dac69f04bf1f1a38b090586568765dc683e7`;
`<version>` is the Talos version in `infrastructure/tuppr/upgrades/talos.yaml`:

- ISO: `https://factory.talos.dev/image/<ID>/<version>/metal-amd64.iso`
- Kernel, initramfs and kernel arguments: `kernel-amd64`, `initramfs-amd64.xz`
  and `cmdline-metal-amd64` under `https://factory.talos.dev/image/<ID>/<version>/`
- Installer: `factory.talos.dev/metal-installer/<ID>:<version>`

## Machine configs

Machine configs hold the secrets, so they are generated into a temporary
directory and never committed. Save the bundle from Bitwarden as
`$T/secrets.yaml` first (`$T` is any scratch directory outside the
repository), then run from the repository root (Git Bash):

```sh
ID=95c107080f9c0747e949eea7ec05dac69f04bf1f1a38b090586568765dc683e7
# The versions the cluster runs: tuppr's targets.
TALOS=$(sed -n 's/.*version: \(v[0-9.]*\) #.*/\1/p' infrastructure/tuppr/upgrades/talos.yaml)
K8S=$(sed -n 's/.*version: v\([0-9.]*\) #.*/\1/p' infrastructure/tuppr/upgrades/kubernetes.yaml)
talosctl gen config homelab https://10.0.0.150:6443 \
  --with-secrets $T/secrets.yaml \
  --kubernetes-version $K8S \
  --install-image factory.talos.dev/metal-installer/$ID:$TALOS \
  --with-docs=false --with-examples=false \
  --config-patch @talos/patches/common.yaml \
  --config-patch @talos/patches/tailscale.yaml \
  --config-patch-control-plane @talos/patches/controlplane.yaml \
  --output $T/out
NODES=<private checkout>/talos/nodes
talosctl machineconfig patch $T/out/controlplane.yaml --patch @$NODES/homelab.yaml -o $T/out/homelab.yaml
talosctl machineconfig patch $T/out/controlplane.yaml --patch @$NODES/homelab2.yaml -o $T/out/homelab2.yaml
talosctl machineconfig patch $T/out/controlplane.yaml --patch @$NODES/homelab3.yaml -o $T/out/homelab3.yaml
talosctl machineconfig patch $T/out/worker.yaml --patch @$NODES/homelab4.yaml -o $T/out/homelab4.yaml
for n in homelab homelab2 homelab3 homelab4; do talosctl validate --mode metal --config $T/out/$n.yaml; done
```

`gen config` writes `controlplane.yaml` and `worker.yaml`. The control-plane
patch goes only into the first, and homelab4's file comes from the second.

`$T/out/talosconfig` is the client config: copy it to `~/.talos/config`, then
`talosctl config endpoint 10.0.0.150` and `talosctl config node 10.0.0.150`.
`talosctl kubeconfig` writes the kubeconfig. Both work over Tailscale too
(`-e <homelab's Tailscale address>` and the same address in the kubeconfig's
`server`): the node patch puts it in the certificates.

To change a running node, edit the patch and apply the regenerated file:
`talosctl apply-config -n 10.0.0.150 --file $T/out/homelab.yaml` (most
changes apply without a reboot; the command says when one is needed).
Changes to the cluster manifests Talos renders (CoreDNS) reach the cluster
only with `talosctl -n 10.0.0.150 upgrade-k8s --to <current version>`; check
them first with `--dry-run`.

## NetworkPolicies

[Cilium](https://docs.cilium.io/en/v1.20/) (`infrastructure/cilium`) is the
CNI. It routes pod traffic between the nodes over VXLAN inside WireGuard
(UDP 51871; OpenBao and several apps speak plain HTTP in the cluster),
replaces kube-proxy (Services, hostPorts and NodePorts in eBPF) and enforces the standard
`networking.k8s.io` NetworkPolicies; this repository uses no Cilium policy
kinds. Talos deploys no CNI and no kube-proxy (`patches/controlplane.yaml`),
and the agents reach the API through KubePrism (`localhost:7445`), Talos's
API load balancer on every node.

What the policies in this repository depend on:

- Cilium gives every set of pod labels (namespace included) an identity and
  carries it through the tunnel, so pod and namespace selectors work across
  nodes. Pods no policy selects are not filtered.
- Services, hostPorts and NodePorts are translated at the pod's interface
  (`socketLB.hostNamespaceOnly`, which gVisor pods need), before any policy
  sees the packet, so a rule sees the pod behind a Service. The
  egress policies of the AI boxes and their sandboxes
  (`apps/production/ai-box`) rely on that: their ipBlock
  excludes every private range, the pod and Service ranges included, and
  they allow pods by namespace label.
- An ipBlock matches addresses outside the cluster and, with
  `policyCIDRMatchMode: [nodes]`, the nodes' own addresses: the API server and
  host-network pods such as AdGuard. Pods match only pod and namespace
  selectors. A `0.0.0.0/0` block does not select the pod's own node, so the
  boxes' egress rules list every node address, with
  the ports of the API server (6443), AdGuard (53) and Traefik (443).
- hostPorts and NodePorts answer on the addresses of Cilium's `devices`: the
  LAN NIC (`en+`) and `tailscale0`, so Traefik answers on the nodes' LAN and
  Tailscale addresses. A hostPort's backend is on the same node, so the client
  address reaches the pod (Frigate's 8554 rule for the Pi, Traefik's client
  addresses).
- Everything from the pod's own node passes: kubelet probes and any process or
  host-network pod on that node, root or not. Host-network traffic from
  another node arrives as that node's address; it matches an ipBlock that covers
  it, never a pod or namespace selector.
- It does not fail open. The eBPF programs stay in the kernel while an agent
  restarts and keep enforcing; a node without a running agent starts no new
  pods. `kubectl -n kube-system get ds cilium` must show 4/4 ready.

Check it with `./scripts/check-network-policies.sh`. It checks that the agents
run, then, from a throwaway pod in claude-agents on each node in turn
(`./scripts/check-network-policies.sh codex-agents`, `antigravity-agents` or
`t3-code-agents` runs it from that box's sandbox, `grok-bot` from the Grok bot's
namespace, where PostgreSQL is blocked; it
names the node, so homelab4's taint does not keep it off), it must
reach DNS, the internet, the Kubernetes API, Traefik, AdGuard and PostgreSQL
(`postgres-rw`), and time out on everything no rule allows: Jenkins (a
namespace without the client label), Talos apid and the kubelet on a node,
the Raspberry Pi (a LAN host; its address comes from `PI_IP` or `.env`, and
without it the script says so once and skips that check), OpenBao, Immich, Nextcloud, Mailu, Frigate, the NAS
(SeaweedFS's S3 included), the camera DNAT and the browsers' MCP ports
(every line `ok`). Hubble runs inside each agent (no
relay, no UI) and shows the flows and verdicts of its own node; pick the agent
on the pod's node:

```sh
kubectl -n kube-system get pods -l k8s-app=cilium -o wide
kubectl -n kube-system exec <cilium pod> -c cilium-agent -- hubble observe --namespace claude-agents --verdict DROPPED
kubectl -n kube-system exec <cilium pod> -c cilium-agent -- cilium-dbg status --verbose
```

Flux upgrades Cilium like any HelmRelease: the chart range `1.x` in
`infrastructure/cilium/release.yaml` takes each new 1.x minor and patch
within an hour of its release, so minors arrive one at a time. The
[upgrade guide](https://docs.cilium.io/en/stable/operations/upgrade/) lists
what each minor changes; if a minor's compatibility table drops the cluster's
Kubernetes minor, pin the range to the last working minor (`~1.20`) until
Kubernetes moves.

## Reinstalling a node

Run it from a PC on the LAN (10.0.0.0/24): in maintenance mode the node has
no Tailscale.

1. Boot the node into maintenance mode from a USB stick with the ISO. Talos
   then runs in RAM and touches no disk. With the kernel argument
   `ip=10.0.0.150::10.0.0.1:255.255.255.0:homelab:<interface>:off:10.0.0.87:1.1.1.1`
   (homelab2: `10.0.0.151`, `homelab2`; homelab3: `10.0.0.152`, `homelab3`;
   homelab4: `10.0.0.153`, `homelab4`;
   `<interface>` is `enx` plus the NIC's MAC from the node patch) it comes up
   on its own address; otherwise it takes one from DHCP.
2. Check it: `talosctl -n <ip> -e <ip> get disks --insecure` and `get links
   --insecure`. homelab installs to `sda` (intecko 256 GB SATA), homelab2 to
   `nvme0n1` (Samsung MZVLW256HEHP), homelab3 to `nvme0n1` (KIOXIA
   KBG40ZNV256G), homelab4 to its 32 GB SATA SSD (DEM24-32GM41BC1D, which its
   patch selects by model), and the link must have the MAC in the node's patch.
3. `talosctl apply-config --insecure -n <ip> -e <ip> --file $T/out/homelab.yaml`.
   This is the only step that erases anything: Talos wipes the install disk,
   installs, and reboots on its static address. A worker then joins by
   itself: `kubectl get nodes` lists homelab4 within two minutes.
4. A new cluster only: `talosctl -n 10.0.0.150 bootstrap` once on homelab.
5. Check `talosctl -n <node> get extensions` (six extensions) and
   `talosctl -n <node> services` (`ext-tailscale` and `ext-iscsid` Running).
6. A new cluster only: bootstrap Flux as in `docs/gitops.md`.

homelab3 is a ThinkCentre M710q: after an install its firmware may keep old
boot entries ahead of "Talos Linux UKI" and boot the USB stick again. Put
Talos first under Startup in the BIOS (F1).

A change `apply-config` refuses, such as the machine type, needs the node's
config wiped first. `talosctl -n <node> reset --system-labels-to-wipe STATE
--reboot` drains the node, takes a control plane out of etcd and reboots it
into maintenance mode on a DHCP address (find it by the MAC); step 3 then
applies the new config without reinstalling. EPHEMERAL stays, and with it the
Tailscale state. `kubectl uncordon <node>` once it is back.

## homelab4

A Fujitsu Futro S940 (Pentium Silver J5005, 4 GB, fanless) and the only
worker: it runs no etcd and no API server, so the control plane stays at three
members. The tenant reserves it for one of its workloads. Its node patch sets
a label and the NoSchedule taint `dedicated`, so the scheduler places only
pods that tolerate the taint there. Of the DaemonSets only those a node needs
tolerate it: Cilium, node-exporter, democratic-csi's node plugins and the
Intel GPU plugin. Traefik does not, so homelab4 answers no ingress traffic.

The same patch reserves 768Mi for the system instead of the 1536Mi in
`patches/common.yaml`: without etcd the Talos services use about 640 MiB.

`talosctl -n 10.0.0.153 ...` reaches it through the control plane endpoint
that `talosctl config endpoint 10.0.0.150` sets.

## Tailscale

The extension keeps its state in `/var/lib/tailscale` on the node's disk and
logs in only when that state is missing (`TS_AUTH_ONCE`). The stored state
(`tailscaled.state` and `profile-data/`) keeps the nodes' Tailscale names and
addresses, so no auth key exists. AdGuard runs on homelab and binds to its LAN
and Tailscale addresses; AdGuard's rewrite rules use the nodes'
addresses (the Tailscale ones come from OpenBao; homelab3 and homelab4 have none yet), and homelab's node patch adds its Tailscale
address to the certSANs.

After a reinstall the state is gone: `talosctl -n <node> logs ext-tailscale`
prints a login URL. It is valid for one minute: the extension then restarts with
a new key and prints a new URL, so open the newest one at once. Then in the admin
console delete the old machine, give the new one the old address and turn off
its key expiry.

## Rebuilding the cluster

Every PV lives on TrueNAS and is pinned in Git, so a rebuilt cluster binds the
same volumes.

## Upgrades

tuppr (`infrastructure/tuppr`) does them. `upgrades/talos.yaml` (TalosUpgrade)
and `upgrades/kubernetes.yaml` (KubernetesUpgrade) hold the target versions;
Flux image automation (`flux-system-tuppr`) moves them to the newest patch of
the current minor (Talos `~1.14` from `ghcr.io/siderolabs/talos`, Kubernetes
`~1.36` from `ghcr.io/siderolabs/kubelet`) and pushes to main. tuppr then
upgrades in its window (04:30-06:30 Europe/Berlin), one node at a time from
another node, only while every node (homelab4 too) is Ready and both `postgres` instances are
ready (the primary's PDB blocks a drain until it can switch over). It keeps
each node's Image Factory schematic, so the extensions come along. The kernel
comes with Talos.

A new schematic (an extension added or removed) is an upgrade by hand to the
new ID, node by node, as below. Then set the same image as the node's
install image, or tuppr refuses the next upgrade because the two differ:
`talosctl -n <node> patch mc --mode no-reboot --patch '{"apiVersion":"v1alpha1","kind":"UnattendedInstallConfig","installer":{"image":"factory.talos.dev/metal-installer/<ID>:<version>"}}'`
(no reboot).

A failed upgrade leaves its node cordoned, on the old version; homelab2 and
homelab3 cannot hold all of homelab's pods, so some stay Pending until
`kubectl uncordon <node>`.

- Status: `kubectl get talosupgrade,kubernetesupgrade`.
- New minor (Talos 1.15, Kubernetes 1.37): change the policy range and the
  version by hand, one minor at a time; Kubernetes only once Flux,
  cert-manager and Cilium support it.
- By hand, without tuppr:

```sh
talosctl -n 10.0.0.153 upgrade --image factory.talos.dev/metal-installer/$ID:<version>
talosctl -n 10.0.0.152 upgrade --image factory.talos.dev/metal-installer/$ID:<version>
talosctl -n 10.0.0.151 upgrade --image factory.talos.dev/metal-installer/$ID:<version>
talosctl -n 10.0.0.150 upgrade --image factory.talos.dev/metal-installer/$ID:<version>
talosctl -n 10.0.0.150 upgrade-k8s --to <1.36.x>
```

Talos boots the new image and keeps the old one; `talosctl rollback` returns
to it. etcd and the API stay up while one control plane reboots; only
clients that use homelab's address (kubectl, talosctl) lose it while homelab
does.

## Without SSH

- Logs: `talosctl -n <node> logs kubelet`, `dmesg`, `services`.
- Files: `talosctl -n <node> read /sys/fs/ext4/<sdX>/errors_count` (an
  aborted ext4 volume still shows `rw` in /proc/mounts).
- Shell tools such as e2fsck: `kubectl debug node/<node> -it --profile=sysadmin --image=alpine`,
  host filesystem under `/host`.
