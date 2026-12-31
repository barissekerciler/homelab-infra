#!/bin/sh
# The image fills its plugin folder at the start, so nothing can be mounted there.
# Its database script runs before this and would miss a plugin named in the Deployment.
ln -sfn /opt/keycloak plugins/keycloak
echo "\$config['plugins'][] = 'keycloak';" >> config/config.docker.inc.php
