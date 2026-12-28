#!/usr/bin/env bash
set -euo pipefail

VERSION="${1:?Usage: $0 <version>}"

sed -i -E "s/^pkgver=.*/pkgver=${VERSION}/" PKGBUILD
sed -i -E "s/^pkgrel=.*/pkgrel=1/" PKGBUILD

rm -f *.tar.gz *.tar.xz *.tar.zst

updpkgsums
makepkg --printsrcinfo > .SRCINFO

git add PKGBUILD .SRCINFO
if git diff --cached --quiet; then
  echo "No changes to commit."
else
  git commit -m "chore: bump PKGBUILD to ${VERSION}"
  git push
fi