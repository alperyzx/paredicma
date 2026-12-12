#!/usr/bin/python

import os
import sys
from time import *
from pareConfig import *
from pareFunc import *


# def main():
def pareClusterMaker(redisReplicationNumber):
    nodeNumber = 0
    serverList = []
    withModules = None
    if doCompile:
        # Redis 8.0+: ask about modules and verify their dependencies BEFORE changing anything.
        plannedServers = list({pareNode[0][0] for pareNode in pareNodes if pareNode[4]})
        proceed, withModules = selectRedisModuleBuild(redisVersion, plannedServers)
        if not proceed:
            logWrite(pareLogFile, bcolors.WARNING + ' :: Cluster creation cancelled.' + bcolors.ENDC)
            return
    makeDir(pareTmpDir)
    for pareNode in pareNodes:
        slaveOfWhom = ''
        nodeIP = pareNode[0][0]
        portNumber = pareNode[1][0]
        dedicateCpuCores = pareNode[2][0]
        maxMemorySize = pareNode[3][0]
        nodeNumber = nodeNumber + 1
        if pareNode[4]:
            serverList.append(nodeIP)
            redisDirMaker(nodeIP, str(nodeNumber))
            redisConfMaker(nodeIP, str(nodeNumber), portNumber, maxMemorySize)
    myServers = list(set(serverList))
    if doCompile:
        redisTarFileName = redisTarFile
        redisCurrentVersion = redisVersion
        
        # Compile locally first
        if compileRedis(redisTarFileName, redisCurrentVersion, withModules):
            # A binary compiled here runs on a server with the same OS and CPU (it just gets a copy);
            # only a server that differs compiles Redis itself.
            localPlatform, plan = redisDistributionPlan(myServers)
            compileOn = {item['server'] for item in plan if item['action'] == 'compile'}
            for myServer in myServers:
                if is_local_server(myServer):
                    # For local server, just copy the compiled binary to the binary directory
                    redisBinaryCopier(myServer, redisVersion)
                elif myServer in compileOn:
                    logWrite(pareLogFile, bcolors.WARNING + f' :: {myServer} differs from this server ({localPlatform}). Compiling Redis on the remote server...' + bcolors.ENDC)
                    if not compileRedisRemote(myServer, redisTarFileName, redisCurrentVersion, withModules):
                        logWrite(pareLogFile, bcolors.FAIL + f' :: Failed to compile Redis on remote server {myServer}!' + bcolors.ENDC)
                        # Ask user if they want to continue
                        continueAnyway = input(bcolors.BOLD + f'\n Remote compilation failed on {myServer}. Continue anyway? (yes/no): ' + bcolors.ENDC)
                        if continueAnyway.lower() != 'yes':
                            return
                else:
                    logWrite(pareLogFile, bcolors.WARNING + f' :: {myServer} has the same OS and CPU as this server. Copying the compiled Redis...' + bcolors.ENDC)
                    if not redisBinaryCopier(myServer, redisVersion):
                        logWrite(pareLogFile, bcolors.FAIL + f' :: Failed to copy Redis to remote server {myServer}!' + bcolors.ENDC)
                        continueAnyway = input(bcolors.BOLD + f'\n Copying to {myServer} failed. Continue anyway? (yes/no): ' + bcolors.ENDC)
                        if continueAnyway.lower() != 'yes':
                            return
        else:
            logWrite(pareLogFile, ' :: There is a problem. While compiling redis!!!')
    if doStartNodes:
        nodeNumber = 0
        for pareNode in pareNodes:
            nodeIP = pareNode[0][0]
            portNumber = pareNode[1][0]
            dedicateCpuCores = pareNode[2][0]
            nodeNumber = nodeNumber + 1
            if pareNode[4]:
                startNode(nodeIP, str(nodeNumber), portNumber, dedicateCpuCores)
    if redisCluster == 'on':
        nodesString = ''
        slaveNodes = []
        for pareNode in pareNodes:
            nodeIP = pareNode[0][0]
            portNumber = pareNode[1][0]
            if pareNode[4]:
                nodesString += ' ' + nodeIP + ':' + portNumber
        makeRedisCluster(nodesString, redisReplicationNumber)
    os.system('touch paredicma.done')
# main()
