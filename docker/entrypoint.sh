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
allow_offline_library=${DY_VAULT_ALLOW_OFFLINE_LIBRARY-false}
case "$data_dir" in
    /*) ;;
    *) fail "DY_VAULT_DATA_DIR must be an absolute directory path." ;;
esac
case "$library_dir" in
    /*) ;;
    *) fail "DY_VAULT_LIBRARY_DIR must be an absolute directory path." ;;
esac
library_path=$(realpath -ms -- "$library_dir")
[ ! -L "$library_path" ] || fail "The library directory must not be a symlink."
data_dir=$(realpath -m -- "$data_dir")
library_dir=$(realpath -m -- "$library_dir")
[ "$data_dir" != / ] && [ "$library_dir" != / ] || fail "Data and library directories cannot be /."
case "$data_dir/" in "$library_dir/"*) fail "Data and library directories must be separate." ;; esac
case "$library_dir/" in "$data_dir/"*) fail "Data and library directories must be separate." ;; esac

tmp_dir="$library_dir/.tmp"
import_tmp_dir="$tmp_dir/imports"
HOME="$data_dir/.home"
export HOME
[ ! -L "$HOME" ] || fail "The home directory must not be a symlink."
mkdir -p -- "$data_dir" || fail "Could not create $data_dir. Check the data mount permissions."
mkdir -p -m 0700 -- "$HOME" || fail "Could not create $HOME. Check the data mount permissions."
if { [ -d "$library_dir" ] || [ "$allow_offline_library" != true ]; } &&
    [ ! -L "$library_dir" ] && [ ! -L "$tmp_dir" ] && [ ! -L "$import_tmp_dir" ]; then
    mkdir -p -m 0700 -- "$import_tmp_dir" || :
fi

check_directories='
    allow_offline=$1
    data_dir=$2
    library_dir=$3
    shift 3
    for directory in "$data_dir" "$data_dir/.home"; do
        [ -w "$directory" ] && [ -x "$directory" ] || {
            printf "Directory %s must be writable and searchable by the service user.\n" "$directory" >&2
            exit 1
        }
    done
    for directory in "$library_dir" "$library_dir/.tmp" "$library_dir/.tmp/imports"; do
        [ ! -L "$directory" ] && [ -d "$directory" ] && [ -w "$directory" ] && [ -x "$directory" ] || {
            printf "Directory %s must be a writable and searchable library directory.\n" "$directory" >&2
            [ "$allow_offline" = true ] || exit 1
            break
        }
    done
    exec "$@"
'
if [ "$(id -u)" -eq 0 ]; then
    # Never traverse the library. Its archived files can keep their original ownership.
    find "$data_dir" -xdev -exec chown -h -- "+$puid:+$pgid" {} +
    for directory in "$library_dir" "$tmp_dir" "$import_tmp_dir"; do
        [ ! -L "$directory" ] && [ -d "$directory" ] || break
        if [ "$(stat -c '%u:%g' -- "$directory" 2>/dev/null)" != "$puid:$pgid" ]; then
            chown -h -- "+$puid:+$pgid" "$directory" || :
        fi
    done
    exec setpriv --reuid="$puid" --regid="$pgid" --clear-groups /bin/sh -c \
        "$check_directories" sh "$allow_offline_library" "$data_dir" "$library_dir" "$@"
else
    exec /bin/sh -c "$check_directories" sh "$allow_offline_library" "$data_dir" "$library_dir" "$@"
fi
