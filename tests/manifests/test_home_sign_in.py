import json
import unittest

from flux_build import rendered, resource
from private_values import home, oauth2_proxy_namespace


def config_lines(release):
    return {
        line.split("=", 1)[0].strip(): line.split("=", 1)[1].strip()
        for line in release["spec"]["values"]["config"]["configFile"].splitlines()
        if "=" in line
    }


def oauth2_proxy():
    return resource(rendered("infrastructure"), "HelmRelease", "oauth2-proxy")


class HomeSignInManifestTest(unittest.TestCase):
    def test_only_people_with_the_role_admin_may_sign_in(self):
        config = config_lines(oauth2_proxy())
        self.assertEqual(config["provider"], '"keycloak-oidc"')
        # Without the role every account of the realm would get in, a guest's too.
        self.assertEqual(json.loads(config["allowed_roles"]), ["admin"])
        self.assertEqual(config["upstreams"], '[ "static://202" ]')
        self.assertEqual(config["reverse_proxy"], "true")

    def test_it_asks_the_realm_and_client_in_git(self):
        config = {key: value.strip('"') for key, value in config_lines(oauth2_proxy()).items()}
        client = resource(rendered("apps/production"), "KeycloakOIDCClient", "oauth2-proxy")
        server = resource(rendered("apps/production"), "Keycloak", "keycloak")
        issuer = f"{server['spec']['hostname']['hostname']}/realms/{client['spec']['realm']}"
        self.assertEqual(config["oidc_issuer_url"], issuer)
        self.assertEqual(config["client_id"], client["metadata"]["name"])
        # It must start while Keycloak is down, so it has the addresses from here.
        self.assertEqual(config["skip_oidc_discovery"], "true")
        for key, path in (("login_url", "auth"), ("redeem_url", "token"), ("oidc_jwks_url", "certs")):
            self.assertEqual(config[key], f"{issuer}/protocol/openid-connect/{path}")

    def test_keycloaks_tokens_stay_out_of_the_cookie_every_host_gets(self):
        self.assertEqual(config_lines(oauth2_proxy())["session_cookie_minimal"], "true")

    def test_every_route_signs_in_through_the_one_auth_host(self):
        release = oauth2_proxy()
        config = config_lines(release)
        self.assertEqual(config["cookie_domains"], '[ ".home.bariss.dev" ]')
        self.assertEqual(config["whitelist_domains"], '[ ".home.bariss.dev" ]')
        ingress = release["spec"]["values"]["ingress"]
        self.assertEqual(ingress["path"], "/oauth2/")
        # The only callback URL; a new protected host changes nothing here.
        [host] = ingress["hosts"]
        self.assertEqual(config["redirect_url"], f'"https://{host}/oauth2/callback"')
        self.assertEqual(
            ingress["annotations"]["traefik.ingress.kubernetes.io/router.entrypoints"], "websecure"
        )

    def test_the_one_auth_host_is_auth_home(self):
        release = oauth2_proxy()
        self.assertEqual(release["spec"]["values"]["ingress"]["hosts"], [home("auth")])
        self.assertEqual(release["metadata"]["namespace"], oauth2_proxy_namespace())

    def test_its_secrets_come_from_openbao(self):
        release = oauth2_proxy()
        namespace, values = release["metadata"]["namespace"], release["spec"]["values"]
        cookie = resource(rendered("infrastructure"), "ExternalSecret", "oauth2-proxy-secret", namespace)
        self.assertEqual([item["secretKey"] for item in cookie["spec"]["data"]], ["cookie-secret"])
        self.assertEqual(values["config"]["requiredSecretKeys"], ["cookie-secret"])
        # The same generated value on both sides.
        [env] = values["extraEnv"]
        self.assertEqual(env["name"], "OAUTH2_PROXY_CLIENT_SECRET")
        ref = env["valueFrom"]["secretKeyRef"]
        mine = resource(rendered("infrastructure"), "ExternalSecret", ref["name"], namespace)
        keycloaks = resource(rendered("apps/production"), "ExternalSecret", ref["name"], "keycloak")
        self.assertEqual(mine["spec"]["data"], keycloaks["spec"]["data"])
        self.assertIn(ref["key"], {item["secretKey"] for item in mine["spec"]["data"]})
