# DC20 全池版 · 轮动观察

[最新研究快照](https://github.com/njedu2023-prog/DC20/tree/rotation-data)　·　[运行记录](https://github.com/njedu2023-prog/DC20/actions/workflows/dc20_rotation.yml)　·　[研究口径](PROTOCOL.md)　·　[下载观察页](https://raw.githubusercontent.com/njedu2023-prog/DC20/main/rotation/watch.html)

将 watch.html 下载到本机并用浏览器打开。页面每 60 秒检查快照，数据由交易时段的半小时任务更新。默认显示行业，可切换个股、按行业联动和查看候选模型进度。GitHub 任务有排队延迟，超过下一个闭合点 5 分钟隐藏陈旧读数。盘中 7 次判断收盘强度，15:00 仅核验，16:00 复核样本及收盘价。休市不采集。

- 原榜数据取自 full-pool-data 的同一提交，市场取数固定至运行版本，所有衍生记录只在 rotation-data。盘中不执行下单，不将原始行情写入远端。研究分支的每次提交独立保留收据、最新摘要及压缩训练状态。缺档不以未来价格补算。
- 预测、结果与训练按交易日衔接，先验证已成熟标签，再更新候选并冻结下个交易日的观察。训练采用固定正则强度的逻辑校正，保留基准。阶段切换和预测分开。研究模型通过独立前向门槛后只在本观察中生效。
- 数据适配位于 adapter.py，特征与训练评估位于 engine.py，半小时接收与盘后核对位于 minute.py，调度与展示数据位于 run.py，独立发布位于 channel.py。只用 Python 标准库。在仓库根目录可运行 `python3 -B rotation/test_loop.py`，无需密钥。正式数据分支与研究分支不可互换。
