# Exit VPS

A VPS in Switzerland (Ubuntu 26.04, 1 vCPU, 2 GB) is Dispatcharr's way to the
internet and the tailnet's exit node, and runs nothing else but Dispatcharr's
HTTP proxy. Each Dispatcharr
pod (web and celery) has a gluetun sidecar with a WireGuard peer of its own
(`apps/production/media/dispatcharr/deployment.yaml`). gluetun sends
everything except the pod and Service ranges through the tunnel and drops
what would go around it; the VPS masquerades the tunnel's traffic behind its
own address. Flux does not manage the VPS: it is set up by hand.

| Peer | Tunnel address | Private key |
| --- | --- | --- |
| `dispatcharr` (web) | 10.13.13.2 | `WEB_PRIVATE_KEY` |
| `dispatcharr-celery` | 10.13.13.3 | `CELERY_PRIVATE_KEY` |

The VPS is 10.13.13.1 in the tunnel and listens on UDP 51820. OpenBao's
`secret/media/dispatcharr-vpn` holds its public IPv4 address (`ENDPOINT_IP`),
its WireGuard public key (`SERVER_PUBLIC_KEY`) and the peers' private keys.
The pods keep the cluster's resolver (`DNS_KEEP_NAMESERVER`): names resolve
through CoreDNS and the nodes' resolvers, not through the tunnel.

Dispatcharr's HTTP and HTTPS connections (`http_proxy` and `https_proxy` in
both pods, which ffmpeg, Streamlink and Python read; the web pod's uWSGI,
which starts ffmpeg under `su -`, reads them from `/etc/profile.d`) end at
tinyproxy on 10.13.13.1:8888, inside the tunnel: the VPS fetches from the
source and sends on to the pods with BBR. Between the VPS and home the tunnel loses about one
packet in a hundred when a server sends in bursts. A stream server that runs
cubic halves its rate at every loss, so a 25 Mbit/s 4K channel arrived at
half speed, while BBR holds its rate through the same loss. What does not read
the proxy settings still leaves through the tunnel, masqueraded.

If the tunnel is down, gluetun keeps blocking: the pods turn NotReady and
streams, M3U and EPG refreshes fail until it is back. A pod that starts then
waits for the tunnel before Dispatcharr starts. If tinyproxy is down, the
same requests fail with the tunnel up.

## Tailnet

The VPS is `swiss-vps` in the tailnet, tagged `tag:vps`, and advertises an
exit node: a family device that picks it sends its internet traffic out from
Switzerland (IPv4 and IPv6). The tailnet policy (Tailscale admin console)
names no tag as a source, so the VPS, like every tagged server, opens no
connection to another machine; the family reaches it on every port,
`autogroup:internet` through it, and `autoApprovers` approves its exit node.
The policy's tests check both directions on every save.

## Host

- SSH only over Tailscale (`ssh ubuntu@swiss-vps`), as `ubuntu` with keys
  only: [`10-hardening.conf`](10-hardening.conf) is in
  `/etc/ssh/sshd_config.d/` (no root, nothing forwarded). If Tailscale is
  down, the provider's web console is the way in.
- [`nftables.conf`](nftables.conf) is `/etc/nftables.conf`: WireGuard,
  Tailscale, ICMP and DHCP in, tinyproxy from the WireGuard peers, and
  everything from `tailscale0`, SSH included
  (the tailnet policy filters it); forwarded only from `wg0` and `tailscale0`
  to the internet, masqueraded. tailscaled runs with `--netfilter-mode=off`,
  so this file holds its rules too. The provider's firewall in front of the
  VPS admits only UDP 51820, UDP 41641 and ICMP; its SSH rule is kept,
  deactivated, for when Tailscale is down. Neither WireGuard nor
  Tailscale answers a packet without a valid key, so the public address
  answers nothing but ping.
- [`tinyproxy.conf`](tinyproxy.conf) is `/etc/tinyproxy/tinyproxy.conf`:
  tinyproxy listens only on 10.13.13.1:8888, admits only the WireGuard peers
  and logs no request, since the URLs carry the IPTV provider's credentials.
  [`tinyproxy-wg0.conf`](tinyproxy-wg0.conf), a drop-in in
  `/etc/systemd/system/tinyproxy.service.d/`, starts and restarts it with
  `wg0`, whose address it binds. `/etc/sysctl.d/90-bbr.conf` makes BBR the TCP
  congestion control, with `tcp_bbr` in `/etc/modules-load.d/bbr.conf`.
  `/etc/gai.conf` puts IPv4 addresses first: tinyproxy connects to the first
  address a name resolves to, and the IPTV provider refuses IPv6 clients.
- The image's daemons the VPS has no use for are masked: snapd,
  ModemManager, multipathd, iSCSI, udisks2 and the VMware tools.
- [`52unattended-upgrades-local`](52unattended-upgrades-local) is in
  `/etc/apt/apt.conf.d/`: unattended-upgrades installs every update of the
  installed packages, security, `-updates` and Tailscale's repository, at
  02:00 UTC and reboots right after when one needs it. The package lists
  refresh at 01:30 UTC (drop-ins for `apt-daily.timer` and
  `apt-daily-upgrade.timer`). `wg0`, tinyproxy, tailscaled and nftables
  start at boot.

## Set up

The image comes with SSH open on the public address; the firewall that
closes it goes in last, once SSH over Tailscale works.

```sh
sudo apt-get install wireguard-tools
printf '%s\n' 'net.ipv4.ip_forward = 1' 'net.ipv6.conf.all.forwarding = 1' \
  | sudo tee /etc/sysctl.d/90-forwarding.conf
sudo sysctl --system
sudo install -m 644 10-hardening.conf /etc/ssh/sshd_config.d/
sudo systemctl reload ssh
sudo systemctl mask --now snapd.service snapd.socket snapd.seeded.service \
  snapd.apparmor.service ModemManager.service multipathd.service \
  multipathd.socket open-iscsi.service iscsid.service iscsid.socket \
  udisks2.service open-vm-tools.service vgauth.service
sudo install -m 644 52unattended-upgrades-local /etc/apt/apt.conf.d/
sudo systemctl edit apt-daily.timer          # OnCalendar 01:30
sudo systemctl edit apt-daily-upgrade.timer  # OnCalendar 02:00
```

Each timer's drop-in, with its own time:

```ini
[Timer]
OnCalendar=
OnCalendar=*-*-* 02:00 UTC
RandomizedDelaySec=0
```

`/etc/wireguard/wg0.conf`, mode 600, with keys from `wg genkey` and
`wg pubkey`:

```ini
[Interface]
Address = 10.13.13.1/24
ListenPort = 51820
PrivateKey = <the VPS's private key>

[Peer]
# dispatcharr (web)
PublicKey = <public key of WEB_PRIVATE_KEY>
AllowedIPs = 10.13.13.2/32

[Peer]
# dispatcharr-celery
PublicKey = <public key of CELERY_PRIVATE_KEY>
AllowedIPs = 10.13.13.3/32
```

```sh
sudo systemctl enable --now wg-quick@wg0
sudo apt-get install tinyproxy
sudo install -m 644 tinyproxy.conf /etc/tinyproxy/tinyproxy.conf
sudo install -D -m 644 tinyproxy-wg0.conf \
  /etc/systemd/system/tinyproxy.service.d/wg0.conf
printf '%s\n' 'net.ipv4.tcp_congestion_control = bbr' \
  | sudo tee /etc/sysctl.d/90-bbr.conf
echo tcp_bbr | sudo tee /etc/modules-load.d/bbr.conf
echo 'precedence ::ffff:0:0/96  100' | sudo tee -a /etc/gai.conf
sudo sysctl --system
sudo systemctl daemon-reload
sudo systemctl restart tinyproxy
```

Put the four values in OpenBao's UI under `secret/media/dispatcharr-vpn`. The
peers' private keys live only there. Reloader restarts the pods when
the Secret changes (ESO reads it every 10 minutes).

Tailscale comes from its own repository, as in its Ubuntu instructions
(`pkgs.tailscale.com/stable/ubuntu`, suite `resolute`). The login URL that
`tailscale up` prints is opened by a tailnet admin, who may apply `tag:vps`:

```sh
sudo apt-get install tailscale
sudo tailscale up --advertise-tags=tag:vps --advertise-exit-node \
  --netfilter-mode=off --accept-dns=false --hostname=swiss-vps
sudo tailscale set --auto-update=false  # apt updates it at 02:00
```

Once `ssh ubuntu@swiss-vps` works from a family device, the firewall goes
in, then the provider's SSH rule is deactivated:

```sh
sudo install -m 755 nftables.conf /etc/nftables.conf
sudo systemctl enable --now nftables
```

## Check

```sh
sudo wg show wg0          # on the VPS: a recent handshake for both peers
tailscale status          # on the VPS: running, the family's devices listed
ss -ltn 'sport = 8888'    # on the VPS: tinyproxy on 10.13.13.1 only
sysctl net.ipv4.tcp_congestion_control  # on the VPS: bbr
systemctl list-timers 'apt-daily*'  # next runs at 01:30 and 02:00 UTC
kubectl -n media exec deploy/dispatcharr -c dispatcharr -- curl -s https://ipinfo.io/country
kubectl -n media exec deploy/dispatcharr-celery -c dispatcharr-celery -- curl -s https://ipinfo.io/country
```

Both pods answer `CH`.
