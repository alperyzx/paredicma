# Recovering Paredicma from a running cluster (`pare-recover.py`)

Use this when the Redis nodes are **still running** but the Paredicma side is gone: the node configuration files, `pareConfig.py`, `pareNodeList.py`, or the whole Paredicma directory. `pare-recover.py` asks the running nodes what they are, rebuilds the Paredicma configuration from that, installs the node configs, and then Paredicma runs as before.

It changes **files only**. It never restarts a node and never touches the data files.

- [Before you start](#before-you-start)
- [The short version](#the-short-version)
- [Step by step](#step-by-step)
- [After `apply`](#after-apply)
- [Renamed commands](#renamed-commands)
- [Data files (RDB and AOF)](#data-files-rdb-and-aof)
- [Troubleshooting](#troubleshooting)
- [Limits](#limits)
- [Security notes](#security-notes)
- [Command reference](#command-reference)

## Before you start

| You need | Why |
|---|---|
| At least one **running node** and the **Redis password** | Everything is read from the live cluster. If every node is down and every config is lost, this tool cannot help (only the data files are left). |
| `redis-cli` on the manager | Used for all queries. If it is not in `PATH`, pass `--redis-cli /path/to/redis-cli` (a global option, before the step name). |
| Network access from the manager to every node's Redis port | The cluster is read over the normal Redis protocol. |
| **Passwordless ssh** from the manager to every server, as the OS user that owns the Redis processes | Used by `check` and `apply` (the same user Paredicma uses, `pareOSUser`). A server that is the manager itself is handled locally. |
| The Redis password in `PARE_REDIS_PASSWORD` (or you are prompted) | The password is never a command-line argument, so it is not visible in the process list, and it is never written to `discovery.json`. |

Run **every step from the same directory** (the working files go to `./recovery/`, change it with `--dir`). `plan` and `apply` additionally need the reviewed `pareConfig.py` and `pareNodeList.py` **next to `pare-recover.py`**, because they use Paredicma's own template to build the node configs.

The nodes must follow the standard Paredicma layout: the config of node *N* is `<redisConfigDir>node<N>/redisN<N>_P<port>.conf`. A node that does not is reported and blocks `generate`; it is not guessed.

## The short version

```bash
export PARE_REDIS_PASSWORD='...'

./pare-recover.py discover --seed 10.0.0.1:7001                     # 1. read the cluster
./pare-recover.py renames                                           # 2. only if you use rename-command
./pare-recover.py generate --ssh-user redisuser                     # 3. write recovery/pareConfig.py and pareNodeList.py
#    review both files, copy them next to pare-recover.py
./pare-recover.py check --ssh-user redisuser                        # 4. permissions, directories, data files, disk
./pare-recover.py plan                                              # 5. regenerated configs against the live nodes
./pare-recover.py apply --ssh-user redisuser                        # 6. install the configs
```

Steps 1 to 5 are read-only on the cluster. Step 3 writes only into `recovery/`. Step 6 writes the node config files and `nodes.conf`.

## Step by step

### 1. `discover`: read the cluster

```bash
./pare-recover.py discover --seed 10.0.0.1:7001
```

Any one node is enough as the seed. It lists the cluster (`CLUSTER NODES`), then every node is asked for `INFO` and `CONFIG GET *`. Result, saved to `recovery/discovery.json`:

```
6 nodes found through 10.0.0.1:7001:
  #1   10.0.0.1:7001  master   redis 8.4.8    maxmemory 50mb
  #2   10.0.0.1:7002  master   redis 8.4.8    maxmemory 50mb
  ...
  #6   10.0.0.2:7003  replica  redis 8.4.8    maxmemory 50mb
Saved recovery/discovery.json
```

`WARNING:` lines are things to know about; `PROBLEM:` lines (exit status 1) must be solved before `generate`:

- `config_file ... does not follow <conf dir>/node<N>/redisN<N>_P<port>.conf`: the node was not created by Paredicma, or was started without a config file.
- `cannot be read: ...`: that node did not answer; see [Troubleshooting](#troubleshooting).
- A warning that a node keeps its AOF in a directory other than `appendonlydir`: see [Data files](#data-files-rdb-and-aof).

### 2. `renames`: renamed or disabled commands (only if you use `rename-command`)

Skip this step if none of your nodes use `rename-command`. See [Renamed commands](#renamed-commands).

### 3. `generate`: write the Paredicma configuration

```bash
./pare-recover.py generate --ssh-user redisuser [--project demo] [--manager-ip 10.0.0.9] [--cpu-cores 1,2] [--web-port 8000]
```

Writes `recovery/pareConfig.py` and `recovery/pareNodeList.py` (mode 600; the first holds the password). Everything that Redis knows comes from the live nodes: version, binary and data directories, log, pid and socket directories, persistence settings, cluster timeouts, memory limits, and the node list in node-number order.

**Review both files before using them.** These cannot be read from Redis:

| Setting | What to do |
|---|---|
| `pareServerIp` | The address of the manager host. It is detected, but check it. |
| CPU pinning (`dedicateCore`, the third field of each node) | Empty or `False` unless you pass `--cpu-cores`. Fill it in if your nodes were pinned with `numactl`. |
| `projectName` | Derived from `/data/<user>/projects/<project>/`, otherwise from the data directory name. Set `--project` if it is wrong. |
| Anything else you tuned outside Paredicma | `plan` will show it (step 5). |

If the node numbers have a gap (for example 1, 2, 4), the missing position is written as an inactive node so the numbering stays right.

Then copy the two files next to `pare-recover.py` (and into the Paredicma directory you will run the web UI from).

### 4. `check`: permission and data-file pre-flight

```bash
./pare-recover.py check --ssh-user redisuser [--manager-ip 10.0.0.9]
```

Read-only, over ssh. Each server is logged into **once** to test the connection, so a wrong ssh user or a down server is one failed login, not one per node. Per node:

```
10.0.0.1:7001
  PASS  ssh            logged in as redisuser
  PASS  process        pid 17644 runs as the ssh user
  PASS  dir.data       /data/redisuser/projects/demo
  PASS  dir.conf       missing, will be created: /data/redisuser/projects/demo/conf/node1
  PASS  dir.log        /data/redisuser/projects/demo/log
  PASS  dir.pid        /var/run
  PASS  dir.sock       /tmp
  PASS  binary         /data/redisuser/.reBin/redis-8.4.8/src/redis-server
  PASS  config         absent: .../conf/node1/redisN1_P7001.conf
  PASS  data.rdb       .../dumpN1_P7001.rdb (190 bytes)
  PASS  data.aof       .../appendonlydir
  PASS  data.manifest  .../appendonlydir/appendonlyN1_P7001.aof.manifest
  PASS  disk           free 30075504KB, data 56KB
78 passed, 0 warnings, 0 failed. Ready for the next phase.
```

| State | Meaning |
|---|---|
| `PASS` | Fine. |
| `WARN` | Not fatal: for example the config already exists (it will be backed up), the RDB file was never saved, the pid or socket directory is not writable (Redis only logs that), or Redis itself reports a failed last save. |
| `FAIL` | Fix it before `apply` (exit status 1): the ssh user is not the owner of the Redis process, a data or log directory is missing or read-only, the AOF directory or manifest is missing, the binary is not executable, or there is less free space than data. |

`check` reads the current process ID from each node, so a restart since `discover` does not matter.

### 5. `plan`: regenerated configs against the live nodes

```bash
./pare-recover.py plan
```

Builds each node's config with Paredicma's own template and compares it with what the node runs now. Nothing is written, and no ssh is needed.

```
#1 10.0.0.1:7001 matches the running node
...
Plan: every regenerated config matches its node.
```

When something differs, `apply` refuses to run:

```
#1 10.0.0.1:7001 DIFFERS from the running node:
    appendfsync          regenerated: 'always'    live: 'everysec'
    cluster-node-timeout regenerated: '15000'     live: '5000'
    requirepass          regenerated: '(hidden)'  live: '(hidden)'
```

Fix `pareConfig.py` (or accept that the node should change) until nothing differs. The compared settings are the data directory and file names, bind and port, log, pid and socket paths, persistence (`save`, `appendonly`, `appendfsync`), cluster settings, `maxmemory`, the slowlog and latency settings, and the passwords (compared but **never printed**). Settings that decide which data files a node loads (`dbfilename`, `appendfilename`, `appenddirname`, `appendonly`) are compared even when the template does not write them, against Redis's defaults.

### 6. `apply`: install the configs

```bash
./pare-recover.py apply --ssh-user redisuser [--manager-ip 10.0.0.9] [--yes]
```

Runs `plan`, then `check`, and stops without changing anything if either is not clean. Then, per node:

1. creates the directory `<redisConfigDir>node<N>/` if it is missing,
2. copies an existing config to `<file>.bak.<YYYYmmddHHMMSS>`,
3. writes the new config through a temporary file with mode **600**, and verifies its checksum and mode,
4. recreates `nodes.conf` with `CLUSTER SAVECONFIG` (the node keeps its node ID).

```
#1 10.0.0.1:7001
  PASS  config      .../conf/node1/redisN1_P7001.conf written
  PASS  mode        mode 600
  PASS  nodes.conf  CLUSTER SAVECONFIG ok
...
Done. No node was restarted.
```

It asks `Install N configs and recreate nodes.conf? [y/N]` unless you pass `--yes`.

The installed files are byte-identical to what Paredicma's own Create Cluster / Add Node writes, so a later Paredicma deploy changes nothing.

## After `apply`

1. Start the Paredicma web UI (`./run.sh`) from the directory that now holds `pareConfig.py` and `pareNodeList.py`, and open the Monitor page: *List Nodes* and *Cluster State Info* should show every node and `ok`.
2. The restored configs matter at the **next restart** of a node. Nothing restarts automatically. To confirm they work, restart one **replica** from its restored config (Paredicma's own restart, or by hand: `cd <redisDataDir>` and run the redis-server binary with the config) and check that it keeps its node ID, its role and its data, and that `cluster_state` stays `ok`. Do masters afterwards, one at a time.
3. The generated configs pin the data directory with `dir "<redisDataDir>"`. A node therefore finds its RDB and AOF files no matter which directory it is started from.
4. When you are done, delete the `recovery/` directory: it holds a copy of the password and the proposed command names.

This was tested on a 6-node cluster (Ubuntu, Redis 8.4.8, password and AOF on): all configs and `nodes.conf` deleted, recovered, then every node killed with `kill -9` and started from the restored configs. Node IDs, roles, all keys and the cluster state were intact.

## Renamed commands

If your nodes use `rename-command` (for example `CONFIG`, `FLUSHALL` or `DEBUG` renamed or disabled), the new names **cannot be read from Redis**, and a config regenerated without them would make the commands available under their standard names again at the next restart. `renames` handles this. It does not execute the commands: it asks `COMMAND INFO <name>`, which answers for a standard name only while it works, and for a candidate name only when it really is that command.

It checks these commands: `CONFIG`, `FLUSHALL`, `FLUSHDB`, `DEBUG`, `KEYS`, `SHUTDOWN`, `CLUSTER`, `REPLICAOF`, `BGREWRITEAOF`, `MONITOR`.

### You know the old names

Client code, a secrets vault or old deploy scripts may still hold them.

```bash
./pare-recover.py renames --rename FLUSHALL=<name> --rename DEBUG=
```

Each name is verified on **every** node (a wrong name is refused and nothing is saved). `--rename DEBUG=` with an empty name says "this command stays disabled". The names are saved to `recovery/renames.json` (mode 600) and `generate` writes them as `rename-command` lines into `redisParameters`. `plan` then matches the live nodes exactly.

If `CONFIG` itself is renamed, `discover` cannot read the node settings, and says so:

```
CONFIG GET: ERR unknown command 'CONFIG' ... A renamed command? Pass its name with --rename COMMAND=<name>
```

Pass it to the first step: `./pare-recover.py discover --seed 10.0.0.1:7001 --rename CONFIG=<name>`.

### You do not know them

Run `renames` with nothing supplied. For every command that is renamed or disabled on all nodes, it proposes a **new** random name, saves it in `recovery/renames.json`, and `generate` writes it into the config. Because the old names cannot be recovered, this means choosing new ones; clients that use the old names will have to be updated. A command that must stay disabled should be given as `--rename X=` instead, otherwise it is switched back on under a secret name.

A new name takes effect **only when a node restarts from the config**, and `apply` never restarts. Roll it out like this:

- **`CONFIG`, `DEBUG`, `KEYS`, `SHUTDOWN` and similar** are not stored anywhere. Restart the nodes one by one, then tell the clients the new names.
- **`FLUSHALL` and `FLUSHDB`** are stored in the AOF and sent to replicas under the name that was used. A node whose config names them differently **refuses to load that AOF** and **cannot follow its master** (tested on Redis 8.4.8). Procedure:
  1. stop writes to the cluster,
  2. run `BGREWRITEAOF` on every node and wait until `aof_rewrite_in_progress` is `0` (this replaces the old names in the AOF),
  3. restart **all** nodes together from the new configs.

`plan` enforces this: a changed or re-enabled `FLUSHALL`/`FLUSHDB` is shown as `BLOCKED` and stops `apply`. After you have prepared the rollout as above, run `plan` and `apply` with `--accept-renames`. For the other commands `plan` shows a `NOTE` only.

If the nodes disagree (a command missing on some nodes and present on others), `renames` says so: that usually means a rename that stopped half way.

## Data files (RDB and AOF)

- The RDB file is `<dir>/<dbfilename>`, the AOF files are in `<dir>/<appenddirname>/` (Redis 7 and later; the default is `appendonlydir`). All of it is read from the live node, and `check` confirms the files exist and are readable and writable.
- Redis has **one** `dir` for both. A path in `dbfilename` is a startup error, and `appenddirname` is a name, not a path. The only way to keep them on another disk is a **symlink inside `dir`**. That works with the generated configs, which only name the files; nothing is moved or renamed. `check` measures the free space where the data really is.
- `dir` is written as the real path Redis reports (symlinks resolved), so a linked `/data` appears as its target. The config, log, pid and socket paths keep the spelling they were configured with.
- **A custom `appenddirname`** (anything but `appendonlydir`) is not written by Paredicma's template, and a node restarted without it loads **no AOF data** (tested: 1 key with the directive, 0 without). `discover` warns, and `plan` blocks `apply` until you add the line to `redisParameters` in `pareConfig.py`:

  ```python
  redisParameters = '''
  daemonize yes
  appenddirname aofdata
  '''
  ```

  The same check covers `dbfilename`, `appendfilename` and `appendonly`.

## Troubleshooting

| You see | Cause and fix |
|---|---|
| `authentication failed (wrong or missing Redis password)` | Wrong `PARE_REDIS_PASSWORD`. |
| `Could not connect to Redis at ...` | The seed (or a node) is not reachable from the manager on its Redis port. Check the address, port and firewall. |
| `redis-cli was not found` | Install it on the manager or pass `--redis-cli /path/to/redis-cli` before the step name. |
| `PROBLEM: ... does not follow <conf dir>/node<N>/...` | The node was not created by Paredicma, or runs without a config file. Not supported; see [Limits](#limits). |
| `ERR unknown command 'CONFIG' ... A renamed command?` | See [Renamed commands](#renamed-commands) and use `--rename CONFIG=<name>`. |
| `check`: `process ... runs as uid X, the ssh user is uid Y` | `--ssh-user` is not the OS user that owns the Redis processes. Use that user. |
| `check`: `not writable` or `missing and ... is not writable` | Fix the owner or mode of that directory on the server, then run `check` again. |
| `check`: `data.manifest not found` or `data.aof not found` | The node's AOF is not where Redis says it is, or it was moved. Do not continue until the files are found. |
| `check`: `ssh: ... Permission denied` or `Connection refused` | Passwordless ssh is not set up for that user and server, or the server is down. Fix it, then wait a moment before retrying: repeated failed logins can get your manager banned by tools like fail2ban. |
| `plan`: `DIFFERS` on `dir` | The `dir` in `pareConfig.py` is not the real path the node uses. Use the real path (see [Data files](#data-files-rdb-and-aof)). |
| `plan`: `(not set: default ...)` | A data-file setting the template does not write; add the suggested line to `redisParameters`. |
| `plan`: `BLOCKED FLUSHALL ...` | See [Renamed commands](#renamed-commands). |
| `Cannot load the Paredicma modules` | `plan` and `apply` need the reviewed `pareConfig.py` and `pareNodeList.py` next to `pare-recover.py`. |
| `pareNodeList.py does not match the cluster` | The node list differs from the live cluster (a node missing, extra, or numbered differently). Regenerate it with `generate`. |

## Limits

- Needs at least one **running node**. Recovering when every node is stopped and every config is lost is not supported.
- **Standard Paredicma layout only.**
- **CPU pinning** cannot be read from Redis (use `--cpu-cores` or edit the files).
- Renamed commands are detected only for the commands listed above. A renamed write command such as `SET` is not detected; it would show up as a node that refuses to load its AOF after a restart.
- `plan` compares the settings Paredicma's template writes (plus the data-file settings). Anything else you tuned outside Paredicma is not compared.
- Tested with Redis 8.4.8 on macOS (manager) and Ubuntu (servers). The data-file handling (`appenddirname`) is for Redis 7 and later; a setting a node does not have (older Redis) is skipped.

## Security notes

- The password travels in the `REDISCLI_AUTH` environment variable of `redis-cli`, never as an argument. It is written only into the generated `pareConfig.py` and the node configs, all mode 600.
- Everything read from a node is validated before it is written into Python source or a Redis config, and every command runs as an argument list without a local shell.
- `recovery/` holds the generated `pareConfig.py` (with the password) and the proposed command names. Delete it when you are done. The Paredicma updater leaves this directory alone.
- Proposed command names are shown nowhere on screen; they are in `recovery/renames.json` and the generated config.

## Command reference

Global options go **before** the step name:

```
./pare-recover.py [--dir recovery] [--redis-cli redis-cli] <step> [options]
```

| Step | Options |
|---|---|
| `discover` | `--seed host:port` (required), `--rename COMMAND=name` (repeatable) |
| `renames` | `--rename COMMAND=name` (repeatable; empty name = stays disabled) |
| `generate` | `--ssh-user` (required), `--project`, `--manager-ip`, `--web-port`, `--cpu-cores` |
| `check` | `--ssh-user` (required), `--manager-ip` |
| `plan` | `--accept-renames` |
| `apply` | `--ssh-user` (required), `--manager-ip`, `--yes`, `--accept-renames` |

`--manager-ip` is the address of the machine you run the tool on, so its own nodes are handled locally and not over ssh. Exit status: `0` clean, `1` something to fix, `2` an error such as a bad argument or an unreachable cluster.
