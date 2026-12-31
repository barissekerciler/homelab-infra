"""The homelab Keycloak theme: a ConfigMap mounted read-only into the server."""

from flux_build import find, rendered, resource

APP = "apps/production"
THEME = "homelab"
THEME_PATH = f"/opt/keycloak/themes/{THEME}"


def theme_files():
    """The theme mount, its files by path under the mount, and its binary paths."""
    pod = find(APP, "Keycloak", "keycloak")["spec"]["unsupported"]["podTemplate"]["spec"]
    mounts = [mount for container in pod["containers"]
              for mount in container.get("volumeMounts", [])
              if mount["mountPath"] == THEME_PATH]
    assert len(mounts) == 1
    [volume] = [volume for volume in pod["volumes"] if volume["name"] == mounts[0]["name"]]
    source = volume["configMap"]
    configmap = resource(rendered(APP), "ConfigMap", source["name"], "keycloak")
    data = configmap.get("data", {})
    binary = configmap.get("binaryData", {})
    files = {}
    binary_paths = set()
    for item in source["items"]:
        key, path = item["key"], item["path"]
        if key in binary:
            files[path] = binary[key]
            binary_paths.add(path)
        else:
            files[path] = data[key]
    return mounts[0], files, binary_paths


def properties(text):
    return dict(line.split("=", 1) for line in (line.strip() for line in text.splitlines())
                if line and not line.startswith("#"))


def test_the_server_uses_the_homelab_theme():
    options = find(APP, "Keycloak", "keycloak")["spec"]["additionalOptions"]
    assert {"name": "spi-theme--default", "value": THEME} in options


def test_the_theme_is_mounted_read_only():
    mount, _, _ = theme_files()
    assert mount.get("readOnly") is True


def test_each_theme_type_extends_its_keycloak_theme():
    _, files, _ = theme_files()
    login = properties(files["login/theme.properties"])
    assert login["parent"] == "keycloak.v2"
    assert "homelab.css" in login["styles"].split()
    for path, parent in {
        "account/theme.properties": "keycloak.v3",
        "admin/theme.properties": "keycloak.v2",
        "welcome/theme.properties": "keycloak",
        "email/theme.properties": "keycloak",
    }.items():
        assert properties(files[path]) == {"parent": parent}


def test_the_theme_has_its_resources_and_messages():
    _, files, binary_paths = theme_files()
    assert {
        "login/resources/homelab.css",
        "login/resources/home.svg",
        "login/messages/messages_en.properties",
        "login/messages/messages_tr.properties",
    } <= files.keys()
    assert "login/resources/dusk.webp" in binary_paths
