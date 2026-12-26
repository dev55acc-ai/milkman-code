#!/bin/bash
# Build the MilkMan Rattle TUI into a native x86-64 Linux ELF.
# Uses an unofficial prebuilt Rattle compiler (commit 3237c14) and --unproved.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/.." && pwd)
out=${1:-$here/milkman-rattle}
work=$here/build
toolchain=${RATTLE_TOOLCHAIN:-$here/.toolchain}

archive_url=https://github.com/oh-meh/rattle-unofficial-build/releases/download/3237c14-1/rattle-3237c14-x86_64-linux.tar.gz
archive_sha=4d1c2af7b9edb14b70ed5a2db8db6e2b75b8c9723425e0686201b0b14277f7ad
compiler_sha=f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0

need() {
  command -v "$1" >/dev/null 2>&1 || {
    echo "missing $1" >&2
    exit 1
  }
}

need curl
need tar
need sha256sum
need cc
need gcc

if [ ! -x "$toolchain/bin/rattle" ]; then
  mkdir -p "$toolchain"
  tmp=$(mktemp -d)
  echo "downloading unofficial Rattle toolchain 3237c14"
  curl -fsSL "$archive_url" -o "$tmp/rattle.tar.gz"
  echo "$archive_sha  $tmp/rattle.tar.gz" | sha256sum -c -
  tar -xzf "$tmp/rattle.tar.gz" -C "$tmp"
  rm -rf "$toolchain"
  mv "$tmp/rattle" "$toolchain"
  rm -rf "$tmp"
fi

echo "$compiler_sha  $toolchain/bin/rattle" | sha256sum -c -

R=$toolchain/bin/rattle
L=$toolchain/lib
LIBS=core,os,access,heap,global,alloc,std
SRC=$here/src/main.rt

rm -rf "$work"
mkdir -p "$work"
cd "$work"

iface_flags=()
for c in core os access heap global alloc std; do
  iface_flags+=(--interface "$L/$c.rti" --codegen-interface "$L/$c.rtc")
done

echo "compiling rattle crate milkman (unproved)"
$R interface "$SRC" --crate-name milkman --output milkman.rti \
  --library-crates "$LIBS" \
  --interface "$L/core.rti" --interface "$L/os.rti" --interface "$L/access.rti" \
  --interface "$L/heap.rti" --interface "$L/global.rti" --interface "$L/alloc.rti" \
  --interface "$L/std.rti"

$R codegen-interface "$SRC" --crate-name milkman --output milkman.rtc \
  --library-crates "$LIBS" "${iface_flags[@]}"

$R bodies "$SRC" --crate-name milkman --output milkman.rtb \
  --library-crates "$LIBS" "${iface_flags[@]}"

$R export milkman.rtb --crate-name milkman --output milkman.rtg --library-crates "$LIBS"

exports=()
objects=()
for c in core os access heap global alloc std; do
  exports+=("$L/$c.rtg")
  objects+=("$L/$c.rto")
done

$R object milkman.rtb "${exports[@]}" --crate-name milkman --output milkman.rto \
  --library-crates "$LIBS"

$R imports milkman.rto --crate-name milkman --output imports.o --library-crates "$LIBS"

echo "compiling the C runtime"
objs=()
for c in "$here"/runtime/*.c; do
  o=$work/$(basename "$c" .c).o
  cc -std=c11 -O2 -Wall -Wextra -fstack-protector-strong -c "$c" -o "$o"
  objs+=("$o")
done
cc imports.o "${objs[@]}" -lm -o image

$R link milkman.rto "${objects[@]}" --unproved --crate-name milkman --output "$out" \
  --image "$work/image" --library-crates "$LIBS"

chmod +x "$out"
echo "built $out"
file "$out"
ls -l "$out"
