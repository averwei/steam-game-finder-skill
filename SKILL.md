---
name: steam-game-finder
description: 用自然语言描述想玩的游戏，或拿一款游戏当锚点找相似游戏，基于 Steam 商店真实数据(标签/价格/好评率/评测数/发售日)返回候选清单。当用户说"想玩个 XX 那样的游戏""有没有像 XX 的游戏""推荐几款 XX 类游戏""最近有什么便宜又好玩的""这几个哪个值得买""这游戏多少钱/好评怎么样"，或给出玩法、题材、时长、预算、联机等偏好时使用。
---

# Steam 选游戏

两条检索路径，都跑 `scripts/steam_find.py`（纯标准库，Windows 用 `python`，无需 Key）。

## 路径 A：描述 → 找游戏

1. 拆描述：玩法循环 → 题材/美术 → 结构与节奏 → 社交 → 情绪，五个维度里挑 **2–4 个最有区分度的**。官方标签名从 `references/tag-playbook.md` 查（也可以用 tagid）。
2. 查：
   ```bash
   python scripts/steam_find.py search --tags "Action Roguelike" "Roguelite" --min-review 88 --min-reviews 2000 --limit 8
   ```
3. 结果不好就调参，别硬答：
   - 少于 3 条 → 去掉一个次要标签，或降 `--min-review` / `--min-reviews`。
   - 太杂、偏题 → 补一个题材或结构标签；不想要某类就 `--exclude Souls-like`。
   - 用户提了预算/新旧/联机/中文 → 加 `--max-price` / `--min-year` / `--tags 在线合作` / `--lang schinese`。
4. **"为什么像"必须自己写**：依据返回的 `tags`、`genres`、`short_description`，一句话点到玩法或题材的共同点，不要复述标签列表。

## 路径 B：按游戏找游戏

```bash
python scripts/steam_find.py like --app "Hades" --limit 8 --min-review 85
```
- 数据来源是 Steam 官方"更多类似"列表，再用标签重合度重排；`--pool 24` 控制候选池，`--no-tags` 可跳过逐个抓页面（更快但失去重合度排序）。
- 锚点名字容易命中续作（`Hades` → `Hades II`），脚本已做完全匹配优先；仍不对就直接给 AppID：`--app 1145360`。
- 输出会带上锚点标签和每款候选的重合标签，直接用这些解释相似点。

## 看单款游戏

```bash
python scripts/steam_find.py info --app "Stardew Valley"
```

## 给用户的输出格式

紧凑表格：游戏 | 价格 | 好评率 | 评测数 | 一句话匹配理由，末尾给 Steam 链接。默认 5–8 款，不要堆 20 款。`--json` 只用于自己解析，**不要贴原始 JSON 或命令行回显给用户**。

## 参数速查

| 参数 | 作用 |
|---|---|
| `--tags a b` | 多个标签 AND（同时命中）|
| `--exclude Horror` | 排除含该标签的游戏 |
| `--min-review 85` | 好评率下限 % |
| `--min-reviews 500` | 评测数下限，防冷门刷分 |
| `--max-price 50` | 价格上限（人民币；`0` = 只要免费）|
| `--min-year 2024` | 最早发售年份 |
| `--lang schinese` | 只要支持简体中文 |
| `--sort reviews / rating / release / price_asc` | 排序方式 |
| `--specials` | 只看正在打折的 |
| `--limit` / `--pages` | 返回条数 / 翻页数（每页 100 条）|
| `--json` | 输出结构化数据 |

## 坑

- 标签只认 Steam 官方英文名（中文表只用于展示）；解析失败会列出候选，照抄即可。
- AND 语义很硬：3 个以上标签常直接 0 结果，先 2 个跑通再加。
- 价格按 `--cc cn` 出人民币，换区改 `--cc us` 等。
- `appdetails` 已不支持逗号批量（会 400），脚本改为逐个查；`like` 一次约 10–20 秒属正常。
- 商店 `appreviews` 接口在国内常被重定向到首页，好评率改从商店页面"全部评测"行读取，脚本已处理。
- 过滤非游戏：`search` 用 `category1=998` 限定游戏；`like` 按 `type=game` 过滤，DLC/原声/软件不会混进来。
- `Early Access` 新作好评率天然偏低，别只按好评率一刀切；想看口碑稳的老游戏加 `--min-reviews 5000`。
