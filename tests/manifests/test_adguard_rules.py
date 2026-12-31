"""Every home-domain name reaches the cluster through one wildcard; only the Pi's names are listed."""

import pytest

from adguard_rules import CLUSTER, CONFIG, PI, rendered, resolve
from private_values import home, need

PI_NAMES = ["dns2", "nas", "router", "raspi", "ha", "vault", "cudy"]
CLIENTS = ["local", "tailscale"]


@pytest.mark.parametrize("client", CLIENTS)
@pytest.mark.parametrize("name", PI_NAMES)
def test_pi_names_answer_only_the_pi(name, client):
    assert resolve(home(name), client) == PI[client]


@pytest.mark.parametrize("client", CLIENTS)
@pytest.mark.parametrize("name", ["grafana", "openbao", "tv", "auth", "cam", "any-new-ingress", "xraspi", "alpha"])
def test_every_other_name_answers_both_nodes(name, client):
    assert resolve(home(name), client) == CLUSTER[client]


@pytest.mark.parametrize("client", CLIENTS)
def test_keycloaks_name_outside_home_answers_the_cluster(client):
    name = f"id.{need('DOMAIN')}"
    assert resolve(name, client) == CLUSTER[client]
    # musl drops the A answer when AAAA comes back as NXDOMAIN (test_frigate.py).
    assert f"||{name}^$dnstype=AAAA,dnsrewrite=NOERROR;;" in rendered()["user_rules"]
    # Chromium fails at Traefik with Cloudflare's HTTPS record.
    assert f"||{name}^$dnstype=HTTPS,dnsrewrite=NOERROR;;" in rendered()["user_rules"]


def test_no_cluster_host_name_is_listed():
    # The wildcard answers every cluster host; listing one here is a mistake.
    text = CONFIG.read_text(encoding="utf-8")
    for word in ("grafana", "openbao"):
        assert word not in text, word
