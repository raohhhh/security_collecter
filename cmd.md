+ Thought: 1.1s
程序已开发完成并通过完整端到端验证。下面是项目总结。
项目完成总结
项目结构
new/
├── config.py              # 配置：API Key、站点列表、采集设置
├── tag_matcher.py         # 标签库定义与匹配逻辑
├── ai_analyzer.py         # GLM-5.2 大模型分析（标签匹配+详细分析）
├── storage.py             # JSON 本地存储（去重/增量更新）
├── generator.py           # Jinja2 静态网页生成
├── run_collect.py         # 模式一：一次性收集
├── run_monitor.py         # 模式二：APScheduler 持久化监控
├── requirements.txt       # 依赖清单
├── collectors/            # 4 个站点采集器
│   ├── base.py            # 基类（HTTP/正文提取/日期解析）
│   ├── enea.py            # WordPress REST API
│   ├── p1sec.py           # Webflow HTML 抓取
│   ├── citizenlab.py      # RSS feed
│   └── crowdstrike.py     # HTML 分类页抓取
├── templates/             # matery 风格模板
│   ├── base.html / index.html / article.html
├── data/articles.json     # 采集数据
└── output/                # 生成的静态网站（560 个 HTML）
实测结果（已跑通）
站点
enea
p1sec
citizenlab
crowdstrike
合计
日期范围 2025-01-07 ~ 2026-08-23，网页已生成到 output/index.html。
使用方法
1. 配置 API Key（在 config.py 或环境变量）：
set DASHSCOPE_API_KEY=sk-你的真实Key
2. 模式一 — 一次性收集：
python run_collect.py              # 全部站点 + AI分析
python run_collect.py enea p1sec    # 指定站点
python run_collect.py --no-ai       # 仅采集不分析
python run_collect.py --skip-fetch  # 仅重新生成网页
3. 模式二 — 每日监控：
python run_monitor.py               # 每天 09:00 自动采集
python run_monitor.py --run-now     # 启动即跑一次
python run_monitor.py --interval 6  # 每 6 小时
4. 查看结果：浏览器打开 output/index.html，支持按来源/标签筛选、搜索、仅看匹配。
AI 分析流程
每篇文章送入 GLM-5.2，先判断是否匹配标签库（信令安全/通信安全/核心网/后量子/AI安全/AI Agent安全），匹配则输出攻击事件背景、时间线、攻击原理、攻击详情、攻击特征，不匹配则输出文章实际类型。结果以 JSON 解析回填。
扩展方式
- 加站点：在 config.py 的 SITES 列表添加配置，在 collectors/ 新建继承 BaseCollector 的采集器
- 加标签：在 tag_matcher.py 的 TAG_LIBRARY 字典添加
▣  Build · GLM-5.2 · 41m 14s