#!/bin/sh
# yq of mikefarah: scitex-writer reads its configuration with it and stops
# without it. The package "yq" of Debian and Ubuntu is another program with
# another syntax. PINNED: "latest" would change the program between builds.
# 4.53.3 is what the live images carry (checked 2026-08-12).
set -e
YQ_VERSION=4.53.3
curl -fsSL \
    "https://github.com/mikefarah/yq/releases/download/v${YQ_VERSION}/yq_linux_amd64" \
    -o /usr/local/bin/yq
chmod +x /usr/local/bin/yq
yq --version | grep -q mikefarah
