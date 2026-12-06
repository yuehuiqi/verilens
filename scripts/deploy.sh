#!/usr/bin/env bash
# 部署到服务器：先跑测试，再备份线上代码与数据库，同步 src/ 与 eval/，只重启本项目的服务。
# 不同步 .env、data/、日志。用法：scripts/deploy.sh <ssh 主机名>
set -euo pipefail
HOST="${1:?用法: scripts/deploy.sh <ssh 主机名>}"; APP=/opt/zhenzhijing; SVC=zhenzhijing
cd "$(dirname "$0")/.."
M=$(mktemp -d)/m; O=(-o ControlMaster=auto -o "ControlPath=$M" -o ControlPersist=60) # 全程复用一条连接，避免频繁建连被拒
ssh() { command ssh "${O[@]}" "$@"; }
.venv/bin/python -m pytest -q tests
ssh "$HOST" "set -e; B=$APP/backup/\$(date +%Y%m%d-%H%M%S); mkdir -p \$B; cp -a $APP/app/src \$B/; [ -d $APP/app/eval ] && cp -a $APP/app/eval \$B/ || true
python3 - \$B/app.db <<'P'
import sqlite3, sys
s = sqlite3.connect('file:$APP/data/app.db?mode=ro', uri=True); d = sqlite3.connect(sys.argv[1]); s.backup(d); d.close()
P
chmod -R go-rwx $APP/backup; echo backup: \$B"
rsync -az -e "ssh ${O[*]}" --delete --exclude '__pycache__' --exclude '.pytest_cache' --exclude '.DS_Store' src/ "$HOST:$APP/app/src/"
rsync -az -e "ssh ${O[*]}" --delete --exclude '.DS_Store' eval/ "$HOST:$APP/app/eval/"
ssh "$HOST" "chown -R root:root $APP/app/src $APP/app/eval; chmod -R a+rX $APP/app/src $APP/app/eval; systemctl restart $SVC; sleep 3; systemctl is-active $SVC; curl -fsS http://127.0.0.1:8080/api/health"

L=$(cd src && find . -name '*.py' -o -name '*.js' -o -name '*.css' -o -name '*.html' | LC_ALL=C sort | xargs shasum | shasum | cut -c1-40)
R=$(ssh "$HOST" "cd $APP/app/src && find . -name '*.py' -o -name '*.js' -o -name '*.css' -o -name '*.html' | LC_ALL=C sort | xargs sha1sum | sha1sum | cut -c1-40")
echo; [ "$L" = "$R" ] && echo "线上代码与本地一致" || { echo "线上代码与本地不一致"; exit 1; }
