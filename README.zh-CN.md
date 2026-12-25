# gmk_cli — 通用 GMS2 资源查询器

[English](README.md) | [简体中文](README.zh-CN.md)

只读、零依赖（纯 Python 3.10+ 标准库）的 GameMaker Studio 2 / GameMaker 2026 工程资源查询工具，提供命令行（`gmk_cli.py`）与 MCP stdio 服务（`gmk_mcp.py`）两种入口。不写入任何工程文件，不含任何具体项目的硬编码，可直接拷到任意 GMS2 工程使用。

## 文件

| 文件 | 职责 |
|---|---|
| `gmk_events.py` | GMS2 事件编号（`eventType` / `eventNum`）→ 语义名与事件文件名 stem |
| `gmk_index.py` | 工程发现（向上找唯一 `*.yyp`）、`.yy` 读取、GML 去注释/字符串（含 GML 2026 模板字符串 `$"..."` / `$'...'`）、函数与构造函数扫描、引用检索 |
| `gmk_query.py` | 五类资源查询 + 关键词搜索，文本与 JSON 两种渲染 |
| `gmk_cli.py` | 命令行入口，附带 `compile` / `run` / `manual` 透传给 `gm-cli` |
| `gmk_mcp.py` | MCP（JSON-RPC 2.0，按行 stdio）服务端 |
| `LICENSE` | Apache-2.0 |

## 命令行用法

在工程目录（或任意子目录）下运行，自动向上查找唯一 `*.yyp`；也可用 `--project <目录>` 指定。

若将本目录拷贝到工程子目录（如 `tools/gmk_cli/`），请将下面命令中的 `gmk_cli.py` 替换为 `tools/gmk_cli/gmk_cli.py`。

```bash
# 脚本：函数签名、顶部注释、scripts / objects 引用计数
python gmk_cli.py script MyScript

# 构造函数：定义处、签名、继承链、子类、成员、new / is_instanceof / 继承引用计数
python gmk_cli.py ctor MyBase

# 物体：父链、子类、sprite、属性、事件（语义名/行数/event_inherited/父类同名事件）、继承事件、引用计数
python gmk_cli.py object obj_example

# 按文件折叠引用行号；再加 --detail 展开完整代码行
python gmk_cli.py object obj_example --refs
python gmk_cli.py object obj_example --refs --detail --limit 10

# 打印某事件的 .gml 源码（语义名或文件名 stem 均可）
python gmk_cli.py object obj_example --event Create
python gmk_cli.py object obj_example --event UserEvent0

# 音效 / 贴图
python gmk_cli.py sound BGM_Example
python gmk_cli.py sprite spr_example

# 关键词搜索（毫秒级，默认最多 100 条）
python gmk_cli.py search player --type object
python gmk_cli.py search turn
```

### 引用输出三档

| 模式 | 输出 |
|---|---|
| 默认 | 只输出计数汇总：`references: 53 hits in 5 files (use --refs to list)`；`ctor` 附 `[new=.., is_instanceof=.., inherits=.., other=..]` |
| `--refs` | 按文件折叠行号（去重升序），如 `scripts/Foo/Foo.gml: 12, 40, 88`；`ctor` 先按 kind 分组 |
| `--refs --detail` | 展开完整代码行，受 `--limit` 限制（`--detail` 单独给出时等价于 `--refs --detail`） |

`--json` 下：默认只含 `reference_total` / `reference_file_total`（`ctor` 另含 `reference_counts`）；`refs` 为 `true` 时含 `references` 折叠条目（`file` / `count` / `lines`，`ctor` 另带 `kind`）；`detail` 为 `true` 时 `references` 为含 `code` 的完整明细。

### 通用选项

| 选项 | 说明 |
|---|---|
| `--project <dir>` | 指定工程目录（默认从当前目录向上找唯一 `*.yyp`） |
| `--exclude <pat>` | 引用检索时跳过匹配路径/资源名，可重复；接受前缀、子串或正则 |
| `--limit <n>` | 列表上限（搜索默认 100，其余默认 30）；超出时明确提示未展示数量 |
| `--refs` | 引用按文件折叠行号（默认只给计数汇总） |
| `--detail` | 引用展开完整代码行（隐含 `--refs`，受 `--limit` 限制） |
| `--json` | 输出结构化 JSON |

`search --type` 可选 `script` / `ctor` / `object` / `sound` / `sprite`（不填为全部，并同时包含资源名与内部构造函数名不同的构造函数）。
当脚本资源名与内部唯一构造函数名不同时，`ctor <资源名>` 与 `ctor <构造函数名>` 均可命中，并输出 `asset: <资源名> (differs from constructor name)` 提示。
查询失败（资源不存在、实际为构造函数而非普通脚本等）打印 `error: ...` 到 stderr 并以退出码 1 结束，相近名称会给出 `did you mean` 提示。

### gm-cli 透传

`compile` / `run` / `manual` 会直接转调本机 `gm-cli`（先查 `PATH`，在 Windows 上找不到再回退 `%APPDATA%\npm\gm-cli.cmd` / `.ps1` / `.bat` / `.exe`），参数原样传递并透传退出码：

```bash
python gmk_cli.py compile
python gmk_cli.py manual read surface_reset_target
```

## 事件命名约定

- `Step`（3）：0 → `Step`，1 → `StepBegin`，2 → `StepEnd`；文件 `Step_0.gml` / `Step_1.gml` / `Step_2.gml`
- `Create`（0）→ `Create_0.gml`，`Destroy`（1）→ `Destroy_0.gml`，`CleanUp`（12）→ `CleanUp_0.gml`
- `Alarm`（2）→ `Alarm0`、`Alarm1`… 文件 `Alarm_0.gml`…
- `Draw`（8）：0 → `Draw`，64 → `DrawGUI`，72 → `DrawBegin`，73 → `DrawEnd`，74 → `DrawGUIBegin`，75 → `DrawGUIEnd`，76 → `PreDraw`，77 → `PostDraw`
- `Other`（7）：0 → `OutsideRoom`，2 → `GameStart`，3 → `GameEnd`，4 → `RoomStart`，5 → `RoomEnd`，7 → `AnimationEnd`，10..25 → `UserEvent0..15`，62 → `AsyncHTTP`，76 → `BroadcastMessage`
- `Collision`（4）：优先用 `.yy` 的 `collisionObjectId` 输出 `Collision_<目标物体名>`（文件查找顺序：`Collision_<obj>.gml` → `Collision_<num>.gml` → 排序后的未分配 `Collision_*.gml`）；取不到目标名时回退 `EventType4_{N} (unknown)`
- 其余未映射编号按类别回退显示：`Create_{N}`、`Destroy_{N}`、`CleanUp_{N}`、`Alarm_{N}`、`Step_{N}`、`Draw_{N}`、`Other_{N}` 或 `EventType{eventType}_{N}`，并附带 ` (unknown)`，不猜测语义

`object` 还会输出 `inherited events` 一行：列出祖先物体上已有、但当前物体未覆写的确定英文事件名及其最近来源祖先，例如 `Step(obj_enemy), Draw(obj_enemy)`。`folder` 字段已去掉 `folders/` 前缀与 `.yy` 后缀。`sound` 文本输出隐藏空值/默认可选项（`exportDir`、`preload=False`、空 `audioGroup`），保留 `file` / `duration` / `sampleRate` / `bitDepth` / `channelFormat` / `compression` / `quality` / `conversionMode` / `volume` 等关键字段。

## MCP 接入

`.mcp.json`（项目根或用户级），按实际存放位置调整 `gmk_mcp.py` 的路径：

```json
{
  "mcpServers": {
    "gmk-mcp": {
      "command": "python",
      "args": ["tools/gmk_cli/gmk_mcp.py"],
      "env": { "PYTHONUTF8": "1" }
    }
  }
}
```

暴露 6 个只读工具：`gmk_search`、`gmk_script_info`、`gmk_ctor_info`、`gmk_object_info`（可选 `event`）、`gmk_sound_info`、`gmk_sprite_info`。通用参数：`project_dir`、`exclude`（字符串数组）、`limit`、`refs`（布尔，折叠行号）、`detail`（布尔，完整代码行）、`format`（`text` / `json`）。工具错误以 `isError: true` 文本返回。

服务进程按工程根目录缓存 `ProjectIndex`：每次调用核对 `.yyp` 的 `(mtime_ns, size)`，变化则整体重建；单个 `.gml` / `.yy` 修改按各自 `st_mtime_ns` 懒失效刷新，新增/删除的 `.gml` 每次引用扫描重新枚举。同一工程第二次查询为毫秒级。

## 许可

Apache-2.0，见 [LICENSE](LICENSE)。
