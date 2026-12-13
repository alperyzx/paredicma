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


## Unreleased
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
