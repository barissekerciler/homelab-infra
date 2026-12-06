# WireGuard exit VPS

A VPS in Switzerland (Ubuntu 26.04, 1 vCPU, 2 GB) is Dispatcharr's way to the
internet, and runs nothing else. Each Dispatcharr pod (web and celery) has a
gluetun sidecar with a WireGuard peer of its own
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

## Host

- SSH as `ubuntu` with keys only (the image's default).
- [`nftables.conf`](nftables.conf) is `/etc/nftables.conf`: SSH, WireGuard,
  ICMP and DHCP in; forwarded only from `wg0` to the internet, masqueraded.
  The provider's firewall in front of the VPS admits UDP 51820 as well.
- unattended-upgrades installs the security updates and reboots at 04:30
  (the VPS's UTC) when one needs it; `wg0` and nftables start at boot.

## Set up

```sh
sudo apt-get install wireguard-tools
sudo install -m 755 nftables.conf /etc/nftables.conf
sudo systemctl enable --now nftables
echo 'net.ipv4.ip_forward = 1' | sudo tee /etc/sysctl.d/90-wireguard.conf
sudo sysctl --system
printf '%s\n' 'Unattended-Upgrade::Automatic-Reboot "true";' \
  'Unattended-Upgrade::Automatic-Reboot-Time "04:30";' \
  | sudo tee /etc/apt/apt.conf.d/52unattended-upgrades-local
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

## Check

```sh
sudo wg show wg0          # on the VPS: a recent handshake for both peers
kubectl -n media exec deploy/dispatcharr -c dispatcharr -- curl -s https://ipinfo.io/country
kubectl -n media exec deploy/dispatcharr-celery -c dispatcharr-celery -- curl -s https://ipinfo.io/country
```

Both pods answer `CH`.
