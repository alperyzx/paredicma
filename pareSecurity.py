# pareSecurity.py - input validation, output escaping and safe error reporting for the web layer.
#
# Every value that arrives in a web request is checked here BEFORE it is used to build a shell command,
# a file path, a node definition or a piece of HTML. A value that is not acceptable raises InputError,
# whose message is safe to show to the user. Nothing in this module depends on the rest of the app.

import html
import ipaddress
import os
import re
import secrets
import shlex
import sys
import traceback


class InputError(ValueError):
    """
    A request parameter is not acceptable. The message is safe to show to the user: it is built from fixed
    text only, and public_message() shows nothing but messages that were produced this way.
    """
    known = {}

    def __init__(self, message='Invalid value.'):
        super().__init__(message)
        if len(InputError.known) < 500:
            InputError.known[message] = message


def public_message(exc):
    """The validation message to show for an InputError (anything unknown becomes a generic text)."""
    return InputError.known.get(str(exc), 'Invalid value.')


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------
def esc(value):
    """HTML-escape any value (None becomes an empty string)."""
    return html.escape('' if value is None else str(value), quote=True)


# ---------------------------------------------------------------------------
# Validators. Each returns the cleaned value or raises InputError.
# Patterns use [0-9] (never \d, which also matches non-ASCII digits) and are matched in full.
# ---------------------------------------------------------------------------
_HOSTNAME = re.compile(r'(?=.{1,253}\Z)[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?'
                       r'(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*')
_NODE_ID = re.compile(r'[0-9a-f]{40}')
_VERSION = re.compile(r'[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}')
_TARBALL = re.compile(r'redis-[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\.tar\.gz')
_DOWNLOAD_NAME = re.compile(r'redis-[0-9][A-Za-z0-9._-]{0,48}\.tar\.gz')
_CPU_LIST = re.compile(r'[0-9]+([,;-][0-9]+)*')
_MEMORY = re.compile(r'[0-9]+(\.[0-9]+)?[ ]?(b|k|kb|m|mb|g|gb|t|tb)?', re.IGNORECASE)
_CONFIG_NAME = re.compile(r'[A-Za-z][A-Za-z0-9._-]{0,63}')
_CONTROL_CHARS = re.compile(r'[\x00-\x08\x0a-\x1f\x7f]')       # everything but tab

# Redis INFO sections and node actions the UI offers (validated against these, never passed through).
INFO_SECTIONS = ('server', 'clients', 'memory', 'persistence', 'stats', 'replication', 'cpu', 'cluster',
                 'commandstats', 'latencystats', 'errorstats', 'keyspace', 'modules', 'all', 'default', 'everything')
NODE_ACTIONS = ('start', 'stop', 'restart')


def _text(value, what):
    if not isinstance(value, str):
        raise InputError(f'Invalid {what}.')
    return value.strip()


def _match(pattern, value, what):
    value = _text(value, what)
    if not pattern.fullmatch(value):
        raise InputError(f'Invalid {what}.')
    return value


def valid_host(value, what='IP address'):
    """An IPv4 address (strict dotted quad) or a host name."""
    value = _text(value, what)
    try:
        ipaddress.IPv4Address(value)
        return value
    except ValueError:
        pass
    if _HOSTNAME.fullmatch(value) and not value.replace('.', '').isdigit():
        return value
    raise InputError(f'Invalid {what}.')


def valid_port(value, what='port'):
    """A TCP port 1-65535, returned as a string (the node list keeps ports as strings)."""
    value = _text(str(value) if isinstance(value, int) else value, what)
    if not re.fullmatch(r'[0-9]{1,5}', value) or not 1 <= int(value) <= 65535:
        raise InputError(f'Invalid {what}.')
    return str(int(value))


def valid_node(value, what='node'):
    """'host:port' of a node."""
    value = _text(value, what)
    host, sep, port = value.rpartition(':')
    if not sep:
        raise InputError(f'Invalid {what}.')
    return f'{valid_host(host, what)}:{valid_port(port, what)}'


def split_node(value, what='node'):
    """'host:port' -> (host, port), both validated."""
    host, _, port = valid_node(value, what).rpartition(':')
    return host, port


def valid_node_id(value, what='node ID'):
    """A Redis cluster node ID: 40 lowercase hex characters."""
    return _match(_NODE_ID, value, what)


def valid_version(value, what='Redis version'):
    """X.Y.Z"""
    return _match(_VERSION, value, what)


def valid_tarball(value, what='Redis package name'):
    """redis-X.Y.Z.tar.gz: a plain file name, never a path."""
    return _match(_TARBALL, value, what)


def valid_download_name(value, what='Redis package name'):
    """A release file name on download.redis.io (redis-....tar.gz): a plain file name, never a path."""
    return _match(_DOWNLOAD_NAME, value, what)


def valid_cpu_list(value, what='CPU cores'):
    """'1', '1,2,3', '0-3'. Empty is accepted (no pinning)."""
    value = _text(value, what)
    if value == '':
        return value
    if len(value) > 64 or not _CPU_LIST.fullmatch(value):
        raise InputError(f'Invalid {what}.')
    return value


def valid_memory(value, what='memory size'):
    """'2gb', '500mb', '1024' ..."""
    return _match(_MEMORY, value, what)


def valid_config_name(value, what='configuration parameter'):
    return _match(_CONFIG_NAME, value, what)


def valid_choice(value, choices, what='value', lower=False):
    value = _text(value, what)
    if lower:
        value = value.lower()
    if value not in choices:
        raise InputError(f'Invalid {what}.')
    return value


def valid_int(value, lo, hi, what='number'):
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise InputError(f'Invalid {what}.')
    if not lo <= number <= hi:
        raise InputError(f'{what[:1].upper()}{what[1:]} must be between {lo} and {hi}.')
    return number


def free_text(value, what='value', max_len=4096):
    """Free text (a configuration value, a Redis command). It must still be quoted wherever it is used;
    this only rejects control characters and absurd lengths."""
    if not isinstance(value, str) or len(value) > max_len or _CONTROL_CHARS.search(value):
        raise InputError(f'Invalid {what}.')
    return value


def redis_args(command, what='command'):
    """A free-form Redis command as a list of arguments, split the way a shell would split it
    (quotes keep a value together) but never executed by a shell."""
    command = free_text(command, what)
    try:
        args = shlex.split(command)
    except ValueError:
        raise InputError('The command has unbalanced quotes.')
    if not args:
        raise InputError('No command specified.')
    return args


def shell_join(args):
    """Quote every argument so a shell sees them as plain data."""
    return ' '.join(shlex.quote(str(a)) for a in args)


def path_inside(base, relative, what='path'):
    """
    base/relative, normalised ('..' resolved, symlinks left alone so a symlinked version directory keeps working).
    The result has to stay inside base: no '..' that leaves it, no absolute relative part.
    """
    base_norm = os.path.normpath(str(base))
    full = os.path.normpath(os.path.join(base_norm, str(relative)))
    if not full.startswith(base_norm + os.sep):       # base itself is rejected too: callers always want something below it
        raise InputError(f'Invalid {what}.')
    return full


def safe_join(base, name, what='file name'):
    """base/name for a plain file name (for files that are written): no directories, no '..', symlinks resolved."""
    name = _text(name, what)
    if not name or name in ('.', '..') or os.path.basename(name) != name or '\\' in name or '\x00' in name:
        raise InputError(f'Invalid {what}.')
    base_real = os.path.realpath(str(base))
    full = os.path.realpath(os.path.join(base_real, name))
    if not full.startswith(base_real + os.sep):
        raise InputError(f'Invalid {what}.')
    return full


# ---------------------------------------------------------------------------
# Errors: show a short message, keep the traceback on the server
# ---------------------------------------------------------------------------
_secret_values = set()


def register_secret(value):
    """Values (e.g. the Redis password) that must never appear in an error shown to a user."""
    if value:
        _secret_values.add(str(value))


def redact(text):
    text = str(text)
    for secret in _secret_values:
        text = text.replace(secret, '***')
    text = re.sub(r'(\s-a\s+)(\S+)', r'\1***', text)                        # redis-cli -a <password>
    text = re.sub(r'((?:requirepass|masterauth)\s+)("[^"]*"|\S+)', r'\1***', text)
    return text


def safe_error(exc, context=''):
    """
    Text for the page. A validation error (InputError) is shown as it is; for anything unexpected the page only
    gets a reference number and the details (message and traceback) go to the server log under that reference.
    """
    ref = secrets.token_hex(3)
    trace = ''.join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    print(f'[error {ref}] {context}\n{redact(trace)}', file=sys.stderr, flush=True)
    if isinstance(exc, InputError):
        return esc(public_message(exc))
    return f'An internal error occurred (reference {ref}). The details are in the server log.'
