#!/usr/bin/env bash
# Bring a fresh clone to a runnable SG13CMOS5L simulation state (issue #2):
# the pinned PDK (both trees from one commit), ngspice, and the six OSDI
# models. Everything lands in this checkout (pdks/, .cache/); nothing is
# installed on the host. Idempotent.
#
#   scripts/setup-env.sh
#   source .cache/env.sh
#
# Linux x86_64 (the pinned openvaf-r binary). Needs python3, curl, tar; make,
# gcc, bison and flex only when ngspice has to be built.
#   SETUP_JOBS=N          ngspice build parallelism (default 2)
#   SETUP_BUILD_NGSPICE=1 build the pinned ngspice even if PATH has a new one
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CACHE="${ROOT:?}/.cache"
DL="$CACHE/downloads"
PDK_ROOT_DIR="$ROOT/pdks/ihp-open-pdk"

die() { echo "setup-env: error: $*" >&2; exit 1; }
log() { echo "setup-env: $*"; }

json_get() {
    python3 -I -c 'import json,sys
v = json.load(open(sys.argv[1]))
for k in sys.argv[2].split("."): v = v[k]
print("\n".join(v) if isinstance(v, list) else v)' "$1" "$2"
}

# fetch_verified <url> <sha256> <dest>: nothing unverified is left at <dest>.
fetch_verified() {
    local url="$1" want="$2" dest="$3"
    if [[ -f "$dest" ]] && echo "$want  $dest" | sha256sum --check --status; then return 0; fi
    log "downloading $url"
    curl -fsSL --retry 3 -o "$dest.part" "$url" || die "download failed: $url"
    echo "$want  $dest.part" | sha256sum --check --status \
        || { rm -f "${dest:?}.part"; die "checksum mismatch for $url (expected $want)"; }
    mv "$dest.part" "$dest"
}

for t in python3 curl tar sha256sum; do command -v "$t" >/dev/null || die "missing tool: $t"; done
[[ "$(uname -s)-$(uname -m)" == "Linux-x86_64" ]] || die "only Linux x86_64 is supported"
mkdir -p "$DL"

# 1. PDK: one tarball, two trees.
PDK_JSON="$ROOT/sim/pdk.json"
COMMIT="$(json_get "$PDK_JSON" source.commit)"
VARIANT="$(json_get "$PDK_JSON" default_variant)"
SIBLING="$(json_get "$PDK_JSON" sibling_variant)"
installed() { [[ -f "$PDK_ROOT_DIR/$1/.fetched-version" && "$(cat "$PDK_ROOT_DIR/$1/.fetched-version")" == "$COMMIT" ]]; }
if ! { installed "$VARIANT" && installed "$SIBLING"; }; then
    tarball="$DL/IHP-Open-PDK-$COMMIT.tar.gz"
    fetch_verified "$(json_get "$PDK_JSON" source.tarball_url)" \
        "$(json_get "$PDK_JSON" source.tarball_sha256)" "$tarball"
    log "extracting $SIBLING and $VARIANT @ ${COMMIT:0:12}"
    rm -rf "${PDK_ROOT_DIR:?}/${VARIANT:?}" "${PDK_ROOT_DIR:?}/${SIBLING:?}"
    mkdir -p "$PDK_ROOT_DIR"
    tar -xzf "$tarball" -C "$PDK_ROOT_DIR" --strip-components=1 \
        "IHP-Open-PDK-$COMMIT/$SIBLING" "IHP-Open-PDK-$COMMIT/$VARIANT"
    # Written last, so an interrupted extraction is redone.
    echo "$COMMIT" >"$PDK_ROOT_DIR/$SIBLING/.fetched-version"
    echo "$COMMIT" >"$PDK_ROOT_DIR/$VARIANT/.fetched-version"
fi
PDK="$PDK_ROOT_DIR/$VARIANT"
dangling="$(find "$PDK/libs.tech/ngspice" "$PDK/libs.tech/verilog-a" -xtype l)"
[[ -z "$dangling" ]] || die "links that point at nothing:
$dangling"

# 2. ngspice: PATH's when new enough, else the pinned build in .cache/.
TOOLS_JSON="$ROOT/sim/setup-tools.json"
FLOOR="$(json_get "$ROOT/sim/toolchain.json" ngspice_min_major)"
NG_VER="$(json_get "$TOOLS_JSON" ngspice.version)"
NG_PREFIX="$CACHE/ngspice-$NG_VER"
ng_major() { "$1" --version 2>/dev/null | sed -n 's/.*ngspice-\([0-9][0-9]*\).*/\1/p' | head -1; }
ng_ok() { local m; [[ -n "$1" && -x "$1" ]] && m="$(ng_major "$1")" && [[ -n "$m" && "$m" -ge "$FLOOR" ]]; }
NGSPICE="$NG_PREFIX/bin/ngspice"
if ! ng_ok "$NGSPICE"; then
    host="$(command -v ngspice || true)"
    if [[ "${SETUP_BUILD_NGSPICE:-0}" != 1 ]] && ng_ok "$host"; then
        NGSPICE="$host"
    else
        for t in make gcc bison flex; do command -v "$t" >/dev/null || die "missing build tool: $t"; done
        src="$DL/ngspice-$NG_VER.tar.gz"
        fetch_verified "$(json_get "$TOOLS_JSON" ngspice.tarball_url)" \
            "$(json_get "$TOOLS_JSON" ngspice.tarball_sha256)" "$src"
        bld="$CACHE/ngspice-build"; rm -rf "${CACHE:?}/ngspice-build"; mkdir -p "$bld"
        tar -xzf "$src" -C "$bld"
        log "building ngspice-$NG_VER (log: $bld/build.log)"
        ( cd "$bld/ngspice-$NG_VER" \
            && ./configure --prefix="$NG_PREFIX" --with-x=no --with-readline=no \
                   --enable-xspice --enable-osdi --disable-debug \
            && nice make -j"${SETUP_JOBS:-2}" && make install ) >"$bld/build.log" 2>&1 \
            || die "ngspice build failed; see $bld/build.log"
    fi
fi
ng_ok "$NGSPICE" || die "no ngspice >= $FLOOR"
log "ngspice-$(ng_major "$NGSPICE") ($NGSPICE)"

# 3. openvaf-r, then the OSDI models compiled from the pinned tree. Models
# built by another compiler or from another tree are rebuilt.
OVA_TAG="$(json_get "$TOOLS_JSON" openvaf.tag)"
OVA_DIR="$CACHE/openvaf-r-$OVA_TAG"
if [[ ! -f "$OVA_DIR/.complete" ]]; then
    src="$DL/openvaf-r-$OVA_TAG.tar.gz"
    fetch_verified "$(json_get "$TOOLS_JSON" openvaf.tarball_url)" \
        "$(json_get "$TOOLS_JSON" openvaf.tarball_sha256)" "$src"
    rm -rf "${CACHE:?}/openvaf-r-${OVA_TAG:?}"; mkdir -p "$OVA_DIR"
    tar -xzf "$src" -C "$OVA_DIR"
    touch "$OVA_DIR/.complete"
fi
OVA_BIN="$(find "$OVA_DIR" -type f -name openvaf-r | head -1)"
[[ -n "$OVA_BIN" ]] || die "no openvaf-r binary in the downloaded archive"

OSDI_DIR="$PDK/libs.tech/ngspice/osdi"
mapfile -t MODELS < <(json_get "$PDK_JSON" osdi)
[[ "${#MODELS[@]}" -gt 0 ]] || die "sim/pdk.json osdi is empty"
stamp="$OSDI_DIR/.built-with"
build=0
[[ -f "$stamp" && "$(cat "$stamp")" == "$COMMIT $OVA_TAG" ]] || build=1
for m in "${MODELS[@]}"; do [[ -f "$PDK/$m" ]] || build=1; done
if [[ $build == 1 ]]; then
    log "compiling OSDI models with openvaf-r $OVA_TAG"
    rm -f "${OSDI_DIR:?}/.built-with"
    for m in "${MODELS[@]}"; do rm -f "${PDK:?}/${m:?}"; done
    ( cd "$PDK/libs.tech/verilog-a" \
        && PATH="$(dirname "$OVA_BIN"):$PATH" bash ./openvaf-compile-va.sh ) \
        || die "OSDI build failed"
fi
for m in "${MODELS[@]}"; do
    [[ -f "$PDK/$m" ]] || die "OSDI model not built: $m"
    deck="$(mktemp --suffix=.cir)"
    # pre_osdi splits its operand on whitespace: load by bare file name from
    # the module's directory, so the checkout path never reaches ngspice.
    printf '* osdi load check\n.control\npre_osdi ./%s\nquit\n.endc\n.end\n' "$(basename "$m")" >"$deck"
    out="$(cd "$(dirname "$PDK/$m")" && "$NGSPICE" -b "$deck" 2>&1)" || { rm -f "${deck:?}"; die "ngspice failed on $m: $out"; }
    rm -f "${deck:?}"
    if grep -qiE "error|only supports OSDI|couldn't|undefined symbol" <<<"$out"; then
        die "ngspice cannot load $m: $out"
    fi
    log "OSDI ok: $(basename "$m")"
done
echo "$COMMIT $OVA_TAG" >"$stamp"

cat >"$CACHE/env.sh" <<ENV
# Generated by scripts/setup-env.sh.
export PDK_ROOT="$PDK_ROOT_DIR"
export PDK="$VARIANT"
export PATH="$(dirname "$NGSPICE"):$(dirname "$OVA_BIN"):\$PATH"
ENV
log "done. Next: source .cache/env.sh"
