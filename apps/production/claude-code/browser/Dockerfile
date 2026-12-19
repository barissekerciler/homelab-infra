# The claude-browser pod's image (../browser-deployment.yaml). Microsoft's
# Playwright MCP image brings Node, @playwright/mcp, the Chromium build that
# release drives, Xvfb, fonts, tini and the user `node` (uid 1000). It runs
# Chromium headless, so this adds what shows the screen: x11vnc, noVNC and
# websockify from Ubuntu's archive. The pod's start script comes from a
# ConfigMap (../browser-configmap.yaml).
#
# The Jenkinsfile at the repository's root builds this on main when this
# directory changed and pushes ghcr.io/barissekerciler/claude-browser. A new
# Playwright MCP release is a change of the FROM line.
FROM mcr.microsoft.com/playwright/mcp:v0.0.88@sha256:e2b408bd18452f9fcdbdda0d00c8377c430aaa6525cdc647e06557e4ec240fd3

USER root

# Xvfb creates its socket directory only as root, so it is made here.
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        x11vnc novnc websockify \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -m 1777 /tmp/.X11-unix

# A number, so the kubelet can tell that the image does not run as root.
USER 1000:1000
