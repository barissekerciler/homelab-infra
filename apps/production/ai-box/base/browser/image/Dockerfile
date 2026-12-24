# The claude-browser image: Microsoft's Playwright MCP image plus x11vnc, noVNC
# and websockify. The root Jenkinsfile builds it; a new release is a change of
# FROM.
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
