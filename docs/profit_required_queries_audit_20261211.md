# 盈1、盈2必要查询范围核验（2026-12-11）

## 结论

本次为依赖核验，不代表生产修复或今日盈利榜已生成。
原始 P0 提交：54f2166c5134f8fb07678b3d85023be96361c214。
其完整 Git 树包含 20466 项：18797 个文件、1669 个目录，truncated=false。
提取原始 validate_tree 函数并用真实树响应执行，复现 COMPLETE_GIT_TREE_REQUIRED。
这是已证实的阻断条件；本次没有完整重放失败 Action 的全部先行步骤，不据此排除其他错误。

## 已核验的输入导入范围

依据 candidate_d_source_adapter._p0_paths、_registration 与原 P0 receipt，去重后为31个文件：4个P0产物、21个交易日daily行情、1份日历、1份固定历史账本、1份同步元数据、3份停牌及注册证据。本日无额外停牌边界行情；其他日期须按回执动态追加，不能写死31。
这不是整个盈榜流水线的总依赖数量。模型evaluation.json、固定runner/importer及其哈希绑定依赖另外核验。

## 其他必须保留的核验

- GitHub真实run、首个attempt、jobs、artifact大小与摘要、原Pages revision及时间身份。
- 当前D四件冻结的存在或不存在证明：day、p0_sources、local_freeze、workflow；部分存在必须拒绝覆盖。
- 已存在冻结时，原observer context/manifest、ACK及归档证据。
- publisher的当日day/index/summary与公开revision；账户累计与结算有独立历史依赖，不可套用31文件清单。

## 为什么不能直接截短清单

现有validate_tree会重算每层Git目录对象哈希，最终校验根tree SHA；它承担完整树证明，不只是文件查找。截取31项会丢失兄弟节点，无法维持同一种证明。
建议替换为按必要路径逐层读取非递归Git树：每个读取的目录完整重算对象SHA，从提交根沿路径验证到目标blob；保留兄弟条目的哈希但不展开无关子树。同时证明四件冻结不存在，保留动态注册与停牌边界依赖。必须覆盖导入、触发、observer/publisher与结算各调用者，不能只改一处。
当前MAX_ENTRIES还用于Pages tar条目限制；只改Git树查询并不保证后续归档解包不会再次触顶。
实现前应测试：超过两万项的无关子树、必要文件缺失、伪造父树/blob SHA、目录截断、部分冻结、合法停牌边界及归档资源限制。

未删除历史文件、未修改上限、未跳过守卫。尚未实施生产修复。

## 当日31文件清单（绑定原提交的Git blob SHA）

- `data/decision_three_engines/five_year_supervised_ledger.csv.gz` — `6ae7a5a5b84506893dcb3996c94773b66053003f`
- `data/market/confirmed_suspensions.json` — `28b5b76b258ace91e6e44aacaf297ec13971adf1`
- `data/market/raw/2026/20261113/daily.csv` — `fd51172bf5f7a4c1bf6194beefffb3c03880bc4d`
- `data/market/raw/2026/20261116/daily.csv` — `d38f984bfbfcb5771c6667848dc3e9809e541fea`
- `data/market/raw/2026/20261117/daily.csv` — `0b84d7330d0d43a934a976e5db10f1a0f5b78ce7`
- `data/market/raw/2026/20261118/daily.csv` — `34c78dc283878041692eb49715bde49569a3c25b`
- `data/market/raw/2026/20261119/daily.csv` — `d3432e9f54aa5a289d52407e98dae6b8a619561d`
- `data/market/raw/2026/20261120/daily.csv` — `97fd0aa74a60a9da2802da9d8e4d11894f1152d6`
- `data/market/raw/2026/20261123/daily.csv` — `9098ccccdb5d76a8732dc8257c374a422f5c22e8`
- `data/market/raw/2026/20261124/daily.csv` — `14a650334819d6e14cf6d149c59539f96eea88a8`
- `data/market/raw/2026/20261125/daily.csv` — `fd442d597dfb640621d9b29920c9dd5395db8547`
- `data/market/raw/2026/20261126/daily.csv` — `85435b149f6a1c5dd80cf88e8f5c274aafe18609`
- `data/market/raw/2026/20261127/daily.csv` — `7a964fa351c29ac0c5d3c00d804ace12c0f85bbf`
- `data/market/raw/2026/20261130/daily.csv` — `d2bf0e3f33709d82ba70f476744b56d2ec0824c3`
- `data/market/raw/2026/20261201/daily.csv` — `a3e922d1e82cf7b15281dd151ef25cc0c3ecb4fa`
- `data/market/raw/2026/20261202/daily.csv` — `b1fe902bbcea6aba8ea1ecd1d30c73d822303cf6`
- `data/market/raw/2026/20261203/daily.csv` — `c40b1ef51a4b6cea7b9c4ab2bb0fafc331c94a76`
- `data/market/raw/2026/20261204/daily.csv` — `7699fbc00e273d00683df48b7fcc966b90eefbff`
- `data/market/raw/2026/20261207/daily.csv` — `85f7c7ef21cf17ef851d2d29d58f47f5a94c8ce0`
- `data/market/raw/2026/20261208/daily.csv` — `58deb04feee21e0479c68d9d3c37cc1c9e4de20d`
- `data/market/raw/2026/20261209/daily.csv` — `5d860293aa4f4a60470c6830561e1915eee1bde6`
- `data/market/raw/2026/20261210/daily.csv` — `1b2ef06feb977c417cc9d6a122969feb8fb9b61b`
- `data/market/raw/2026/20261211/_sync_meta.json` — `b1720d5456bc0456dedd593229ea86ee0518f09e`
- `data/market/raw/2026/20261211/daily.csv` — `1c8350571f0034b670b8905ed7b6db0f2bfb72e2`
- `data/market/suspension_evidence/index.json` — `d92be4c37b2d843a8e140dfbdd2c5af172f23581`
- `data/market/suspension_evidence/versions/b60caf40673d2fb0f9272437a1781f9d0737112432318bf14d14dd2b4c43a5be.json` — `43a7c15b585741acbd2b95ec8ffa3cfba16ef580`
- `data/market/trade_cal_sse.csv` — `b8cf0e3fc81a67a91f27c2a9098e676ac1449d21`
- `outputs/decision/primary_d_receipt_20261211.json` — `e41b7ed30ac74b4cda46cc4642feac607088d807`
- `outputs/decision/primary_d_runtime_features_20261211.csv` — `76e65548614ca7f0cb7cb9f0339a19ec1b9ef259`
- `outputs/decision/three_rank_top10_20261211.csv` — `36ed53f10544d510d8e947a392b63f416ec81b0d`
- `outputs/decision/three_rank_top10_20261211.json` — `4e189119fb0e37034761142193bc10788f4a19ec`
