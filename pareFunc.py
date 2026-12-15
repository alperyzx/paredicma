# !/usr/bin/python

import os
import sys
import subprocess
from time import *
from pareConfig import *
from pareNodeList import *
import socket
from string import *
from screenMenu import *
import importlib
import shutil
import tempfile
import contextlib
import shlex
import re

import pareSecurity as sec


def shq(value):
    """Quote a value so a shell sees it as one plain word."""
    return shlex.quote(str(value))


def isSafeHost(host):
    """A host name or address that is safe in a command line (never starts with '-')."""
    return re.fullmatch(r'[A-Za-z0-9:][A-Za-z0-9._:-]{0,252}', str(host)) is not None


def sshArgs(host, remoteCommand, options=('-q', '-o', 'StrictHostKeyChecking no'), compress=True):
    """
    Argument list that runs remoteCommand on host over ssh. It is run WITHOUT a local shell (see runArgs);
    the remote shell receives remoteCommand as one string, so quote the values inside it with shq().
    """
    if not isSafeHost(host):
        raise ValueError('Invalid host name or address')
    return ['ssh'] + list(options) + [str(pareOSUser) + '@' + str(host)] + (['-C'] if compress else []) + [remoteCommand]


def cmdText(argv):
    """An argument list as text for logs (the value after -a, the Redis password, is hidden)."""
    words = [str(a) for a in argv]
    for i, word in enumerate(words[:-1]):
        if word == '-a':
            words[i + 1] = '***'
    return ' '.join(shq(w) for w in words)


def runArgs(argv, cwd=None, timeout=None):
    """
    Like subprocess.getstatusoutput(), but for an argument list: the program is started directly and no
    local shell parses anything, so a value in the list can never become a command. Returns (status, output).
    """
    try:
        done = subprocess.run(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              universal_newlines=True, timeout=timeout)
    except OSError as e:
        print(f'runArgs: could not start {argv[0] if argv else ""}: {e}', file=sys.stderr, flush=True)   # detail: server log only
        return 127, 'could not start the program'
    except subprocess.TimeoutExpired:
        return 124, 'command timed out'
    output = done.stdout or ''
    if output.endswith('\n'):
        output = output[:-1]
    return done.returncode, output


def runArgsTty(argv, quiet=False):
    """Like os.system() for an argument list: output goes to the terminal (nowhere if quiet). Returns the status."""
    try:
        return subprocess.call(argv, stdout=subprocess.DEVNULL if quiet else None)
    except OSError:
        return 127


def redisCliArgs(nodeIP, portNumber, args, cluster_mode=False, with_timeout=False):
    """redis-cli argument list for one Redis command (args is a list of words, e.g. ['CONFIG', 'GET', 'maxmemory'])."""
    if redisPwdAuthentication:
        exe = redisBinaryDir + 'src/redis-cli'
    else:
        exe = redisBinaryDir + '/src/redis-cli'
    argv = (['timeout', '3'] if with_timeout else []) + [exe, '-h', str(nodeIP), '-p', str(portNumber)]
    if cluster_mode:
        argv.append('-c')
    if redisPwdAuthentication:
        argv += ['--no-auth-warning', '-a', str(redisPwd)]
    return argv + [str(a) for a in args]


def redisClusterArgs(*args):
    """redis-cli --cluster <args> as an argument list (password added when authentication is on)."""
    argv = [redisBinaryDir + 'src/redis-cli', '--cluster'] + [str(a) for a in args]
    if redisPwdAuthentication == 'on':
        argv += ['-a', str(redisPwd)]
    return argv


def installedRedisServer(version):
    """
    redis-server of an installed version on THIS server, or None. The path is taken from the directory listing,
    so only a version that is really installed can ever be started - it is never built from the value itself.
    """
    wanted = 'redis-' + str(version)
    try:
        names = os.listdir(redisBinaryBase)
    except OSError:
        return None
    for name in names:
        if name == wanted and os.path.isfile(redisBinaryBase + name + '/src/redis-server'):
            return redisBinaryBase + name + '/src/redis-server'
    return None


def redisCliQuery(nodeIP, portNumber, args, grep=(), grep_any=(), exclude=(), with_timeout=False, cluster_mode=False):
    """
    Run one redis-cli command as an argument list (no shell) and filter the output lines in Python the way the old
    'redis-cli ... | grep ...' pipelines did: every word in grep must be in a line, one of grep_any, none of exclude.
    Like the pipeline, the status is that of the last filter: 0 when a line is left, else 1. Returns (status, output).
    """
    status, output = runArgs(redisCliArgs(nodeIP, portNumber, args, cluster_mode=cluster_mode, with_timeout=with_timeout))
    if not (grep or grep_any or exclude):
        return status, output
    lines = output.splitlines()
    for word in grep:
        lines = [l for l in lines if word in l]
    if grep_any:
        lines = [l for l in lines if any(word in l for word in grep_any)]
    for word in exclude:
        lines = [l for l in lines if word not in l]
    return (0 if lines else 1), '\n'.join(lines)


def redisCliOutput(nodeIP, portNumber, args, **filters):
    """Like subprocess.check_output() for redisCliQuery: the output, or CalledProcessError when the status is not 0."""
    status, output = redisCliQuery(nodeIP, portNumber, args, **filters)
    if status != 0:
        raise subprocess.CalledProcessError(status, 'redis-cli', output=output)
    return output


def localRedisProcess(processID, trailing_space=True):
    """(status, lines of 'ps -ef' that belong to a redis-server with this process ID) - no shell pipeline."""
    status, output = runArgs(['ps', '-ef'])
    needle = str(processID) + (' ' if trailing_space else '')
    lines = [l for l in output.splitlines() if 'redis-server' in l and needle in l and 'grep' not in l]
    return status, '\n'.join(lines)


def validPid(value):
    """A process ID as printed by Redis: digits only."""
    return re.fullmatch(r'[0-9]{1,10}', str(value)) is not None


def _collect_missing_tools(command_list):
    """
    Return missing commands from command_list based on local PATH lookup.
    """
    missing = []
    for cmd in command_list:
        status, _ = subprocess.getstatusoutput('command -v ' + shq(cmd))
        if status != 0:
            missing.append(cmd)
    return missing


def _toolNames(items):
    """Names of the tools in a list of (name, detail) pairs."""
    return [name for name, _ in items if name in ('rsync', 'make', 'tar', 'gcc', 'g++')]


def check_redis_compile_requirements_local():
    """
    Validate that this server can compile Redis (core build tools, build directory).
    Same probe as the module dependency check, so the install commands match the OS.

    Returns:
        dict: {
            'ok': bool,
            'missing_required': list of tool names,
            'missing_optional': list of tool names,
            'message': str
        }
    """
    result = check_redis_build_requirements(None, False)
    optional = _toolNames(result['missing_optional'])
    if not shutil.which('tclsh'):
        optional.append('tclsh')          # only needed for 'make test'
    return {
        'ok': result['ok'],
        'missing_required': [name for name, _ in result['missing_required']],
        'missing_optional': optional,
        'message': result['message'],
    }


def check_redis_compile_requirements_remote(serverIP):
    """
    Validate that a remote server can compile Redis, over SSH (one connection).
    Same return shape as check_redis_compile_requirements_local().
    """
    if is_local_server(serverIP):
        return check_redis_compile_requirements_local()
    result = check_redis_build_requirements(serverIP, False)
    return {
        'ok': result['ok'],
        'missing_required': [name for name, _ in result['missing_required']],
        'missing_optional': _toolNames(result['missing_optional']),
        'message': result['message'],
    }


# ---------------------------------------------------------------------------
# Redis 8.x bundled modules (JSON, Search, Bloom, TimeSeries) build support.
# Requirements are documented in docs/redis-modules-build-requirements.md;
# keep the constants below in sync with that file.
# ---------------------------------------------------------------------------
REDIS_MODULES_MIN_MAJOR = 8          # first Redis major version that bundles modules
REDIS_MODULES_GCC_MIN = '10'
REDIS_MODULES_CMAKE_MIN = '3.25'
REDIS_MODULES_CMAKE_MAX = '3.31.6'   # CMake 4.x breaks the module builds
REDIS_MODULES_LLVM_MAJOR = '21'      # must match the LLVM used by Rust 1.94
REDIS_MODULES_LLVM_FULL = '21.1.8'   # exact package version: plain 'dnf install clang' now pulls a newer LLVM
REDIS_MODULES_MIN_FREE_GB = 8
REDIS_CORE_MIN_FREE_GB = 2           # a build without modules
REDIS_MODULES_DOC = 'docs/redis-modules-build-requirements.md'
# Tool locations that are not on a service account's default PATH.
REDIS_MODULES_EXTRA_PATH = ('/opt/rh/gcc-toolset-13/root/usr/bin:/usr/local/llvm/bin:/usr/lib/llvm-'
                            + REDIS_MODULES_LLVM_MAJOR + '/bin:$HOME/.local/bin:$HOME/.cargo/bin')

# One probe per server, run locally or over SSH (`sh -s`). Output lines:
#   OS|<id>|<id_like>|<pretty name>   MISSING|<name>|<detail>   OPTIONAL|<name>|<detail>
# Core tier (always): the tools every Redis build needs and a usable build directory.
# Modules tier (@MODULES_PART@ is filled in only when modules are wanted): Redis 8 module toolchain.
_REDIS_BUILD_PROBE = r'''
@PATH_LINE@
ver_ge() { [ "$(printf '%s\n%s\n' "$1" "$2" | sort -V | head -n 1)" = "$2" ]; }
miss() { echo "MISSING|$1|$2"; }
opt() { echo "OPTIONAL|$1|$2"; }
case "$(uname -s)" in
  Linux)  ( . /etc/os-release 2>/dev/null; echo "OS|${ID:-unknown}|${ID_LIKE:-}|${PRETTY_NAME:-}" ) ;;
  Darwin) echo "OS|darwin||macOS" ;;
esac
for c in make tar gcc g++; do
  command -v "$c" >/dev/null 2>&1 || miss "$c" "not found"
done
command -v rsync >/dev/null 2>&1 || opt rsync "not found (needed to copy binaries between servers)"
d=@DIR@
p="$d"
while [ ! -d "$p" ] && [ "$p" != "/" ] && [ "$p" != "." ]; do p=$(dirname "$p"); done
[ -w "$p" ] || miss base-dir "no write access to $p (the build directory is $d)"
free=$(df -Pk "$p" 2>/dev/null | awk 'NR==2{print int($4/1048576)}')
if [ -n "$free" ] && [ "$free" -lt @MIN_GB@ ]; then
  opt disk "only ${free} GB free in $p, the build needs about @MIN_GB@ GB"
fi
@MODULES_PART@
exit 0
'''

# Copy tier: a server that only RECEIVES the compiled binary needs rsync and a writable directory, no compiler.
_REDIS_COPY_PROBE = r'''
PATH="/usr/local/bin:$PATH"
miss() { echo "MISSING|$1|$2"; }
opt() { echo "OPTIONAL|$1|$2"; }
case "$(uname -s)" in
  Linux)  ( . /etc/os-release 2>/dev/null; echo "OS|${ID:-unknown}|${ID_LIKE:-}|${PRETTY_NAME:-}" ) ;;
  Darwin) echo "OS|darwin||macOS" ;;
esac
command -v rsync >/dev/null 2>&1 || miss rsync "not found (needed to receive the compiled binary)"
d=@DIR@
p="$d"
while [ ! -d "$p" ] && [ "$p" != "/" ] && [ "$p" != "." ]; do p=$(dirname "$p"); done
[ -w "$p" ] || miss base-dir "no write access to $p (the binary directory is $d)"
free=$(df -Pk "$p" 2>/dev/null | awk 'NR==2{print int($4/1048576)}')
if [ -n "$free" ] && [ "$free" -lt 1 ]; then
  opt disk "only ${free} GB free in $p"
fi
exit 0
'''

_REDIS_MODULES_PROBE_PART = r'''
[ "$(uname -s)" = Linux ] || { opt os "module dependency check supports Linux only; skipped"; exit 0; }
for c in git python3 autoconf aclocal libtoolize; do
  command -v "$c" >/dev/null 2>&1 || miss "$c" "not found"
done
if command -v gcc >/dev/null 2>&1; then
  v=$(gcc -dumpversion 2>/dev/null)
  ver_ge "$v" @GCC_MIN@ || miss gcc "found $v, need >= @GCC_MIN@"
fi
if command -v cmake >/dev/null 2>&1; then
  v=$(cmake --version 2>/dev/null | awk 'NR==1{print $3}')
  { ver_ge "$v" @CMAKE_MIN@ && ver_ge @CMAKE_MAX@ "$v"; } || miss cmake "found $v, need @CMAKE_MIN@ - @CMAKE_MAX@"
else
  miss cmake "not found"
fi
command -v cargo >/dev/null 2>&1 || miss cargo "not found"
command -v rustup >/dev/null 2>&1 || opt rustup "not found (needed to fetch the pinned Rust versions)"
if command -v clang >/dev/null 2>&1; then
  v=$(clang --version 2>/dev/null | sed -n 's/.*clang version \([0-9][0-9]*\).*/\1/p' | head -n 1)
  [ "$v" = "@LLVM@" ] || miss clang "found ${v:-unknown}, need @LLVM@.x (must match Rust's LLVM)"
else
  miss clang "not found"
fi
command -v ld.lld >/dev/null 2>&1 || command -v lld >/dev/null 2>&1 || miss lld "not found"
[ -f /usr/include/openssl/ssl.h ] || miss openssl-devel "OpenSSL headers not found"
curl -s -I -m 5 https://static.rust-lang.org >/dev/null 2>&1 || opt network "static.rust-lang.org not reachable (rustup/cargo need internet during the build)"
'''

_RUSTUP_CMD = 'curl -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain none'
_LLVM_RHEL = ' '.join(p + '-' + REDIS_MODULES_LLVM_FULL for p in ('clang', 'lld', 'llvm'))
_LLVM_DEBIAN = ' '.join(p + '-' + REDIS_MODULES_LLVM_MAJOR for p in ('clang', 'lld', 'llvm'))


def _hint(rhel, debian, darwin=None):
    hints = {'rhel': rhel, 'debian': debian}
    if darwin:
        hints['darwin'] = darwin
    return hints


# Core tier (every Redis build): what to install for each missing tool
_XCODE_CLT = [('cmd', 'xcode-select --install')]
_REDIS_CORE_HINTS = {
    'gcc': _hint([('pkg', 'gcc')], [('pkg', 'build-essential')], _XCODE_CLT),
    'g++': _hint([('pkg', 'gcc-c++')], [('pkg', 'build-essential')], _XCODE_CLT),
    'make': _hint([('pkg', 'make')], [('pkg', 'build-essential')], _XCODE_CLT),
    'tar': _hint([('pkg', 'tar')], [('pkg', 'tar')], _XCODE_CLT),
    'rsync': _hint([('pkg', 'rsync')], [('pkg', 'rsync')], [('cmd', 'brew install rsync')]),
}


def _installHints(name, family, withModules):
    """Install steps for one missing dependency: the module toolchain's own advice wins when modules are built."""
    if withModules and name in _REDIS_MODULES_HINTS:
        return _REDIS_MODULES_HINTS[name].get(family, [])
    return _REDIS_CORE_HINTS.get(name, {}).get(family, [])


_GCC_HINT = _hint([('pkg', 'gcc-toolset-13-gcc gcc-toolset-13-gcc-c++ gcc-toolset-13-libatomic-devel')],
                  [('pkg', 'build-essential')])
_AUTOTOOLS_HINT = _hint([('pkg', 'autoconf automake libtool')], [('pkg', 'autoconf automake libtool')])
_LLVM_HINT = _hint([('pkg', _LLVM_RHEL)], [('pkg', _LLVM_DEBIAN)])
_RUSTUP_HINT = _hint([('cmd', _RUSTUP_CMD)], [('cmd', _RUSTUP_CMD)])

# dependency id -> {OS family: [('pkg', 'package names') | ('cmd', 'shell command'), ...]}
# 'rhel' = dnf based (RHEL, Rocky, Alma, Fedora), 'debian' = apt based (Debian, Ubuntu).
_REDIS_MODULES_HINTS = {
    'gcc': _GCC_HINT,
    'g++': _GCC_HINT,
    'make': _hint([('pkg', 'make')], [('pkg', 'build-essential')]),
    'git': _hint([('pkg', 'git')], [('pkg', 'git')]),
    'tar': _hint([('pkg', 'tar')], [('pkg', 'tar')]),
    'python3': _hint([('pkg', 'python3.11 python3.11-pip python3.11-devel')], [('pkg', 'python3')]),
    'autoconf': _AUTOTOOLS_HINT,
    'aclocal': _AUTOTOOLS_HINT,
    'libtoolize': _AUTOTOOLS_HINT,
    'clang': _LLVM_HINT,
    'lld': _LLVM_HINT,
    'openssl-devel': _hint([('pkg', 'openssl-devel')], [('pkg', 'libssl-dev')]),
    # distro cmake is too new (CMake 4.x) or too old; pip/pipx gives the supported version
    'cmake': _hint([('cmd', "python3.11 -m pip install 'cmake==" + REDIS_MODULES_CMAKE_MAX + "'")],
                   [('pkg', 'pipx'), ('cmd', "pipx install 'cmake==" + REDIS_MODULES_CMAKE_MAX + "'")]),
    'cargo': _RUSTUP_HINT,
    'rustup': _RUSTUP_HINT,
}


def _osFamily(osId, osLike):
    """'darwin' for macOS, 'debian' for Debian/Ubuntu and derivatives, otherwise 'rhel' (dnf based)."""
    ids = (osId + ' ' + osLike).lower().split()
    if 'darwin' in ids:
        return 'darwin'
    return 'debian' if ('debian' in ids or 'ubuntu' in ids) else 'rhel'


def redis_version_supports_modules(version):
    """True when the Redis version (e.g. '8.12.2') bundles modules (8.0 and newer)."""
    try:
        return int(str(version).strip().split('.')[0]) >= REDIS_MODULES_MIN_MAJOR
    except (ValueError, IndexError):
        return False


def _redis_build_probe_script(targetDir, withModules, purpose='build'):
    """
    Shell script for the probe. purpose 'build': core tier always, module tier when withModules.
    purpose 'copy': only what a server needs to receive a compiled binary.
    """
    import shlex
    if purpose == 'copy':
        return _REDIS_COPY_PROBE.replace('@DIR@', shlex.quote(targetDir))
    if withModules:
        pathLine = 'PATH="' + REDIS_MODULES_EXTRA_PATH + ':/usr/local/bin:$PATH"'
        modulesPart = _REDIS_MODULES_PROBE_PART
        minGb = REDIS_MODULES_MIN_FREE_GB
    else:
        pathLine = 'PATH="/usr/local/bin:$PATH"'
        modulesPart = ''
        minGb = REDIS_CORE_MIN_FREE_GB
    return (_REDIS_BUILD_PROBE
            .replace('@MODULES_PART@', modulesPart)
            .replace('@PATH_LINE@', pathLine)
            .replace('@GCC_MIN@', REDIS_MODULES_GCC_MIN)
            .replace('@CMAKE_MIN@', REDIS_MODULES_CMAKE_MIN)
            .replace('@CMAKE_MAX@', REDIS_MODULES_CMAKE_MAX)
            .replace('@LLVM@', REDIS_MODULES_LLVM_MAJOR)
            .replace('@MIN_GB@', str(minGb))
            .replace('@DIR@', shlex.quote(targetDir)))


def check_redis_build_requirements(serverIP=None, withModules=False, purpose='build'):
    """
    Check what is needed to compile Redis on this server (serverIP None or a local address) or on a
    remote one (over SSH as pareOSUser). Nothing is installed.
      core tier (always):  make, tar, gcc, g++, a writable build directory with room to build
      modules tier (withModules): cmake, Rust, clang 21, autotools, ... for the Redis 8 modules
    purpose='copy' checks a server that only receives the compiled binary: rsync and a writable directory.

    Returns:
        dict: {
            'ok': bool,                    # False when a required dependency is missing
            'missing_required': [(id, detail), ...],
            'missing_optional': [(id, detail), ...],
            'family': 'rhel' | 'debian' | 'darwin',
            'message': str                 # human readable report incl. OS-specific install commands
        }
    """
    isLocal = serverIP is None or is_local_server(serverIP)
    where = 'local server' if isLocal else serverIP
    what = ('receive the compiled Redis' if purpose == 'copy'
            else 'build Redis with modules' if withModules else 'build Redis')
    # Builds happen under redisBinaryBase (temporary build area), on this server and on remote servers.
    script = _redis_build_probe_script(redisBinaryBase, withModules, purpose)
    cmd = ['sh', '-s'] if isLocal else [
        'ssh', '-q', '-o', 'StrictHostKeyChecking no', '-o', 'ConnectTimeout=8', '-o', 'BatchMode=yes',
        f'{pareOSUser}@{serverIP}', 'sh', '-s']
    try:
        proc = subprocess.run(cmd, input=script, capture_output=True, text=True, timeout=90)
    except Exception as e:
        print(f'check_redis_build_requirements: {e}', file=sys.stderr, flush=True)    # detail: server log only
        return {'ok': False, 'missing_required': [('check', 'could not run the check')], 'missing_optional': [], 'family': 'rhel',
                'message': f'Could not check the build dependencies on {where}.'}
    if proc.returncode != 0:
        if proc.returncode == 255 and not isLocal:
            reason = (f'SSH connection to {pareOSUser}@{serverIP} failed (server unreachable, or the SSH key '
                      'is not authorized). The dependencies cannot be verified.')
        else:
            reason = proc.stderr.strip() or f'exit {proc.returncode}'
        return {'ok': False, 'missing_required': [('check', reason)], 'missing_optional': [], 'family': 'rhel',
                'message': f'Could not check the build dependencies on {where}: {reason}'}

    missing, optional = [], []
    osId, osLike, osName = '', '', ''
    for line in proc.stdout.splitlines():
        if line.startswith('OS|'):
            fields = (line.split('|') + ['', '', '', ''])[1:4]
            osId, osLike, osName = fields[0], fields[1], fields[2]
            continue
        parts = line.split('|', 2)
        if len(parts) != 3:
            continue
        (missing if parts[0] == 'MISSING' else optional).append((parts[1], parts[2]))
    family = _osFamily(osId, osLike)

    if not missing:
        msg = (f'Ready to receive the compiled binary on {where}.' if purpose == 'copy'
               else f'Build dependencies are present on {where}.')
        for name, detail in optional:
            msg += f'\n   warning: {name}: {detail}'
        return {'ok': True, 'missing_required': [], 'missing_optional': optional, 'family': family, 'message': msg}

    lines = [f'Missing dependencies to {what} on {where}:']
    for name, detail in missing:
        lines.append(f'   - {name}: {detail}')
    for name, detail in optional:
        lines.append(f'   warning: {name}: {detail}')
    pkgs, cmds = [], []
    needed = [name for name, _ in missing + [o for o in optional if o[0] in ('rustup', 'rsync')]]
    for name in needed:
        for kind, text in _installHints(name, family, withModules):
            if kind == 'pkg':
                for pkg in text.split():
                    if pkg not in pkgs:
                        pkgs.append(pkg)
            elif text not in cmds:
                cmds.append(text)
    if pkgs or cmds:
        if family == 'debian':
            lines.append(f'   Install on {osName or "Debian/Ubuntu"} (as root / sudo):')
            if pkgs:
                lines.append('     apt install -y ' + ' '.join(pkgs))
        elif family == 'darwin':
            lines.append('   Install (macOS):')
        else:
            lines.append('   Install (as root / sudo; RHEL 8 needs the CodeReady Builder repo enabled):')
            if pkgs:
                lines.append('     dnf install -y ' + ' '.join(pkgs))
        for c in cmds:
            lines.append('     ' + c)
        if withModules and family == 'debian' and ('clang' in needed or 'cmake' in needed):
            lines.append(f'   (paredicma puts /usr/lib/llvm-{REDIS_MODULES_LLVM_MAJOR}/bin and ~/.local/bin first on PATH when it builds)')
    if any(name == 'base-dir' for name, _ in missing):
        lines.append(f'   Make the build directory writable for {pareOSUser}, or change redisBinaryBase in pareConfig.py.')
    if withModules:
        lines.append(f'   Details: {REDIS_MODULES_DOC}')
    return {'ok': False, 'missing_required': missing, 'missing_optional': optional, 'family': family,
            'message': '\n'.join(lines)}


def check_redis_module_requirements(serverIP=None):
    """Build dependencies including the module toolchain (see check_redis_build_requirements)."""
    return check_redis_build_requirements(serverIP, True)


def selectRedisModuleBuild(redisVersionStr, serverList=None):
    """
    Interactive pre-flight before compiling. For Redis 8.0+ it first asks whether modules are wanted.
    Then it verifies the dependencies on this machine (it compiles) and on every remote server in
    serverList: a server with the same OS and CPU only needs to receive a copy (rsync), a server that
    differs compiles Redis itself and needs the build tools. The user can install anything missing
    BEFORE compiling.

    Returns (proceed, withModules):
        (True, None)   version has no bundled modules, build as before
        (True, False)  build Redis core only
        (True, True)   build with modules
        (False, None)  user cancelled
    """
    withModules = None
    if redis_version_supports_modules(redisVersionStr):
        print(bcolors.BOLD + f'\n Redis {redisVersionStr} bundles optional modules '
              '(JSON, Search, Bloom, TimeSeries, vector sets).' + bcolors.ENDC)
        print(' Building them needs extra tools (cmake, Rust, clang 21, gcc 10+, ...) and internet access.')
        while True:
            answer = input(bcolors.BOLD + ' Build Redis WITH modules? (yes/no) [no]: ' + bcolors.ENDC).strip().lower()
            if answer in ('', 'n', 'no'):
                logWrite(pareLogFile, bcolors.WARNING + ' :: Modules not selected, building Redis core only.' + bcolors.ENDC)
                withModules = False
                break
            if answer in ('y', 'yes'):
                withModules = True
                break
            print(bcolors.FAIL + ' !!! Please answer yes or no.' + bcolors.ENDC)

    while True:
        # decided again on every pass: a server may have come back, or been fixed
        local, plan = redisDistributionPlan(serverList)
        targets = [(None, 'build')]
        for item in plan:
            if item['action'] == 'unreachable':
                logWrite(pareLogFile, bcolors.WARNING + f" :: {item['server']} cannot be reached over SSH: it will be skipped." + bcolors.ENDC)
            elif item['action'] == 'copy':
                logWrite(pareLogFile, bcolors.OKGREEN + f" :: {item['server']} ({item['platform']}) gets a copy of the build from this server." + bcolors.ENDC)
                targets.append((item['server'], 'copy'))
            else:
                logWrite(pareLogFile, bcolors.OKGREEN + f" :: {item['server']} ({item['platform']}) differs from this server ({local}): it compiles Redis itself." + bcolors.ENDC)
                targets.append((item['server'], 'build'))
        allOk = True
        for target, purpose in targets:
            result = check_redis_build_requirements(target, bool(withModules) and purpose == 'build', purpose)
            if result['ok']:
                logWrite(pareLogFile, bcolors.OKGREEN + ' :: ' + result['message'] + bcolors.ENDC)
            else:
                allOk = False
                logWrite(pareLogFile, bcolors.FAIL + ' :: ' + result['message'] + bcolors.ENDC)
        if allOk:
            return True, withModules
        if withModules:
            prompt = ('\n Install the missing dependencies, then choose:\n'
                      '   (r) re-check   (n) build WITHOUT modules   (c) cancel   [r]: ')
        else:
            prompt = ('\n Install the missing dependencies, then choose:\n'
                      '   (r) re-check   (c) cancel   [r]: ')
        choice = input(bcolors.BOLD + prompt + bcolors.ENDC).strip().lower()
        if withModules and choice in ('n', 'no'):
            logWrite(pareLogFile, bcolors.WARNING + ' :: Building Redis core only (without modules).' + bcolors.ENDC)
            withModules = False
            continue            # the core tools still have to be there: check again
        if choice in ('c', 'cancel'):
            logWrite(pareLogFile, bcolors.WARNING + ' :: Cancelled by user.' + bcolors.ENDC)
            return False, None
        # anything else (including empty / r): check again


def redisMakeCommand(withModules, remote=False):
    """
    Shell command that builds Redis inside the extracted source directory.
    withModules None  -> plain 'make' (previous behaviour)
                True  -> core + all modules
                False -> core only (8.x tarballs; falls back to 'make' if the
                         tarball has no scripts/build.sh)
    remote=True escapes $ because the command is embedded in a double-quoted ssh string.
    """
    if withModules is None:
        return 'make'
    if withModules is False:
        return 'if [ -f scripts/build.sh ]; then make build core; else make; fi'
    cmd = ('export PATH=' + REDIS_MODULES_EXTRA_PATH + ':$PATH; '
           'make -j$(getconf _NPROCESSORS_ONLN) all')
    return cmd.replace('$', '\\$') if remote else cmd


def redisBuildSucceeded(output, withModules):
    """Decide from make output whether the build worked (module failures are not fatal to make's hint line)."""
    if 'make test' not in output and 'Hint: It' not in output:
        return False
    if withModules:
        return 'module failure' not in output and 'FAILED (continuing' not in output
    return True


def serverPlatform(serverIP=None):
    """
    '<OS> <CPU>' as printed by `uname -sm` (e.g. 'Linux x86_64', 'Darwin arm64') for this server
    (serverIP None or a local address) or for a remote server over SSH. None when it cannot be read.
    A compiled Redis only runs on a server with the same value, so it decides whether a binary can be
    copied or has to be compiled there.
    """
    if serverIP is None or is_local_server(serverIP):
        status, out = subprocess.getstatusoutput('uname -sm')
    else:
        if not isSafeHost(serverIP):
            return None
        status, out = runArgs(
            sshArgs(serverIP, 'uname -sm', ('-q', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', '-o', 'StrictHostKeyChecking no'), compress=False))
    lines = [line.strip() for line in out.splitlines() if line.strip()]
    return lines[-1] if status == 0 and lines else None


def redisDistributionPlan(serverList):
    """
    Decide what happens on every remote server. A binary compiled here runs on a server with the same
    OS and CPU, so such a server just gets a copy; only a server that differs compiles Redis itself.

    Returns (localPlatform, [{'server', 'platform', 'action'}, ...]) with action
        'copy'         same OS and CPU as this server: receives the compiled binary (rsync)
        'compile'      different OS or CPU: compiles Redis on its own
        'unreachable'  SSH does not answer: nothing can be done there now
    """
    local = serverPlatform(None)
    plan = []
    for ip in sorted({s for s in (serverList or []) if not is_local_server(s)}):
        platform = serverPlatform(ip)
        if platform is None:
            action = 'unreachable'
        else:
            action = 'copy' if platform == local else 'compile'
        plan.append({'server': ip, 'platform': platform, 'action': action})
    return local, plan


def is_local_server(serverIP):
    """
    Comprehensive check if a server IP refers to the local machine.
    
    This function checks multiple conditions to determine if an IP address
    refers to the local server where the application is running:
    1. Direct match with configured pareServerIp
    2. Localhost addresses (127.0.0.1, localhost)
    3. Match with any local network interface IP addresses
    
    Args:
        serverIP: The IP address or hostname to check
        
    Returns:
        True if the IP refers to the local server, False otherwise
    """
    # Check if it matches the configured server IP
    if serverIP == pareServerIp:
        return True
    
    # Check for localhost addresses
    if serverIP in ['127.0.0.1', 'localhost', '::1']:
        return True
    
    # Get all local IP addresses from network interfaces
    try:
        # Get the hostname
        hostname = socket.gethostname()
        
        # Get all IP addresses associated with the hostname
        local_ips = socket.gethostbyname_ex(hostname)[2]
        
        # Also add the result of gethostbyname for the hostname
        local_ips.append(socket.gethostbyname(hostname))
        
        # Check if serverIP matches any local IP
        if serverIP in local_ips:
            return True
            
        # Additional check: try to resolve the serverIP and compare
        try:
            # If serverIP is a hostname, resolve it
            resolved_ip = socket.gethostbyname(serverIP)
            if resolved_ip in local_ips or resolved_ip == pareServerIp:
                return True
        except socket.gaierror:
            # If we can't resolve, continue with other checks
            pass
            
    except Exception as e:
        # If we can't determine local IPs, fall back to pareServerIp check only
        print(f"Warning: Could not determine local IPs: {e}")
        pass
    
    return False


def validIP(IPaddr):
    try:
        socket.inet_aton(IPaddr)
        return True
    except socket.error:
        return False


def is_ssh_available(serverIP):
    if serverIP == pareServerIp:
        return True  # No need for SSH control
    if not isSafeHost(serverIP):
        return False
    try:
        subprocess.run(
            ['ssh', '-o', 'PasswordAuthentication=no', '-o', 'ConnectTimeout=2', f'{pareOSUser}@{serverIP}', 'exit'],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True  # SSH connection succeeded
    except (subprocess.CalledProcessError, OSError):
        return False  # SSH connection failed


def pingServer (nodeIP):
    if not isSafeHost(nodeIP):
        return False
    try:
        # Use subprocess to execute the ping command
        # -c 1 sets the count of ping packets to 1
        # -W 1 sets the timeout to 1 second
        # The command returns 0 if the server is reachable, else a non-zero value
        subprocess.run(["ping", "-c", "1", "-W", "1", nodeIP], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True  # Server is reachable
    except subprocess.CalledProcessError:
        return False  # Server is not reachable or ping command failed


def pingredisNode(nodeIP, portNumber):
    pingStatus, pingResponse = redisCliQuery(nodeIP, portNumber, ['ping'], with_timeout=True)
    if pingStatus == 0 & pingResponse.find('PONG') > -1:
        return True
    else:
        return False


def getnodeNumbers(serverIP):
    nodenumbers = []
    for index, pareNode in enumerate(pareNodes, start=1):
        if pareNode[0][0] == serverIP:
            nodenumbers.append(index)
    return nodenumbers


def getNodeList():
    """
    Returns a list of active Redis nodes in 'ip:port' format.
    Forces a reload of the pareNodes configuration before returning the list.
    """
    # Force reload the pareNodeList module to get fresh data
    try:
        import importlib
        importlib.reload(sys.modules['pareNodeList'])
        from pareNodeList import pareNodes as fresh_pareNodes

        # Build nodeList from the freshly loaded configuration
        nodeList = []
        for pareNode in fresh_pareNodes:
            if pareNode[4]:  # Check if the node is active
                nodeIP = pareNode[0][0]
                port = pareNode[1][0]
                nodeList.append(f"{nodeIP}:{port}")

        return nodeList
    except Exception as e:
        # If reload fails, fall back to using current pareNodes (better than nothing)
        print(f"Warning: Failed to reload pareNodeList module: {str(e)}")
        nodeList = []
        for pareNode in pareNodes:
            if pareNode[4]:  # Check if the node is active
                nodeIP = pareNode[0][0]
                port = pareNode[1][0]
                nodeList.append(f"{nodeIP}:{port}")
        return nodeList


def getuniqueServers(pareNodes):
    servers = set()
    for pareNode in pareNodes:
        nodeIp = pareNode[0][0]
        if pareNode[4]:  # Check if the node is active
            servers.add(nodeIp)
    uniqueservers = list(servers)
    return uniqueservers


def redisConnectCmd(nodeIP, portNumber, redisCmd, cluster_mode=False):
    redisCliCmd = ''
    cluster_flag = ' -c' if cluster_mode else ''
    if redisPwdAuthentication:
        redisCliCmd = redisBinaryDir + 'src/redis-cli -h ' + shlex.quote(str(nodeIP)) + ' -p ' + shlex.quote(str(portNumber)) + cluster_flag + ' --no-auth-warning -a ' + shlex.quote(str(redisPwd)) + ' ' + redisCmd
    else:
        redisCliCmd = redisBinaryDir + '/src/redis-cli -h ' + shlex.quote(str(nodeIP)) + ' -p ' + shlex.quote(str(portNumber)) + cluster_flag + ' ' + redisCmd
    return redisCliCmd


def redisConnectCmdwithTimeout(nodeIP, portNumber, redisCmd):
    redisCliCmd = ''
    if redisPwdAuthentication:
        redisCliCmd = 'timeout 3  ' + redisBinaryDir + 'src/redis-cli -h ' + shlex.quote(str(nodeIP)) + ' -p ' + shlex.quote(str(portNumber)) + ' --no-auth-warning -a ' + shlex.quote(str(redisPwd)) + ' ' + redisCmd
    else:
        redisCliCmd = 'timeout 3  ' + redisBinaryDir + '/src/redis-cli -h ' + shlex.quote(str(nodeIP)) + ' -p ' + shlex.quote(str(portNumber)) + ' ' + redisCmd
    return redisCliCmd


def isNodeMaster(nodeIP, nodeNumber, portNumber):
    queryRespond = '  master'
    pingStatus, queryRespond = redisCliQuery(nodeIP, portNumber, ['info', 'replication'], grep=['role'])
    if queryRespond.find('master') > 0:
        return True
    else:
        return False



def isNodeHasSlave(nodeIP, nodeNumber, portNumber):
    pingStatus, pingResponse = redisCliQuery(nodeIP, portNumber, ['info', 'replication'], grep=['connected_slaves'])
    if pingStatus == 0 & pingResponse.find(':0') > 0:
        return False
    else:
        return True


def clusterCheck(contactNode):
    myNodeIP = pareNodes[contactNode - 1][0][0]
    myNodePORT = pareNodes[contactNode - 1][1][0]
    clusterArgs = redisClusterArgs('check', myNodeIP + ':' + myNodePORT)
    retVal = 'Unknown'
    checkStatus, checkResponse = runArgs(clusterArgs)
    if checkResponse.find('[ERR]') != -1:
        return False
    else:
        return True


def clusterFix(contactNode):
    myNodeIP = pareNodes[contactNode - 1][0][0]
    myNodePORT = pareNodes[contactNode - 1][1][0]
    clusterArgs = redisClusterArgs('fix', myNodeIP + ':' + myNodePORT)
    retVal = 'Unknown'
    fixStatus, fixResponse = runArgs(clusterArgs)
    if fixResponse.find('[OK]') != -1:
        return True
    else:
        return False


def showRedisLogFile(nodeIP, nodeNum, portNumber, myLineNum):
    if is_local_server(nodeIP):
        returnCmd, cmdResponse = runArgs(
            ['tail', '-' + str(myLineNum), redisLogDir + 'redisN' + nodeNum + '_P' + portNumber + '.log'])
        print(bcolors.OKGREEN + cmdResponse + bcolors.ENDC)
        input(bcolors.BOLD + '\n----------------------\nPress Enter to Return Paredicman Menu' + bcolors.ENDC)
    else:
        returnCmd, cmdResponse = runArgs(
            sshArgs(nodeIP, 'tail -' + shq(myLineNum) + ' ' + shq(redisLogDir + 'redisN' + nodeNum + '_P' + portNumber + '.log')))
        print(bcolors.OKGREEN + cmdResponse + bcolors.ENDC)
        input(bcolors.BOLD + '\n----------------------\nPress Enter to Return Paredicman Menu' + bcolors.ENDC)


def clusterSlotBalanceMapper(balanceStrategy, maxSlotBarier):
    nodeNumber = 0
    contactNode = -1
    spResponse = ''
    myNodeInfoList = []
    allSlotNumber = 16386
    if maxSlotBarier == 0:
        maxSlotBarier = 4000
    maxSlotBarier += 1
    for pareNode in pareNodes:
        nodeIP = pareNode[0][0]
        portNumber = pareNode[1][0]
        nodeNumber = nodeNumber + 1
        if pareNode[4]:
            isPing = pingredisNode(nodeIP, portNumber)
            if isPing:
                if contactNode == -1:
                    contactNode = nodeNumber
                # spStatus,spResponse = redisCliQuery(nodeIP, portNumber, ['CLUSTER', 'NODES'], grep=['master', 'myself'], exclude=['fail'])
                spStatus, spRes = redisCliQuery(nodeIP, portNumber, ['CLUSTER', 'NODES'], grep=['master', 'myself'], exclude=['fail'])
                if len(spRes) > 20:
                    spResponse += spRes + '\n'
    # break
    spResponseRaw = spResponse.split('\n')
    # print spResponseRaw
    for spResponseLine in spResponseRaw:
        spResponseArray = spResponseLine.split(' ')
        nodeSlotNumber = 0
        if len(spResponseArray) >= 8 and spResponseArray[7] == 'connected':

            if len(spResponseArray) == 8:
                myNodeInfoList.append([spResponseArray[0], 0])
            # print 'step 1')
            else:
                myIndex = 8
                maxIndexNumber = len(spResponseArray)
                while myIndex <= maxIndexNumber:
                    slotNumber = spResponseArray[myIndex - 1]
                    if slotNumber.find('-') == -1:
                        nodeSlotNumber += 1
                    else:
                        slotRange = slotNumber.split('-')
                        # print ('step 4')
                        nodeSlotNumber = nodeSlotNumber + (int(slotRange[1]) - int(slotRange[0])) + 1
                    myIndex += 1
                myNodeInfoList.append([spResponseArray[0], nodeSlotNumber - 1])

    if balanceStrategy == 'nodeBase':
        movedSlotsNumber = 0
        balanceSlotNumber = 0
        totalNodes = len(myNodeInfoList)
        FloatBalanceSlotNumber = float(allSlotNumber / totalNodes)
        FloatBalanceSlotNumberInt = int(allSlotNumber / totalNodes)
        # print (str(FloatBalanceSlotNumber))
        # print (str(float(FloatBalanceSlotNumberInt)))
        # sleep(3)
        if maxSlotBarier == 4001:
            runArgsTty(redisClusterArgs('rebalance', pareNodes[contactNode - 1][0][0] + ':' + pareNodes[contactNode - 1][1][0]))
        else:

            if FloatBalanceSlotNumber == float(FloatBalanceSlotNumberInt):
                balanceSlotNumber = int(FloatBalanceSlotNumber)
            else:
                balanceSlotNumber = int(FloatBalanceSlotNumber) - 1
            myNodeInfoListIndexer = 0
            processHealth = True
            for myNodeInfo in myNodeInfoList:
                if processHealth:
                    if movedSlotsNumber <= maxSlotBarier:
                        # print ('Step 1:Slot Barier :'+str(maxSlotBarier))
                        # print ('Step 1:balanceSlotNumber :'+str(balanceSlotNumber))
                        if myNodeInfo[1] < balanceSlotNumber:
                            slotDiff = balanceSlotNumber - myNodeInfo[1]
                            stepSize = 1
                            while slotDiff > 0 and movedSlotsNumber <= maxSlotBarier:
                                # print ('Step 3:balanceSlotNumber :'+str(balanceSlotNumber))
                                # if(slotDiff>10 and slotDiff<=100):
                                # stepSize=10
                                if (myNodeInfoList[myNodeInfoListIndexer][1] > balanceSlotNumber and
                                        myNodeInfoList[myNodeInfoListIndexer][0] != myNodeInfo[0]):
                                    if myNodeInfoList[myNodeInfoListIndexer][1] > balanceSlotNumber + 30 and slotDiff > 30:
                                        stepSize = 30
                                    elif (myNodeInfoList[myNodeInfoListIndexer][
                                              1] > balanceSlotNumber + 10 and slotDiff > 10):
                                        stepSize = 10
                                    elif (myNodeInfoList[myNodeInfoListIndexer][
                                              1] > balanceSlotNumber + 5 and slotDiff > 5):
                                        stepSize = 5
                                    else:
                                        stepSize = 1
                                    reshardClusterSilent(contactNode, myNodeInfoList[myNodeInfoListIndexer][0],
                                                         myNodeInfo[0], str(stepSize))
                                    print('FROM Node ID' + myNodeInfoList[myNodeInfoListIndexer][
                                        0] + '\n-> TO Node ID :' + myNodeInfo[0] + '\nMoved Slots :' + str(
                                        stepSize) + bcolors.OKGREEN + ' OK :)' + bcolors.ENDC)
                                    print('TO Node ID :' + str(
                                        myNodeInfo[0]) + '              Slot Diff :' + bcolors.OKBLUE + str(
                                        slotDiff) + bcolors.ENDC)
                                    sleep(3)
                                    if not clusterCheck(contactNode):
                                        print(
                                            bcolors.FAIL + '!!! Warning !!! Cluster Check Fail. I will try to fix It' + bcolors.ENDC)
                                        sleep(10)
                                        if clusterFix(contactNode):
                                            print(bcolors.OKGREEN + ' OK :) I fixed it ;)' + bcolors.ENDC)
                                            sleep(5)
                                        else:
                                            processHealth = False
                                    myNodeInfoList[myNodeInfoListIndexer][1] -= stepSize
                                    myNodeInfo[1] += stepSize
                                    slotDiff -= stepSize
                                    movedSlotsNumber += stepSize
                                if slotDiff <= 10:
                                    stepSize = 1
                                if myNodeInfoListIndexer < len(myNodeInfoList) - 1:
                                    myNodeInfoListIndexer += 1
                                else:
                                    myNodeInfoListIndexer = 0
                        else:
                            print(
                                bcolors.WARNING + 'This node has more (or equal ) slots than  balance slot level :) ' +
                                myNodeInfo[0] + bcolors.ENDC)
                    else:
                        print(
                            bcolors.WARNING + 'You reached "max  move slots" per node barier. If you want to move '
                                              'further, run balancer again. Total Moved Slot Number:  '
                            + str(movedSlotsNumber) + bcolors.ENDC)
                else:
                    print(
                        bcolors.FAIL + '!!! ERROR !!! I tried to fix Slots, however it does NOT work. The process '
                                       'was terminated !!! ' + bcolors.ENDC)

        clusterInfo(pareNodes[contactNode - 1][0][0], pareNodes[contactNode - 1][1][0])
        showMemoryUsage()
    elif balanceStrategy == 'memBase':
        movedSlotsNumber = 0
        stepSize = 1
        loopControl = 0
        myIndexArray1 = 0
        myIndexArray2 = 0
        myNodeSlotList = getMemoryBaseBalanceSlotNumbers()
        myIndexMax = len(myNodeSlotList)
        # print myNodeSlotList
        # print '----------***************************------------'
        # print myNodeInfoList
        sleep(1)
        # myNodeInfoList[nodeId][SlotNumber]
        # myNodeSlotList [nodeNumber][balancedSlotsNumber]
        processHealth = True
        stepSize = 1
        if myIndexMax == len(myNodeInfoList):
            if movedSlotsNumber < maxSlotBarier:
                while myIndexArray1 < myIndexMax and movedSlotsNumber < maxSlotBarier:
                    #                                   print 'step 1 myIndexArray1 :'+str(myIndexArray1 )+' <  myIndexMax:'+str(myIndexMax)
                    #                                   print 'step 1 movedSlotsNumber :'+str(movedSlotsNumber )+' <  maxSlotBarier:'+str(maxSlotBarier)
                    stepSize = 1
                    #                                   sleep(1)
                    while myNodeInfoList[myIndexArray1][1] < myNodeSlotList[myIndexArray1][1]:
                        print('Node Slot Number :' + str(
                            myNodeInfoList[myIndexArray1][1]) + '               Slot Diff :' + bcolors.OKBLUE + str(
                            myNodeSlotList[myIndexArray1][1] - myNodeInfoList[myIndexArray1][1]) + bcolors.ENDC)
                        # print 'step 2 myNodeInfoList[myIndexArray1][1]:'+str(myNodeInfoList[myIndexArray1][1])+' <
                        # yNodeSlotList[myIndexArray1][1]-1:'+str(myNodeSlotList[myIndexArray1][1]-1)
                        myIndexArray2 = 0
                        loopControl += 1
                        while myIndexArray2 < myIndexMax and movedSlotsNumber < maxSlotBarier:
                            # print 'step 3 myIndexArray2:'+str(myIndexArray2)+'  myIndexMax'+str(myIndexMax) print
                            # 'step 3 movedSlotsNumber:'+str(movedSlotsNumber)+'  maxSlotBarier'+str(maxSlotBarier)
                            loopControl += 1
                            if myIndexArray1 == myIndexArray2 and myIndexArray2 < myIndexMax - 1:
                                myIndexArray2 += 1
                            elif myIndexArray1 == myIndexArray2 and myIndexArray2 >= myIndexMax - 1:
                                myIndexArray2 = 0
                            else:
                                if (myNodeInfoList[myIndexArray2][1] > myNodeSlotList[myIndexArray2][1] and
                                        myNodeInfoList[myIndexArray1][1] < myNodeSlotList[myIndexArray1][1]):
                                    # print 'step 4 myNodeInfoList[myIndexArray2][1]:'+str(myNodeInfoList[myIndexArray2][1])+'  myNodeSlotList[myIndexArray2][1]+1:'+str(myNodeSlotList[myIndexArray2][1]+1)
                                    # print 'step 4 myNodeInfoList[myIndexArray1][1]:'+str(myNodeInfoList[myIndexArray1][1])+'  myNodeSlotList[myIndexArray1][1]-1'+str(myNodeSlotList[myIndexArray1][1]-1)
                                    if (myNodeInfoList[myIndexArray2][1] > myNodeSlotList[myIndexArray2][1] + 30 and
                                            myNodeInfoList[myIndexArray1][1] < myNodeSlotList[myIndexArray1][1] - 30):
                                        stepSize = 30
                                    elif (myNodeInfoList[myIndexArray2][1] > myNodeSlotList[myIndexArray2][1] + 10 and
                                          myNodeInfoList[myIndexArray1][1] < myNodeSlotList[myIndexArray1][1] - 10):
                                        stepSize = 10
                                    elif (myNodeInfoList[myIndexArray2][1] > myNodeSlotList[myIndexArray2][1] + 5 and
                                          myNodeInfoList[myIndexArray1][1] < myNodeSlotList[myIndexArray1][1] - 5):
                                        stepSize = 5
                                    else:
                                        stepSize = 1
                                    if (reshardClusterSilent(contactNode, myNodeInfoList[myIndexArray2][0],
                                                             myNodeInfoList[myIndexArray1][0], str(stepSize))):
                                        print('FROM Node ID' + myNodeInfoList[myIndexArray2][0] + '\n-> TO Node ID :' +
                                              myNodeInfoList[myIndexArray1][0] + '\nMoved Slots :' + str(
                                            stepSize) + bcolors.OKGREEN + ' OK :)' + bcolors.ENDC)
                                        myNodeInfoList[myIndexArray1][1] += stepSize
                                        myNodeInfoList[myIndexArray2][1] -= stepSize
                                        movedSlotsNumber += stepSize
                                        myIndexArray2 += 1
                                    stepSize = 1
                                else:
                                    myIndexArray2 += 1
                            stepSize = 1
                            if movedSlotsNumber >= maxSlotBarier or loopControl == 100000:
                                break
                        if movedSlotsNumber >= maxSlotBarier or loopControl == 100000:
                            break

                    sleep(2)
                    if not clusterCheck(contactNode):
                        print(bcolors.FAIL + '!!! Warning !!! Cluster Check Fail. I will try to fix It' + bcolors.ENDC)
                        sleep(2)
                        if clusterFix(contactNode):
                            print(bcolors.OKGREEN + ' OK :) I fixed it ;)' + bcolors.ENDC)
                            sleep(2)
                    myIndexArray1 += 1
                    if movedSlotsNumber >= maxSlotBarier or loopControl == 100000:
                        break
            clusterInfo(pareNodes[contactNode - 1][0][0], pareNodes[contactNode - 1][1][0])
            showMemoryUsage()

        else:
            (bcolors.WARNING + '!!! ERROR Different Array Size !!!' + bcolors.ENDC)
    else:
        return False


# def reshardClusterSilentUbuntu(contactNode,fromNodeID,toNodeID,slotNumber): myNodeIP=pareNodes[contactNode-1][0][0]
# myNodePORT=pareNodes[contactNode-1][1][0] clusterString=redisBinaryDir+'src/redis-cli --cluster reshard
# '+myNodeIP+':'+myNodePORT+' --cluster-from '+fromNodeID+' --cluster-to '+toNodeID+' --cluster-slots '+slotNumber+'
# --cluster-yes' returnCmd=os.system(clusterString) if(returnCmd==0): return True else: return False
def reshardClusterSilent(contactNode, fromNodeID, toNodeID, slotNumber):
    myNodeIP = pareNodes[contactNode - 1][0][0]
    myNodePORT = pareNodes[contactNode - 1][1][0]
    clusterArgs = redisClusterArgs('reshard', myNodeIP + ':' + myNodePORT, '--cluster-from', fromNodeID,
                                   '--cluster-to', toNodeID, '--cluster-slots', slotNumber, '--cluster-yes')
    returnCmd, cmdResponse = runArgs(clusterArgs)
    if returnCmd == 0:
        return True
    else:
        return False


def reshardCluster(contactNode, fromNodeID, toNodeID, slotNumber):
    myNodeIP = pareNodes[contactNode - 1][0][0]
    myNodePORT = pareNodes[contactNode - 1][1][0]
    clusterArgs = redisClusterArgs('reshard', myNodeIP + ':' + myNodePORT, '--cluster-from', fromNodeID,
                                   '--cluster-to', toNodeID, '--cluster-slots', slotNumber, '--cluster-yes')
    returnCmd = runArgsTty(clusterArgs)
    if returnCmd == 0:
        return True
    else:
        return False
    slotInfo(myNodeIP, myNodePORT)


def changePareNodeListFile(oldValue, newValue):
    """
    Updates the pareNodeList.py file by replacing oldValue with newValue.
    Now handles variations in spacing within array notation.
    Returns True if file was updated successfully, False otherwise.
    """
    try:
        fileContent = fileReadFull("pareNodeList.py")
        match_found = False
        updated_content = False
        newFileContent = fileContent

        # Save the original oldValue for logging purposes
        original_oldValue = oldValue

        # First try exact match
        if oldValue in fileContent:
            newFileContent = fileContent.replace(oldValue, newValue)
            match_found = True
            logWrite(pareLogFile, f"Found exact match for: {oldValue}")

            # Immediately write the file with changes - properly handle file operations
            try:
                with open("pareNodeList.py", 'w') as f:
                    f.write(newFileContent + '\n#### Node list File was Changed by paredicma at ' + get_datetime() +
                            '\n#### old value:' + original_oldValue + '\n#### new value:' + newValue)
                    # Perform flush inside the with block before file is closed
                    f.flush()
                    os.fsync(f.fileno())  # Ensure write is committed to disk

                updated_content = True
                logWrite(pareLogFile, f"File updated successfully with new content")
                return True  # Return immediately after successful write
            except Exception as e:
                logWrite(pareLogFile, f"Error writing to file after exact match: {str(e)}")
                return False
        else:
            # Try using regex patterns for matching
            try:
                import re

                # Extract the IP, port, cores, memsize from oldValue
                pattern = r"pareNodes\.append\(\[\['([^']+)'\],\['([^']+)'\],\['([^']+)'\],\['([^']+)'\],([Tt]rue)\]\)"
                match = re.search(pattern, oldValue)

                if match:
                    serverIP = match.group(1)
                    serverPORT = match.group(2)
                    cpuCoreIDs = match.group(3)
                    maxMemSize = match.group(4)

                    # Create pattern to search for this node with any formatting
                    node_pattern = fr"pareNodes\.append\(\[\['{re.escape(serverIP)}'\],\s*\['{re.escape(serverPORT)}'\],\s*\['{re.escape(cpuCoreIDs)}'\],\s*\['{re.escape(maxMemSize)}'\],\s*([Tt]rue)\]\)"

                    # Find the node in the file content
                    existing = re.search(node_pattern, fileContent)
                    if existing:
                        # Get the exact text that matched for replacement
                        exact_match = existing.group(0)
                        match_found = True
                        logWrite(pareLogFile, f"Found match using regex: {exact_match}")

                        # Replace only this exact match
                        newFileContent = fileContent.replace(exact_match, newValue)

                        # Write the file with the proper old value
                        with open("pareNodeList.py", 'w') as f:
                            f.write(newFileContent + '\n#### Node list File was Changed by paredicma at ' + get_datetime() +
                                    '\n#### old value:' + exact_match + '\n#### new value:' + newValue)
                            # Perform flush inside the with block
                            f.flush()
                            os.fsync(f.fileno())  # Ensure write is committed to disk

                        updated_content = True
                        logWrite(pareLogFile, f"File updated successfully with new content")
                        return True
            except Exception as regex_error:
                logWrite(pareLogFile, f"Error in regex replacement: {str(regex_error)}")

            # If all else fails, try direct string replacement one more time
            if not match_found:
                logWrite(pareLogFile, f"No match found, attempting direct file edit")

                # Try direct node identification using IP and port
                try:
                    import re
                    # Extract IP and PORT from the oldValue
                    ip_port_match = re.search(r"\[\['([^']+)'\],\['([^']+)'\]", oldValue)
                    if ip_port_match:
                        ip = ip_port_match.group(1)
                        port = ip_port_match.group(2)

                        # Search for lines containing this IP and port with True
                        lines = fileContent.split('\n')
                        for i, line in enumerate(lines):
                            if f"[['{ip}'" in line and f"['{port}'" in line and "True]" in line:
                                # Found the line - replace it and preserve it as the old value
                                exact_line = lines[i]
                                lines[i] = newValue
                                newFileContent = '\n'.join(lines)
                                match_found = True

                                # Write the updated content
                                with open("pareNodeList.py", 'w') as f:
                                    f.write(newFileContent + '\n#### Node list File was Changed by paredicma at ' + get_datetime() +
                                            '\n#### old value:' + exact_line + '\n#### new value:' + newValue)
                                    f.flush()
                                    os.fsync(f.f.fileno())

                                logWrite(pareLogFile, f"Found and replaced line by IP:PORT search: {ip}:{port}")
                                updated_content = True
                                return True
                except Exception as line_error:
                    logWrite(pareLogFile, f"Error in line-by-line replacement: {str(line_error)}")

            # If we still haven't found a match, just try a basic replace as last resort
            if not match_found:
                logWrite(pareLogFile, f"No match found using any method, trying simple replace")
                newFileContent = fileContent.replace(oldValue, newValue)

                with open("pareNodeList.py", 'w') as f:
                    f.write(newFileContent + '\n#### Node list File was Changed by paredicma at ' + get_datetime() +
                            '\n#### old value:' + original_oldValue + '\n#### new value:' + newValue)
                    f.flush()
                    os.fsync(f.fileno())

                updated_content = True
                logWrite(pareLogFile, f"Attempted simple file replace")
                return updated_content

        # We should never get here, but just in case
        return updated_content

    except Exception as e:
        logWrite(pareLogFile, f"Error in changePareNodeListFile: {str(e)}")
        return False


def changePareConfigFile(oldValue, newValue):
    retVal = False
    fileContent = fileReadFull("pareConfig.py")
    newFileContent = fileContent.replace(oldValue, newValue)
    fileClearWrite("pareConfig.py",
                   newFileContent + '\n#### Config File was Changed by paredicma at ' + get_datetime() + '\n#### old value:' + oldValue + '\n#### new value:' + newValue)
    retVal = True
    return retVal


def redisNodesVersionControl():
    nodeNumber = 0
    for pareNode in pareNodes:
        nodeIP = pareNode[0][0]
        portNumber = pareNode[1][0]
        nodeNumber = nodeNumber + 1
        if pareNode[4]:
            print(bcolors.BOLD + 'Node Number :' + str(
                nodeNumber) + '  Node IP :' + nodeIP + '  Node Port :' + portNumber + bcolors.ENDC)
            print(redisCliQuery(nodeIP, portNumber, ['info', 'server'], grep=['redis_version'])[1])


def checkReplicationStatus():
    retCRS = True
    for pareNode in pareNodes:
        pareConfig.redisBinaryDir = redisBinaryDir.replace('redis-' + redisVersion, 'redis-' + newRedisVersion)
        nodeIP = pareNode[0][0]
        portNumber = pareNode[1][0]
        nodeNumber = nodeNumber + 1
        if pareNode[4]:
            print(bcolors.BOLD + 'Node Number :' + str(
                nodeNumber) + '  Node IP :' + nodeIP + '  Node Port :' + portNumber + bcolors.ENDC)
            if isNodeMaster(nodeIP, nodeNumber, portNumber):
                pmdStatus, cmdResponse = redisCliQuery(nodeIP, portNumber, ['info', 'replication'])
                if cmdResponse.find('state=online') == -1:
                    retCRS = False
                    print(bcolors.WARNING + '!!! Master Node :' + str(
                        nodeNumber) + ' IP: ' + nodeIP + ' PORT:' + portNumber + ' has no ONLINE REPLICA SLAVE !!!\n Operation canceled.  ' + bcolors.ENDC)
                searchKeyOffset = 'offset='
                searchMasterKeyOffset = 'master_repl_offset:'
                colNumOffset = cmdResponse.find('offset=')
                cmdResponse = cmdResponse[colNumOffset + len(searchKeyOffset):]
                colNumOffset = cmdResponse.find(',')
                slaveOffset = int(cmdResponse[:colNumOffset])
                colNumOffset = cmdResponse.find(searchMasterKeyOffset)
                cmdResponse = cmdResponse[colNumOffset + len(searchMasterKeyOffset):]
                colNumOffset = cmdResponse.find('\n')
                masterOffset = int(cmdResponse[:colNumOffset])
                print('Master offset:' + str(masterOffset) + ' : slave offset:' + str(slaveOffset))
                if masterOffset - slaveOffset > 3:
                    retCRS = False
                    print(bcolors.WARNING + '!!! Master Node :' + str(
                        nodeNumber) + ' IP: ' + nodeIP + ' PORT:' + portNumber + 'has no SYNC REPLICA SLAVE !!!\n '
                                                                                 'Operation canceled. ' + bcolors.ENDC)
    return retCRS


def restartAllMasters(newRedisVersion):
    global redisBinaryDir
    global redisVersion
    stateResult = True
    nodeNumber = 0
    if checkReplicationStatus:
        for pareNode in pareNodes:
            redisBinaryDir = redisBinaryDir.replace('redis-' + redisVersion, 'redis-' + newRedisVersion)
            nodeIP = pareNode[0][0]
            portNumber = pareNode[1][0]
            dedicateCpuCores = pareNode[2][0]
            nodeNumber = nodeNumber + 1
            if pareNode[4]:
                print(bcolors.BOLD + 'Node Number :' + str(
                    nodeNumber) + '  Node IP :' + nodeIP + '  Node Port :' + portNumber + bcolors.ENDC)
                if isNodeMaster(nodeIP, nodeNumber, portNumber):
                    pmdStatus, cmdResponse = redisCliQuery(nodeIP, portNumber, ['info', 'server'], grep=['redis_version'])
                    if cmdResponse.find(newRedisVersion) == -1:
                        stopResult = stopNode(nodeIP, str(nodeNumber), portNumber)
                        if not stopResult:
                            stateResult = False
                            logWrite(pareLogFile,
                                     bcolors.FAIL + '!!! Master restart canceled: the old process did not stop in time !!!' + bcolors.ENDC)
                            continue
                        startNode(nodeIP, str(nodeNumber), portNumber, dedicateCpuCores)
                        # sleep(2)
                        pmdStatus, cmdResponse = redisCliQuery(nodeIP, portNumber, ['info', 'server'], grep=['redis_version'])
                        if cmdResponse.find(newRedisVersion) >= 0:
                            logWrite(pareLogFile,
                                     bcolors.OKGREEN + 'Master redis node started  with new version :' + newRedisVersion + bcolors.ENDC)
                            print(cmdResponse)
                            logWrite(pareLogFile, bcolors.BOLD + 'node Id :' + str(
                                nodeNumber) + ' nodeIP: ' + nodeIP + ' nodePort:' + portNumber + bcolors.ENDC)
                        else:
                            stateResult = False
                            logWrite(pareLogFile,
                                     bcolors.FAIL + '!!! There might be a problem with master restart !!! Manuel '
                                                    'check is recommended !!!' + bcolors.ENDC)
                    else:
                        logWrite(pareLogFile, bcolors.WARNING + 'This node has already upgraded..' + bcolors.ENDC)
    # restartNode(nodeIP,str(nodeNumber),portNumber,dedicateCpuCores)
    else:
        logWrite(pareLogFile, '!!! Master nodes upgrade was canceled !!! Not Sync !!!')
        stateResult = False
    return stateResult


def restartAllSlaves(newRedisVersion):
    global redisBinaryDir
    global redisVersion
    stateResult = True
    nodeNumber = 0
    for pareNode in pareNodes:
        redisBinaryDir = redisBinaryDir.replace('redis-' + redisVersion, 'redis-' + newRedisVersion)
        nodeIP = pareNode[0][0]
        portNumber = pareNode[1][0]
        dedicateCpuCores = pareNode[2][0]
        nodeNumber = nodeNumber + 1
        if pareNode[4]:
            print(bcolors.BOLD + 'Node Number :' + str(
                nodeNumber) + '  Node IP :' + nodeIP + '  Node Port :' + portNumber + bcolors.ENDC)
            if not isNodeMaster(nodeIP, nodeNumber, portNumber):
                pmdStatus, cmdResponse = redisCliQuery(nodeIP, portNumber, ['info', 'server'], grep=['redis_version'])
                if cmdResponse.find(newRedisVersion) == -1:
                    stopResult = stopNode(nodeIP, str(nodeNumber), portNumber)
                    if not stopResult:
                        stateResult = False
                        logWrite(pareLogFile,
                                 bcolors.FAIL + '!!! Slave restart canceled: the old process did not stop in time !!!' + bcolors.ENDC)
                        continue
                    startNode(nodeIP, str(nodeNumber), portNumber, dedicateCpuCores)
                    pmdStatus, cmdResponse = redisCliQuery(nodeIP, portNumber, ['info', 'server'], grep=['redis_version'])
                    if cmdResponse.find(newRedisVersion) >= 0:
                        logWrite(pareLogFile,
                                 bcolors.BOLD + 'Slave redis node started  with new version :' + newRedisVersion)
                        print(cmdResponse)
                        logWrite(pareLogFile, bcolors.BOLD + 'node Id :' + str(
                            nodeNumber) + ' nodeIP: ' + nodeIP + ' nodePort:' + portNumber + bcolors.ENDC)
                    else:
                        stateResult = False
                        logWrite(pareLogFile,
                                 bcolors.FAIL + '!!! There might be a problem with slave restart !!! Manuel check is '
                                                'recommended !!!' + bcolors.ENDC)
                else:
                    print(bcolors.WARNING + 'This node has already upgraded..' + bcolors.ENDC)
    # restartNode(nodeIP,str(nodeNumber),portNumber,dedicateCpuCores)
    return stateResult


def clusterStateInfo(nodeIP, nodeNumber, portNumber):
    print(bcolors.BOLD + '\nCluster State node ->' + str(
        nodeNumber) + ' node IP :' + nodeIP + ' node Port : ' + portNumber + '\n' + bcolors.ENDC)
    pmdStatus, cmdResponse = redisCliQuery(nodeIP, portNumber, ['cluster', 'info'], grep=['cluster_state'])
    if cmdResponse.find('ok') >= 0:
        print(bcolors.OKGREEN + cmdResponse + bcolors.ENDC)
    else:
        print(bcolors.FAIL + cmdResponse + bcolors.ENDC)


def clusterInfo(nodeIP, portNumber):
    print('\n------- Cluster Nodes -------\n')
    print(redisCliQuery(nodeIP, portNumber, ['CLUSTER', 'NODES'], grep=['master'])[1])
    print('\nCluster Slots Check\n------------------------------------------ ')
    clStatus, clResponse = runArgs(redisClusterArgs('check', nodeIP + ':' + portNumber))
    print(bcolors.BOLD + clResponse[:clResponse.find('>>>')] + bcolors.ENDC)
    input(bcolors.BOLD + '\n----------------------\nPress Enter to Return Paredicmon Menu' + bcolors.ENDC)


def slotInfo(nodeIP, portNumber):
    print('\n------- Cluster Slots -------\n')
    print(redisCliQuery(nodeIP, portNumber, ['CLUSTER', 'SLOTS'])[1])
    print(redisCliQuery(nodeIP, portNumber, ['CLUSTER', 'NODES'], grep=['master'])[1])
    print('\nCluster Slots Check\n------------------------------------------ ')
    clStatus, clResponse = runArgs(redisClusterArgs('check', nodeIP + ':' + portNumber))
    print(bcolors.BOLD + clResponse[:clResponse.find('>>>')] + bcolors.ENDC)
    input(bcolors.BOLD + '\n----------------------\nPress Enter to Return Paredicmon Menu' + bcolors.ENDC)


def funcNodesList():
    print(bcolors.BOLD + 'Listing Nodes' + bcolors.ENDC)
    masterNodeList = ''
    slaveNodeList = ''
    unknownNodeList = ''
    nodeNumber = 0
    for pareNode in pareNodes:
        nodeIP = pareNode[0][0]
        portNumber = pareNode[1][0]
        nodeNumber = nodeNumber + 1
        if pareNode[4]:
            returnVal = slaveORMasterNode(nodeIP, portNumber)
            if returnVal == 'M':
                masterNodeList += bcolors.OKGREEN + 'Node Number :' + str(
                    nodeNumber) + ' Server IP :' + nodeIP + ' Port:' + portNumber + ' UP\n' + bcolors.ENDC
            elif returnVal == 'S':
                myStatus, myResponse = redisCliQuery(nodeIP, portNumber, ['info', 'replication'], grep_any=['master_host:', 'master_port:'])
                if myStatus == 0:
                    slaveNodeList += bcolors.OKBLUE + 'Node Number :' + str(
                        nodeNumber) + ' Server IP :' + nodeIP + ' Port:' + portNumber + ' UP   ' + bcolors.ENDC + bcolors.OKGREEN + ' -> ' + myResponse.replace(
                        "\nmaster_port", "") + '\n' + bcolors.ENDC
                else:
                    slaveNodeList += bcolors.OKBLUE + 'Node Number :' + str(
                        nodeNumber) + ' Server IP :' + nodeIP + ' Port:' + portNumber + ' UP\n' + bcolors.ENDC
            else:
                unknownNodeList += bcolors.FAIL + 'Node Number :' + str(
                    nodeNumber) + ' Server IP :' + nodeIP + ' Port:' + portNumber + ' DOWN\n' + bcolors.ENDC
    returnVAl = input(
        bcolors.BOLD + '\n------- Master Nodes -------\n' + bcolors.ENDC + masterNodeList + bcolors.BOLD + '\n------- Slave Nodes -------\n' + bcolors.ENDC + slaveNodeList + bcolors.BOLD + '\n------- Down Nodes -------\n' + bcolors.ENDC + unknownNodeList + bcolors.BOLD + '\n--------------\nPress enter to continue...' + bcolors.ENDC)


def serverInfo(serverIP):
    if is_local_server(serverIP):
        print('\n------- Server Informations (' + serverIP + ') ------\n')
        print('\n------- CPU Cores -------------------------------\n')
        os.system("numactl --hardware")
        print('\n------- Memory Usage-----------------------------\n')
        os.system("free -g")
        print('\n------- Disk Usage-------------------------------\n')
        os.system("df -h")
        print('\n------- Redis  Nodes ----------------------------\n')
    else:
        print('\n------- Server Informations (' + serverIP + ') ------\n')
        print('\n------- CPU Cores -------------------------------\n')
        runArgsTty(sshArgs(serverIP, 'numactl --hardware'))
        print('\n------- Memory Usage-----------------------------\n')
        runArgsTty(sshArgs(serverIP, 'free -g'))
        print('\n------- Disk Usage-------------------------------\n')
        runArgsTty(sshArgs(serverIP, 'df -h'))
        print('\n------- Redis  Nodes ----------------------------\n')

    masterNodeList = ''
    slaveNodeList = ''
    unknownNodeList = ''
    nodenumbers = getnodeNumbers(serverIP)

    for pareNode in pareNodes:
        if pareNode[0][0] == serverIP:
						   
            portNumber = pareNode[1][0]
									   
            if pareNode[4]:
                returnVal = slaveORMasterNode(serverIP, portNumber)
                nodeNumber = nodenumbers.pop(0)
                if returnVal == 'M':
																			  
                    masterNodeList += bcolors.OKGREEN + f'Node Number: {nodeNumber} Server IP: {serverIP} Port: {portNumber} UP\n' + bcolors.ENDC
                elif returnVal == 'S':
																			
                    slaveNodeList += bcolors.OKBLUE + f'Node Number: {nodeNumber} Server IP: {serverIP} Port: {portNumber} UP\n' + bcolors.ENDC
                else:
                    unknownNodeList += bcolors.FAIL + f'Node Number: {nodeNumber} Server IP: {serverIP} Port: {portNumber} DOWN\n' + bcolors.ENDC

    input(
        bcolors.BOLD + '\n------- Master Nodes -------\n' + bcolors.ENDC + masterNodeList + bcolors.BOLD + '\n------- Slave Nodes -------\n' + bcolors.ENDC + slaveNodeList + bcolors.BOLD + '\n------- Unknown Nodes -------\n' + bcolors.ENDC + unknownNodeList + bcolors.BOLD + '\n--------------\nPress Enter to Return Paredicmon Menu' + bcolors.ENDC)



def validIP(IPaddr):
    try:
        socket.inet_aton(IPaddr)
        return True
    except socket.error:
        return False


def redisConnectCmd(nodeIP, portNumber, redisCmd, cluster_mode=False):
    redisCliCmd = ''
    cluster_flag = ' -c' if cluster_mode else ''
    if redisPwdAuthentication:
        redisCliCmd = redisBinaryDir + 'src/redis-cli -h ' + shlex.quote(str(nodeIP)) + ' -p ' + shlex.quote(str(portNumber)) + cluster_flag + ' --no-auth-warning -a ' + shlex.quote(str(redisPwd)) + ' ' + redisCmd
    else:
        redisCliCmd = redisBinaryDir + '/src/redis-cli -h ' + shlex.quote(str(nodeIP)) + ' -p ' + shlex.quote(str(portNumber)) + cluster_flag + ' ' + redisCmd
    return redisCliCmd


def redisConnectCmdwithTimeout(nodeIP, portNumber, redisCmd):
    redisCliCmd = ''
    if redisPwdAuthentication:
        redisCliCmd = 'timeout 3  ' + redisBinaryDir + 'src/redis-cli -h ' + shlex.quote(str(nodeIP)) + ' -p ' + shlex.quote(str(portNumber)) + ' --no-auth-warning -a ' + shlex.quote(str(redisPwd)) + ' ' + redisCmd
    else:
        redisCliCmd = 'timeout 3  ' + redisBinaryDir + '/src/redis-cli -h ' + shlex.quote(str(nodeIP)) + ' -p ' + shlex.quote(str(portNumber)) + ' ' + redisCmd
    return redisCliCmd


def nodeInfo(nodeIP, nodeNumber, portNumber, infoCmd):
    retVal = 'Unknown'
    listStatus, listResponse = redisCliQuery(nodeIP, portNumber, ['info'] + str(infoCmd).split())
    if listStatus == 0:
        retVal = listResponse
    else:
        retVal = bcolors.FAIL + ' !!! No Information or Connection Problem !!!' + bcolors.ENDC
    return retVal


def slaveORMasterNode(nodeIP, portNumber):
    retVal = 'U'
    listStatus, listResponse = redisCliQuery(
        nodeIP, portNumber, ['cluster', 'nodes'], grep=['myself'], with_timeout=True)
    if listStatus == 0:
        if 'master' in listResponse:
            retVal = 'M'
        elif 'slave' in listResponse:
            retVal = 'S'
    else:
        retVal = 'U'
    return retVal


def getMemoryBaseBalanceSlotNumbers():
    nodeNumber = 0
    totalMemPer = 0.0
    totalMaxMemByte = 0.0
    nodeListSlots = []
    nodeListMem = []
    for pareNode in pareNodes:
        nodeIP = pareNode[0][0]
        portNumber = pareNode[1][0]
        nodeNumber = nodeNumber + 1
        if pareNode[4]:
            memStatus, memResponse = redisCliQuery(nodeIP, portNumber, ['info', 'memory'], grep=['maxmemory:'])
            if memStatus == 0 and isNodeMaster(nodeIP, nodeNumber, portNumber):
                maxMemByte = float(memResponse[memResponse.find('maxmemory:') + 10:])
                nodeListMem.append([nodeNumber, maxMemByte])
                totalMaxMemByte += maxMemByte
    if totalMaxMemByte == 0:
        print(bcolors.FAIL + '!!!Division by Zero ERROR !!!' + bcolors.ENDC)
    else:
        for nodeMem in nodeListMem:
            nodeListSlots.append([nodeMem[0], int((nodeMem[1] / totalMaxMemByte) * 16384)])
    return nodeListSlots


def showMemoryUsage():
    os.system("clear")
    # while(True):
    # sleep(1)
    print('Memory Usage\n-------------------------------')
    print(
        bcolors.HEADER + 'nodeID                NodeIP                           NodePort       Used Mem(GB)    Max Mem(GB)     Usage (%)' + bcolors.ENDC)
    nodeNumber = 0
    totalMemPer = 0.0
    totalUsedMemByte = 0
    totalMaxMemByte = 0
    printTextMaster = ''
    printTextSlave = ''
    isMaster = False
    for pareNode in pareNodes:
        nodeIP = pareNode[0][0]
        portNumber = pareNode[1][0]
        nodeNumber = nodeNumber + 1
        if pareNode[4]:
            memStatus, memResponse = redisCliQuery(nodeIP, portNumber, ['info', 'memory'], grep_any=['used_memory:', 'maxmemory:'])
            if memStatus == 0:
                usedMemByte = float(memResponse[12:memResponse.find('maxmemory:') - 1])
                maxMemByte = float(memResponse[memResponse.find('maxmemory:') + 10:])
                usedMem = round(usedMemByte / (1024 * 1024 * 1024), 3)
                maxMem = round(maxMemByte / (1024 * 1024 * 1024), 3)
                usagePerMem = round((usedMem / maxMem) * 100, 2)
                # totalUsedMemByte+=usedMemByte
                # totalMaxMemByte+=maxMemByte
                if isNodeMaster(nodeIP, nodeNumber, portNumber):
                    isMaster = True
                    totalUsedMemByte += usedMemByte
                    totalMaxMemByte += maxMemByte
                    str(nodeNumber) + ' ' + nodeIP + '-( M )                    ' + portNumber + '              ' + str(
                        usedMem) + '            ' + str(maxMem) + '             ' + str(usagePerMem) + '%' + bcolors.ENDC + '\n'
                else:
                    isMaster = False
                    str(nodeNumber) + ' ' + nodeIP + '-( S )                    ' + portNumber + '              ' + str(
                        usedMem) + '            ' + str(maxMem) + '             ' + str(usagePerMem) + '%' + bcolors.ENDC + '\n'
                if usagePerMem >= 90.0:
                    if isMaster:
                        printTextMaster += bcolors.FAIL + str(
                            nodeNumber) + '     ' + nodeIP + '-( M )                    ' + portNumber + '              ' + str(
                            usedMem) + '                ' + str(maxMem) + '             ' + str(
                            usagePerMem) + '%' + bcolors.ENDC + '\n'
                    else:
                        printTextSlave += bcolors.FAIL + str(
                            nodeNumber) + '     ' + nodeIP + '-( S )                    ' + portNumber + '              ' + str(
                            usedMem) + '                ' + str(maxMem) + '             ' + str(
                            usagePerMem) + '%' + bcolors.ENDC + '\n'
                elif 80.00 <= usagePerMem < 90.00:
                    if isMaster:
                        printTextMaster += bcolors.WARNING + str(
                            nodeNumber) + '     ' + nodeIP + '-( M )                    ' + portNumber + '              ' + str(
                            usedMem) + '                ' + str(maxMem) + '             ' + str(
                            usagePerMem) + '%' + bcolors.ENDC + '\n'
                    else:
                        printTextSlave += bcolors.WARNING + str(
                            nodeNumber) + '     ' + nodeIP + '-( S )                    ' + portNumber + '              ' + str(
                            usedMem) + '                ' + str(maxMem) + '             ' + str(
                            usagePerMem) + '%' + bcolors.ENDC + '\n'
                else:
                    if isMaster:
                        printTextMaster += bcolors.OKGREEN + str(
                            nodeNumber) + '     ' + nodeIP + '-( M )                    ' + portNumber + '              ' + str(
                            usedMem) + '                ' + str(maxMem) + '             ' + str(
                            usagePerMem) + '%' + bcolors.ENDC + '\n'
                    else:
                        printTextSlave += bcolors.OKGREEN + str(
                            nodeNumber) + '     ' + nodeIP + '-( S )                    ' + portNumber + '              ' + str(
                            usedMem) + '                ' + str(maxMem) + '             ' + str(
                            usagePerMem) + '%' + bcolors.ENDC + '\n'
            else:
                print(
                    bcolors.FAIL + '!!! Warning !!!! A problem occurred, while memory usage checking !!! nodeID :' + str(
                        nodeNumber) + ' NodeIP:' + nodeIP + ' NodePort:' + portNumber + '' + bcolors.ENDC)
    print(
        printTextMaster + bcolors.BOLD + '-------------------------------------------' + bcolors.ENDC)
    print(printTextSlave)
    totalUsedMem = round((totalUsedMemByte / (1024 * 1024 * 1024)), 3)
    totalMaxMem = round((totalMaxMemByte / (1024 * 1024 * 1024)), 3)
    if totalMaxMem == 0:
        totalMemPer = 0.0
    else:
        totalMemPer = round(((totalUsedMem / totalMaxMem) * 100), 2)
    print(
        bcolors.BOLD + '-----------------------------' + bcolors.ENDC)
    print(bcolors.BOLD + 'TOTAL ( Only Master )                                         :' + str(totalUsedMem) + 'GB    ' + str(
        totalMaxMem) + 'GB              ' + str(totalMemPer) + '% ' + bcolors.ENDC)
    input('\n-----------------------------------------\nPress Enter to Return Paredicmon Menu')


								 
																										
														
				   
		 
					


												 
							 
														  
																			 
									   
				   
		 
					


def migrateDataFrom(toIP, toPort, fromIP, fromPORT, fromPWD):
    if redisPwdAuthentication == 'on':
        nodeNumber = 0
        for pareNode in pareNodes:
            nodeIP = pareNode[0][0]
            portNumber = pareNode[1][0]
            nodeNumber = nodeNumber + 1
            if pareNode[4]:
                # print ('Redis configuration will change  will rewrite on Node Number :'+str(nodeNumber)+'  Node IP
                # :'+nodeIP+'  Node Port :'+portNumber )
                runArgsTty(redisCliArgs(nodeIP, portNumber, ['CONFIG', 'SET', 'requirepass', '']))
    if fromPWD == '':
        os.system('date')
        logWrite(pareLogFile, bcolors.BOLD + "\nData importing is starting... Please wait !!!" + bcolors.ENDC)
        runArgsTty(['./redis-' + redisVersion + '/src/redis-cli', '--cluster', 'import', toIP + ':' + toPort,
                    '--cluster-from', fromIP + ':' + fromPORT, '--cluster-copy'], quiet=True)
        os.system('date')
        logWrite(pareLogFile, bcolors.BOLD + "\nData importing ended. " + bcolors.ENDC)
    else:
        runArgsTty(['./redis-' + redisVersion + '/src/redis-cli', '-h', fromIP, '-p', fromPORT, '--no-auth-warning', '-a', fromPWD,
                    'Config', 'set', 'requirepass', ''])
        os.system('date')
        logWrite(pareLogFile, bcolors.BOLD + "\nData importing is starting... Please wait !!!" + bcolors.ENDC)
        runArgsTty(['./redis-' + redisVersion + '/src/redis-cli', '--cluster', 'import', toIP + ':' + toPort,
                    '--cluster-from', fromIP + ':' + fromPORT, '--cluster-copy'], quiet=True)
        os.system('date')
        logWrite(pareLogFile, bcolors.BOLD + "\nData importing ended. " + bcolors.ENDC)
        runArgsTty(['./redis-' + redisVersion + '/src/redis-cli', '-h', fromIP, '-p', fromPORT,
                    'Config', 'set', 'requirepass', fromPWD])
    if redisPwdAuthentication == 'on':
        nodeNumber = 0
        for pareNode in pareNodes:
            nodeIP = pareNode[0][0]
            portNumber = pareNode[1][0]
            nodeNumber = nodeNumber + 1
            if pareNode[4]:
                # print ('Redis configuration will change  will rewrite on Node Number :'+str(nodeNumber)+'  Node IP
                # :'+nodeIP+'  Node Port :'+portNumber )
                runArgsTty(redisCliArgs(nodeIP, portNumber, ['CONFIG', 'SET', 'requirepass', redisPwd]))


												   
														  
																						  
													 
					
		 
				   


def makeRedisCluster(nodesString, redisReplicationNumber):
    nodeAddresses = str(nodesString).split()
    if redisReplicationNumber == '0':
        clusterArgs = redisClusterArgs('create', *nodeAddresses)
    else:
        clusterArgs = redisClusterArgs('create', *nodeAddresses, '--cluster-replicas', redisReplicationNumber)
    logWrite(pareLogFile, bcolors.BOLD + ':: Cluster create string : ' + cmdText(clusterArgs) + bcolors.ENDC)
    runArgsTty(clusterArgs)


def delPareNode(delNodeID):
    try:
        # Force reload pareNodeList to get the latest data
        try:
            import importlib
            importlib.reload(sys.modules['pareNodeList'])
            from pareNodeList import pareNodes as fresh_pareNodes

            # Use the fresh_pareNodes list for validation
            node_id_int = int(delNodeID)
            if node_id_int < 1 or node_id_int > len(fresh_pareNodes):
                logWrite(pareLogFile, f'Error: Invalid node ID {delNodeID}. Valid range is 1-{len(fresh_pareNodes)}')
                return False

            # Use the fresh node data
            pareNode = fresh_pareNodes[node_id_int - 1]
            serverIP = pareNode[0][0]
            serverPORT = pareNode[1][0]
        except Exception as e:
            # Fall back to current pareNodes if reload fails
            node_id_int = int(delNodeID)
            if node_id_int < 1 or node_id_int > len(pareNodes):
                logWrite(pareLogFile, f'Error: Invalid node ID {delNodeID}. Valid range is 1-{len(pareNodes)}')
                return False

            serverIP = pareNodes[node_id_int - 1][0][0]
            serverPORT = pareNodes[node_id_int - 1][1][0]

        nodeNumber = 0
        contactNodeIP = ""
        contactNodePort = ""

        # First, find a healthy node to serve as contact point for the cluster operation
        for pareNode in pareNodes:
            if pareNode[4]:
                if isNodeMaster(pareNode[0][0], str(nodeNumber + 1), pareNode[1][0]):
                    contactNodeIP = pareNode[0][0]
                    contactNodePort = pareNode[1][0]
                    break
            nodeNumber += 1

        # If we couldn't find a contact node, report error
        if not contactNodeIP or not contactNodePort:
            logWrite(pareLogFile, bcolors.FAIL + 'Error: Could not find an active master node to use as contact point' + bcolors.ENDC)
            return False

        # Check if the node to delete is reachable
        if not pingredisNode(serverIP, serverPORT):
            logWrite(pareLogFile, bcolors.WARNING + f'Warning: Node {delNodeID} ({serverIP}:{serverPORT}) is not responding. Will attempt to delete from cluster anyway.' + bcolors.ENDC)

        # Get the cluster node ID of the node we want to delete
        pingStatus, queryRespond = redisCliQuery(serverIP, serverPORT, ['cluster', 'nodes'], grep=['myself'])

        if pingStatus == 0:
            queryRespondList = queryRespond.split(' ')
            nodeId = queryRespondList[0]

            clusterArgs = redisClusterArgs('del-node', contactNodeIP + ':' + contactNodePort, nodeId)

            logWrite(pareLogFile,
                     bcolors.BOLD + 'Deleting node ' + serverIP + ':' + serverPORT + ' (ID: ' + nodeId + ') from cluster using contact node ' +
                     contactNodeIP + ':' + contactNodePort + bcolors.ENDC)
            logWrite(pareLogFile, bcolors.BOLD + 'Command: ' + cmdText(clusterArgs) + bcolors.ENDC)

            procStatus, procResult = runArgs(clusterArgs)
            if procResult.find('[ERR]') == -1:
                logWrite(pareLogFile, queryRespond)
                logWrite(pareLogFile,
                         bcolors.OKGREEN + 'Node ' + serverIP + ':' + serverPORT + ' was successfully deleted from the cluster' + bcolors.ENDC)
                return True
            else:
                logWrite(pareLogFile, queryRespond)
                logWrite(pareLogFile,
                         bcolors.FAIL + '!!! Failed to delete node ' + serverIP + ':' + serverPORT + ' !!!' + bcolors.ENDC)
                logWrite(pareLogFile, bcolors.FAIL + '!!! This node might be a NON-empty master node !!!' + bcolors.ENDC)
                logWrite(pareLogFile, bcolors.FAIL + 'Error: ' + procResult + bcolors.ENDC)
                return False
        else:
            logWrite(pareLogFile,
                     bcolors.FAIL + '!!! Failed to get node ID for ' + serverIP + ':' + serverPORT + ' !!!' + bcolors.ENDC)

            # Special case: Try to get the node ID from a contact node instead
            # This helps when the node is unreachable but still in the cluster config
            lookupStatus, lookupResult = runArgs(redisCliArgs(contactNodeIP, contactNodePort, ['cluster', 'nodes']))
            wanted = str(serverIP) + ':' + str(serverPORT)
            lookupResult = '\n'.join(l for l in lookupResult.splitlines() if wanted in l)

            if lookupStatus == 0 and lookupResult.strip():
                # We found the node info - extract the ID
                try:
                    nodeId = lookupResult.strip().split(' ')[0]

                    logWrite(pareLogFile,
                         bcolors.WARNING + f'Node {serverIP}:{serverPORT} is unreachable but found in cluster config. Using node ID: {nodeId}' + bcolors.ENDC)

                    clusterArgs = redisClusterArgs('del-node', contactNodeIP + ':' + contactNodePort, nodeId)

                    logWrite(pareLogFile, bcolors.BOLD + 'Command: ' + cmdText(clusterArgs) + bcolors.ENDC)

                    procStatus, procResult = runArgs(clusterArgs)
                    if procResult.find('[ERR]') == -1:
                        logWrite(pareLogFile,
                                 bcolors.OKGREEN + 'Node ' + serverIP + ':' + serverPORT + ' was successfully deleted from the cluster' + bcolors.ENDC)
                        return True
                    else:
                        logWrite(pareLogFile,
                                 bcolors.FAIL + '!!! Failed to delete node ' + serverIP + ':' + serverPORT + ' !!!' + bcolors.ENDC)
                        logWrite(pareLogFile, bcolors.FAIL + 'Error: ' + procResult + bcolors.ENDC)
                except Exception as e:
                    logWrite(pareLogFile,
                             bcolors.FAIL + f'Error processing alternate node lookup: {str(e)}' + bcolors.ENDC)

            return False
    except Exception as e:
        import traceback
        logWrite(pareLogFile, bcolors.FAIL + f'Unexpected error in delPareNode: {str(e)}' + bcolors.ENDC)
        logWrite(pareLogFile, bcolors.FAIL + traceback.format_exc() + bcolors.ENDC)
        return False


def addMasterNode(serverIP, serverPORT):
    targetIP = ''
    targetPORT = ''
    nodeNumber = 0
    for pareNode in pareNodes:
        if pareNode[4]:
            if isNodeMaster(pareNode[0][0], str(nodeNumber + 1), pareNode[1][0]):
                targetIP = pareNode[0][0]
                targetPORT = pareNode[1][0]
                break
        nodeNumber += 1
    clusterArgs = redisClusterArgs('add-node', serverIP + ':' + serverPORT, targetIP + ':' + targetPORT)
    if pingredisNode(serverIP, serverPORT):
        logWrite(pareLogFile,
                 bcolors.BOLD + 'Adding new master node to redis cluster : ' + cmdText(clusterArgs) + bcolors.ENDC)
        if runArgsTty(clusterArgs) == 0:
            return True
            logWrite(pareLogFile,
                     bcolors.OKGREEN + 'New Node was added. OK :)!!!: Node IP:' + serverIP + ' PORT:' + serverPORT + bcolors.ENDC)
        else:
            return False
    else:
        return False


def addSlaveNode(serverIP, serverPORT):
    """
    Note: This function is deprecated. Use addSpecificSlaveNode instead to assign
    slave nodes to specific masters.

    Legacy function that attempts to add a new slave node to the Redis cluster
    with automatic master assignment, but this approach is no longer recommended.
    """


def addSpecificSlaveNode(serverIP, serverPORT, cMasterID):
    targetIP = ''
    targetPORT = ''
    nodeNumber = 0

    # Validate master ID format (should be 40 character hex string)
    if not (len(cMasterID) == 40 and all(c in '0123456789abcdef' for c in cMasterID.lower())):
        logWrite(pareLogFile, bcolors.FAIL + 'Invalid master node ID format: ' + cMasterID + '. Expected 40 character hex string.' + bcolors.ENDC)
        return False

    # Find a contact node to use as entry point to the cluster
    for pareNode in pareNodes:
        if pareNode[4]:
            if isNodeMaster(pareNode[0][0], str(nodeNumber + 1), pareNode[1][0]):
                targetIP = pareNode[0][0]
                targetPORT = pareNode[1][0]
                break
        nodeNumber += 1

    # Verify the master ID exists in the cluster
    verifyStatus, verifyOutput = runArgs(redisCliArgs(targetIP, targetPORT, ['CLUSTER', 'NODES']))
    verifyOutput = '\n'.join(l for l in verifyOutput.splitlines() if cMasterID in l)

    if verifyStatus != 0 or not verifyOutput or len(verifyOutput.strip()) == 0:
        logWrite(pareLogFile, bcolors.FAIL + 'Master node ID ' + cMasterID + ' not found in the cluster' + bcolors.ENDC)
        return False

    # Make sure the target is actually a master
    if 'master' not in verifyOutput:
        logWrite(pareLogFile, bcolors.FAIL + 'Node ID ' + cMasterID + ' is not a master node' + bcolors.ENDC)
        return False

    # Build the cluster command
    clusterArgs = redisClusterArgs('add-node', serverIP + ':' + serverPORT, targetIP + ':' + targetPORT,
                                   '--cluster-slave', '--cluster-master-id', cMasterID)

    # Execute the command only if the node is pingable
    if pingredisNode(serverIP, serverPORT):
        logWrite(pareLogFile, bcolors.BOLD + 'Adding new slave node to redis cluster : ' + cmdText(clusterArgs) + bcolors.ENDC)
        cmdStatus, cmdOutput = runArgs(clusterArgs)

        if cmdStatus == 0:
            logWrite(pareLogFile, bcolors.OKGREEN + 'Successfully added slave node to master ' + cMasterID + bcolors.ENDC)
            return True
        else:
            logWrite(pareLogFile, bcolors.FAIL + 'Failed to add slave node: ' + cmdOutput + bcolors.ENDC)
            return False
    else:
        logWrite(pareLogFile, bcolors.FAIL + 'Cannot ping the new node at ' + serverIP + ':' + serverPORT + bcolors.ENDC)
        return False


def getMasterNodesID():
    print('Master Node IDs :')
    pongNumber = 0
    nonPongNumber = 0
    for pareNode in pareNodes:
        nodeIP = pareNode[0][0]
        portNumber = pareNode[1][0]
        if pareNode[4]:
            isPing = pingredisNode(nodeIP, portNumber)
            if isPing:
                print(redisCliQuery(nodeIP, portNumber, ['cluster', 'nodes'], grep=['master'])[1])
                break



def startNode(nodeIP, nodeNumber, portNumber, dedicateCpuCores,redis_version=None):
    startResult = 1
    # Get the latest redisVersion if not explicitly provided
    if redis_version is None:
        import importlib
        importlib.reload(sys.modules['pareConfig'])
        from pareConfig import redisVersion
        redis_version = redisVersion

    startResult = 1

    # Build the correct Redis binary path
    redis_binary_path = redisBinaryBase + 'redis-' + redis_version + '/src/redis-server'
    startDir = redisDataDir if (is_local_server(nodeIP) and os.path.isdir(redisDataDir)) else None   # the old 'cd <data dir>;'
    local_binary = installedRedisServer(redis_version) if is_local_server(nodeIP) else None

    if pingredisNode(nodeIP, portNumber):
        logWrite(pareLogFile,
                 bcolors.WARNING + ':: ' + nodeIP + ' :: WARNING !!! redis node  ' + nodeNumber + ' has been  already started. The process was canceled.' + bcolors.ENDC)
    else:
        if is_local_server(nodeIP):
            if local_binary is None:
                startResult, startOutput = 127, 'redis-server ' + str(redis_version) + ' is not installed on this server'
                logWrite(pareLogFile,
                    bcolors.FAIL + ':: ' + nodeIP + ' :: ERROR starting redis node ' + nodeNumber + ': ' + startOutput + bcolors.ENDC)
                print(bcolors.FAIL + 'Error output: ' + startOutput + bcolors.ENDC)
            elif dedicateCore:
                confFile = redisConfigDir + 'node' + nodeNumber + '/redisN' + nodeNumber + '_P' + portNumber + '.conf'
                print(cmdText(['numactl', '--physcpubind=' + dedicateCpuCores, '--localalloc', local_binary, confFile]))  # Print the command for debugging
                startResult, startOutput = runArgs(['numactl', '--physcpubind=' + dedicateCpuCores, '--localalloc', local_binary, confFile], cwd=startDir)

                # Log both success and error output
                if startResult != 0:
                    logWrite(pareLogFile,
                        bcolors.FAIL + ':: ' + nodeIP + ' :: ERROR starting redis node ' + nodeNumber + ': ' + startOutput + bcolors.ENDC)
                    print(bcolors.FAIL + 'Error output: ' + startOutput + bcolors.ENDC)
            else:
                start_cmd = ['env', local_binary, redisConfigDir + 'node' + nodeNumber + '/redisN' + nodeNumber + '_P' + portNumber + '.conf']   # env just execs it
                print(cmdText(start_cmd))  # Print the command for debugging
                startResult, startOutput = runArgs(start_cmd, cwd=startDir)

                # Log both success and error output
                if startResult != 0:
                    logWrite(pareLogFile,
                        bcolors.FAIL + ':: ' + nodeIP + ' :: ERROR starting redis node ' + nodeNumber + ': ' + startOutput + bcolors.ENDC)
                    print(bcolors.FAIL + 'Error output: ' + startOutput + bcolors.ENDC)
        else:
            if dedicateCore:
                start_cmd = sshArgs(nodeIP, 'cd ' + shq(redisDataDir) + ';numactl --physcpubind=' + shq(dedicateCpuCores) + ' --localalloc ' + shq(redis_binary_path) + ' ' + shq(redisConfigDir + 'node' + nodeNumber + '/redisN' + nodeNumber + '_P' + portNumber + '.conf'))
                print(cmdText(start_cmd))  # Print the command for debugging
                startResult, startOutput = runArgs(start_cmd, cwd=startDir)

                # Log both success and error output
                if startResult != 0:
                    logWrite(pareLogFile,
                        bcolors.FAIL + ':: ' + nodeIP + ' :: ERROR starting redis node ' + nodeNumber + ': ' + startOutput + bcolors.ENDC)
                    print(bcolors.FAIL + 'Error output: ' + startOutput + bcolors.ENDC)
            else:
                start_cmd = sshArgs(nodeIP, 'cd ' + shq(redisDataDir) + ';' + shq(redis_binary_path) + ' ' + shq(redisConfigDir + 'node' + nodeNumber + '/redisN' + nodeNumber + '_P' + portNumber + '.conf'))
                print(cmdText(start_cmd))  # Print the command for debugging
                startResult, startOutput = runArgs(start_cmd, cwd=startDir)

                # Log both success and error output
                if startResult != 0:
                    logWrite(pareLogFile,
                        bcolors.FAIL + ':: ' + nodeIP + ' :: ERROR starting redis node ' + nodeNumber + ': ' + startOutput + bcolors.ENDC)
                    print(bcolors.FAIL + 'Error output: ' + startOutput + bcolors.ENDC)

        if startResult == 0:
            logWrite(pareLogFile,
                     bcolors.OKGREEN + ':: ' + nodeIP + ' :: OK -> redis node  ' + nodeNumber + ' started.' + bcolors.ENDC)
            logWrite(pareLogFile,
                     bcolors.BOLD + ':: ' + nodeIP + ' :: checking... -> redis node : ' + nodeNumber + bcolors.ENDC)
            sleep(5)
            pingStatus, pingResponse = redisCliQuery(nodeIP, portNumber, ['ping'])
            if pingStatus == 0 & pingResponse.find('PONG') > -1:
                logWrite(pareLogFile,
                         bcolors.OKGREEN + ':: ' + nodeIP + ' :: OK  -> redis node : ' + nodeNumber + bcolors.ENDC)
            else:
                logWrite(pareLogFile,
                         bcolors.FAIL + ':: ' + nodeIP + ' :: WARNING !!! redis node  ' + nodeNumber + ' WAS NOT PING. CHECK IT.' + bcolors.ENDC)
        else:
            # Enhanced error reporting
            logWrite(pareLogFile,
                     bcolors.FAIL + ':: ' + nodeIP + ' :: WARNING !!! redis node  ' + nodeNumber + ' DID NOT start. CHECK IT.' + bcolors.ENDC)

            # Check for common error conditions
            try:
                # Verify directory and file permissions
                if is_local_server(nodeIP):
                    config_path = sec.path_inside(redisConfigDir, 'node' + nodeNumber + '/redisN' + nodeNumber + '_P' + portNumber + '.conf')
                    if not os.path.exists(config_path):
                        logWrite(pareLogFile,
                                bcolors.FAIL + 'ERROR: Config file does not exist: ' + config_path + bcolors.ENDC)

                    # Check if the binary exists
                    if local_binary is None:
                        logWrite(pareLogFile,
                                bcolors.FAIL + 'ERROR: Redis server binary does not exist: ' + redis_binary_path + bcolors.ENDC)

                    # Try to get more info by running redis-server with the config directly
                    check_cmd = [local_binary or 'redis-server', config_path, '--test-conf']
                    logWrite(pareLogFile,
                            bcolors.BOLD + 'Running config check: ' + cmdText(check_cmd) + bcolors.ENDC)
                    check_status, check_output = runArgs(check_cmd)
                    logWrite(pareLogFile,
                            bcolors.BOLD + 'Config check result: ' + check_output + bcolors.ENDC)
            except Exception as e:
                logWrite(pareLogFile,
                        bcolors.FAIL + 'Error during troubleshooting: ' + str(e) + bcolors.ENDC)


def switchMasterSlave(nodeIP, nodeNumber, portNumber):
    if isNodeMaster(nodeIP, nodeNumber, portNumber):
        processStatus, processResponse = redisCliQuery(nodeIP, portNumber, ['info', 'replication'], grep=['slave0'])
        spStatus = 1
        if processResponse.find('online') > 0:
            cutCursor1 = processResponse.find('ip=')
            processResponse = processResponse[cutCursor1 + 3:]
            cutCursor2 = processResponse.find(',')
            slaveIP = processResponse[:cutCursor2]
            processResponse = processResponse[cutCursor2:]
            cutCursor3 = processResponse.find('port=')
            processResponse = processResponse[cutCursor3 + 5:]
            cutCursor4 = processResponse.find(',')
            slavePort = processResponse[:cutCursor4]
            logWrite(pareLogFile,
                     bcolors.WARNING + 'Master/slave switch process is starting... This might take some times' + bcolors.ENDC)
            spStatus, spResponse = redisCliQuery(slaveIP, slavePort, ['CLUSTER', 'FAILOVER'])
            # sleep(20)
            if spStatus == 0:
                turnWhile = True
                while turnWhile:
                    spStat, spResp = redisCliQuery(
                        slaveIP, slavePort, ['INFO', 'replication'], with_timeout=True)
                    if spResp.find('role:master') > -1:
                        turnWhile = False
                        logWrite(pareLogFile, bcolors.OKGREEN + 'Switch master/slave command successed.' + bcolors.ENDC)
                        logWrite(pareLogFile,
                                 bcolors.OKBLUE + 'New Slave  IP:PORT ' + nodeIP + ':' + portNumber + bcolors.ENDC)
                        logWrite(pareLogFile,
                                 bcolors.OKBLUE + 'New Master IP:PORT ' + slaveIP + ':' + slavePort + bcolors.ENDC)
                        sleep(3)
                    else:
                        print(bcolors.WARNING + 'Switch master/slave continue... Please wait' + bcolors.ENDC)
                        sleep(5)

                return True
            else:
                logWrite(pareLogFile, bcolors.FAIL + '!!! Switch master/slave command failed. !!!' + bcolors.ENDC)
                return False

        else:
            logWrite(pareLogFile, bcolors.FAIL + '!!! There is no designated slave for node :' + str(
                nodeNumber) + ' . Operation was canceled !!!' + bcolors.ENDC)
            return False
    else:
        logWrite(pareLogFile, bcolors.FAIL + '!!!This node is not Master. The process canceled!!!' + bcolors.ENDC)
        return False


def killNode(nodeIP, nodeNumber, portNumber):
    processResponse = ''
    processID = 'NULL'
    killNode = 'NO'
    hasSlave = False

    # Use slaveORMasterNode instead of isNodeMaster for more reliable role identification
    if slaveORMasterNode(nodeIP, portNumber) == 'M':
        myResponse = input(
            bcolors.FAIL + "\nThis node is Master node( nodeIP:" + nodeIP + " nodePort:" + portNumber + "), Do you want to stop this node (yes/no): " + bcolors.ENDC)
        myResponse = myResponse.lower()
        if myResponse == 'yes':
            if isNodeHasSlave(nodeIP, nodeNumber, portNumber):
                isSwitch = switchMasterSlave(nodeIP, nodeNumber, portNumber)
                if isSwitch:
                    killNode = 'YES'
                else:
                    myResponse = input(
                        bcolors.FAIL + "\n Switching Master to slave failed \n Do you want to continue (force kill) ? "
                                       "(yes/no): " + bcolors.ENDC)
                    if myResponse == 'yes':
                        killNode = 'YES'
                    elif myResponse == 'no':
                        print(bcolors.WARNING + ' You canceled stopping process.' + bcolors.ENDC)
                        sleep(2)
                    else:
                        print(bcolors.FAIL + 'You entered wrong value :' + myResponse + bcolors.ENDC)
            else:
                myResponse = input(
                    "\n!!!! This node is Master node, and has no slave !!!!!\n !!!! which means that redis cluster will be DOWN(FAIL) !!!!!\n Do you want to continue ? (yes/no): " + bcolors.ENDC)
                myResponse = myResponse.lower()
                if myResponse == 'yes':
                    killNode = 'YES'
                elif myResponse == 'no':
                    print(bcolors.WARNING + ' You canceled stopping process.' + bcolors.ENDC)
                    sleep(2)
                else:
                    print(bcolors.FAIL + 'You entered wrong value :' + myResponse + bcolors.ENDC)
                    sleep(2)
        elif myResponse == 'no':
            killNode = 'NO'
            print(bcolors.WARNING + ' You canceled stopping process.' + bcolors.ENDC)
            sleep(3)
        else:
            print(bcolors.FAIL + 'You entered wrong value :' + myResponse + bcolors.ENDC)
    else:
        # This is a slave node, no need to confirm
        killNode = 'YES'

    processStatus, processResponse = redisCliQuery(nodeIP, portNumber, ['info', 'server'], grep=['process_id:'])
    prCursor = processResponse.find('process_id:')
    processID = processResponse[prCursor + 11:].strip()  # Extract process ID
    if not validPid(processID):
        processID = 'NULL'    # never hand anything but a number to kill
    if is_local_server(nodeIP) and processID != 'NULL' and killNode == 'YES':
        killResult = runArgsTty(['kill', processID])
        turnWhile = True
        while turnWhile:
            killResult, killOutput = localRedisProcess(processID)
            if killOutput.find(processID) > -1:
                print(bcolors.WARNING + '!!! Redis Node Stopping process continue... !!! Please wait. ' + bcolors.ENDC)
                sleep(5)
            else:
                logWrite(pareLogFile, bcolors.BOLD + '!!! Redis Node Stopped !!! ' + bcolors.ENDC)
                turnWhile = False

        sleep(2)
        return True
    elif not is_local_server(nodeIP) and processID != 'NULL' and killNode == 'YES':
        killResult = runArgsTty(sshArgs(nodeIP, 'kill  ' + shq(processID)))
        turnWhile = True
        while turnWhile:
            killResult, killOutput = runArgs(
                sshArgs(nodeIP, 'ps -ef | grep redis-server | grep ' + shq(processID) + ' | grep -v "grep"'))
            if killOutput.find(processID) > -1:
                print(bcolors.WARNING + '!!! Redis Node Stopping process continue... !!! Please wait. ' + bcolors.ENDC)
                sleep(5)
            else:
                logWrite(pareLogFile, bcolors.BOLD + '!!! Redis Node Stopped !!! ' + bcolors.ENDC)
                turnWhile = False
        sleep(2)
        return True
    else:
        print('!!!The process canceled!!!')
        return False


def stopNode(nodeIP, nodeNumber, portNumber, non_interactive=False):
    stopResult = 1
    if pingredisNode(nodeIP, portNumber):
        if non_interactive:
            # Non-interactive version for web interface
            return kill_node_non_interactive(nodeIP, nodeNumber, portNumber)
        else:
            return killNode(nodeIP, nodeNumber, portNumber)
    else:
        logWrite(pareLogFile,
                 bcolors.FAIL + ':: ' + nodeIP + ' :: WARNING !!! redis node  ' + nodeNumber + 'has been already '
                                                                                               'stopped. The process '
                                                                                               'was canceled.' +
                 bcolors.ENDC)
        return True


def kill_node_non_interactive(nodeIP, nodeNumber, portNumber):
    """Non-interactive version of killNode for web interface"""
    processID = 'NULL'

    # Get the process ID
    processStatus, processResponse = redisCliQuery(nodeIP, portNumber, ['info', 'server'], grep=['process_id:'])

    if processStatus == 0 and 'process_id:' in processResponse:
        prCursor = processResponse.find('process_id:')
        processID = processResponse[prCursor + 11:].strip()  # Extract process ID
        if not validPid(processID):
            logWrite(pareLogFile, bcolors.FAIL + f'Cannot stop {nodeIP}:{portNumber}: unexpected process ID' + bcolors.ENDC)
            return False

        logWrite(pareLogFile, f'Stopping Redis node {nodeIP}:{portNumber} (process ID: {processID})')

        if is_local_server(nodeIP):
            # Local node
            killResult = runArgsTty(['kill', processID])
            stopResult = wait_for_process_end(processID)
        else:
            # Remote node
            killResult = runArgsTty(sshArgs(nodeIP, 'kill ' + shq(processID)))
            stopResult = wait_for_remote_process_end(nodeIP, processID)

        if not stopResult:
            logWrite(pareLogFile, bcolors.FAIL + f'!!! Redis Node (PID: {processID}) did not stop in time. Restart canceled !!!' + bcolors.ENDC)
            return False

        logWrite(pareLogFile, bcolors.BOLD + '!!! Redis Node Stopped !!! ' + bcolors.ENDC)
        return True


def wait_for_process_end(processID):
    """Wait for a process to end, checking every 10 seconds until 1 minute is over, then every 30 seconds, within 5 minutes"""
    deadline = time() + 300
    interval = 10
    started = time()
    attempt = 0
    while time() < deadline:
        attempt = attempt + 1
        killResult, killOutput = localRedisProcess(processID)

        if killOutput.find(processID) == -1:
            return True  # Process has ended

        logWrite(pareLogFile, bcolors.WARNING + f'!!! Redis Node Stopping process continue... (attempt {attempt}) !!! Please wait.' + bcolors.ENDC)

        if time() - started >= 60:
            interval = 30
        sleep(interval)

    logWrite(pareLogFile, bcolors.FAIL + f'!!! Redis Node may still be running (PID: {processID}) after 5 minutes !!!' + bcolors.ENDC)
    return False


def wait_for_remote_process_end(nodeIP, processID):
    """Wait for a process to end on a remote server, checking every 10 seconds until 1 minute is over, then every 30 seconds, within 5 minutes"""
    deadline = time() + 300
    interval = 10
    started = time()
    attempt = 0
    while time() < deadline:
        attempt = attempt + 1
        killResult, killOutput = runArgs(
            sshArgs(nodeIP, 'ps -ef | grep redis-server | grep ' + shq(processID) + ' | grep -v grep'))

        if not killOutput.strip():
            return True  # Process has ended

        logWrite(pareLogFile, bcolors.WARNING + f'!!! Remote Redis Node Stopping process continue... (attempt {attempt}) !!! Please wait.' + bcolors.ENDC)

        if time() - started >= 60:
            interval = 30
        sleep(interval)

    logWrite(pareLogFile, bcolors.FAIL + f'!!! Remote Redis Node may still be running (PID: {processID}) after 5 minutes !!!' + bcolors.ENDC)
    return False


def restartNode(nodeIP, nodeNumber, portNumber, dedicateCpuCores, redis_version=None):
    stopResult = stopNode(nodeIP, nodeNumber, portNumber)
    if not stopResult:
        logWrite(pareLogFile, bcolors.FAIL + ':: ' + nodeIP + ' :: ERROR !!! redis node  ' + nodeNumber + ' was not stopped in time. Restart canceled !!!' + bcolors.ENDC)
        return False
    startNode(nodeIP, nodeNumber, portNumber, dedicateCpuCores, redis_version)
    return True


def logWrite(logfile, message):
    """
    Write a message to the specified log file and print to console.

    Args:
        logfile: The path to the log file
        message: The message to write to the log file
    """
    try:
        with open(logfile, 'a') as f:
            f.write(f"{message}\n")
        print(message)  # Also print to console
    except Exception as e:
        print(f"Error writing to log file: {e}")


# Make sure pareLogFile is defined
if 'pareLogFile' not in globals():
    pareLogFile = "/tmp/paredicma.log"

# ---------------------------------------------------------------------------
# Redis tarballs and build trees live under redisBinaryBase, never in the working directory:
#   <redisBinaryBase>tarballs/        downloaded or uploaded redis-X.Y.Z.tar.gz files
#   <redisBinaryBase>.build/build-*   temporary build area, removed after every build (success or not)
#   <redisBinaryBase>redis-X.Y.Z/     the finished build: a COPY of the build tree. rsync skips files
#                                     that are already identical, so repeating a build is cheap.
# ---------------------------------------------------------------------------
def redisTarballDir():
    """Where downloaded and uploaded Redis tarballs are kept."""
    return redisBinaryBase + 'tarballs/'


def findRedisTarball(name):
    """
    Full path of a Redis tarball, or None. Looks in the tarball directory first, then in the working
    directory (tarballs that were placed there by hand keep working). `name` may also be a path.
    """
    base = os.path.basename(str(name))
    if not re.fullmatch(r'redis-[0-9][A-Za-z0-9._-]{0,48}\.tar\.gz', base):
        return None    # only real Redis release file names are ever looked up
    candidates = [sec.path_inside(redisTarballDir(), base), sec.path_inside(os.getcwd(), base)]
    explicit = str(name)
    if os.path.isabs(explicit):         # an absolute path is honoured only below the binary base directory
        try:
            candidates.insert(1, sec.path_inside(redisBinaryBase, os.path.relpath(explicit, redisBinaryBase)))
        except sec.InputError:
            pass
    for candidate in candidates:
        if os.path.isfile(candidate):
            return os.path.abspath(candidate)
    return None


def redisBuiltTree(version):
    """Directory of the finished build of a Redis version (with trailing slash)."""
    return sec.path_inside(redisBinaryBase, 'redis-' + str(version)) + '/'


def redisBuiltWithModules(version):
    """True when the finished build of this version contains compiled module libraries."""
    import glob
    return bool(glob.glob(redisBuiltTree(version) + 'modules/*/*.so'))


@contextlib.contextmanager
def redisBuildArea():
    """Temporary build directory inside redisBinaryBase. It is removed afterwards, whatever happens."""
    root = redisBinaryBase + '.build/'
    os.makedirs(root, exist_ok=True)
    stage = tempfile.mkdtemp(prefix='build-', dir=root)
    try:
        yield stage
    finally:
        shutil.rmtree(stage, ignore_errors=True)
        try:
            os.rmdir(root)      # only succeeds when no other build is running
        except OSError:
            pass


def _syncDir(src, dest, delete=False):
    """Copy the contents of directory src (trailing slash) into dest. rsync skips identical files."""
    if shutil.which('rsync'):
        cmd = ['rsync', '-a'] + (['--delete'] if delete else []) + [src, dest]
    else:
        cmd = ['cp', '-pR', src.rstrip('/') + '/.', dest]
    return runArgs(cmd)


def _validRedisVersion(version):
    """A Redis version string safe to use in file names and shell commands (e.g. 8.0.2 or 8.0-rc1)."""
    return isinstance(version, str) and re.fullmatch(r'[0-9][A-Za-z0-9._-]{0,30}', version) is not None


def buildAndPublishRedis(tarPath, version, withModules=None, afterBuild=None):
    """
    Extract tarPath in a temporary build area, build Redis there and copy the finished tree to
    redisBinaryBase/redis-<version>/. The working directory is never touched.
    afterBuild(treeDir) may run extra steps (e.g. 'make test'); returning False stops before the copy.

    Returns {'ok': bool, 'step': 'extract'|'compile'|'test'|'copy'|'done', 'message': str,
             'output': str, 'target': str}
    """
    if not _validRedisVersion(version):
        return {'ok': False, 'step': 'extract', 'message': 'Invalid Redis version', 'output': '', 'target': ''}
    target = redisBuiltTree(version)
    with redisBuildArea() as stage:
        extractStatus, extractOutput = runArgs(['tar', '-xzf', tarPath, '-C', stage])
        tree = sec.path_inside(stage, 'redis-' + version)
        if extractStatus != 0 or not os.path.isdir(tree):
            reason = extractOutput if extractStatus != 0 else f'the package does not contain a redis-{version} folder'
            return {'ok': False, 'step': 'extract', 'message': f'Failed to extract {os.path.basename(tarPath)}: {reason}',
                    'output': extractOutput, 'target': target}

        buildStatus, buildOutput = runArgs(['sh', '-c', redisMakeCommand(withModules)], cwd=tree)
        if buildStatus != 0 or not redisBuildSucceeded(buildOutput, withModules):
            return {'ok': False, 'step': 'compile', 'message': 'Compilation failed',
                    'output': buildOutput, 'target': target}

        if afterBuild is not None and not afterBuild(tree):
            return {'ok': False, 'step': 'test', 'message': 'Stopped after the build (tests were not accepted)',
                    'output': buildOutput, 'target': target}

        os.makedirs(target, exist_ok=True)
        copyStatus, copyOutput = _syncDir(tree + '/', target, delete=True)
        if copyStatus != 0:
            return {'ok': False, 'step': 'copy', 'message': f'Compiled, but copying to {target} failed: {copyOutput}',
                    'output': copyOutput, 'target': target}
    return {'ok': True, 'step': 'done', 'message': f'Redis {version} compiled and copied to {target}',
            'output': buildOutput, 'target': target}


def _copyBuiltTree(myServerIP, myRedisVersion, destDir):
    """Copy the finished build redisBinaryBase/redis-X/ to destDir on this or a remote server."""
    source = redisBuiltTree(myRedisVersion)
    if not os.path.isfile(source + 'src/redis-server'):
        logWrite(pareLogFile,
                 bcolors.FAIL + f' !!! Redis {myRedisVersion} is not compiled yet (no {source}src/redis-server) !!!' + bcolors.ENDC)
        return False
    if is_local_server(myServerIP):
        if os.path.abspath(source) == os.path.abspath(destDir):
            logWrite(pareLogFile,
                     bcolors.OKGREEN + f':: {myServerIP} :: OK -> redis binary is already in {destDir}' + bcolors.ENDC)
            return True
        if not makeDir(destDir):
            logWrite(pareLogFile,
                     bcolors.FAIL + ' !!! A problem occurred while creating local binary directory !!!' + bcolors.ENDC)
            return False
        cmdStatus, cmdResponse = _syncDir(source, destDir)
        if cmdStatus == 0:
            logWrite(pareLogFile,
                     bcolors.OKGREEN + f':: {myServerIP} :: OK -> redis binary was copied.' + bcolors.ENDC)
            return True
        logWrite(pareLogFile,
                 bcolors.FAIL + ' !!! A problem occurred while copying binary files locally !!!' + bcolors.ENDC)
        return False
    if not makeRemoteDir(destDir, myServerIP):
        logWrite(pareLogFile,
                 bcolors.FAIL + ' !!! A problem occurred while creating remote binary directory !!!' + bcolors.ENDC)
        return False
    cmdStatus, cmdResponse = runArgs(['rsync', '-aqz', source, f'{pareOSUser}@{myServerIP}:{destDir}'])
    if cmdStatus == 0:
        logWrite(pareLogFile,
                 bcolors.OKGREEN + f':: {myServerIP} :: OK -> redis binary was copied via rsync.' + bcolors.ENDC)
        return True
    logWrite(pareLogFile,
             bcolors.FAIL + ' !!! A problem occurred while copying binary files remotely using rsync !!!' + bcolors.ENDC)
    return False


def redisBinaryCopier(myServerIP, myRedisVersion):
    return _copyBuiltTree(myServerIP, myRedisVersion, redisBinaryDir)


def redisNewBinaryCopier(myServerIP, myRedisVersion):
    global redisBinaryDir
    global redisVersion
    redisBinaryDir = redisBinaryDir.replace('redis-' + redisVersion, 'redis-' + myRedisVersion)
    return _copyBuiltTree(myServerIP, myRedisVersion, redisBinaryDir)


def compileRedis(redisTarFileName, redisCurrentVersion, withModules=None):
    """
    Builds Redis from a tarball and copies the result to redisBinaryBase/redis-<version>/.
    withModules: None = plain make (legacy), False = core only, True = core + modules.
    The working directory is not used: see redisBuildArea().
    """
    prereq = check_redis_compile_requirements_local()
    if not prereq['ok']:
        logWrite(pareLogFile, bcolors.FAIL + ' :: ' + prereq['message'] + bcolors.ENDC)
        return False

    if withModules:
        modPrereq = check_redis_module_requirements()
        if not modPrereq['ok']:
            logWrite(pareLogFile, bcolors.FAIL + ' :: ' + modPrereq['message'] + bcolors.ENDC)
            return False

    if prereq['missing_optional']:
        logWrite(
            pareLogFile,
            bcolors.WARNING + ' :: Optional compile tools missing: ' + ', '.join(prereq['missing_optional']) + bcolors.ENDC
        )

    tarPath = findRedisTarball(redisTarFileName)
    if not tarPath:
        logWrite(pareLogFile,
                 bcolors.FAIL + f' :: ERROR: Redis tar file not found: {redisTarFileName} '
                                f'(looked in {redisTarballDir()} and the working directory)' + bcolors.ENDC)
        return False

    logWrite(pareLogFile,
             bcolors.OKGREEN + ' ::' + tarPath + ' will be extracted and compiled in a temporary build area.\n'
                               'please wait, the process (compile Redis - make) continue...' + bcolors.ENDC)

    def afterBuild(tree):
        """Interactive 'make test' step, run in the build area before the result is copied."""
        logWrite(pareLogFile, bcolors.OKGREEN + ' :: OK ->  redis was compiled.' + bcolors.ENDC)
        doMakeTest = input(bcolors.BOLD + '\n Do you want to "make test" Press (yes/no): ' + bcolors.ENDC)
        doMakeTest = doMakeTest.lower()
        if doMakeTest == 'yes':
            logWrite(pareLogFile,
                     bcolors.WARNING + 'please wait, the process (compile test - make test ) continue...' + bcolors.ENDC)
            compileResponseTest = runArgs(['make', 'test'], cwd=tree)[1]
            if compileResponseTest.find('All tests passed') != -1:
                logWrite(pareLogFile, bcolors.OKGREEN + ' :: OK -> redis make test is successfull.' + bcolors.ENDC)
                return True
            doContinue = input(
                bcolors.FAIL + '!!! A problem was occurred, during "make test". \n You should run command  '
                               '"make test" manually on another screen then you should continue from here.  '
                               '\n Do you want to continue? Press (yes/no): ' + bcolors.ENDC)
            return doContinue.lower() == 'yes'
        if doMakeTest == 'no':
            logWrite(pareLogFile, bcolors.WARNING + 'You entered "no" . "make test" canceled.' + bcolors.ENDC)
        else:
            logWrite(pareLogFile,
                     bcolors.WARNING + ' !!! You entered wrong value. "make test" canceled !!!' + bcolors.ENDC)
        return True

    result = buildAndPublishRedis(tarPath, redisCurrentVersion, withModules, afterBuild)
    if result['ok']:
        logWrite(pareLogFile, bcolors.OKGREEN + ' :: ' + result['message'] + bcolors.ENDC)
    else:
        logWrite(pareLogFile, bcolors.FAIL + ' :: ' + result['message'] + bcolors.ENDC)
    return result['ok']


def compileRedisRemote(serverIP, redisTarFileName, redisCurrentVersion, withModules=None):
    """
    Compiles Redis on a remote server.
    This is necessary when remote servers have different architectures (e.g., Linux vs macOS).
    The tar file is copied to the remote server and compiled there.
    withModules: None = plain make (legacy), False = core only, True = core + modules.

    Returns True if compilation was successful, False otherwise.
    """
    if is_local_server(serverIP):
        logWrite(pareLogFile,
                 bcolors.WARNING + f' ::{serverIP}:: Skipping remote compile - this is the local server.' + bcolors.ENDC)
        return True
    
    logWrite(pareLogFile,
             bcolors.BOLD + f' ::{serverIP}:: Starting remote Redis compilation...' + bcolors.ENDC)

    prereq = check_redis_compile_requirements_remote(serverIP)
    if not prereq['ok']:
        logWrite(pareLogFile, bcolors.FAIL + f' ::{serverIP}:: {prereq["message"]}' + bcolors.ENDC)
        return False

    if prereq['missing_optional']:
        logWrite(
            pareLogFile,
            bcolors.WARNING + f' ::{serverIP}:: Optional compile tools missing: ' + ', '.join(prereq['missing_optional']) + bcolors.ENDC
        )

    if withModules:
        modPrereq = check_redis_module_requirements(serverIP)
        if not modPrereq['ok']:
            logWrite(pareLogFile, bcolors.FAIL + f' ::{serverIP}:: ' + modPrereq['message'] + bcolors.ENDC)
            return False

    if not _validRedisVersion(redisCurrentVersion) or not re.fullmatch(r'[A-Za-z0-9.-]{1,253}', str(serverIP)):
        logWrite(pareLogFile, bcolors.FAIL + ' !!! Invalid server address or Redis version, compile refused !!!' + bcolors.ENDC)
        return False

    # Check if tar file exists locally (tarball directory first, then the working directory)
    tarPath = findRedisTarball(redisTarFileName)
    if not tarPath:
        logWrite(pareLogFile,
                 bcolors.FAIL + f' :: ERROR: Redis tar file not found: {redisTarFileName} '
                                f'(looked in {redisTarballDir()} and the working directory)' + bcolors.ENDC)
        return False
    
    # Create binary base directory on remote server
    if not makeRemoteDir(redisBinaryBase, serverIP):
        logWrite(pareLogFile,
                 bcolors.FAIL + f' ::{serverIP}:: Failed to create binary base directory: {redisBinaryBase}' + bcolors.ENDC)
        return False
    
    # Copy tar file to remote server
    logWrite(pareLogFile,
             bcolors.BOLD + f' ::{serverIP}:: Copying Redis tar file to remote server...' + bcolors.ENDC)
    
    scpStatus, scpOutput = runArgs(['scp', tarPath, f'{pareOSUser}@{serverIP}:{redisBinaryBase}'])
    
    if scpStatus != 0:
        logWrite(pareLogFile,
                 bcolors.FAIL + f' ::{serverIP}:: Failed to copy tar file: {scpOutput}' + bcolors.ENDC)
        return False
    
    logWrite(pareLogFile,
             bcolors.OKGREEN + f' ::{serverIP}:: Tar file copied successfully.' + bcolors.ENDC)
    
    # Extract and compile on remote server
    logWrite(pareLogFile,
             bcolors.BOLD + f' ::{serverIP}:: Extracting and compiling Redis (this may take a few minutes)...' + bcolors.ENDC)
    
    remote_compile_cmd = sshArgs(
        serverIP,
        'cd ' + shq(redisBinaryBase) + ' && '
        + 'tar -xvf ' + shq(os.path.basename(tarPath)) + ' && '
        + 'cd ' + shq('redis-' + redisCurrentVersion) + ' && '
        + redisMakeCommand(withModules))

    compileStatus, compileOutput = runArgs(remote_compile_cmd)

    # Check for successful compilation (look for "make test" in output which indicates success)
    if redisBuildSucceeded(compileOutput, withModules):
        logWrite(pareLogFile,
                 bcolors.OKGREEN + f' ::{serverIP}:: Redis compiled successfully on remote server.' + bcolors.ENDC)
        
        # Verify the binary exists
        verify_cmd = sshArgs(
            serverIP,
            'test -x ' + shq(redisBinaryBase + 'redis-' + redisCurrentVersion + '/src/redis-server') + ' && echo EXISTS')
        verifyStatus, verifyOutput = runArgs(verify_cmd)
        
        if 'EXISTS' in verifyOutput:
            logWrite(pareLogFile,
                     bcolors.OKGREEN + f' ::{serverIP}:: Redis binary verified at {redisBinaryBase}redis-{redisCurrentVersion}/src/redis-server' + bcolors.ENDC)
            return True
        else:
            logWrite(pareLogFile,
                     bcolors.FAIL + f' ::{serverIP}:: Compilation appeared successful but binary not found!' + bcolors.ENDC)
            return False
    else:
        logWrite(pareLogFile,
                 bcolors.FAIL + f' ::{serverIP}:: Remote compilation failed. Output: {compileOutput[-500:]}' + bcolors.ENDC)
        return False


def redisConfText(nodeIP, nodeNumber, portNumber, maxMemorySize):
    """The text of one node's redis.conf (pure: nothing is written). redisConfMaker writes and distributes it."""
    redisConfigText = '#######This config file was generated by paredicma#######\n'
    redisConfigText += 'bind ' + nodeIP + '\n'
    redisConfigText += 'port ' + portNumber + '\n'
    # Pin the data directory (rdb and aof files). Without it Redis uses the directory it was started from, and a node
    # restarted from another directory (systemd, another shell) comes up with no data.
    redisConfigText += 'dir "' + redisDataDir + '"\n'
    redisConfigText += 'unixsocket "' + unixSocketDir + 'redisN' + nodeNumber + '_P' + portNumber + '.sock"\n'
    redisConfigText += 'pidfile "' + pidFileDir + 'redisN' + nodeNumber + '_P' + portNumber + '.pid"\n'
    redisConfigText += 'logfile "' + redisLogDir + 'redisN' + nodeNumber + '_P' + portNumber + '.log"\n'
    if rdb == 'on':
        redisConfigText += 'dbfilename  "dumpN' + nodeNumber + '_P' + portNumber + '.rdb"\n'
        redisConfigText += rdbValue + '\n'
    if aof == 'on':
        redisConfigText += 'appendonly yes\n'
        redisConfigText += 'appendfilename  "appendonlyN' + nodeNumber + '_P' + portNumber + '.aof"\n'
        redisConfigText += aofValue + '\n'
    if redisCluster == 'on':
        redisConfigText += 'cluster-enabled yes\n'
        redisConfigText += 'cluster-config-file "' + redisConfigDir + 'node' + nodeNumber + '/' + 'node' + nodeNumber + '_P' + portNumber + '.conf"\n'
        redisConfigText += clusterNodeTimeout + '\n'
        redisConfigText += clusterParameters + '\n'
    if maxMemory == 'on':
        redisConfigText += 'maxmemory ' + maxMemorySize + '\n'
    if redisPwdAuthentication == 'on':
        redisConfigText += 'requirepass "' + redisPwd + '"\n'
        redisConfigText += 'masterauth "' + redisPwd + '"'
    redisConfigText += redisParameters
    return redisConfigText


def redisConfMaker(nodeIP, nodeNumber, portNumber, maxMemorySize):
    redisConfigText = redisConfText(nodeIP, nodeNumber, portNumber, maxMemorySize)
    try:
        os.makedirs(pareTmpDir, exist_ok=True)      # the local work directory may not exist yet on a fresh install
    except OSError as e:
        logWrite(pareLogFile,
                 bcolors.FAIL + ' ::' + nodeIP + ':: Cannot create the local directory ' + pareTmpDir + ' : ' + str(e) + bcolors.ENDC)
        return False
    if not fileClearWrite(pareTmpDir + 'redisN' + nodeNumber + '_P' + portNumber + '.conf', redisConfigText):
        logWrite(pareLogFile,
                 bcolors.FAIL + ' ::' + nodeIP + ':: Cannot write ' + pareTmpDir + 'redisN' + nodeNumber + '_P' + portNumber + '.conf' + bcolors.ENDC)
        return False
    logWrite(pareLogFile,
             bcolors.OKGREEN + ' ::' + nodeIP + '::' + pareTmpDir + 'redisN' + nodeNumber + '_P' + portNumber + '.conf file was created.' + bcolors.ENDC)

    targetDir = redisConfigDir + 'node' + nodeNumber + '/'

    if is_local_server(nodeIP):
        # First verify target directory exists
        if not os.path.exists(targetDir):
            try:
                os.makedirs(targetDir)
                logWrite(pareLogFile,
                         bcolors.OKGREEN + ' ::' + nodeIP + ':: Directory created: ' + targetDir + bcolors.ENDC)
            except Exception as e:
                logWrite(pareLogFile,
                         bcolors.FAIL + ' ::' + nodeIP + ':: ERROR creating directory: ' + targetDir + ' - ' + str(e) + bcolors.ENDC)
                return False

        # Now copy the file
        copyStatus, copyOutput = runArgs(
            ['cp', '-f', pareTmpDir + 'redisN' + nodeNumber + '_P' + portNumber + '.conf', targetDir])

        if copyStatus == 0:
            # Verify file was actually copied
            if os.path.exists(targetDir + 'redisN' + nodeNumber + '_P' + portNumber + '.conf'):
                logWrite(pareLogFile,
                     bcolors.OKGREEN + ' ::' + nodeIP + ':: redisN' + nodeNumber + '_P' + portNumber + '.conf file was copied.' + bcolors.ENDC)
                return True
            else:
                logWrite(pareLogFile,
                     bcolors.FAIL + ' ::' + nodeIP + ':: File copy appeared to succeed but file not found in destination! Check permissions.' + bcolors.ENDC)
                return False
        else:
            logWrite(pareLogFile,
                     bcolors.FAIL + ' ::' + nodeIP + ':: ERROR copying file: ' + copyOutput + bcolors.ENDC)
            return False
    else:
        # For remote nodes, first make sure the directory exists
        mkdirStatus, mkdirOutput = runArgs(
            sshArgs(nodeIP, 'mkdir -p ' + shq(targetDir)))

        if mkdirStatus != 0:
            logWrite(pareLogFile,
                     bcolors.FAIL + ' ::' + nodeIP + ':: ERROR creating directory on remote server: ' + mkdirOutput + bcolors.ENDC)
            return False

        # Now copy the file
        copyStatus, copyOutput = runArgs(
            ['scp', pareTmpDir + 'redisN' + nodeNumber + '_P' + portNumber + '.conf', pareOSUser + '@' + nodeIP + ':' + targetDir])

        if copyStatus == 0:
            # Verify file was copied
            verifyStatus, verifyOutput = runArgs(
                sshArgs(nodeIP, 'ls ' + shq(targetDir + 'redisN' + nodeNumber + '_P' + portNumber + '.conf')))

            if verifyStatus == 0:
                logWrite(pareLogFile,
                         bcolors.OKGREEN + ' ::' + nodeIP + ':: redisN' + nodeNumber + '_P' + portNumber + '.conf file was copied.' + bcolors.ENDC)
                return True
            else:
                logWrite(pareLogFile,
                         bcolors.FAIL + ' ::' + nodeIP + ':: File copy appeared to succeed but file not found in destination! Check permissions. ' + verifyOutput + bcolors.ENDC)
                return False
        else:
            logWrite(pareLogFile,
                     bcolors.FAIL + ' ::' + nodeIP + ':: redisN' + nodeNumber + '_P' + portNumber + '.conf ERROR when file copy: ' + copyOutput + bcolors.ENDC)
            return False


def redisDirMaker(nodeIP, nodeNumber, redis_version=None):
    """
    Creates the necessary directories for Redis on local or remote server.
    redis_version: the version whose binary directory is prepared (default: the configured one).
    Returns True if all directories were successfully created, False otherwise.
    """
    directoryDone = True
    if redis_version:
        try:
            if not _validRedisVersion(str(redis_version)):
                raise sec.InputError('Invalid Redis version.')
            binaryDir = sec.path_inside(redisBinaryBase, 'redis-' + str(redis_version)) + '/'
        except sec.InputError:
            logWrite(pareLogFile, bcolors.FAIL + ' ::' + nodeIP + ':: Invalid Redis version, no directories were created' + bcolors.ENDC)
            return False
    else:
        binaryDir = redisBinaryDir

    if is_local_server(nodeIP):
        # Local server
        directories = [
            redisDataDir,
            redisConfigDir,
            redisLogDir,
            binaryDir,
            unixSocketDir,
            pidFileDir,
            redisConfigDir + 'node' + nodeNumber
        ]

        for directory in directories:
            if not makeDir(directory):
                logWrite(pareLogFile,
                         bcolors.FAIL + ' ::' + nodeIP + ':: Failed to create directory: ' + directory + bcolors.ENDC)
                directoryDone = False
    else:
        # Remote server
        print(bcolors.WARNING + 'Working on remote server...' + bcolors.ENDC)
        directories = [
            redisDataDir,
            redisConfigDir,
            redisLogDir,
            binaryDir,
            unixSocketDir,
            pidFileDir,
            redisConfigDir + 'node' + nodeNumber
        ]

        for directory in directories:
            if not makeRemoteDir(directory, nodeIP):
                logWrite(pareLogFile,
                         bcolors.FAIL + ' ::' + nodeIP + ':: Failed to create directory: ' + directory + bcolors.ENDC)
                directoryDone = False

    return directoryDone


def makeRemoteDir(dir_name, nodeIP):
    try:
        # Check if the directory exists remotely
        isOK, checkOutput = runArgs(
            sshArgs(nodeIP, 'if [ -d ' + shq(dir_name) + ' ]; then echo yesThereIs; else echo noThereIsNot; fi')
        )

        # Check for connection issues
        if isOK != 0:
            logWrite(pareLogFile,
                     bcolors.FAIL + ' ::' + nodeIP + ':: SSH connection failed when checking directory: ' + dir_name + ' - ' + checkOutput + bcolors.ENDC)
            return False

        if 'yesThereIs' in checkOutput:
            # Directory already exists remotely
            logWrite(pareLogFile,
                     bcolors.WARNING + ' ::' + nodeIP + ':: Directory already exists = ' + dir_name + bcolors.ENDC)
            return True
        else:
            # Directory doesn't exist, create it remotely
            mkdirStatus, mkdirOutput = runArgs(
                sshArgs(nodeIP, 'mkdir -p ' + shq(dir_name))
            )

            if mkdirStatus == 0:
                logWrite(pareLogFile,
                         bcolors.OKGREEN + ' ::' + nodeIP + ':: Directory was created = ' + dir_name + bcolors.ENDC)
                return True
            else:
                logWrite(pareLogFile,
                         bcolors.FAIL + ' ::' + nodeIP + ':: Failed to create directory: ' + dir_name + ' - ' + mkdirOutput + bcolors.ENDC)
                return False

    except Exception as e:
        logWrite(pareLogFile,
                 bcolors.FAIL + ' ::' + nodeIP + ':: Error occurred while creating directory: ' + dir_name + ' - ' + str(e) + bcolors.ENDC)
        return False


def makeDir(dir_name):
    try:
        if os.path.isdir(dir_name):
            logWrite(pareLogFile, bcolors.WARNING + 'Directory already exists = ' + dir_name + bcolors.ENDC)
            return True
        else:
            os.makedirs(dir_name, exist_ok=True)
            logWrite(pareLogFile, bcolors.OKGREEN + 'Directory was created = ' + dir_name + bcolors.ENDC)
            return True
    except Exception as e:
        logWrite(pareLogFile,
                 bcolors.FAIL + '!!! Error occurred while creating directory !!! = ' + dir_name + ' - ' + str(e) + bcolors.ENDC)
        return False


def get_datetime():
    my_year = str(localtime()[0])
    my_mounth = str(localtime()[1])
    my_day = str(localtime()[2])
    my_hour = str(localtime()[3])
    my_min = str(localtime()[4])
    my_sec = str(localtime()[5])
    if len(str(my_mounth)) == 1:
        my_mounth = "0" + my_mounth
    if len(my_day) == 1:
        my_day = "0" + my_day
    if len(my_hour) == 1:
        my_hour = "0" + my_hour
    if len(my_min) == 1:
        my_min = "0" + my_min
    if len(my_sec) == 1:
        my_sec = "0" + my_sec
    return my_year + "." + my_mounth + "." + my_day + " " + my_hour + ":" + my_min + ":" + my_sec


def fileAppendWrite(file, writeText):
    try:
        with open(file, 'a') as fp:  # Open file in append mode ('a' for text mode)
            fp.write(writeText + '\n')  # Writing text along with a newline character
    except Exception as e:
        print(f"An error occurred while writing to the file {file}: {e}")


def fileRead(file):
    returnTEXT = ""
    try:
        fp = open(file, 'r')
        returnTEXT = fp.readlines()
        fp.close()
        return returnTEXT
    except:
        print(bcolors.FAIL + '!!! An error is occurred while reading file !!!' + bcolors.ENDC)
        return ""


def fileReadFull(file):
    returnTEXT = ""
    try:
        fp = open(file, 'r')
        returnTEXT = fp.read()
        fp.close()
        return returnTEXT
    except:
        print(bcolors.FAIL + '!!! An error is occurred while reading file !!!' + bcolors.ENDC)
        return ""


def fileClearWrite(file, writeText):
    """Write writeText to file (replacing it). Returns True when the file was written, else False."""
    try:
        with open(file, 'w') as fp:  # Open file in write mode ('w' for text mode)
            fp.write(writeText + '\n')  # Writing text along with a newline character
        return True
    except Exception as e:
        print(f"An error occurred while writing to the file {file}: {e}")
        return False


def logWrite(logFile, logText):
    if writePareLogFile:
        print(logText)
        logText = '* (' + get_datetime() + ') ' + logText
        fileAppendWrite(logFile, logText)
    else:
        print(logText)









