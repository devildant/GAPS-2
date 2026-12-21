#!/bin/sh
exec /usr/bin/chromium --no-sandbox --disable-gpu --disable-dev-shm-usage --disable-background-networking "$@"
