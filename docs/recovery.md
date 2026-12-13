# Recovering Paredicma from a running cluster (`pare-recover.py`)

Use this when the Redis nodes are **still running** but the Paredicma side is gone: the node configuration files, `pareConfig.py`, `pareNodeList.py`, or the whole Paredicma directory. `pare-recover.py` asks the running nodes what they are, rebuilds the Paredicma configuration from that, installs the node configs, and then Paredicma runs as before.

It changes **files only**. It never restarts a node and never touches the data files.

There are two situations, and two ways to use it:

| Situation | What to run |
|---|---|
| **Some node config files are missing, but your Paredicma directory (`pareConfig.py`, `pareNodeList.py`) is fine** | One command: [`restore`](#case-1-some-node-configs-are-missing-restore) |
| **The Paredicma directory is lost too** | Rebuild it from the running nodes, step by step: [the full recovery](#case-2-everything-is-lost-step-by-step) |

- [Before you start](#before-you-start)
- [Case 1: some node configs are missing (`restore`)](#case-1-some-node-configs-are-missing-restore)
- [Case 2: everything is lost (step by step)](#case-2-everything-is-lost-step-by-step)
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
| `redis-cli` on the manager | Used for all queries. It is found by itself: in `PATH`, else in the `redisBinaryDir` of your `pareConfig.py`, else next to the Redis binary the nodes run, else in Paredicma's own binary directory (`/data/<user>/.reBin/redis-*/src/redis-cli` or `~/.reBin/redis-*/src/redis-cli`, newest version, and only a file that belongs to you). If none of those exists, pass `--redis-cli /path/to/redis-cli` (before or after the step name). |
| Network access from the manager to every node's Redis port | The cluster is read over the normal Redis protocol. |
| **Passwordless ssh** from the manager to every server, as the OS user that owns the Redis processes | Used by `check` and `apply`/`restore` (the same user Paredicma uses, `pareOSUser`, which is the default for `--ssh-user`). A server that is the manager itself is handled locally. |
| The Redis password in `PARE_REDIS_PASSWORD` (or you are prompted) | The password is never a command-line argument, so it is not visible in the process list, and it is never written to `discovery.json`. |

Run it **from the Paredicma directory**: the working files go to `./recovery/` (change it with `--dir`), and `restore`, `plan` and `apply` use the `pareConfig.py` and `pareNodeList.py` **next to `pare-recover.py`**, because they build the node configs with Paredicma's own template. When those files exist, the tool takes the ssh user, the node list and `redis-cli` from them, so you normally pass only the password.

The nodes must follow the standard Paredicma layout: the config of node *N* is `<redisConfigDir>node<N>/redisN<N>_P<port>.conf`. A node that does not is reported and blocks `generate`; it is not guessed.

## Case 1: some node configs are missing (`restore`)

Your `pareConfig.py` and `pareNodeList.py` are intact, a few node config files were deleted or lost, and the nodes are running.

```bash
export PARE_REDIS_PASSWORD='...'
./pare-recover.py restore
```

That is all. It reads the cluster through the nodes in your `pareNodeList.py`, compares what your files would write with what each node really runs, checks permissions on the servers, shows the result, asks once, and puts back only what is missing:

```
Found 6 nodes through 192.168.1.29:19101.
Compared with the running nodes: all 6 configs match.
Server check: 6 of 6 nodes ready.
Put the configs back on 6 nodes (files that are already correct are left alone)? [y/N] y
  OK    #1 192.168.1.29:19101  already correct, left alone
  OK    #2 192.168.1.29:19102  restored (config written, nodes.conf ready)
  ...
Done: 2 restored, 0 updated, 4 already correct, 0 failed. No node was restarted.
```

- **Nothing is changed unless everything matches.** If your files and a node disagree, `restore` shows the difference in plain words, with what to do, and stops. For example, `pareNodeList.py` says `50mb` but the node runs `60mb`: change `pareNodeList.py` to `60mb`, or run `CONFIG SET maxmemory 50mb` on the node, then run `restore` again. See [reading the plan](#5-plan-compare-your-files-with-the-live-nodes).
- **Files that are already correct are left alone**: no rewrite, no backup copy. A file with different content is backed up as `<file>.bak.<timestamp>` before it is replaced. A missing `nodes.conf` is recreated; an existing one is not touched.
- Running it again is harmless: the second run reports everything as already correct.
- Useful options: `--yes` (no question), `--seed host:port` (instead of the nodes in `pareNodeList.py`), `--ssh-user`, `--manager-ip`, `--redis-cli`, `--rename CONFIG=<name>` (if `CONFIG` is renamed, see [Renamed commands](#renamed-commands)).

If `restore` reports a problem with the layout or the cluster, or your Paredicma files are gone as well, use Case 2.

## Case 2: everything is lost (step by step)

```bash
export PARE_REDIS_PASSWORD='...'

./pare-recover.py discover --seed 10.0.0.1:7001                     # 1. read the cluster
./pare-recover.py renames                                           # 2. only if you use rename-command
./pare-recover.py generate --ssh-user redisuser                     # 3. write recovery/pareConfig.py and pareNodeList.py
#    review both files, copy them next to pare-recover.py
./pare-recover.py check                                             # 4. permissions, directories, data files, disk
./pare-recover.py plan                                              # 5. generated files against the live nodes
./pare-recover.py apply                                             # 6. install the configs
```

Do not paste the `# ...` comments into the shell: everything after `#` is ignored by the shell, including any option you put there.

Steps 1, 2, 4 and 5 are read-only on the cluster. Step 3 writes only into `recovery/`. Step 6 writes the node config files and `nodes.conf`. After step 3 the tool finds everything it needs in the copied files, so steps 4 to 6 need no further options.

## Step by step (Case 2)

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

Skip this step if none of your nodes use `rename-command`. It looks for the names the cluster uses (your `pareConfig.py`, its backups and the shipped `pareConfig.py.default`) and verifies them on every node; see [Renamed commands](#renamed-commands).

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

> **Copy them only if your own `pareConfig.py` and `pareNodeList.py` are lost.** If they exist, copying replaces them, together with every setting the tool cannot read from Redis (CPU pinning, the AI settings, the `rename-command` names). If only node config files are missing, you do not need `generate` at all: use [`restore`](#case-1-some-node-configs-are-missing-restore). `generate` prints a warning when your files exist.

### 4. `check`: permission and data-file pre-flight

```bash
./pare-recover.py check [-v]
```

Read-only, over ssh. Each server is logged into **once** to test the connection, so a wrong ssh user or a down server is one failed login, not one per node. The output lists only what needs your attention, with the same message on several nodes shown once:

```
Server check: 6 of 6 nodes ready.
```

Problems are listed above that line, one per kind. When everything is fine there is nothing but the summary.

`-v` lists every check of every node (ssh login, process owner, data, config, log, pid and socket directories, binary, existing config, RDB file, AOF directory and manifest, free disk space):

```
10.0.0.1:7001
  PASS  ssh            logged in as redisuser
  PASS  process        pid 17644 runs as the ssh user
  PASS  dir.data       /data/redisuser/projects/demo
  PASS  dir.conf       missing, will be created: /data/redisuser/projects/demo/conf/node1
  ...
  PASS  disk           free 30075504KB, data 56KB
```

| State | Meaning |
|---|---|
| `PASS` | Fine (not shown in the short output). |
| `WARN` | Not fatal: for example the RDB file was never saved, or Redis itself reports a failed last save. (A pid or socket directory that is not writable, such as `/var/run` for a non-root user, is not reported: Redis only logs a warning and runs without it. `-v` shows it as a `PASS` with a note.) |
| `FAIL` | Fix it before going on (exit status 1): the ssh user is not the owner of the Redis process, a data or log directory is missing or read-only, the AOF directory or manifest is missing, the binary is not executable, or there is less free space than data. |

`check` reads the current process ID from each node, so a restart since `discover` does not matter.

### 5. `plan`: compare your files with the live nodes

```bash
./pare-recover.py plan
```

Builds each node's config from your `pareConfig.py` and `pareNodeList.py` with Paredicma's own template and compares it with what the node runs now. Nothing is written. When everything matches it says so in one line:

```
Compared with the running nodes: all 6 configs match.
```

When something differs, only the nodes that differ are listed, with what to do, and nothing is installed:

```
#1 10.0.0.1:7001 does NOT match your pareConfig.py / pareNodeList.py:
    maxmemory    your files: 50mb        the node runs: 60mb
      -> if 60mb is right, change this node to 60mb in pareNodeList.py; if 50mb is right, run CONFIG SET maxmemory 50mb on the node
Nothing was changed. Fix the differences above, then run the same command again.
```

Why it stops: if the file were installed as it is, the node would silently go back to the value in the file at its next restart. The compared settings are the data directory and file names, bind and port, log, pid and socket paths, persistence (`save`, `appendonly`, `appendfsync`), cluster settings, `maxmemory`, the slowlog and latency settings, and the passwords (compared but **never printed**). Settings that decide which data files a node loads (`dbfilename`, `appendfilename`, `appenddirname`, `appendonly`) are compared even when the template does not write them, against Redis's defaults.

A data directory that is spelled differently from what Redis reports (a symlinked `/data`) is not a difference: when the two spellings differ, the server resolves the path and the directories are compared as real paths. This needs the ssh user (`--ssh-user`, default `pareOSUser`); when there is none yet (your Paredicma files are lost and not copied back), `plan` runs without it and such a spelling difference is simply reported.

### 6. `apply`: install the configs

```bash
./pare-recover.py apply [--yes]
```

Runs `plan`, then the server check, and stops without changing anything if either is not clean. It asks `Put the configs back on N nodes ...? [y/N]` unless you pass `--yes`. Per node:

- a config file that is **already correct** is left alone (only its mode is made 600),
- a **missing** one is written through a temporary file with mode **600**, and its checksum and mode are verified,
- a file with **different content** is copied to `<file>.bak.<YYYYmmddHHMMSS>` first,
- `nodes.conf` is recreated with `CLUSTER SAVECONFIG` when it is missing or the config was written (the node keeps its node ID); an existing `nodes.conf` of an unchanged node is not touched.

```
  OK    #1 10.0.0.1:7001  already correct, left alone
  OK    #2 10.0.0.1:7002  restored (config written, nodes.conf ready)
  OK    #3 10.0.0.2:7001  updated (the old file was kept as redisN3_P7001.conf.bak.20261214003340)
Done: 1 restored, 1 updated, 1 already correct, 0 failed. No node was restarted.
```

The installed files are byte-identical to what Paredicma's own Create Cluster / Add Node writes, so a later Paredicma deploy changes nothing. `restore` (Case 1) is this same step, preceded by its own `discover`.

## After `apply`

1. Start the Paredicma web UI (`./run.sh`) from the directory that now holds `pareConfig.py` and `pareNodeList.py`, and open the Monitor page: *List Nodes* and *Cluster State Info* should show every node and `ok`.
2. The restored configs matter at the **next restart** of a node. Nothing restarts automatically. To confirm they work, restart one **replica** from its restored config (Paredicma's own restart, or by hand: `cd <redisDataDir>` and run the redis-server binary with the config) and check that it keeps its node ID, its role and its data, and that `cluster_state` stays `ok`. Do masters afterwards, one at a time.
3. The generated configs pin the data directory with `dir "<redisDataDir>"`. A node therefore finds its RDB and AOF files no matter which directory it is started from.
4. When you are done, delete the `recovery/` directory: it holds a copy of the password and the proposed command names.

This was tested on a 6-node cluster (Ubuntu, Redis 8.4.8, password and AOF on): all configs and `nodes.conf` deleted, recovered, then every node killed with `kill -9` and started from the restored configs. Node IDs, roles, all keys and the cluster state were intact.

## Renamed commands

If your nodes use `rename-command` (for example `CONFIG`, `FLUSHALL` or `DEBUG` renamed or disabled), the new names **cannot be read from Redis**, and a config regenerated without them would make the commands available under their standard names again at the next restart. `renames` handles this. It does not execute the commands: it asks `COMMAND INFO <name>`, which answers for a standard name only while it works, and for a candidate name only when it really is that command.

It checks these commands: `CONFIG`, `FLUSHALL`, `FLUSHDB`, `DEBUG`, `KEYS`, `SHUTDOWN`, `CLUSTER`, `REPLICAOF`, `BGREWRITEAOF`, `MONITOR`.

### Names found automatically

`renames` first tries the names it can find: the `rename-command` lines in your `pareConfig.py`, in any backup of it (`pareConfig.py.bak` and the like) and in the shipped `pareConfig.py.default` (many clusters kept its example names, `aO**3p**qw` and `qw**f0**tU`). Each candidate is only a guess: it is used when **every node** answers to it, and ignored otherwise.

```
  FLUSHALL       found in pareConfig.py.default and verified on every node: in use
  FLUSHDB        found in pareConfig.py.default and verified on every node: in use
```

Only a command whose name cannot be found this way gets a [proposed new name](#you-do-not-know-them).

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
| `redis-cli was not found (looked in ...)` | It is looked for in `PATH`, in the `redisBinaryDir` of your `pareConfig.py` and next to the binary the nodes run. Install it on the manager, or pass `--redis-cli /path/to/redis-cli`. |
| `PROBLEM: ... does not follow <conf dir>/node<N>/...` | The node was not created by Paredicma, or runs without a config file. Not supported; see [Limits](#limits). |
| `ERR unknown command 'CONFIG' ... A renamed command?` | See [Renamed commands](#renamed-commands) and use `--rename CONFIG=<name>`. |
| `check`: `process ... runs as uid X, the ssh user is uid Y` | `--ssh-user` is not the OS user that owns the Redis processes. Use that user. |
| `check`: `not writable` or `missing and ... is not writable` | Fix the owner or mode of that directory on the server, then run `check` again. |
| `check`: `data.manifest not found` or `data.aof not found` | The node's AOF is not where Redis says it is, or it was moved. Do not continue until the files are found. |
| `check`: `ssh: ... Permission denied` or `Connection refused` | Passwordless ssh is not set up for that user and server, or the server is down. Fix it, then wait a moment before retrying: repeated failed logins can get your manager banned by tools like fail2ban. |
| `does NOT match your pareConfig.py / pareNodeList.py` | Your files and the node disagree. Each difference comes with what to do; fix it and run the same command again. A `dir` that is only a symlink spelling is not reported. |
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

Options may be given before or after the step name:

```
./pare-recover.py <step> [options]
```

| Step | Options |
|---|---|
| `restore` | `--seed host:port`, `--ssh-user`, `--manager-ip`, `--rename COMMAND=name` (repeatable), `--yes`, `--accept-renames` |
| `discover` | `--seed host:port`, `--rename COMMAND=name` (repeatable) |
| `renames` | `--rename COMMAND=name` (repeatable; empty name = stays disabled) |
| `generate` | `--ssh-user`, `--project`, `--manager-ip`, `--web-port`, `--cpu-cores` |
| `check` | `--ssh-user`, `--manager-ip`, `-v` / `--verbose` |
| `plan` | `--ssh-user`, `--manager-ip`, `--accept-renames` |
| `apply` | `--ssh-user`, `--manager-ip`, `--yes`, `--accept-renames` |

Every step also accepts `--dir` (working directory, default `recovery`) and `--redis-cli`.

Defaults when your Paredicma files exist: `--ssh-user` is `pareOSUser`, `--seed` is the nodes in `pareNodeList.py` (the next one is tried when a node does not answer, but a wrong password stops at once), and `--redis-cli` is found as described under [Before you start](#before-you-start). `--manager-ip` is the address of the machine you run the tool on, so its own nodes are handled locally and not over ssh. Exit status: `0` clean, `1` something to fix, `2` an error such as a bad argument or an unreachable cluster.
