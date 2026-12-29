# Maintainer: ziad-aboughaleb <ziadaboughaleb@gmail.com>
pkgname=trued
pkgver=0.1.1
pkgrel=1
pkgdesc="Minimal, strict, drift-aware declarative system and dotfile manager for Arch Linux"
arch=('any')
url="https://github.com/ziad-aboughaleb/trued"
license=('MIT')
depends=(
  'python>=3.14'
  'python-click>=8.5.1'
  'pyalpm>=0.10.12'
  'python-zstandard>=0.26.0'
)
makedepends=(
  'python-build'
  'python-installer'
  'python-uv-build'
)
checkdepends=(
  'python-pytest'
)
optdepends=(
  'devtools: build AUR packages in a clean chroot'
  'git: clone AUR package repositories'
)
source=("$pkgname-$pkgver.tar.gz::$url/archive/refs/tags/v$pkgver.tar.gz")
sha256sums=('ea4a6fe0ddcd9e45884fde009357a2896a92b6738a800b5a3f3b4299c9dd1e4a')

build() {
  rm -rf "$srcdir/dist"
  python -m build --wheel --no-isolation -o "$srcdir/dist" "$startdir"
}

check() {
  rm -rf "$srcdir/test-env"
  python -m installer --destdir="$srcdir/test-env" "$srcdir"/dist/*.whl
  local site_packages
  site_packages=$(python -c "import site; print(site.getsitepackages()[0])")
  PYTHONPATH="$srcdir/test-env/$site_packages" pytest "$startdir"
}

package() {
  python -m installer --destdir="$pkgdir" "$srcdir"/dist/*.whl
  install -Dm644 "$startdir/README.md" "$pkgdir/usr/share/doc/$pkgname/README.md"
  install -Dm644 "$startdir/LICENSE" "$pkgdir/usr/share/licenses/$pkgname/LICENSE"
}
