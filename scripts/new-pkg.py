#!/usr/bin/env python3
"""Generate a packages/<name>/<version>/pkg.toml recipe from Void Linux templates + Arch metadata."""

import argparse
import hashlib
import json
import os
import re
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request


ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PACKAGES_DIR = os.path.join(ROOT_DIR, "packages")

VOID_SITES = {
    "SOURCEFORGE_SITE": "https://downloads.sourceforge.net/sourceforge",
    "NONGNU_SITE": "https://download.savannah.nongnu.org/releases",
    "UBUNTU_SITE": "http://archive.ubuntu.com/ubuntu/pool",
    "XORG_SITE": "https://www.x.org/releases/individual",
    "DEBIAN_SITE": "https://ftp.debian.org/debian/pool",
    "GNOME_SITE": "https://download.gnome.org/sources",
    "KERNEL_SITE": "https://www.kernel.org/pub/linux",
    "CPAN_SITE": "https://www.cpan.org/modules/by-module",
    "PYPI_SITE": "https://files.pythonhosted.org/packages/source",
    "MOZILLA_SITE": "https://ftp.mozilla.org/pub",
    "GNU_SITE": "https://ftp.gnu.org/gnu",
    "FREEDESKTOP_SITE": "https://www.freedesktop.org/software",
    "KDE_SITE": "https://download.kde.org/stable",
    "VIDEOLAN_SITE": "https://download.videolan.org/pub/videolan",
}

ARCHIVE_EXT_RE = re.compile(r"\.(tar\.(gz|xz|bz2|zst|lz)|tgz|txz|tbz2|zip)(\?.*)?$", re.I)


def fetch_text(url: str) -> str | None:
    req = urllib.request.Request(url, headers={"User-Agent": "slick-packages/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.read().decode()
    except urllib.error.HTTPError:
        return None


def fetch_arch_meta(name: str) -> dict:
    raw = fetch_text(f"https://archlinux.org/packages/search/json/?name={name}")
    if not raw:
        return {}
    data = json.loads(raw)
    results = [r for r in data.get("results", []) if r.get("pkgname") == name]
    return results[0] if results else {}


def parse_void_template(name: str) -> dict:
    txt = fetch_text(
        f"https://raw.githubusercontent.com/void-linux/void-packages/master/srcpkgs/{name}/template"
    )
    if not txt:
        return {}

    def get_var(key: str) -> str:
        m = re.search(rf'^{key}=(?:"([^"]*)"|\'([^\']*)\'|([^\s#]+))', txt, re.M)
        if not m:
            return ""
        return next((g for g in m.groups() if g is not None), "").strip()

    ver = get_var("version")
    pkgname = get_var("pkgname") or name

    env = dict(VOID_SITES)
    for m in re.finditer(r'^([A-Za-z_][A-Za-z0-9_]*)=(?:"([^"]*)"|\'([^\']*)\'|([^\s#]+))', txt, re.M):
        k = m.group(1)
        v = next((g for g in m.groups()[1:] if g is not None), "").strip()
        if k not in env and k not in {"distfiles", "checksum", "depends", "configure_args", "short_desc"}:
            env[k] = v
    env["version"] = ver
    env["pkgname"] = pkgname

    def expand(val: str) -> str:
        if "." in ver:
            val = val.replace("${version%.*}", ".".join(ver.split(".")[:2]))
            val = val.replace("${version%%.*}", ver.split(".")[0])
        for k, v in sorted(env.items(), key=lambda item: -len(item[0])):
            val = val.replace(f"${{{k}}}", v).replace(f"${k}", v)
        return val

    dist_raw = expand(get_var("distfiles"))
    dist_url = dist_raw.split()[0] if dist_raw else ""
    checksum = get_var("checksum").split()[0] if get_var("checksum") else ""
    if not re.fullmatch(r"[0-9a-fA-F]{64}", checksum):
        checksum = ""

    configure_args = re.sub(r"\$\(vopt_[^)]*\)", "", expand(get_var("configure_args")))
    configure_args = " ".join(configure_args.split())

    return {
        "version": ver,
        "short_desc": get_var("short_desc"),
        "build_style": get_var("build_style"),
        "configure_args": configure_args,
        "distfiles": dist_url,
        "checksum": checksum,
        "depends": expand(get_var("depends")).split(),
        "has_custom_build": bool(re.search(r"^(do_build|do_install)\s*\(\)", txt, re.M)),
    }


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
        "glib": "glib",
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
    out = ["glibc"] if "glibc" in known else []
    for d in raw_deps:
        base = re.split(r"[<>=:]", d)[0]
        mapped = alias.get(base, base)
        if mapped in known and mapped not in out:
            out.append(mapped)
    return out


def download_and_inspect(url: str, extra_args: str = "", build_style: str = "") -> tuple[str, str, str]:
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
        subfiles = set()
        try:
            with tarfile.open(tmp_path, "r:*") as tf:
                names = tf.getnames()
                if names:
                    top_dir = names[0].split("/")[0]
                for n in names:
                    parts = n.split("/")
                    if len(parts) == 2:
                        files.add(parts[1])
                    elif len(parts) == 3:
                        subfiles.add(f"{parts[1]}/{parts[2]}")
        except tarfile.TarError:
            pass

        args_suffix = f" {extra_args}" if extra_args else ""
        if build_style == "meson" or "meson.build" in files:
            build_tpl = (
                f"cd {top_dir}\n"
                f"meson setup build --prefix=/usr --buildtype=release{args_suffix}\n"
                "ninja -C build\n"
                'DESTDIR="$PKG_DIR" ninja -C build install'
            )
        elif build_style == "cmake" or "CMakeLists.txt" in files:
            build_tpl = (
                f"cd {top_dir}\n"
                f"cmake -B build -G Ninja -DCMAKE_INSTALL_PREFIX=/usr -DCMAKE_BUILD_TYPE=Release{args_suffix}\n"
                "cmake --build build\n"
                'DESTDIR="$PKG_DIR" cmake --install build'
            )
        elif build_style == "cargo" or "Cargo.toml" in files:
            build_tpl = (
                f"cd {top_dir}\n"
                f"cargo build --release --locked{args_suffix}\n"
                'install -Dm755 target/release/<BIN> "$PKG_DIR/usr/bin/<BIN>"'
            )
        elif build_style == "gnu-configure" or "configure" in files or "configure.ac" in files:
            cfg = f"./configure --prefix=/usr{args_suffix}"
            if "configure" not in files and "configure.ac" in files:
                cfg = f"autoreconf -fi && {cfg}"
            build_tpl = (
                f"cd {top_dir}\n"
                f"{cfg}\n"
                "make -j$(nproc)\n"
                'make DESTDIR="$PKG_DIR" install'
            )
        elif (
            "unix/Makefile" in subfiles
            and not any(m in files for m in ("Makefile", "makefile", "GNUmakefile"))
        ):
            build_tpl = (
                f"cd {top_dir or '<SRC_DIR>'}\n"
                "make -j$(nproc) -f unix/Makefile generic\n"
                'make PREFIX=/usr DESTDIR="$PKG_DIR" -f unix/Makefile install'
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


def validate_pkg_toml(text: str, require_source: bool = True) -> list[str]:
    errors = []
    for bad in ("<FILL_SHA256>", "<FILL_TARBALL_URL>", "<SRC_DIR>", "$(vopt_"):
        if bad in text:
            errors.append(f"contains '{bad}'")
    for m in re.finditer(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", text):
        var = m.group(1)
        if var in VOID_SITES or var in {"version", "pkgname"} or var.startswith("XBPS_"):
            errors.append(f"unresolved Void variable '${{{var}}}'")
    url_m = re.search(r'^source_url\s*=\s*"([^"]+)"', text, re.M)
    if url_m:
        url = url_m.group(1)
        if url != "none" and not ARCHIVE_EXT_RE.search(url):
            errors.append("source_url does not point to a source archive")
        elif url == "none" and require_source:
            errors.append("source_url cannot be 'none'")
    elif require_source:
        errors.append("source_url is missing")
    return errors


def check_all_packages() -> int:
    failed = 0
    for root, _, filenames in os.walk(PACKAGES_DIR):
        for fn in filenames:
            if fn != "pkg.toml":
                continue
            path = os.path.join(root, fn)
            with open(path, encoding="utf-8") as f:
                errs = validate_pkg_toml(f.read(), require_source=False)
            if errs:
                rel = os.path.relpath(path, ROOT_DIR)
                print(f"INVALID {rel}: {'; '.join(errs)}", file=sys.stderr)
                failed += 1
    if not failed:
        print("All pkg.toml files passed validation.")
    return 1 if failed else 0


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Create a pkg.toml recipe from Void Linux template + Arch metadata"
    )
    ap.add_argument("name", nargs="?", help="Package name (e.g. jq, ripgrep, tmux)")
    ap.add_argument("--void-name", help="Override Void template name (e.g. fish-shell)")
    ap.add_argument("--version", help="Override version")
    ap.add_argument("--url", help="Override source tarball URL")
    ap.add_argument("--force", action="store_true", help="Overwrite existing pkg.toml")
    ap.add_argument("--check", action="store_true", help="Validate all existing pkg.toml files")
    args = ap.parse_args()

    if args.check:
        return check_all_packages()
    if not args.name:
        ap.error("the following arguments are required: name (or use --check)")

    void_name = args.void_name or args.name
    void = parse_void_template(void_name)
    arch = fetch_arch_meta(args.name)
    if void:
        print(f"Found Void template: {void_name} {void.get('version', '')} (style: {void.get('build_style') or 'auto'})")
    if arch:
        print(f"Found Arch metadata: {arch['pkgname']} {arch['pkgver']}")

    desc = void.get("short_desc") or arch.get("pkgdesc") or f"{args.name} package"
    deps = map_deps(arch.get("depends", []) + void.get("depends", []))
    src_url = args.url or void.get("distfiles") or ""

    if not src_url:
        print(
            f"Error: no source tarball URL found for '{args.name}'. Pass --url <tarball_url> or --void-name <void_pkg>.",
            file=sys.stderr,
        )
        return 1
    if not ARCHIVE_EXT_RE.search(src_url):
        print(
            f"Error: source URL does not look like a source archive: {src_url}",
            file=sys.stderr,
        )
        return 1

    print(f"Downloading {src_url}...")
    sha, top_dir, build_cmd = download_and_inspect(
        src_url,
        extra_args=void.get("configure_args", ""),
        build_style=void.get("build_style", ""),
    )
    url_ver = None
    for cand in (top_dir, os.path.basename(src_url)):
        m = re.search(r"[-_v](\d+(?:\.\d+)+)", cand)
        if m:
            url_ver = m.group(1)
            break
    version = args.version or (void.get("version") if not args.url else None) or url_ver or arch.get("pkgver") or "1.0.0"

    if void and (not void.get("build_style") or void.get("has_custom_build")):
        print("WARNING: Void template uses custom do_build/do_install — verify build commands in pkg.toml!", file=sys.stderr)
    if void and fetch_text(f"https://github.com/void-linux/void-packages/tree/master/srcpkgs/{void_name}/patches"):
        print("WARNING: Void template has patches/ — build may need distribution patches or older C standard.", file=sys.stderr)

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
    errs = validate_pkg_toml(toml)
    if errs:
        print(f"Error: generated pkg.toml failed validation: {'; '.join(errs)}", file=sys.stderr)
        return 1

    with open(out_file, "w") as f:
        f.write(toml)
    print(f"Created {out_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
