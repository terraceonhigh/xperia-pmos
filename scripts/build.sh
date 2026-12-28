#!/usr/bin/env bash
# Build on a native Linux filesystem (including WSL2). No USB access needed.
set -euo pipefail

scripts=$(cd "$(dirname "$0")" && pwd)
if (( $# < 2 )); then
    echo "Usage: $0 LENA.zip BUILD_DIRECTORY [--development] [--aw882xx]" >&2
    exit 2
fi
profile=release
board=standard
prepare_options=()
install_options=()
pack_options=()
for option in "${@:3}"; do
    case "$option" in
        --development)
            profile=development
            install_options=(--add device-sony-pdx213-devtools-systemd)
            pack_options+=(--development)
            ;;
        --aw882xx)
            board=aw882xx
            prepare_options=(--aw882xx)
            pack_options+=(--aw882xx)
            ;;
        *) echo "Unknown option: $option" >&2; exit 2 ;;
    esac
done
echo "Building $profile with the $board device tree"
for tool in git python3 sha256sum simg2img debugfs e2fsck img2simg openssl kpartx dtc fdtput fdtget fdtoverlay; do
    command -v "$tool" >/dev/null || { echo "Missing tool: $tool" >&2; exit 1; }
done
archive=$(realpath -e "$1")
build=$(realpath -m "$2")
export PYTHONDONTWRITEBYTECODE=1
if [[ "$build" == /mnt/[a-z]/* || "$build" == *" "* ]]; then
    echo "Choose a Linux build directory without spaces, e.g. ~/pdx213-build" >&2
    exit 2
fi

# A retry must not silently build the copy staged before a local source edit.
source_digest() (
    cd "$scripts/.."
    sha256sum device/testing/*/* modem/ta-service-pdx213/* \
        scripts/{prepare,camera_modes}.py scripts/build.sh | sha256sum
)
sources=$(source_digest)

if [[ ! -e "$build" ]]; then
    mkdir -p -m 700 "$build"
    mkdir -m 700 "$build/tmp"
    export TMPDIR="$build/tmp"
    git clone --depth 1 --branch 3.13.1 https://gitlab.nura.eco/nura/pmbootstrap.git "$build/pmb"
    git clone --depth 1 --branch v26.12 https://gitlab.nura.eco/nura/pmaports.git "$build/ports"
    # pmbootstrap reads channels.cfg from origin/main even on a release branch.
    git -C "$build/ports" fetch --depth 1 origin main:refs/remotes/origin/main
    python3 "$scripts/prepare.py" "$archive" "$build/ports" "${prepare_options[@]}"

    jobs=$(nproc)
    if (( jobs > 14 )); then jobs=14; fi
    cat > "$build/pmbootstrap.cfg" <<EOF
[pmbootstrap]
aports = $build/ports
work = $build/pmbootstrap
device = sony-pdx213
ui = phosh
service_manager = systemd
jobs = $jobs
extra_space = 512
ssh_keys = False
user = user

[mirrors]
alpine = https://dl-cdn.alpinelinux.org/alpine/
pmaports = https://mirror.nura.eco/postmarketos/
systemd = https://mirror.nura.eco/postmarketos/extra-repos/systemd/
EOF
    # Match the empty work directory made by pmbootstrap 3.13.1 init.
    mkdir "$build/pmbootstrap"
    echo 9 > "$build/pmbootstrap/version"
    printf '%s\n' "$profile-$board" > "$build/variant"
    printf '%s\n' "$sources" > "$build/sources.sha256"
else
    if [[ ! -f "$build/variant" || $(cat "$build/variant") != "$profile-$board" ]]; then
        echo "Use a new directory for a different build profile or board variant." >&2
        exit 1
    fi
    if [[ ! -f "$build/sources.sha256" || $(cat "$build/sources.sha256") != "$sources" ]]; then
        echo "Staged sources differ from this checkout. Choose a new build directory." >&2
        exit 1
    fi
    echo "Resuming matching staged sources in $build."
    export TMPDIR="$build/tmp"
fi

pmb() {
    local options=()
    if (( EUID == 0 )); then options+=(--as-root); fi
    "$build/pmb/pmbootstrap.py" "${options[@]}" -c "$build/pmbootstrap.cfg" \
        -p "$build/ports" -w "$build/pmbootstrap" "$@"
}

if [[ ${PDX213_PREPARE_ONLY:-0} == 1 ]]; then
    echo "Sources staged under $build/ports/device/testing and $build/ports/modem"
    exit 0
fi

pmb kconfig check --categories community linux-sony-pdx213
pmb build --lax firmware-sony-pdx213 linux-sony-pdx213 ta-service-pdx213 \
    hexagonrpcd-sony-pdx213 device-sony-pdx213
pmb install --single-partition --filesystem ext4 --no-sparse "${install_options[@]}"
pmb export --no-install "$build/export"
python3 "$scripts/check_images.py" --profile "$profile" \
    "$build/export/boot.img" "$build/export/sony-pdx213.img"
# These are host-side image tools. They are never added to the phone's rootfs.
pmb chroot --add android-tools-avbtool,android-tools-mkdtboimg,android-tools-mkbootimg -- /bin/true
python3 "$scripts/pack.py" "$build/export" "$build/images" "${pack_options[@]}"
echo "Verified install images in $build/images. Flashing is a separate step."
