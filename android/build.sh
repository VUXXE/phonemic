#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
sdk=${SDK:-"$HOME/.cache/phonemic/sdk"}
tools="$sdk/build-tools/35.0.0"
platform="$sdk/platforms/android-35/android.jar"
keydir="${XDG_DATA_HOME:-$HOME/.local/share}/phonemic/signing"
mkdir -p build "$keydir"
chmod 700 "$keydir"
tmp=$(mktemp -d build/apk.XXXXXXXX)
trap 'rm -rf "$tmp"' EXIT
"$tools/aapt2" compile --dir android/res -o "$tmp/res.zip"
"$tools/aapt2" link --manifest android/AndroidManifest.xml -I "$platform" \
    --java "$tmp" -o "$tmp/base.apk" "$tmp/res.zip"
javac --release 11 -encoding UTF-8 -classpath "$platform" -d "$tmp/classes" \
    "$tmp/io/phonemic/R.java" android/src/io/phonemic/*.java
"$tools/d8" --lib "$platform" --min-api 28 --output "$tmp" "$tmp"/classes/io/phonemic/*.class
jar uf "$tmp/base.apk" -C "$tmp" classes.dex
"$tools/zipalign" -f 4 "$tmp/base.apk" "$tmp/aligned.apk"
if [[ ! -e "$keydir/phonemic.p12" ]]; then
    (umask 077; openssl rand -hex 32 > "$keydir/password")
    keytool -genkeypair -alias phonemic -keystore "$keydir/phonemic.p12" \
        -storepass:file "$keydir/password" -keyalg RSA -keysize 3072 -validity 10000 -dname 'CN=Phonemic'
fi
"$tools/apksigner" sign --ks "$keydir/phonemic.p12" --ks-pass "file:$keydir/password" \
    --out build/Phonemic.apk "$tmp/aligned.apk"
"$tools/apksigner" verify --verbose build/Phonemic.apk
