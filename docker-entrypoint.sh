#!/bin/sh
# Runs the image's command (python server.py) as the unprivileged user "whoop".
#
# Started as root, the default, it first gives that user /data and the token files there,
# then drops root for good. A volume can be mounted over /data owned by root: a Fly.io
# volume, a bind mount whose host folder Docker created, or a volume an older version of this
# image, which ran as root, wrote tokens.json into. Started with `docker run --user`, it
# changes nothing and runs the command as that user.
set -eu

if [ "$(id -u)" -eq 0 ]; then
    give() {
        # -h: a symlink itself, never the file it points to.
        if [ -e "$1" ] && [ "$(stat -c %u "$1")" != "$(id -u whoop)" ]; then
            chown -h whoop:whoop "$1"
        fi
    }
    give /data
    # Only the files the server writes, not a bind-mounted folder's other contents.
    token_file=${TOKEN_STORE_PATH:-/data/tokens.json}
    if [ "$(dirname "$token_file")" = /data ]; then
        give "$token_file"
        give "$token_file.lock"
    fi
    exec setpriv --reuid=whoop --regid=whoop --init-groups --no-new-privs -- "$@"
fi
exec "$@"
