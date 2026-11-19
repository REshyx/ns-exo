# GitHub 统一仓库与更新方式

主仓库为 `https://github.com/REshyx/ns-exo.git`，可见性为 Private，主分支为 `main`。本地、Dawn、szcs 共享提交历史；平台各自保留依赖安装、编译产物、网格大文件和运行结果。

| 位置 | 工作目录 |
|---|---|
| Windows 本地 | `C:/Users/18490/Documents/Codex/2026-11-17/dan/ns-exo` |
| Dawn | `/work1/siat_crl_2/SHYX/SoftWare/petsc/ns-exo` |
| szcs | `/home/share/nsls_chenrl/ns-exo-port-20261119/ns-exo` |

源码、配方、边界配置、文档、小网格及 `config/petsc/` 中的版本和补丁纳入 Git。现有 `.gitignore` 继续排除 `baseline/`、`build/`、`runs/`、求解器可执行文件、压缩包和列出的较大输入文件。几何目录的 `catalog.json` 记录输入路径、大小和校验和，完整输入可从现有两端项目或打包文件恢复。仅克隆 Git 仓库不足以恢复全部大网格和已安装的 PETSc。

文档目录统一使用小写 `doc/`。`.gitattributes` 保留源文件原始字节，避免跨平台换行转换影响冻结输入的校验和。Windows 本地用于编辑和提交；当前检出配置 `core.symlinks=false`，符号链接以目标路径文本呈现。运行与输入闭包检查应在 Linux 的真实符号链接和完整输入目录中进行。

日常修改先更新主分支，再创建工作分支。以下命令均在项目根目录运行。

```bash
git status --short
git checkout main
git fetch origin
git merge --ff-only origin/main
git checkout -b topic/describe-change
# 修改文件后，按文件名选择需要提交的内容。
git add path/to/changed-file
git commit -m "Describe the resulting change"
git push -u origin topic/describe-change
```

工作分支检查完成后合入 `main`。Dawn、szcs 更新前先检查工作区；有本地改动时先整理提交，再进行更新。

```bash
git status --short
git fetch origin
git checkout main
git merge --ff-only origin/main
git rev-parse HEAD
```

`--ff-only` 遇到分叉会停止，避免更新时隐式生成合并提交。两端试验对比以 `git rev-parse HEAD` 完全相同为准，同时记录实际二进制哈希、PETSc 构建、输入哈希和生效参数；相同源码提交不能替代这些记录。

私有仓库的本地认证由 Git Credential Manager 管理，不把认证信息写入远端地址、脚本或仓库。服务器直接访问时可各自配置只读部署密钥；尚未配置认证或网络不可达时，通过本地 Git bundle 中转，保留同一提交历史。

```bash
# 本地：确认已推送 GitHub 后，导出 main 的完整历史。
git bundle create ns-exo-main.bundle main
# 将 bundle 传到目标服务器的项目目录之外，然后在服务器项目根目录执行：
git fetch /absolute/path/ns-exo-main.bundle refs/heads/main:refs/remotes/origin/main
git checkout main
git merge --ff-only origin/main
git rev-parse HEAD
```

bundle 中转不改变 `origin` 的 GitHub 地址。大输入、依赖安装和运行目录不经过 bundle。更新源码前后均保留它们；不要对现有计算目录执行清理忽略文件的命令。
