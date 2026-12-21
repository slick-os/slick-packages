#!/usr/bin/env python3
"""Generate a packages/<name>/<version>/pkg.toml recipe using Arch metadata and tarball inspection."""

import argparse
import hashlib
import json
import os
import re
import sys
import tarfile
import tempfile
import urllib.request


ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PACKAGES_DIR = os.path.join(ROOT_DIR, "packages")


def fetch_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "slick-packages/1.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode())


def fetch_arch_meta(name: str) -> dict:
    data = fetch_json(f"https://archlinux.org/packages/search/json/?name={name}")
    results = [r for r in data.get("results", []) if r.get("pkgname") == name]
    return results[0] if results else {}


def map_deps(raw_deps: list[str]) -> list[str]:
    known = set(os.listdir(PACKAGES_DIR)) if os.path.isdir(PACKAGES_DIR) else set()
    alias = {
        "systemd-libs": "systemd-libs",
        "libudev": "systemd-libs",
        "zlib": "zlib",
        "xz": "xz",
        "zstd": "zstd",
        "openssl": "openssl",
        "curl": "curl",
        "glib2": "glib",
        "glibc": "glibc",
        "gcc-libs": "gcc-libs",
        "ncurses": "ncurses",
        "readline": "readline",
        "pcre2": "pcre2",
        "bzip2": "bzip2",
        "lz4": "lz4",
        "expat": "expat",
        "libxml2": "libxml2",
        "libyaml": "libyaml",
        "libffi": "libffi",
        "dbus": "dbus",
        "wayland": "wayland",
        "gtk4": "gtk4",
        "gtk4-layer-shell": "gtk4-layer-shell",
        "pango": "pango",
        "cairo": "cairo",
        "gdk-pixbuf2": "gdk-pixbuf",
    }
    out = []
    for d in raw_deps:
        base = re.split(r"[<>=:]", d)[0]
        mapped = alias.get(base, base)
        if mapped in known and mapped not in out:
            out.append(mapped)
    return out


def download_and_inspect(url: str) -> tuple[str, str, str]:
    with tempfile.NamedTemporaryFile(delete=False) as tmp:
        tmp_path = tmp.name
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "slick-packages/1.0"})
        h = hashlib.sha256()
        with urllib.request.urlopen(req, timeout=60) as r, open(tmp_path, "wb") as f:
            while chunk := r.read(65536):
                h.update(chunk)
                f.write(chunk)
        sha = h.hexdigest()

        top_dir = ""
        files = set()
        try:
            with tarfile.open(tmp_path, "r:*") as tf:
                names = tf.getnames()
                if names:
                    top_dir = names[0].split("/")[0]
                for n in names:
                    parts = n.split("/")
                    if len(parts) == 2:
                        files.add(parts[1])
        except tarfile.TarError:
            pass

        if "meson.build" in files:
            build_tpl = (
                f"cd {top_dir}\n"
                'meson setup build --prefix=/usr --buildtype=release\n'
                "ninja -C build\n"
                'DESTDIR="$PKG_DIR" ninja -C build install'
            )
        elif "CMakeLists.txt" in files:
            build_tpl = (
                f"cd {top_dir}\n"
                "cmake -B build -G Ninja -DCMAKE_INSTALL_PREFIX=/usr -DCMAKE_BUILD_TYPE=Release\n"
                "cmake --build build\n"
                'DESTDIR="$PKG_DIR" cmake --install build'
            )
        elif "Cargo.toml" in files:
            build_tpl = (
                f"cd {top_dir}\n"
                "cargo build --release --locked\n"
                'install -Dm755 target/release/<BIN> "$PKG_DIR/usr/bin/<BIN>"'
            )
        elif "configure" in files or "configure.ac" in files:
            cfg = "./configure --prefix=/usr" if "configure" in files else "autoreconf -fi && ./configure --prefix=/usr"
            build_tpl = (
                f"cd {top_dir}\n"
                f"{cfg}\n"
                "make -j$(nproc)\n"
                'make DESTDIR="$PKG_DIR" install'
            )
        else:
            build_tpl = (
                f"cd {top_dir or '<SRC_DIR>'}\n"
                "make PREFIX=/usr -j$(nproc)\n"
                'make PREFIX=/usr DESTDIR="$PKG_DIR" install'
            )
        return sha, top_dir, build_tpl
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def main() -> int:
    ap = argparse.ArgumentParser(description="Create a pkg.toml recipe from Arch metadata + tarball")
    ap.add_argument("name", help="Package name (e.g. jq, ripgrep, tmux)")
    ap.add_argument("--version", help="Override version (defaults to Arch pkgver)")
    ap.add_argument("--url", help="Source tarball URL (downloads to compute sha256 & detect build system)")
    ap.add_argument("--force", action="store_true", help="Overwrite existing pkg.toml")
    args = ap.parse_args()

    meta = fetch_arch_meta(args.name)
    if meta:
        print(f"Found Arch package: {meta['pkgname']} {meta['pkgver']} ({meta.get('url', '')})")
    else:
        print(f"Warning: '{args.name}' not found in Arch repo API; using defaults.")

    desc = meta.get("pkgdesc") or f"{args.name} package"
    deps = map_deps(meta.get("depends", []))

    if args.url:
        print(f"Downloading {args.url}...")
        sha, top_dir, build_cmd = download_and_inspect(args.url)
        src_url = args.url
        url_ver = None
        for cand in (top_dir, os.path.basename(args.url)):
            m = re.search(r"[-_v](\d+(?:\.\d+)+)", cand)
            if m:
                url_ver = m.group(1)
                break
        version = args.version or url_ver or meta.get("pkgver") or "1.0.0"
    else:
        version = args.version or meta.get("pkgver") or "1.0.0"
        sha = "<FILL_SHA256>"
        src_url = meta.get("url") or "<FILL_TARBALL_URL>"
        build_cmd = (
            f"cd {args.name}-{version}\n"
            "./configure --prefix=/usr\n"
            "make -j$(nproc)\n"
            'make DESTDIR="$PKG_DIR" install'
        )

    out_dir = os.path.join(PACKAGES_DIR, args.name, version)
    out_file = os.path.join(out_dir, "pkg.toml")
    if os.path.exists(out_file) and not args.force:
        print(f"Error: {out_file} already exists (use --force to overwrite).", file=sys.stderr)
        return 1

    os.makedirs(out_dir, exist_ok=True)
    deps_str = ", ".join(f'"{d}"' for d in deps)
    toml = (
        f'name = "{args.name}"\n'
        f'version = "{version}"\n'
        f'arch = "x86_64"\n'
        f'description = "{desc.replace(chr(34), chr(39))}"\n'
        f'deps = [{deps_str}]\n'
        f'makedeps = []\n'
        f'source_url = "{src_url}"\n'
        f'sha256 = "{sha}"\n\n'
        f'build = """\n{build_cmd}\n"""\n'
    )
    with open(out_file, "w") as f:
        f.write(toml)
    print(f"Created {out_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
