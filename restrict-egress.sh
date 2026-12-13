#!/bin/bash
set -euo pipefail
# Only packets owned by the dedicated service account enter these chains.
for tool in iptables ip6tables; do
  fw(){ "$tool" -w 5 "$@"; }
  fw -S KAZU_CDP >/dev/null 2>&1 || fw -N KAZU_CDP
  fw -F KAZU_CDP
  fw -A KAZU_CDP -m conntrack --ctstate ESTABLISHED -j RETURN
  if [[ $tool = iptables ]]; then
    for proto in udp tcp; do
      fw -A KAZU_CDP -d 127.0.0.53 -p "$proto" --dport 53 -j RETURN
    done
    for subnet in 0.0.0.0/8 10.0.0.0/8 100.64.0.0/10 127.0.0.0/8 169.254.0.0/16 172.16.0.0/12 192.0.0/24 192.168.0.0/16 198.18.0.0/15 224.0.0.0/4 240.0.0.0/4 129.225.206.77; do
      fw -A KAZU_CDP -d "$subnet" -j REJECT
    done
    fw -A KAZU_CDP -p tcp --dport 443 -j RETURN
  fi
  fw -A KAZU_CDP -j REJECT
  fw -C OUTPUT -m owner --uid-owner kazucdp -j KAZU_CDP 2>/dev/null ||
    fw -I OUTPUT 1 -m owner --uid-owner kazucdp -j KAZU_CDP
done
