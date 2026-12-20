# WatchParty's image: upstream's Dockerfile with npm install instead of npm ci,
# which fails on upstream's lock file.
FROM node:24-alpine

COPY . /usr/src

WORKDIR /usr/src

RUN npm install

RUN npm run build

ENTRYPOINT ["/bin/sh", "-c", "npm start"]
