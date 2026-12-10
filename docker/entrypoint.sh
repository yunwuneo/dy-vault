#!/bin/sh
set -eu

fail() {
    printf '%s\n' "$1" >&2
    exit 1
}

validate_id() {
    case "$2" in
        ''|*[!0-9]*) fail "$1 must be a decimal integer." ;;
    esac
    [ "${#2}" -le 10 ] && [ "$2" -le 4294967294 ] || fail "$1 is outside the UID/GID range."
}

puid=${PUID-1000}
pgid=${PGID-1000}
mask=${UMASK-0022}
validate_id PUID "$puid"
validate_id PGID "$pgid"
[ "$puid" -ne 0 ] || fail "PUID must identify a non-root user."
[ "$pgid" -ne 0 ] || fail "PGID must identify a non-root group."
case "$mask" in
    [0-7][0-7][0-7]|0[0-7][0-7][0-7]) umask "$mask" ;;
    *) fail "UMASK must be an octal permission mask from 000 to 0777." ;;
esac

data_dir=${DY_VAULT_DATA_DIR-/data}
library_dir=${DY_VAULT_LIBRARY_DIR-/library}
case "$data_dir" in
    /*) ;;
    *) fail "DY_VAULT_DATA_DIR must be an absolute directory path." ;;
esac
case "$library_dir" in
    /*) ;;
    *) fail "DY_VAULT_LIBRARY_DIR must be an absolute directory path." ;;
esac
data_dir=$(realpath -m -- "$data_dir")
library_dir=$(realpath -m -- "$library_dir")
[ "$data_dir" != / ] && [ "$library_dir" != / ] || fail "Data and library directories cannot be /."
case "$data_dir/" in "$library_dir/"*) fail "Data and library directories must be separate." ;; esac
case "$library_dir/" in "$data_dir/"*) fail "Data and library directories must be separate." ;; esac

tmp_dir="$library_dir/.tmp"
import_tmp_dir="$tmp_dir/imports"
HOME="$data_dir/.home"
export HOME
[ ! -L "$tmp_dir" ] && [ ! -L "$HOME" ] || fail "The temporary and home directories must not be symlinks."
[ ! -L "$import_tmp_dir" ] || fail "The import staging directory must not be a symlink."
mkdir -p -- "$data_dir" || fail "Could not create $data_dir. Check the data mount permissions."
mkdir -p -m 0700 -- "$import_tmp_dir" || fail "Could not create $import_tmp_dir. Check the library mount permissions."
mkdir -p -m 0700 -- "$HOME" || fail "Could not create $HOME. Check the data mount permissions."

if [ "$(id -u)" -eq 0 ]; then
    # Never traverse the library. Its archived files can keep their original ownership.
    find "$data_dir" -xdev -exec chown -h -- "+$puid:+$pgid" {} +
    chown -h -- "+$puid:+$pgid" "$library_dir" "$tmp_dir" "$import_tmp_dir"
    set -- setpriv --reuid="$puid" --regid="$pgid" --clear-groups /bin/sh -c '
        for directory do
            [ "$directory" = -- ] && break
            [ -w "$directory" ] && [ -x "$directory" ] || {
                printf "Directory %s must be writable and searchable by the service user.\n" "$directory" >&2
                exit 1
            }
            shift
        done
        shift
        exec "$@"
    ' sh "$data_dir" "$library_dir" "$tmp_dir" "$import_tmp_dir" "$HOME" -- "$@"
else
    for directory in "$data_dir" "$library_dir" "$tmp_dir" "$import_tmp_dir" "$HOME"
    do
        [ -w "$directory" ] && [ -x "$directory" ] || fail "Directory $directory must be writable and searchable by the Docker user."
    done
fi
exec "$@"
