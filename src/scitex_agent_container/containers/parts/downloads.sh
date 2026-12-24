# Sourced by the recipes (POSIX sh). Needs $TMPDIR.
# One dropped connection must not throw away the whole build: downloads are
# tried again. Not every program does that itself (cargo does not retry a TLS
# error of git), hence the function.
printf 'retry = 5\nretry-connrefused\n' > "$TMPDIR/.curlrc"
export CURL_HOME="$TMPDIR"
echo 'Acquire::Retries "5";' > /etc/apt/apt.conf.d/80-sac-retries
try_again() {
    attempt=1
    until "$@"; do
        [ "$attempt" -lt 5 ] || return 1
        echo "attempt $attempt failed, trying again: $*" >&2
        sleep $((attempt * ${SAC_RETRY_WAIT:-15}))
        attempt=$((attempt + 1))
    done
}
