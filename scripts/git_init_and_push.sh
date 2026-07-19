#!/bin/bash
# ============================================================================
# Git 仓库初始化 + 推送到 GitHub
# 仓库: https://github.com/Bestlili/industrial-ai.git
# 在 industrial_ai/ 目录下执行：bash scripts/git_init_and_push.sh
# ============================================================================

set -euo pipefail

REMOTE_URL="https://github.com/Bestlili/industrial-ai.git"
PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "${PROJECT_ROOT}"

echo "==== [1/5] 检查 Git 是否已初始化 ===="
if [ ! -d ".git" ]; then
    git init -b main
    echo "[OK] Git 仓库已初始化（默认分支 main）"
else
    echo "[OK] Git 仓库已存在，跳过 init"
fi

echo "==== [2/5] 配置远程地址 ===="
if git remote get-url origin &>/dev/null; then
    git remote set-url origin "${REMOTE_URL}"
    echo "[OK] 远程地址已更新为 ${REMOTE_URL}"
else
    git remote add origin "${REMOTE_URL}"
    echo "[OK] 远程地址已添加: ${REMOTE_URL}"
fi

echo "==== [3/5] 暂存并提交 ===="
git add -A
if git diff --cached --quiet; then
    echo "[INFO] 没有待提交的变更"
else
    git commit -m "chore: Day1 项目脚手架（环境/DB/YOLO/Vue3/LangGraph/Git策略）"
    echo "[OK] 已提交"
fi

echo "==== [4/5] 创建 develop 分支 ===="
if git show-ref --quiet refs/heads/develop; then
    echo "[OK] develop 分支已存在"
else
    git branch develop
    echo "[OK] develop 分支已创建"
fi

echo "==== [5/5] 推送到 GitHub ===="
echo "[INFO] 首次推送会要求认证（GitHub）："
echo "       - 用户名：你的 GitHub 用户名（Bestlili）"
echo "       - 密码：GitHub 密码已不支持 HTTPS 推送，必须用 Personal Access Token (PAT)"
echo "       - 令牌获取：GitHub → Settings → Developer settings → Personal access tokens → Tokens (classic)"
echo "         → Generate new token → 勾选 repo 权限 → 生成"
echo "       - 或改用 SSH：git remote set-url origin git@github.com:Bestlili/industrial-ai.git"
echo ""
git push -u origin main
git push -u origin develop

echo ""
echo "==== 完成 ===="
echo "访问仓库: ${REMOTE_URL}"
echo ""
echo "后续开发流程："
echo "  git add -A"
echo "  git commit -m \"feat(m1): 描述\""
echo "  git push"
