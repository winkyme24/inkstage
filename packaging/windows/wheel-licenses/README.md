# Native components in the pinned Windows wheels

The native-file inventory points to the notices supplied by the wheel and the
additional notices below. This table describes the Windows x64 wheels in the
server lockfile.

| Wheel | Bundled component | Provenance |
| --- | --- | --- |
| cryptography 49.0.0 | OpenSSL 4.0.1 | [Wheel changelog](https://cryptography.io/en/49.0.0/changelog/) and the wheel's OpenSSL version. [Upstream licence](https://github.com/openssl/openssl/blob/openssl-4.0.1/LICENSE.txt). |
| cffi 2.1.1 | Vendored x86/x64 libffi from the CPython distribution | The `src/c/libffi_x86_x64` files and build recipe in the [cffi source release](https://pypi.org/project/cffi/2.1.1/#files) supply the copyright and permission notices. The vendor tree does not identify a standalone libffi release. |
| PyYAML 6.0.4 | LibYAML 0.2.6 | [Wheel release notes](https://github.com/yaml/pyyaml/releases/tag/6.0.4) and the wheel's LibYAML version. [Upstream licence](https://github.com/yaml/libyaml/blob/0.2.6/License). |
| argon2-cffi-bindings 26.2.0 | Vendored Argon2, including its reference dependencies | `extras/libargon2/LICENSE` in the [bindings source release](https://pypi.org/project/argon2-cffi-bindings/26.2.0/#files). |

The cryptography, jiter, and pydantic-core source releases include Cargo
lockfiles. The wheels do not include a link map identifying the exact retained
Rust crates, features, compiler runtime objects, or their separate notices. The
shipped wheel notices and the table above are the verified inventory.
