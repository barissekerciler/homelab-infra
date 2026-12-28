import json
import unittest

from flux_build import rendered, resource
from private_values import home, need, oauth2_proxy_namespace


def config_lines(release):
    return {
        line.split("=", 1)[0].strip(): line.split("=", 1)[1].strip()
        for line in release["spec"]["values"]["config"]["configFile"].splitlines()
        if "=" in line
    }


def oauth2_proxy():
    return resource(rendered("infrastructure"), "HelmRelease", "oauth2-proxy")


class HomeSignInManifestTest(unittest.TestCase):
    def test_only_one_github_account_may_sign_in(self):
        config = config_lines(oauth2_proxy())
        self.assertEqual(config["provider"], '"github"')
        # An empty list or name would let every GitHub account in.
        [user] = json.loads(config["github_users"])
        self.assertTrue(user.strip())
        self.assertEqual(config["upstreams"], '[ "static://202" ]')
        self.assertEqual(config["reverse_proxy"], "true")

    def test_the_one_account_is_the_owners(self):
        config = config_lines(oauth2_proxy())
        self.assertEqual(config["github_users"], f'[ "{need("GITHUB_USER")}" ]')

    def test_every_route_signs_in_through_the_one_auth_host(self):
        release = oauth2_proxy()
        config = config_lines(release)
        self.assertEqual(config["cookie_domains"], '[ ".home.bariss.dev" ]')
        self.assertEqual(config["whitelist_domains"], '[ ".home.bariss.dev" ]')
        ingress = release["spec"]["values"]["ingress"]
        self.assertEqual(ingress["path"], "/oauth2/")
        # The GitHub App's only callback URL; a new protected host changes nothing here.
        [host] = ingress["hosts"]
        self.assertEqual(config["redirect_url"], f'"https://{host}/oauth2/callback"')
        self.assertEqual(
            ingress["annotations"]["traefik.ingress.kubernetes.io/router.entrypoints"], "websecure"
        )

    def test_the_one_auth_host_is_auth_home(self):
        release = oauth2_proxy()
        self.assertEqual(release["spec"]["values"]["ingress"]["hosts"], [home("auth")])
        self.assertEqual(release["metadata"]["namespace"], oauth2_proxy_namespace())

    def test_oauth2_proxy_secret_comes_from_openbao(self):
        secret = resource(rendered("infrastructure"), "ExternalSecret", "oauth2-proxy-secret",
                          oauth2_proxy()["metadata"]["namespace"])
        self.assertEqual({item["secretKey"] for item in secret["spec"]["data"]},
                         {"client-id", "client-secret", "cookie-secret"})
