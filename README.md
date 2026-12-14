## Python Automatic REDIs Cluster MAnager & MAker

#### Paredicma is a comprehensive web-based tool for monitoring, managing, and maintaining Redis clusters. It provides an intuitive interface to perform complex Redis cluster operations through a simple web UI.

<img width="2048" height="2048" alt="image" src="https://github.com/user-attachments/assets/8f7fcbfb-03a0-4942-afca-0229d37218bf" />


## Python Automatic REDIs Cluster MAnager&MAker
This program was developed to make Redis Cluster installation, managament, upgrade and maintanence easier, especially for non-Docker environments. 

## Prerequirements:
sshd ( with passwordless ssh-keygen auth. between servers ),
numactl( if you want to use dedicate cpu-core )

cli: python 3.1 <br>
webview: python 3.8, fastapi, uvicorn

## 1- Download and extract :
Download -> paredicmaV2-master.zip
extract -> unzip paredicmaV2-master.zip
cd paredicmaV2-master

## 2- Installation :
You do not need to install it, Just configure and run it.

## 3- Configuration :
Configure pareNodeList.py file, change ip, port, cpu core and max_memory per node, according to your cluster.
Configure pareConfig.py file, according to your cluster

## 4 - run program
cli: python3.x paredicma-cli.py <br>
webview: ./run.sh

<img width="799" height="927" alt="image" src="https://github.com/user-attachments/assets/48357446-2c37-4bf2-990a-ffb993447c3a" />


## Version: 3.5
#### Update Date				: 14.12.2026
#### Release Note			: Recovery CLI (`pare-recover.py`) to bring a running Redis cluster back under Paredicma after the Paredicma directory or node config files were lost, node configs that pin the data directory, and compact Monitor sections that load when opened.

#### Upgrade notes
- **Nothing on the clusters changes.** The update replaces the Paredicma code on the manager only. Running Redis nodes and their config files are not touched, and no restart is needed.
- **Node configs written after the update contain a `dir` line** (see *Node configuration now pins the data directory* below). Existing configs are not rewritten.
- **`pare-recover.py` is executable only from the update after the one that installs it** (the updater that does the first download cannot set the bit): run `chmod a+x pare-recover.py` once, or use `python3 pare-recover.py`.
- **The updater leaves the `recovery/` directory alone** (it holds the results of a recovery run). It still removes local `.py`, `.sh`, `.txt` and `.json` files that are not in the release, so run `./run.sh --update --dry-run` first and back up the directory.
- **Fix:** *Update Redis Version in Configuration* (Maintenance) showed its title and description twice.

#### Recovery: bring a running cluster back under Paredicma (`pare-recover.py`)
**Full guide: [docs/recovery.md](docs/recovery.md)** (prerequisites, every step with its output, renamed commands, troubleshooting).

Node config files were lost, but the Redis nodes are still running and you know the Redis password. `pare-recover.py` needs only `redis-cli` and ssh. Run it from the Paredicma directory; it takes the ssh user, the node list and `redis-cli` from your `pareConfig.py` / `pareNodeList.py`.

**Some node config files are missing (your `pareConfig.py` and `pareNodeList.py` are fine): one command.**

    export PARE_REDIS_PASSWORD=...        # or you are asked; never a command-line argument
    ./pare-recover.py restore

It reads the cluster, compares what your files would write with what each node runs, checks permissions on the servers, and then puts back only the missing files (files that are already correct are left alone, no backup noise). If your files and a node disagree it shows the difference in plain words, with what to do, and changes nothing. It never restarts a node.

**The Paredicma directory is lost too: rebuild it from the running nodes, step by step.**

    ./pare-recover.py discover --seed 10.0.0.1:7001     # 1. read the cluster (read-only)
    ./pare-recover.py renames                           # 2. only if you use rename-command
    ./pare-recover.py generate --ssh-user redisuser     # 3. write recovery/pareConfig.py and pareNodeList.py
    # review both files and copy them into the Paredicma directory
    ./pare-recover.py check                             # 4. permissions, directories, data files, disk (read-only)
    ./pare-recover.py plan                              # 5. generated files against the live nodes (read-only)
    ./pare-recover.py apply                             # 6. install the configs

- **What is read from the nodes:** `CLUSTER NODES` (all nodes), `INFO` (version, binary, config path, process ID, persistence health) and `CONFIG GET *` (paths, memory limit, persistence, cluster settings). The password is never written to `discovery.json`; the generated files are mode 600.
- **Data files:** the RDB file is `<dir>/<dbfilename>` and the AOF files are in `<dir>/<appenddirname>/`, taken from the live node. `check` confirms they exist and are readable and writable, and that there is enough free space (measured where the data really is). Redis has one `dir` for both: a path in `dbfilename` is a startup error and `appenddirname` cannot be changed or be a path. The only way to keep them on another disk is a **symlink inside `dir`**, which works with the generated configs because they only name the files. Nothing is moved or renamed. `dir` itself is written as the real path Redis reports (symlinks resolved, e.g. a linked `/data` becomes its target); the config, log, pid and socket paths keep the spelling they were configured with. When your `pareConfig.py` spells the data directory differently from what Redis reports (a symlink), the server resolves it and the two count as the same.
- **A custom `appenddirname`** (anything but `appendonlydir`) is not written by Paredicma's template, and a node restarted without it loads **no AOF data**. `discover` warns, and the plan stops until you add the line (`appenddirname <name>`) to `redisParameters` in `pareConfig.py`. The same check covers `dbfilename`, `appendfilename` and `appendonly`.
- **The plan is the safety net.** Any difference stops the install and is shown in plain words with what to do; passwords are compared but never printed.
- **`apply` / `restore` change files only.** A missing config is written with mode 600; a file with different content is first copied to `<file>.bak.<timestamp>`; `nodes.conf` is recreated with `CLUSTER SAVECONFIG` when missing. Nothing is changed unless the server check and the plan are clean, and it asks for confirmation (`--yes` skips it).
- **Standard layout only.** The nodes must have been created by Paredicma (`<redisConfigDir>node<N>/redisN<N>_P<port>.conf`). A node that does not follow it is reported, not guessed.
- **Ssh logins are kept few:** one probe per server first, so a wrong ssh user or a down server is one failed login, not one per node.
- **Cannot be read from Redis, so review them in the generated files:** CPU pinning and `pareServerIp`.
- **Renamed commands (`rename-command`).** If your `pareConfig.py` is intact, its `rename-command` lines are verified against the nodes and nothing else is needed. If it is lost, Redis does not show the new names, but it shows whether a standard name still works (`COMMAND INFO <name>` answers only while it does, and executes nothing), so `renames` finds the commands that are renamed or disabled (`CONFIG`, `FLUSHALL`, `FLUSHDB`, `DEBUG`, `KEYS`, `SHUTDOWN`, `CLUSTER`, `REPLICAOF`, `BGREWRITEAOF`, `MONITOR`).
  - **Found automatically:** `renames` first tries the names in your `pareConfig.py`, its backups and the shipped `pareConfig.py.default` (whose example names many clusters kept) and uses one only when every node answers to it.
  - **You know the old names** (client code, a secrets vault): `renames --rename FLUSHALL='<name>'` (quote it, names often contain `*`). Each name is verified on every node and written into `redisParameters` of the generated config. `--rename DEBUG=` (empty) keeps a command disabled. If `CONFIG` itself is renamed, pass `--rename CONFIG=<name>` to `discover` or `restore`.
  - **You do not know them:** the tool proposes new random names and writes them into the config (`recovery/renames.json` and `pareConfig.py`, mode 600). A new name takes effect only when a node restarts from the config, which the tool never does.
  - **Rolling out new names.** `CONFIG`, `DEBUG`, `KEYS` and the like are not stored anywhere: restart the nodes one by one and tell the clients. `FLUSHALL` and `FLUSHDB` are stored in the AOF and sent to replicas under the name used, so a node with another name cannot load that AOF and cannot follow its master (verified on Redis 8.4.8): stop writes, run `BGREWRITEAOF` on every node, wait until `aof_rewrite_in_progress` is 0, then restart **all** nodes together. The plan blocks a changed or re-enabled `FLUSHALL`/`FLUSHDB` until you pass `--accept-renames`; for the other commands it only notes the change.
  - A regenerated config without a rename line re-enables the command under its standard name on the next restart, so the plan reports that too.
- **Tested** on a 6-node cluster on Ubuntu: all configs deleted, recovered, then every node killed with `kill -9` and started from the restored configs. Node IDs, roles, data and cluster state were intact. `restore` was tested with two configs missing (one also without `nodes.conf`): two restored, four left alone, no backup files, cluster `ok`.

#### Node configuration now pins the data directory
Generated node configs contain `dir "<redisDataDir>"`. Before, Redis used the directory it was started from (Paredicma starts nodes from `redisDataDir`), so a node restarted from another directory (systemd, a different shell) came up with no data and created a new, empty AOF there. Existing clusters are not affected until their configs are regenerated; the setting is the same directory the nodes already use.

#### Monitor page
- *Ping Nodes*, *List Nodes*, *Slot Info*, *Cluster State Info* and *Memory Usage* are compact and load when the section is opened. The old buttons became a *Refresh* button at the top right, on the same line as the counts, with the time of the last update.
- *Node Info* and *Server Info* run when the section is opened, with the first node, command and server selected. Changing a combobox runs them again automatically, so the *Get Server Info* button is gone and the *Refresh* button sits at the top right.
- The nodes are pinged and queried at the same time, so a node that does not answer no longer makes the whole section wait for it.
- *List Nodes* shows one two-line card per master (replicas as chips, node IDs shortened, full ID on hover and copied on click). *Memory Usage* uses readable units and no longer fails for a node without a memory limit (`maxmemory 0`).

## Version: 3.4
#### Update Date				: 13.12.2026
#### Release Note			: Redis 8 module builds and per-server copy-or-compile, a reworked Cluster Maker (create the cluster as the final step), and security hardening of the web UI and of every command the app runs (validated requests, commands run as argument lists with no local shell, escaped output).

#### Upgrade notes
- **Manager > Command for all nodes:** the command is handed to redis-cli as arguments. `;`, `|` and `$(...)` are no longer run by a shell on the manager host, and `CONFIG GET *` now reaches Redis as a pattern.
- **Errors:** an unexpected error shows only a reference ID on the page. The details (message and traceback) are in the server log under that ID.
- **Local nodes** are started only from a Redis version that is installed on that server.
- **Fix:** deploying nodes (Maintenance > deploy / Cluster Maker) failed on a fresh install with `No such file or directory: 'temparedicma/redisN<n>_P<port>.conf'`, because the local work directory `temparedicma/` did not exist. It is now created automatically in the work directory, and a failed write stops the step instead of continuing.
- **Cluster Maker:** *Compile & Distribute* only puts the binaries on the servers now. It no longer creates directories, writes configs or starts nodes. Creating the cluster is the final step (*Create Redis Cluster*): it checks that the selected version runs on every server, prepares and starts the nodes, and forms the cluster. Its version list shows the compiled binaries found in the binary directory (and refreshes after a compile), and the *Skip compilation* and *Build with modules* options are gone from that step, because compiling happens in the step above.
- **Cluster creation output:** the `redis-cli --cluster create` output (including the `CLUSTER MEET` step) is now written to the log and shown in the Maker result, also when the creation fails.
- **Passwords** with special characters (`;` `$` `&` `|` ...) now work, and the Redis password is hidden in logged cluster commands.

#### Cleanup (safe to delete)
Earlier versions of *Maintenance > Restart slaves* (with a new Redis version) wrote a file that nothing reads, on every server that has a slave node:

    <redisConfigDir><pareOSUser>_redisN<node number>_P<port>.conf
    e.g. /data/redis/conf/redisuser_redisN1_P7001.conf

It only contains `server-binary ...` lines. The real node configs are `<redisConfigDir>node<node number>/redisN<node number>_P<port>.conf` and were never changed by this step, so nothing was broken. Redis 8.x does not accept a `server-binary` line, so these files must never be used as a node config. List them with `ls <redisConfigDir>*_redisN*_P*.conf`, check them and delete them. This release no longer creates them.

## Version: 3.1             :
### Update Date             : 11.03.2026
### UpdatedBy               : Alper Yıldız 
### Release Note            : AI features, Session Management

## Version: 3.0
#### UpdateDate				: 30.11.2025
#### UpdatedBy				: Alper Yıldız
#### Release Note			: Cluster Maker Feature was added to Web View.


## Version: 2.5
#### UpdateDate				: 05.05.2025
#### UpdatedBy				: Alper Yıldız
#### Release Note			: Enhanced Management and Maintenance features, including Redis Cluster Upgrade.


## Version: 2.1
#### UpdateDate				: 27.02.2024
#### UpdatedBy				: Alper Yıldız
#### Release Note			: Web View Support with FastAPI (Monitoring Section)

## Version: 2.0 
#### UpdateDate				: 07.12.2023
#### UpdatedBy				: Alper Yıldız
#### Release Note			: Python3 support
#### Software Requirement	: Python3.x or above, sshd( with passwordless ssh-keygen auth. between servers ), numactl 
#### OS System 				: Redhat/Centos 7+ ( possible Ubuntu, debian )

## Version: 1.0 
#### Author				: Mustafa YAVUZ
#### E-mail				: msyavuz@gmail.com


<br>

© 2026 GitHub, Inc.
