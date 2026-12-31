# License texts for the Android app's runtime

What the APK bundles that has no license file elsewhere in this repository or
the toolchain. `build.sh` puts them all in `THIRD_PARTY_NOTICES.txt`.

| File | Component | Source |
|---|---|---|
| `chaquopy-LICENSE.txt` | Chaquopy runtime | github.com/chaquo/chaquopy `LICENSE.txt` |
| `kotlin-LICENSE.txt` | Kotlin standard library | github.com/JetBrains/kotlin `license/LICENSE.txt` |
| `openssl-LICENSE.txt` | OpenSSL 3 (`libssl`, `libcrypto`, in Chaquopy's Python) | github.com/openssl/openssl `LICENSE.txt` |
| `libffi-LICENSE.txt` | libffi (in Python's `_ctypes`) | github.com/libffi/libffi `LICENSE` |
| `xz-COPYING.txt` | liblzma (in Python's `_lzma`) | github.com/tukaani-project/xz `COPYING` |
| `bzip2-LICENSE.txt` | libbzip2 (in Python's `_bz2`) | sourceware.org/git/bzip2.git `LICENSE` |
| `sqlite-NOTICE.txt` | SQLite (in Python's `sqlite3`) | public domain, sqlite.org/copyright.html |

Fetched 2026-11-30. Replace a file when its component changes license.
