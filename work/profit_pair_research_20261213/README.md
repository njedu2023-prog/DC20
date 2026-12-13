# DC20 盈1、盈2离线研究

本目录只用于回放与前瞻对照。没有网络调用、下单、在线数据写入或晋级榜更改。请在独立目录内运行，所有相对路径以当前目录为准。公开仓库只放研究代码。研究包另附本次本地快照、模型权重、校验输入和结果。

## 复现

使用 Python 3.12 和 requirements.txt 对应版本，备份原始包后，在研究包目录内执行以下命令。

```sh
python validate.py
python evaluate.py
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 python train.py fit
python validate.py
```

第一行只加载已冻结权重和 D 日特征，核对 2026 年初至本次数据截止日的评分。第二行使用已保存的分折预测重建统计。第三行会重训候选并重新生成预测、阈值和结果。最后一行逐条核验模型导出、单日重放、名单截断和输入缺失处理。默认不重新下载行情。原版排序及每笔模拟成交结果是实验的固定输入。输出为情景测算，不能用作成交凭证。

## 输入约定

- panel.csv.gz 按 signal_date 与 ts_code 排序且键唯一。每行是一个信号日符合盈利评分资格的候选，日期为 YYYYMMDD，old 为当日原模型名次，fixed 为其分数。FEATS 及 D 日开高低收和成交量是模型基础输入。idx 是交易日序号。成交标志 proxy_fill、扣费后收益率 slot_net_return、金额 pnl、标签可用日 label_available_date 和模拟退出日 actual_exit_date 仅供训练和计量。已确认未成交的机会收益为零，缺失或未结算保持空值，eligible_day 只在整组都有终态时为真。
- archives/limits.csv 按 D 与代码给出封板时刻、开板次数、换手率、封单额与成交额之比等。PATHS 列只取当日已知数据。首封和末封为从 09:30 起的自然分钟。变化量相对本轮首板。
- archives/roster.csv 以 signal_date、ts_code、old 记录独立核对的完整合格名单。新信号应从已冻结的完整名册提取，严禁从截短的模型输入反推名单。
- archives/capacity.csv 用 capacity_price_match 对早期日开盘代理做成交额压力检验。archives/unverified_amounts.csv 记录金额算术冲突样本及 reported_auction_amount，仅供敏感性分析。
- results/scores_2026.csv 保存研究回放的名次和过滤决定。validate.py 仅读取 D 输入预测，另行读此表验证。

## 逐日检验

```sh
python predict.py cohorts.csv limits.csv roster.csv decisions.csv
```

cohorts.csv 需提供完整合格组及 predict.REQUIRED 列。不能只送盈1、盈2，组内相对特征会改变。名册不一致时拒绝输出。若整日特征缺失，离线推断保持原名次并返回 INCOMPLETE_KEEP_ORIGINAL。历史回放保留缺失交给树模型处理，另在 paired.csv 的 complete_features 列报告缺失日回退的增量。交易决定只在信息齐备时生成，不读买入日行情。

## 模型与检验

2021 年第一季度以晋级顺序预热。自第二季度起每季向前扩展，整组标签必须早于预测期。2021 年不启用过滤。2026 年权重和阈值全年固定。每年按此前季度滚动 Ridge 选出的两个名次各自的历史预测分布，取低端 20% 分位作为过滤门槛。低于门槛的名次留空，不递补。

- gross 是收益过滤分，等于扣费收益 CatBoost 回归的 50%，加上 ExtraTrees 回归的 25% 和模拟成交概率乘以成交后收益预测的 25%。这里的字段名仅作程序标识。各项拟合目标均以扣费后回报为基础。对极值的截断只用于部分模型训练。回放按未截断的实际模拟结果计量。
- downside 单独预测扣费收益与零的较小值，衡量预期损失，越负越差。
- 研究比较了原排序、滚动重训、直接重排及多种跳过规则。原版五年回看使用后期冻结参数，有训练期重叠。按季重训的五年结果另列。2026 标签未参与参数拟合，但研究已比较过 2026 年表现，不能当成独立盲测。
- results/metrics.csv 按时段、名次、策略输出净盈亏、胜率与已实现最大回撤等。slot 为 0 表示两名合计。results/paired.csv 按信号日配对，计算连续五日和十日循环分组重采样区间。results/sensitivity.csv 显示不同门槛相对原版的增量。results/逐笔对照.csv 给出原版及两套过滤方案逐笔差异。
