FROM archlinux:latest

RUN pacman -Syu --noconfirm && \
    pacman -S --noconfirm --needed \
      base-devel git curl wget ca-certificates \
      cmake meson ninja pkgconf bison flex gperf nasm perl \
      python python-mako python-packaging python-yaml itstool \
      rust clang cargo-c \
      alsa-lib appstream bubblewrap bzip2 cairo dbus expat \
      fcft fontconfig freetype2 fribidi fuse3 gdk-pixbuf2 gettext \
      glib2 glib2-devel glm graphene gtk4 gtk4-layer-shell harfbuzz hwdata \
      json-glib libarchive libassuan libcap libdisplay-info libdrm \
      libepoxy libevdev libffi libgpg-error libinput libjpeg-turbo \
      libliftoff libpciaccess libpng libseccomp libxkbcommon libxml2 \
      libxmlb libyaml lua mesa mtdev ncurses nlohmann-json openssl \
      pango pcre2 pipewire pixman seatd tllist tzdata libutf8proc \
      util-linux wayland wayland-protocols xdg-dbus-proxy xz \
      yyjson zlib zstd && \
    pacman -Scc --noconfirm

COPY yoink /usr/local/bin/yoink
RUN chmod 755 /usr/local/bin/yoink

WORKDIR /workspace
