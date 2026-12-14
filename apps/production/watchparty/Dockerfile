# WatchParty's image, built by the Jenkins job `watchparty` (Jenkinsfile) with
# upstream master as the context. Upstream's own Dockerfile is this one with
# `npm ci`, which fails because upstream's package-lock.json misses packages;
# this one installs the way upstream's CI builds its releases
# (.github/workflows/nodejs.yml): npm install, then npm run build.
FROM node:24-alpine

COPY . /usr/src

WORKDIR /usr/src

RUN npm install

RUN npm run build

ENTRYPOINT ["/bin/sh", "-c", "npm start"]
