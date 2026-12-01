# crodev Git 提交工作流实施计划

> **For Hermes:** Use subagent-driven-development skill to implement this plan task-by-task.

**Goal:** 为 crodev 仓库建立 Git 版本管理：将现有文件（软件架构.md、AGENTS.md、.hermes/ 计划）纳入版本控制并完成首次提交。

**Architecture:** 本仓库已存在 `.git/`（此前 `git status` 显示仅 软件架构.md 为 untracked），但无任何提交历史。方案：确认分支状态 → 补 .gitignore → 分批 add + commit（文档先行，计划文件次之）。不涉及任何代码构建或测试，纯 Git 操作。

**Tech Stack:** git（MSYS bash 环境），无其他依赖。

---

## 当前状态 / 假设

- 仓库根：D:\myplace\workspace\projects\crodev
- 已确认存在：.git/、软件架构.md（已转 UTF-8）、AGENTS.md、.hermes/plans/（2 份计划）、.hermes/ 目录
- 此前 git log 为空（无提交），git status 显示 `?? 软件架构.md`（当时 AGENTS.md 和 .hermes/ 尚未创建）
- git 身份（user.name / user.email）未确认——若未配置，提交会失败，需先处理
- 无远程仓库（git remote 未知，本计划不涉及 push）

## 提议方案

三个提交，按逻辑分层：

1. **chore: initial commit with architecture contract** —— 软件架构.md（项目唯一契约）
2. **docs: add AGENTS.md agent instructions** —— AGENTS.md
3. **chore: add implementation plans** —— .hermes/plans/*.md（或整个 .hermes/）

在此之前先创建 .gitignore（Python 项目标配，为后续开发做准备）。

---

## 分步计划

### Task 1: 环境检查（只读）

**Objective:** 确认 git 状态、身份配置、远程仓库情况。

**Step 1: 检查命令**

```bash
cd "D:\myplace\workspace\projects\crodev" && git status --short && git log --oneline -5 2>&1 | head -3; git config user.name; git config user.email; git remote -v; git branch --show-current
```

**预期：** status 列出 untracked 文件；log 为空报 "fatal: your current branch 'master' does not have any commits yet"；user.name/email 可能有全局配置；remote 大概率为空；分支为 master 或 main。

**Step 2: 判断**

- 若 user.name / user.email 为空 → Task 2 前先问用户要用什么身份，或使用全局配置（`git config --global user.name`）。
- 其余情况直接进 Task 2。

### Task 2: 创建 .gitignore

**Objective:** Python 项目标配忽略规则，防止后续 build/dist/.crodev 产物入库。

**Step 1: 写文件**

创建 `D:\myplace\workspace\projects\crodev\.gitignore`：

```gitignore
# Python
__pycache__/
*.py[cod]
*.egg-info/
.pytest_cache/
.venv/
venv/

# crodev build artifacts（契约 §5.2，init 后生成）
build/
dist/
.crodev/

# OS
Thumbs.db
.DS_Store
```

**Step 2: 验证**

Run: `git status --short`
预期：.gitignore 出现在 untracked 列表，且未误伤任何现有文件。

### Task 3: 分三次提交

**Objective:** 按逻辑分层建立提交历史。

**Step 1: 提交架构契约**

```bash
cd "D:\myplace\workspace\projects\crodev" && git add 软件架构.md && git commit -m "docs: add architecture contract (软件架构.md v1.1, UTF-8)"
```

预期：1 file changed；commit 成功。

**Step 2: 提交 AGENTS.md**

```bash
git add AGENTS.md && git commit -m "docs: add AGENTS.md agent instructions"
```

**Step 3: 提交 .gitignore 与计划文件**

```bash
git add .gitignore .hermes/ && git commit -m "chore: add .gitignore and implementation plans"
```

**Step 4: 验证**

```bash
git log --oneline && git status --short
```

预期：3 条提交记录；working tree clean。

## 文件变更清单

- Create: `.gitignore`
- 入库：`软件架构.md`、`AGENTS.md`、`.hermes/plans/2026-12-02_033944-crodev-mvp-implementation.md`、`.hermes/plans/2026-12-02_041359-crodev-git-commit-workflow.md`

## 风险 / 权衡 / 开放问题

- **风险：git 身份未配置** → 提交前必须确认（Task 1 拦截）。
- **权衡：.hermes/ 是否入库** → 计划文档是项目决策记录的一部分，建议入库；若用户不想公开计划，可改为加入 .gitignore（开放问题 1）。
- **权衡：commit message 语言** → 仓库契约文档为中文，但 commit 建议用英文前缀+英文描述（与业界惯例一致）；若用户偏好中文 message 可调整（开放问题 2）。
- **注：** 本计划与 crodev 用户档案中的 GW-BASIC 提交规范（Co-Authored-By trailer）无关——那是另一个项目；若用户要求同样的 trailer 格式，需在 Task 3 前确认（开放问题 3）。
- 无远程仓库，本计划不包含 push；若用户有远程（GitHub/Gitee），需提供 URL（开放问题 4）。

## 验证

最终验证即 Task 3 Step 4：`git log --oneline` 显示 3 条提交 + `git status` clean。
