# Steam Game Finder Skill

> 给 AI agent 用的 Steam 选游戏技能：**说一句你想玩什么，或者丢给它一款游戏**，它从 Steam 商店真实数据里捞出候选——标签、价格、好评率、评测数、发售日全部实时抓取，不需要 Steam API Key。

An agent skill (`SKILL.md`) for Steam game discovery. Describe the game you want to play, or pass a game you already like, and it returns candidates backed by live Steam Store data (tags, price, review score, release date). Keyless. Works with Claude Code, Codex, Cursor, or any Agent Skills runtime.

## 它解决什么问题

Steam 上有几万款游戏，「想玩点什么」和「有没有像 XX 那样的」这两类需求，用商店的关键词搜索基本搜不出来。这个技能把两条路走通：

| 你说 | 它做什么 |
|---|---|
| 「想找一两小时一局、能一直刷、别太硬核的动作游戏」 | 拆成 Steam 标签（Action Roguelike + Roguelite，排除 Souls-like）去筛 |
| 「有没有像英灵神殿、雾锁王国那种生存建造的」 | 走 Steam 官方「更多类似」列表，再按标签重合度重排 |
| 「星露谷现在多少钱、好评多少」 | 直接给商店详情 |

## 安装

把仓库放进你的 skills 目录，目录名与 `SKILL.md` 里的 `name` 保持一致（`steam-game-finder`）：

```bash
git clone https://github.com/averwei/steam-game-finder-skill.git ~/.claude/skills/steam-game-finder
```

Codex、Cursor 或其他 Agent Skills 运行时同理，放进各自的 skills 目录即可；也可以只把 `SKILL.md` 的 frontmatter 描述交给 agent 当工具说明。

## 用法（纯命令行也能用）

```bash
python scripts/steam_find.py --help

# 按标签筛（多个标签 = AND，同时命中）
python scripts/steam_find.py search --tags "Open World Survival Craft" "Base Building" \
  --min-review 80 --min-reviews 2000 --limit 10

# 按游戏找相似
python scripts/steam_find.py like --app "Valheim" --limit 8 --min-review 80

# 单款详情
python scripts/steam_find.py info --app "Stardew Valley"

# 标签名查 ID（中文描述对照见 references/tag-playbook.md）
python scripts/steam_find.py tags roguelite "farming sim"
```

输出示例（真实抓取）：

```
AppID    游戏                    价格         好评  评测数   发售        标签
1623730  Palworld / 幻兽帕鲁     -30% ¥75.60  92%   107,114  2026-07-09  开放世界, 生存, 生物收集, 多人
361420   ASTRONEER               -90% ¥10.80  90%   14,804   2019-02-05  多人, 开放世界生存制作, 太空, 生存
```

## 数据从哪来（全部免 Key）

| 用途 | 接口 |
|---|---|
| 标签词典（429 个，中英对照） | `store.steampowered.com/tagdata/populartags/{english,schinese}` |
| 按标签筛游戏 | `store.steampowered.com/search/results/?tags=...&infinite=1`（JSON 包裹的 HTML） |
| 相似游戏 | `store.steampowered.com/recommended/morelike/app/{appid}` |
| 详情与价格 | `store.steampowered.com/api/appdetails?appids={id}&cc=cn` |
| 好评率 | 商店页面 `user_reviews_summary_row`（`appreviews` 接口在国内会被重定向到首页） |
| 名字 → AppID | `store.steampowered.com/api/storesearch` |

## 已知限制

- **不是全库语义检索**：只有「标签 AND」和「官方更多类似」两个来源，两个来源之外的游戏不会出现。
- 标签是硬 AND，3 个以上经常直接 0 结果。
- `like` 只看官方相似页的前 N 个候选（`--pool`，默认 24）。
- 好评率与评测数按商店页面可见语言统计，和商店总量不一致属正常。
- 同名 DLC / 续作会干扰锚定（`Remnant II` 会命中 DLC），用 AppID 指定。
- 国内直连 `store.steampowered.com` 常被阻断，脚本会自动读环境变量或 Windows 系统代理，也可用 `--proxy` 指定。

## 目录

```
SKILL.md                    技能说明与检索流程（给 agent 读的）
references/tag-playbook.md  中文描述 → Steam 标签映射表
scripts/steam_find.py       免 Key 检索脚本（纯标准库）
```

## License

MIT
