# Exit VPS

A VPS in Switzerland (Ubuntu 26.04, 1 vCPU, 2 GB) is Dispatcharr's way to the
internet and the tailnet's exit node, and runs nothing else. Each Dispatcharr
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

If the tunnel is down, gluetun keeps blocking: the pods turn NotReady and
streams, M3U and EPG refreshes fail until it is back. A pod that starts then
waits for the tunnel before Dispatcharr starts.

## Tailnet

The VPS is `swiss-vps` in the tailnet, tagged `tag:vps`, and advertises an
exit node: a family device that picks it sends its internet traffic out from
Switzerland (IPv4 and IPv6). The tailnet policy (Tailscale admin console)
names no tag as a source, so the VPS, like every tagged server, opens no
connection to another machine; the family reaches it on every port,
`autogroup:internet` through it, and `autoApprovers` approves its exit node.
The policy's tests check both directions on every save.

## Host

- SSH as `ubuntu` with keys only (the image's default), on the public address
  and over Tailscale.
- [`nftables.conf`](nftables.conf) is `/etc/nftables.conf`: SSH, WireGuard,
  Tailscale, ICMP and DHCP in, everything from `tailscale0` (the tailnet
  policy filters it); forwarded only from `wg0` and `tailscale0` to the
  internet, masqueraded. tailscaled runs with `--netfilter-mode=off`, so this
  file holds its rules too. The provider's firewall in front of the VPS admits
  UDP 51820 and 41641 as well.
- [`52unattended-upgrades-local`](52unattended-upgrades-local) is in
  `/etc/apt/apt.conf.d/`: unattended-upgrades installs every update of the
  installed packages, security, `-updates` and Tailscale's repository, at
  02:00 UTC and reboots right after when one needs it. The package lists
  refresh at 01:30 UTC (drop-ins for `apt-daily.timer` and
  `apt-daily-upgrade.timer`). `wg0`, tailscaled and nftables start at boot.

## Set up

```sh
sudo apt-get install wireguard-tools
sudo install -m 755 nftables.conf /etc/nftables.conf
sudo systemctl enable --now nftables
printf '%s\n' 'net.ipv4.ip_forward = 1' 'net.ipv6.conf.all.forwarding = 1' \
  | sudo tee /etc/sysctl.d/90-forwarding.conf
sudo sysctl --system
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

## Check

```sh
sudo wg show wg0          # on the VPS: a recent handshake for both peers
tailscale status          # on the VPS: running, the family's devices listed
systemctl list-timers 'apt-daily*'  # next runs at 01:30 and 02:00 UTC
kubectl -n media exec deploy/dispatcharr -c dispatcharr -- curl -s https://ipinfo.io/country
kubectl -n media exec deploy/dispatcharr-celery -c dispatcharr-celery -- curl -s https://ipinfo.io/country
```

Both pods answer `CH`.
