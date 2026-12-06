#!/usr/bin/env bash
# 用 Tailscale Funnel 把本机 127.0.0.1:8080 暴露为公网 HTTPS（https://<主机名>.<tailnet>.ts.net）。
# 用户态网络 + 服务账号运行：不建网卡，不改路由、DNS、防火墙，不监听宿主机 443，与现有代理服务互不影响。
# 在服务器上以 root 运行：setup_funnel.sh install → login（打开输出的链接授权）→ on ；停用：off
set -euo pipefail
D=/opt/zhenzhijing/tailscale; U=zhenzhijing; SOCK=$D/run/tailscaled.sock
ts() { "$D/bin/tailscale" --socket="$SOCK" "$@"; }
case "${1:-}" in
install)
  V=$(curl -fsS 'https://pkgs.tailscale.com/stable/?mode=json' | python3 -c 'import json,sys;print(json.load(sys.stdin)["Tarballs"]["amd64"])')
  T=$(mktemp -d); curl -fsSL -o "$T/ts.tgz" "https://pkgs.tailscale.com/stable/$V"
  echo "$(curl -fsSL "https://pkgs.tailscale.com/stable/$V.sha256")  $T/ts.tgz" | sha256sum -c -
  mkdir -p $D/bin $D/state $D/run; tar -xzf "$T/ts.tgz" -C "$T" --strip-components=1
  install -m755 "$T/tailscale" "$T/tailscaled" $D/bin/; rm -rf "$T"; chown -R $U:$U $D/state $D/run; chmod 700 $D/state
  cat > /etc/systemd/system/zhenzhijing-funnel.service <<S
[Unit]
Description=真知镜 公网 HTTPS（Tailscale Funnel，用户态）
After=network-online.target
Wants=network-online.target

[Service]
User=$U
ExecStart=$D/bin/tailscaled --tun=userspace-networking --statedir=$D/state --socket=$SOCK --port=0
Restart=always
RestartSec=5
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
S
  systemctl daemon-reload; systemctl enable --now zhenzhijing-funnel; sleep 3; systemctl is-active zhenzhijing-funnel ;;
login) ts up --hostname=zhenzhijing --accept-dns=false --accept-routes=false --timeout="${2:-600s}" ;;
on) ts funnel --bg http://127.0.0.1:8080; ts funnel status ;;
off) ts funnel reset; ts funnel status ;;
status) ts status; ts funnel status ;;
*) echo "用法: $0 install|login|on|off|status"; exit 1 ;;
esac
