# Maintainer: ziad-aboughaleb <ziadaboughaleb@gmail.com>
pkgname=trued
pkgver=0.1.0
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
  'python-hypothesis'
)
optdepends=(
  'devtools: build AUR packages in a clean chroot'
  'git: clone AUR package repositories'
)
source=("$pkgname-$pkgver.tar.gz::$url/archive/refs/tags/v$pkgver.tar.gz")
sha256sums=('7c27430b4698c8e0f24558cf121e4e6b21d834dd3a9ca35f7ac94d4a2ec384e1')

build() {
  rm -rf "$srcdir/dist"
  python -m build --wheel --no-isolation -o "$srcdir/dist" "$srcdir/$pkgname-$pkgver"
}

check() {
  rm -rf "$srcdir/test-env"
  python -m installer --destdir="$srcdir/test-env" "$srcdir"/dist/*.whl
  local site_packages
  site_packages=$(python -c "import site; print(site.getsitepackages()[0])")
  PYTHONPATH="$srcdir/test-env/$site_packages" pytest "$srcdir/$pkgname-$pkgver/tests"
}

package() {
  python -m installer --destdir="$pkgdir" "$srcdir"/dist/*.whl
  install -Dm644 "$srcdir/$pkgname-$pkgver/README.md" "$pkgdir/usr/share/doc/$pkgname/README.md"
  install -Dm644 "$srcdir/$pkgname-$pkgver/LICENSE" "$pkgdir/usr/share/licenses/$pkgname/LICENSE"
}
