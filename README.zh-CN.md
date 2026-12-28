# renfold

**安全、先预览的批量重命名工具。**

`renfold` 可以一次性重命名大量文件：正则替换、顺序编号、按扩展名/通配符过滤、改大小写——而且**动手前先把完整方案给你看**。它绝不覆盖已有文件，每一批执行过的重命名都能一条命令撤销。

零依赖，Python 3.9+，支持 Windows、macOS、Linux。

## 特点

- **默认只是预览（dry run）**：逐条列出 `旧名 -> 新名`，只有加上 `--apply` 才真的改。
- **绝不覆盖**：目标名已存在，或两个文件会改成同一个名字时，直接跳过并说明原因。故意不提供 `--force`。
- **可撤销**：每批重命名记录在工作目录的 `.renfold-undo.json`；`renfold --undo` 按批次逆序恢复。恢复不了的条目会留在历史里，处理完原因可以再试。
- **真正的正则**：捕获组 `\1`、命名组 `\g<name>`；`-F` 按普通文本处理。
- **内置编号**：`-n/--number` 让替换串里的 `{n}`、`{n:03d}` 变成递增序号。
- **指哪打哪**：`--ext jpg,png` 按扩展名，`--glob "IMG_*"` 按文件名，`-r` 递归；不会进入 `.git`、符号链接或目录联接（junction）。
- **跨平台**：检查 Windows 保留设备名、非法字符、结尾空格/点，也支持只改大小写的重命名（`Photo.TXT -> photo.TXT`）。

## 安装

```bash
pip install git+https://github.com/cquan4602-wq/renfold.git
```

不想 pip 安装也可以从仓库直接跑：

```powershell
# Windows PowerShell
$env:PYTHONPATH = "src"; python -m renfold ...
```

```bash
# Linux / macOS
PYTHONPATH=src python -m renfold ...
```

## 用法

```
renfold [选项] PATTERN REPLACEMENT
renfold --undo -p DIR
```

`PATTERN` 是 Python 正则，只匹配**文件名**（不含路径）；`REPLACEMENT` 支持反向引用（`\1`、`\g<name>`），加 `-n` 后支持 `{n}` 占位符。

| 选项 | 说明 |
| --- | --- |
| `-p`, `--path DIR` | 工作目录，默认当前目录 |
| `-a`, `--apply` | 真正执行；不加就是预览 |
| `-r`, `--recursive` | 包含子目录（跳过 `.git` 和链接） |
| `-F`, `--fixed-strings` | `PATTERN` 按字面文本处理 |
| `-i`, `--ignore-case` | 忽略大小写 |
| `-e`, `--ext LIST` | 只处理这些扩展名：`jpg,png` 或 `.jpg,.png` |
| `-g`, `--glob GLOB` | 只处理匹配该通配符的文件（可重复），如 `"IMG_*"` |
| `-n`, `--number` | 把替换串里的 `{n}` / `{n:03d}` 展开成从 1 开始的序号 |
| `--lower` / `--upper` | 结果名转小写 / 大写；扩展名保持不变 |
| `--undo` | 撤销 `DIR` 中最近执行的一批 |
| `--version` | 显示版本 |

退出码：`0` 成功；`1` 运行错误（正则写错、撤销失败等）；`2` 命令行或路径错误。

### 例子

```bash
# 预览：IMG_0001.JPG -> trip-0001.JPG
renfold 'IMG_(\d+)' 'trip-\1' -p ./photos

# 确认无误后执行
renfold 'IMG_(\d+)' 'trip-\1' -p ./photos --apply

# 递归地给所有 jpg 前面加三位补零序号
renfold '^' 'trip-{n:03d}-' -n -r --ext jpg -p ./photos --apply

# 空格换下划线，名字转小写
renfold ' ' '_' --ext jpg,png --lower --apply

# 字面替换（否则 . 是正则元字符）
renfold '.bak' '' -F --apply

# 只处理 Screenshot 开头的文件
renfold 'Screenshot' 'shot' -g 'Screenshot*' --apply

# 后悔了
renfold --undo
```

## 安全模型

- **只重命名普通文件**；文件夹、符号链接、Windows junction 都不碰，`-r` 也不会进入链接或 `.git`。
- **只能同目录改名**：`REPLACEMENT` 不允许包含 `/` 或 `\`；空名、保留设备名（`CON`、`NUL`、`COM1` 等）、Windows 非法字符都会跳过并说明原因。
- **不覆盖已有文件**：目标已存在 → 跳过。多个源映射到同一个目标 → 按排序第一个生效，其余跳过。
- **允许只改大小写**（`Photo.TXT -> photo.TXT`），不会丢东西。
- **替换结果不会再次参与匹配**：每个文件只按原始名字匹配一次，不会连锁改名。所以 `a -> b`、`b -> a` 这种互换会被判为冲突并跳过；需要互换请借一个临时中间名。
- **撤销按批次、从最新一批开始**；如果改名后的文件被移走/删除，或原名字又被占用，该条会保留在撤销历史中，其余条目照常恢复。
- 工作目录里的 `.renfold-undo.json` 是撤销历史（它自己永远不会成为重命名候选）。

## 开发与测试

```bash
python -m unittest discover -s tests -t . -v
```

共 51 个测试：正则编译、编号、过滤、冲突、仅大小写改名、Windows 文件名校验、链接跳过、执行/撤销往返、部分撤销、损坏历史以及 CLI 端到端。

```
src/renfold/
  core.py     计划 / 执行 / 撤销逻辑与文件名校验
  cli.py      argparse 命令行和文字输出
tests/        仅用标准库的 unittest 套件
```

欢迎 PR —— 保持零依赖，改动请附带测试。

## 许可

[MIT](LICENSE)
