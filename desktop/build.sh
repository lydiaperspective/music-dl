#!/usr/bin/env bash
set -euo pipefail
umask 022
cd "$(dirname "$0")/.."
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
dir="$work/MusicDL.AppDir"
mkdir -p "$dir/media/bin"
cp -r app spotify_login.py desktop/{AppRun,launcher.py,music-dl.desktop,music-dl.png} "$dir/"
chmod +x "$dir/AppRun"
cp -r desktop/window "$dir/"
curl -fsSL --retry 3 https://github.com/electron/electron/releases/download/v45.8.2/electron-v45.8.2-linux-x64.zip -o "$work/electron.zip"
echo "fac4e412c83c71d4fe78c098aba46486db84e76e7511bce28dfe914ee2c737a3  $work/electron.zip" | sha256sum -c -
unzip -q "$work/electron.zip" -d "$dir/electron"
uv python install 3.12 --install-dir "$work/runtime" --no-bin
mv "$work"/runtime/cpython-3.12.*-linux-x86_64-gnu "$dir/python"
uv pip install --link-mode copy --python "$dir/python/bin/python3" --break-system-packages -r requirements.txt pip

cp desktop/package*.json "$work/"
npm ci --prefix "$work" --ignore-scripts
install "$work/node_modules/@deno/linux-x64-glibc/deno" "$dir/media/bin/"
curl -fsSL --retry 3 https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-linux64-gpl.tar.xz -o "$work/ff.tar.xz"
tar -xJf "$work/ff.tar.xz" -C "$dir/media" --strip-components=1 --wildcards '*/bin/ffmpeg' '*/bin/ffprobe' '*/LICENSE.txt'
for tool in deno ffmpeg ffprobe; do
    "$dir/media/bin/$tool" -version >/dev/null 2>&1 || "$dir/media/bin/$tool" --version
done
curl -fsSL --retry 3 https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage -o "$work/tool"
curl -fsSL --retry 3 https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64 -o "$work/runtime.bin"
chmod +x "$work/tool"
chmod -R a+rX "$dir"
ARCH=x86_64 "$work/tool" --appimage-extract-and-run --runtime-file "$work/runtime.bin" --comp zstd --mksquashfs-opt=-Xcompression-level --mksquashfs-opt=5 "$dir" MusicDL-x86_64.AppImage
