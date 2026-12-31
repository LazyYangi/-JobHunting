#!/bin/zsh
set -eu
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"
url='http://127.0.0.1:8765/'
if curl --noproxy '*' --silent --fail --max-time 2 "$url" | grep -q '职采 · 职位采集工作台'; then
    open "$url"
    exit 0
fi
if ! command -v uv >/dev/null; then
    echo '找不到 uv，请先安装 uv。'
    exit 1
fi
echo '此窗口运行期间可以采集职位。按 Control + C 停止面板服务。'
exec uv run --locked panel.py --open
