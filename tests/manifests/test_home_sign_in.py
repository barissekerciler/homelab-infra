import unittest

from flux_build import rendered, resource
from private_values import home, need, oauth2_proxy_namespace


def config_lines(release):
    return {
        line.split("=", 1)[0].strip(): line.split("=", 1)[1].strip()
        for line in release["spec"]["values"]["config"]["configFile"].splitlines()
        if "=" in line
    }


class HomeSignInManifestTest(unittest.TestCase):
    def test_only_the_owner_github_account_may_sign_in(self):
        release = resource(
            rendered("infrastructure"), "HelmRelease", "oauth2-proxy", oauth2_proxy_namespace()
        )
        config = config_lines(release)
        self.assertEqual(config["provider"], '"github"')
        self.assertEqual(config["github_users"], f'[ "{need("GITHUB_USER")}" ]')
        self.assertEqual(config["upstreams"], '[ "static://202" ]')
        self.assertEqual(config["reverse_proxy"], "true")

    def test_every_route_signs_in_through_the_one_auth_host(self):
        release = resource(
            rendered("infrastructure"), "HelmRelease", "oauth2-proxy", oauth2_proxy_namespace()
        )
        # The GitHub App's only callback URL; a new protected host changes nothing here.
        config = config_lines(release)
        self.assertEqual(config["redirect_url"], f'"https://{home("auth")}/oauth2/callback"')
        self.assertEqual(config["cookie_domains"], '[ ".home.bariss.dev" ]')
        self.assertEqual(config["whitelist_domains"], '[ ".home.bariss.dev" ]')
        ingress = release["spec"]["values"]["ingress"]
        self.assertEqual(ingress["path"], "/oauth2/")
        self.assertEqual(ingress["hosts"], [home("auth")])
        self.assertEqual(
            ingress["annotations"]["traefik.ingress.kubernetes.io/router.entrypoints"], "websecure"
        )

    def test_every_signed_in_host_resolves_on_lan_and_tailscale(self):
        # The cluster wildcard covers them unless a host is one of the Pi's names.
        from adguard_rules import CLUSTER, resolve

        release = resource(
            rendered("infrastructure"), "HelmRelease", "oauth2-proxy", oauth2_proxy_namespace()
        )
        for host in release["spec"]["values"]["ingress"]["hosts"]:
            for client in ("local", "tailscale"):
                self.assertEqual(resolve(host, client), CLUSTER[client], f"{host} {client}")

    def test_oauth2_proxy_secret_comes_from_openbao(self):
        secret = resource(
            rendered("infrastructure"), "ExternalSecret", "oauth2-proxy-secret", oauth2_proxy_namespace()
        )
        self.assertEqual({item["secretKey"] for item in secret["spec"]["data"]},
                         {"client-id", "client-secret", "cookie-secret"})
        self.assertEqual(secret["spec"]["secretStoreRef"]["name"], "openbao")


if __name__ == "__main__":
    unittest.main()
