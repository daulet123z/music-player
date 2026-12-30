#!/usr/bin/env bash
# Готовая папка dist/MusicPlayer (от PyInstaller) -> .deb и AppImage в dist/release.
#   bash packaging/linux.sh 0.12.140
set -euo pipefail
cd "$(dirname "$0")/.."
VERSION=$1
OUT=dist/release; mkdir -p "$OUT"
WORK=$(mktemp -d); trap 'rm -rf "$WORK"' EXIT

# --- .deb: Ubuntu, Debian, Mint ---
DEB="$WORK/deb"
mkdir -p "$DEB"/{DEBIAN,opt,usr/bin,usr/share/applications,usr/share/icons/hicolor/256x256/apps}
cp -a dist/MusicPlayer "$DEB/opt/music-player"
ln -s /opt/music-player/MusicPlayer "$DEB/usr/bin/music-player"
cp packaging/music-player.desktop "$DEB/usr/share/applications/"
cp assets/icon.png "$DEB/usr/share/icons/hicolor/256x256/apps/music-player.png"
cat > "$DEB/DEBIAN/control" <<EOF
Package: music-player
Version: $VERSION
Architecture: amd64
Maintainer: daulet123z <daulet123z@users.noreply.github.com>
Installed-Size: $(du -sk "$DEB/opt" | cut -f1)
Depends: libc6 (>= 2.35), libgl1, libegl1, ca-certificates, xdg-utils
Recommends: gnome-keyring | kwalletmanager
Section: sound
Priority: optional
Homepage: https://github.com/daulet123z/music-player
Description: Music Player
 YouTube Music, SoundCloud и Spotify в одном плеере.
EOF
chmod -R u+rwX,go+rX,go-w "$DEB"
dpkg-deb --root-owner-group -Zxz --build "$DEB" "$OUT/music-player_${VERSION}_amd64.deb"

# --- AppImage: остальные (Fedora, Arch, openSUSE…) ---
APP="$WORK/MusicPlayer.AppDir"
mkdir -p "$APP/usr/lib"
cp -a dist/MusicPlayer "$APP/usr/lib/music-player"
cp packaging/music-player.desktop "$APP/"
cp assets/icon.png "$APP/music-player.png"
cat > "$APP/AppRun" <<'EOF'
#!/bin/sh
exec "$(dirname "$(readlink -f "$0")")/usr/lib/music-player/MusicPlayer" "$@"
EOF
chmod +x "$APP/AppRun"
ARCH=x86_64 "$APPIMAGETOOL" --appimage-extract-and-run "$APP" "$OUT/MusicPlayer-$VERSION-x86_64.AppImage"
ls -la "$OUT"
