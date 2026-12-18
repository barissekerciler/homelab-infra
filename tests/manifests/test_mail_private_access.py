import subprocess
import unittest
from pathlib import Path

import yaml
from private_values import home, need


REPO_ROOT = Path(__file__).resolve().parents[2]


def render(path):
    output = subprocess.run(
        ["kustomize", "build", str(path)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [item for item in yaml.safe_load_all(output) if item]


def resource(items, kind, name):
    matches = [
        item
        for item in items
        if item.get("kind") == kind
        and item.get("metadata", {}).get("name") == name
    ]
    if len(matches) != 1:
        raise AssertionError(f"expected one {kind}/{name}, found {len(matches)}")
    return matches[0]


class MailPrivateAccessManifestTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mail = render(REPO_ROOT / "apps" / "production" / "mail")
        cls.infrastructure = render(REPO_ROOT / "infrastructure")

    def test_public_wireguard_accepts_only_server_smtp(self):
        config = resource(self.mail, "ConfigMap", "mailu-wireguard-template")
        post_up = [
            line.split("=", 1)[1].strip()
            for line in config["data"]["wg0.conf"].splitlines()
            if line.startswith("PostUp")
        ]
        inbound = [line for line in post_up if "INPUT -i %i" in line]

        self.assertEqual(
            inbound,
            [
                "iptables -A INPUT -i %i -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT",
                "iptables -A INPUT -i %i -p tcp --dport 2500 -m conntrack --ctstate DNAT --ctorigdstport 25 -j ACCEPT",
                "iptables -A INPUT -i %i -j DROP",
            ],
        )

    def test_postfix_sends_only_from_the_tunnel_address_over_ipv4(self):
        values = yaml.safe_load(
            (REPO_ROOT / "apps/production/mail/mailu/release.yaml").read_text()
        )["spec"]["values"]
        settings = values["postfix"]["overrides"]["postfix.cf"].splitlines()

        self.assertIn("inet_protocols = ipv4", settings)
        self.assertTrue(
            any(line.startswith("smtp_bind_address = ") for line in settings)
        )

    def test_private_routes_terminate_home_tls_and_reencrypt_to_mailu(self):
        transport = resource(self.mail, "ServersTransportTCP", "mailu-tls")
        self.assertEqual(
            transport["spec"],
            {
                "tls": {
                    "serverName": f"mx.{need('DOMAIN')}",
                    "insecureSkipVerify": False,
                },
            },
        )

        client_tls = resource(self.mail, "TLSOption", "mailu-clients")
        self.assertEqual(
            client_tls["spec"],
            {"minVersion": "VersionTLS12"},
        )

        imap_client_tls = resource(
            self.mail, "TLSOption", "mailu-imap-clients"
        )
        self.assertEqual(
            imap_client_tls["spec"],
            {
                "minVersion": "VersionTLS12",
                "alpnProtocols": ["imap"],
            },
        )

        expectations = {
            "mailu-submissions": ("submissions", 465, "mailu-clients"),
            "mailu-imaps": ("imaps", 993, "mailu-imap-clients"),
        }
        for name, (entrypoint, port, tls_option) in expectations.items():
            route = resource(self.mail, "IngressRouteTCP", name)
            self.assertEqual(route["spec"]["entryPoints"], [entrypoint])
            self.assertEqual(
                route["spec"]["tls"],
                {"options": {"name": tls_option}},
            )
            self.assertEqual(len(route["spec"]["routes"]), 1)
            rule = route["spec"]["routes"][0]
            self.assertEqual(rule["match"], f"HostSNI(`{home('mx')}`)")
            self.assertEqual(
                rule["services"],
                [
                    {
                        "name": "mailu-front",
                        "port": port,
                        "tls": True,
                        "serversTransport": "mailu-tls",
                    },
                ],
            )

    def test_traefik_defines_submission_and_imap_entrypoints(self):
        values = yaml.safe_load((REPO_ROOT / "infrastructure/traefik/release.yaml").read_text())["spec"]["values"]
        service_spec = values["service"]["spec"]
        self.assertEqual(service_spec["ipFamilyPolicy"], "SingleStack")
        self.assertEqual(service_spec["ipFamilies"], ["IPv4"])

        ports = values["ports"]
        for name, port in (("submissions", 465), ("imaps", 993)):
            self.assertEqual(
                ports[name],
                {
                    "port": port,
                    "exposedPort": port,
                    "hostPort": port,
                    "protocol": "TCP",
                    "expose": {"default": True},
                },
            )

    def test_split_dns_uses_private_home_name_for_mail_clients(self):
        adguard = next(
            item
            for item in self.infrastructure
            if item.get("kind") == "ConfigMap"
            and item.get("metadata", {}).get("name", "").startswith(
                "adguardhome-config-"
            )
        )
        config = yaml.safe_load(adguard["data"]["AdGuardHome.yaml"])
        rules = config["user_rules"]
        from adguard_rules import CLUSTER, resolve

        for client in ("local", "tailscale"):
            self.assertEqual(resolve(home("mx"), client), CLUSTER[client])
        # The public mx.<domain> is not rewritten.
        public = f"mx.{need('DOMAIN')}"
        self.assertFalse([rule for rule in rules if public in rule])
        self.assertEqual(resolve(public, "local"), set())


if __name__ == "__main__":
    unittest.main()
