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
)
makedepends=(
  'python-build'
  'python-installer'
  'python-uv-build'
)
checkdepends=(
  'python-pytest'
)
source=("$pkgname-$pkgver.tar.gz::$url/archive/refs/tags/v$pkgver.tar.gz")
sha256sums=('SKIP')

build() {
  cd "$pkgname-$pkgver"
  python -m build --wheel --no-isolation
}

check() {
  cd "$pkgname-$pkgver"
  pytest
}

package() {
  cd "$pkgname-$pkgver"
  python -m installer --destdir="$pkgdir" dist/*.whl
  install -Dm644 README.md "$pkgdir/usr/share/doc/$pkgname/README.md"
  # Uncomment if you have a LICENSE file in the repo:
  # install -Dm644 LICENSE "$pkgdir/usr/share/licenses/$pkgname/LICENSE"
}
