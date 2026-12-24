#!/bin/sh
# Hosts often attach storage owned by root, and so is a backup restored by hand. Hand both to the app's own user, then give up root for good.
set -e
if [ "$(id -u)" = 0 ]; then
  chown -R agent:agent "$DATA_DIR"
  export HOME=/home/agent
  exec setpriv --reuid=agent --regid=agent --init-groups --no-new-privs "$@"
fi
exec "$@"
