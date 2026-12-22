# DC20 全池研究

[全池入口](https://njedu2023-prog.github.io/DC20/full-pool/)与[正式入口](https://njedu2023-prog.github.io/DC20/)在同一个 Pages 站点。正式站只带上全池静态入口，无需下载或执行全池数据和模型。全池独立从 a-share-top3-data 的固定提交读取行情，保留完整二板、三板池，采用独立晋级快照、扩展 Ridge、全池 RC25 与 R5。风险只作观察，历史复算和事前冻结分开，席位独立核算。模拟账本不等于券商成交。

## 运行与恢复

工作日北京时间 21:10 计划触发 full_pool_daily.yml。GitHub 可能延迟。工作日 21:37、22:37 和次日 00:37、03:37、07:37（周五后含周六）再次核验。全池退出工作流在 main 上定时或手动成功后也会唤醒核验，晚间 21:20 前不据此发榜。只使用完成事件，不读取退出产物。所有出榜入口共用全池独立并发组。定时、手动与完成事件都会读取已核验交易日历和独立分支，检查最近应出的 D、T、T+1、历史连续性、逐股冻结、结算日期和证据缺口。已完成则跳过模型计算和发布，未完成则从冻结数据补跑。休市日不造榜。迟到的定时任务如遇下一交易日 15:00 至 21:10 前，暂停计算，避免提前冻结新榜。日历不足时仅结算并警示。需要人工修复时在 GitHub Actions 选择 main，先确认没有同日有效任务。已经交付且无缺口则跳过。缺少本次新榜且已到 T 日 09:15 时停止补冻，已冻结的证据可继续补查。代码推送只核对已保存快照，不占用出榜队列、不上传或发布。首次部署以 2026-12-16 的 62 日、756 条为基准。流水线校验封存参数与三日预测、行情提交、D/T/T+1、逐股结果、旧冻结记录和已结算金额。模型作业只读，发布作业不接触行情令牌，也不加载模型。无 Pages 部署权限，不回写 main。写入前后都校验 Git 对象和父版本。禁止强推。

T 日全天停牌仅按 entry_suspensions.py 中已核准的公告核对。证券、日期和基础资料须一致，完整的日线、每日指标和竞价表均无该股记录，且当日涨跌停价表可核时才计停牌未买入。公告链接和文件摘要写入当日结算证据，价格、收益保持空值。普通缺数与持仓期间停牌不适用。

自动输出分支 full-pool-data 只有 latest.json、state.json.gz 和 audit.json。前台依次尝试只读原始文件、GitHub Contents API、浏览器已验证快照与内嵌历史。失败会标明数据日期。上次成功的分支头为恢复点。勿将正式名单或账本复制进全池。缺少分钟证据时新名单可用，待核验不记零，修复数据后重新运行完整工作流。初次失败且未建数据分支时重跑上线工作流。遇到跨日补跑按记录时点标注回放。保留旧版入口作为 rescue.html，升级时分别更新相应校验文件。

日历目前覆盖至 2026-12-31。到期前需要审核下一完整年度的 SSE 日历。通过 FULL_POOL_CALENDAR_SHA256 和 FULL_POOL_CALENDAR_PATH 指定行情仓内的核准 CSV，逐日校验连续性与上一交易日。未补齐时，12 月 30、31 日只结算，跨年拒绝使用过期日历。

## 复核

本目录内按以下步骤在空目录解包并检查，使用 Python 3.12 和 Node.js。运行包为单个 gzip 压缩 tar 的有序分片，包含可审阅的 Python、前端、模型参数、冻结输入与 manifest.json。校验前不要加载模型。构建出入口使用 bundle.py 和解包后生成的 public/index.html。只读取数据包，页面不执行远端脚本。

```sh
cat runtime/part-?? > runtime.tgz
sha256sum -c runtime.sha256
mkdir work
tar -xzf runtime.tgz -C work
python -m pip install --only-binary=:all: -r requirements.txt
python -B work/run.py --test-replay
python -B work/run.py --render
mkdir delivery
python -B channel.py stage work delivery
```

两侧共享 GitHub 仓库、服务配额、Pages 站点和上游行情。隔离覆盖业务运行、模型、账本、失败重试和日常数据提交，平台或共同数据源中断仍可能影响两侧。
