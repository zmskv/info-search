#!/usr/bin/env bash
set -eu

retry_mongo() {
    local address=$1
    local script=$2
    for ((retry = 0; retry < 45; retry++)); do
        if mongosh --quiet "$address" --eval "$script"; then
            return
        fi
        sleep 1
    done
    echo "MongoDB startup timed out: $address" >&2
    return 1
}

replica() {
    local host=$1 port=$2 set=$3 role=$4
    local uri="mongodb://$host:$port/admin?directConnection=true&serverSelectionTimeoutMS=1500"
    retry_mongo "$uri" "
        try { rs.status(); }
        catch (error) {
            if (error.code !== 94) throw error;
            const result = rs.initiate({_id:'$set', $role members:[{_id:0,host:'$host:$port'}]});
            if (!result.ok) throw Error(EJSON.stringify(result));
        }"
    retry_mongo "$uri" 'if (!db.hello().isWritablePrimary) quit(1)'
}

replica config 27019 config-rs 'configsvr:true,'
replica shard-a 27018 shard-a-rs ''
replica shard-b 27018 shard-b-rs ''

retry_mongo 'mongodb://router:27017/admin?serverSelectionTimeoutMS=2000' '
    const admin = db.getSiblingDB("admin");
    function checked(result) {
        if (!result.ok) throw Error(EJSON.stringify(result));
        return result;
    }
    const shards = checked(admin.runCommand({listShards:1})).shards.map(x => x._id);
    for (const node of ["shard-a", "shard-b"]) {
        if (!shards.includes(node))
            checked(admin.runCommand({addShard:node+"-rs/"+node+":27018",name:node}));
    }
    const ns = "mai_ir.articles";
    if (!db.getSiblingDB("config").collections.findOne({_id:ns,dropped:{$ne:true}})) {
        checked(admin.runCommand({enableSharding:"mai_ir"}));
        checked(admin.runCommand({shardCollection:ns,key:{_id:"hashed"},numInitialChunks:8}));
    }
    printjson(checked(admin.runCommand({listShards:1})).shards);
'
