# Building Redis 8.x with modules on RHEL 8.10

Applies to `redis-8.12.2.tar.gz` (release tarball, modules bundled). Covers
RedisJSON, RediSearch, RedisBloom, RedisTimeSeries and the in-tree vector sets.

Verified by a full build in a clean AlmaLinux 8.10 container (binary-compatible
with RHEL 8.10), aarch64. Not yet run on x86_64 or on real RHEL.
Plain Redis core without modules only needs `gcc gcc-c++ make tar`.
Everything below is only for builds that include the modules.

## 0. Every build (with or without modules): core tools

paredicma checks these before ANY compile, on this server and, when "Compile on each server" is on, on every
cluster server (the same probe as the module check, run locally or over SSH). It prints the install command for the
detected OS.

| Needed | RHEL / Rocky / Alma (dnf) | Debian / Ubuntu (apt) | macOS |
|---|---|---|---|
| `gcc`, `g++`, `make` | `gcc gcc-c++ make` | `build-essential` | `xcode-select --install` |
| `tar` | `tar` | `tar` | preinstalled |
| `rsync` (warning only: copying binaries between servers) | `rsync` | `rsync` | preinstalled |
| a writable build directory (`redisBinaryBase`) with about 2 GB free | | | |

A build without modules needs nothing else and no internet access. The sections below are the extra tools for
the Redis 8 modules.

## 1. Repositories

- CodeReady Builder: `codeready-builder-for-rhel-8-x86_64-rpms`
  (AlmaLinux/Rocky: `powertools`)
- EPEL (`epel-release`). Installed during the test, but not tested whether it is
  strictly required.

## 2. Packages (dnf)

```sh
sudo dnf install -y \
  gcc-toolset-13-gcc gcc-toolset-13-gcc-c++ gcc-toolset-13-libatomic-devel \
  make git tar xz which curl wget \
  openssl-devel systemd-devel zlib-devel bzip2-devel libffi-devel \
  python3.11 python3.11-pip python3.11-devel \
  autoconf automake libtool \
  clang-21.1.8 lld-21.1.8 llvm-21.1.8
```

Why each group is needed:

| Package(s) | Reason |
|---|---|
| `gcc-toolset-13-*` | Base gcc 8.5 is too old (RediSearch needs gcc >= 10). Put `/opt/rh/gcc-toolset-13/root/usr/bin` first on PATH. |
| `python3.11` | A `python3` must exist. A clean EL8 has none and the RedisJSON/TimeSeries builds fail with "Cannot find python3 interpreter". Select it with `sudo alternatives --set python3 /usr/bin/python3.11`. Default 3.6 not tested. |
| `python3.11-pip` | Needed to install cmake (section 3). |
| `autoconf automake libtool` | RedisTimeSeries builds bundled libevent from source (`aclocal: command not found` otherwise). |
| `clang-21.1.8 lld-21.1.8 llvm-21.1.8` | RediSearch cross-language LTO needs clang with the same LLVM major version as Rust (Rust 1.94 = LLVM 21). **Pin the exact version**: the `llvm-toolset` module is one rolling stream and a plain `dnf install clang` now installs 22.x, which fails the LTO check. Do not `dnf update` these afterwards. Verify availability with `dnf --showduplicates list clang`; if 21.x is not offered, use the LLVM 21.1.8 tarball (`modules/redisearch/src/.install/install_llvm.sh`). |
| `openssl-devel` | `BUILD_TLS=yes`. |
| `systemd-devel` | Auto-detected, enables systemd notify support. |
| `git wget curl tar xz which` | Used by module build scripts. |
| `zlib-devel bzip2-devel libffi-devel` | Installed by the upstream EL8 install scripts; not individually tested. |

## 3. Not available from RHEL repos

- **CMake 3.25 to 3.31.6.** EL8's cmake is too old; CMake 4.x breaks the build.
  ```sh
  python3.11 -m pip install 'cmake==3.31.6'
  ```
- **Rust** via rustup, no default toolchain needed. Modules pin their own
  versions (RedisJSON 1.92, RediSearch 1.94) and rustup fetches them on demand.
  ```sh
  curl -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain none
  ```

## 3b. Debian / Ubuntu (apt) equivalent

Tested on Ubuntu 26.04 (x86_64). The paredicma dependency check detects the OS and prints these commands.

```sh
sudo apt install -y build-essential git tar python3 autoconf automake libtool libssl-dev \
  clang-21 lld-21 llvm-21 pipx
pipx install 'cmake==3.31.6'      # distro cmake is 4.x, which breaks the module builds
curl -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain none
```

- LLVM must be 21.x to match Rust. Ubuntu installs it in `/usr/lib/llvm-21/bin` and pipx installs cmake in
  `~/.local/bin`; paredicma puts both first on PATH when it builds, so the system clang/cmake are not replaced.
- A core build (no modules) only needs `build-essential tar rsync libssl-dev`.

## 3c. Compile here and copy, or compile on the server

A compiled binary only runs on a server with the same OS and CPU (`uname -sm`). paredicma decides per server,
automatically, and shows the decision in the dependency report and in the confirmation dialog:

| Server | What happens | What it needs |
|---|---|---|
| this server (the paredicma host) | compiles Redis once | the build tools (section 0, plus sections 1-3 for modules) |
| same OS and CPU as the host | receives a copy of the host's build (rsync) | `rsync` and a writable binary directory |
| different OS or CPU | compiles Redis on its own | the same build tools as the host |
| not reachable over SSH | skipped (reported, does not block) | |

"Deploy a compiled version" never compiles: it only copies, and reports servers with another OS or CPU.

## 4. Build

```sh
export PATH=/opt/rh/gcc-toolset-13/root/usr/bin:$HOME/.cargo/bin:$PATH
export BUILD_TLS=yes INSTALL_RUST_TOOLCHAIN=yes
cd redis-8.12.2
make -j"$(nproc)" all
```

Outputs: `src/redis-server`, `modules/redisbloom/redisbloom.so`,
`modules/redisearch/redisearch.so`, `modules/redisjson/rejson.so`,
`modules/redistimeseries/redistimeseries.so`.

## 5. Constraints and notes

- **Internet access required during the build** (rustup, cargo crates, pip, and
  possibly GitHub). A server without outbound access cannot build modules.
- **Disk:** about 7 to 8 GB free during the build.
- **Time/CPU:** RediSearch and RedisJSON (Rust + LTO) take far longer than
  Redis core. Use `-j"$(nproc)"`.
- `make bootstrap` does **not** work with this tarball; install dependencies
  manually as above.
- `redis.conf` loads modules from relative paths (`./modules/<name>/<name>.so`).
  Start the server from the source directory or use absolute paths.
- **Runtime** needs only stock RHEL 8.10 libraries (`libssl.so.1.1`,
  `libcrypto.so.1.1`, `libsystemd`, `libstdc++`, `libz`). Recommended: build once
  on a build host/container and copy `redis-server` plus the four `.so` files to
  production, so the toolchain is not needed there.

## 6. Quick check script (for the future warning)

Minimum commands whose absence should trigger the warning before compiling with
modules:

```
gcc (>= 10) g++ make tar git cmake (3.25-3.31.6) cargo (or rustup) clang (exactly 21.x)
python3 autoconf automake libtool
```
Plus the headers/packages: `openssl-devel systemd-devel`.
