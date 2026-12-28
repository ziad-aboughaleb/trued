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
)
optdepends=(
  'devtools: build AUR packages in a clean chroot'
  'git: clone AUR package repositories'
)
source=("$pkgname-$pkgver.tar.gz::$url/archive/refs/tags/v$pkgver.tar.gz")
sha256sums=('e00202e2fdb6bcfe338700889a723ace9c6f016d99c4396051cda48732e5c054')

build() {
  cd "$pkgname-$pkgver"
  python -m build --wheel --no-isolation
}

check() {
  cd "$pkgname-$pkgver"
  python -m installer --destdir=test-env dist/*.whl
  local site_packages
  site_packages=$(python -c "import site; print(site.getsitepackages()[0])")
  PYTHONPATH="$PWD/test-env/$site_packages" pytest
}

package() {
  cd "$pkgname-$pkgver"
  python -m installer --destdir="$pkgdir" dist/*.whl
  install -Dm644 README.md "$pkgdir/usr/share/doc/$pkgname/README.md"
  install -Dm644 LICENSE "$pkgdir/usr/share/licenses/$pkgname/LICENSE"
}
