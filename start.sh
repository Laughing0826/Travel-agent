#!/bin/sh
# Hosts often attach storage owned by root. Hand it to the app's own user, then give up root for good.
set -e
if [ "$(id -u)" = 0 ]; then
  chown agent:agent "$DATA_DIR"
  export HOME=/home/agent
  exec setpriv --reuid=agent --regid=agent --init-groups --no-new-privs "$@"
fi
exec "$@"
