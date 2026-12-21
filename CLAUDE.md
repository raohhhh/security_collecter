我现在要开发一个知识收集程序，针对各个技术博客网站进行文章的分析收集。
有两个模式，第一个是收集
模式一：收集各网站2025至今的所有博客文章，需要对文章进行标签匹配，再进行AI阅读分析。
1.针对各个网站的文章和发表排版进行分析，获取博客文章列表，根据时间排序，筛选2025年之后的
2.针对每篇博客文章抽取其所有标题，标签，正文内容，通过调用大模型API对该文章进行AI分析，先判断是否匹配标签库中的文章类型，如果不匹配则输出该文章类型，如果匹配则进行文章详细AI阅读分析，输出其概述，包括攻击事件背景，时间线，攻击原理，攻击详情，攻击特征，都是中文格式等。
3.将分析完之后的输出记录在本地，包括该文章发布时间，匹配标签，发布时间，AI分析内容，可通过可视化的网页展示。可以使用自定义网站，或者已有的博客网站模板，例如：https://github.com/blinkfox/hexo-theme-matery


模式二：运行一个持久化程序，每天对这些网站进行监控，如果有更新文章则对其进行模式一的操作。

标签库：需要匹配的文章类型，后续还会有添加
1.信令安全：信令攻击
2.通信安全：5G安全，4G安全，3G安全，2G安全
3.核心网：核心网网元
4.后量子
5.AI安全：AI攻击，提示词注入
6.AI Agent安全

需要收集的博客列表如下，后续还会有添加
1.enea网站，网址：https://www.enea.com/insights/
2.p1security网站，网址：https://www.p1sec.com/blog
3.citizenlab网站，网址：https://citizenlab.ca/reports/ ;RSS:https://citizenlab.ca/feed
4.crowdstrike网址，网址： https://www.crowdstrike.com/en-us/blog/

```
大模型API： 阿里百炼GLM5.2模型API调用的bash命令实例：
curl -kX POST "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions" -H "Content-Type: application/json" -H "Authorization: Bearer sk-xxxx" -d '{
    "model": "GLM-5.2",
    "messages": [
        {
            "role": "system",
            "content": "you are a good AI tool"
        },
        {
            "role": "user",
            "content": "hello"
        }
    ],
    "temperature": 1.0,
    "stream": false
}'
```

```

```



0824

不需要收集每一篇的博客，是需要调用大模型api进行AI分析后匹配到标签库才需要保存到本地，否则只需要在日志中打印输出该文章连接和AI分析的其属于的类型。
我已经将API Key配置到config.py，重新调用大模型API进行模式一的操作，进行文章详细AI阅读分析，输出其概述，包括攻击事件背景，时间线，攻击原理，攻击详情，攻击特征，都是中文格式等。
保存到本地的out目录下的article_xx.html格式，建议修改为有唯一性的命名格式，比如根据其属于的网站+原文链接+时间凑成一个合理的id作为命名格式，这样同一篇博客被多次收集分析也不会出现两篇分析结果，而是用最新的覆盖之前的。


0824-2
index.html修改一下样式，以文章的发布时间每一周有一条分隔线。为了避免总量文件太多一页展示太多网页也会卡，需要进行分页，可以数量，或者每一周，每一月进行分页选择。

0824-3
当前收集到的博客标题还是原文的英文标题，标题也需要转换成中文格式的。原文的英文标题可以放到html详情里的文章正文部分。我看到了你已经更新了output目录下的html内容，但是没有更新templates目录下的article.html，这样后续运行收集最新的博客文章时格式就不是更新的格式

0824-4
已收集的博客的时间存在问题，比如output/p1sec__open5gs-vulnerabilities-uncovered-by-p1-security__2026-08-20.html 中找到原文，发布时间是Apr 22, 2026，但是程序却识别为2026-08-20的时间了

0824-5

刚刚执行python run_collect.py citizenlab，执行一半我发现不对就停了，加入了一些数据到articles.json
对config.py的SINCE_YEAR进行修改，改为2025.12.30日期，需要爬取这个日期之后的
然后对collectors/citizenlab.py文件进行修改，之前爬取的日期都没有限制为2025年之后，爬到这个网站全量的博客了，包括2021年的都有，而且收集到的博客对应的日期都是错误的。

  {
    "url": "https://citizenlab.ca/research/uncovering-global-telecom-exploitation-by-covert-surveillance-actors/",
    "title": "",
    "title_cn": "移动通信中持续存在的信任危机：针对3G和4G信令网络的监控活动分析",
    "site": "citizenlab",
    "author": "",
    "published_date": "2026-07-03"} 比如这篇文章的日期应该是April 23, 2026。
对网页https://citizenlab.ca/reports/ 进行爬取，这个页面显示有213 Results，再排查到2025.12.30日期，只剩大概8篇。 你重新搞一下


，对应的日志报告在一个文件哪几行。
我需要排查一下为什么citizenlab网站其中的这篇文章 https://citizenlab.ca/research/uncovering-global-telecom-exploitation-by-covert-surveillance-actors/ 没有匹配到标签库被抓取


0826
我检查了代码，发现多篇博客进行时间过滤的时候直接与config.SINCE_DATE进行了字符串的比较，但是会导致"2023-9-30" > "2023-12-30" ,需要改成转为为时间戳之后的大小判断会比较准

1218

新增网站

```
5.positive technologie网站，两个网址：https://global.ptsecurity.com/en/research/pt-esc-threat-intelligence/ 和 https://global.ptsecurity.com/en/research/analytics/
6.checkpoint网站，网址：http://blog.checkpoint.com/security
7.cellusys网站，网址：https://cellusys.com/telecoms-conversation
```



1219

```
我需要增加一些网站:
8.先知社区，网址：https://xz.aliyun.com/
9.安全客，网址：https://www.anquanke.com/

```



```
开发一个专门针对https://arxiv.org/的采集器，收集的逻辑和之前也不一定相同，因为arxiv有自己的标签或者摘要等信息，收集到具体论文后展示的信息维度也和之前的安全事件不同。
只需要匹配信令安全和通信安全的论文
TAG_LIBRARY = {
    "信令安全": ["信令攻击"],
    "通信安全": ["5G安全", "4G安全", "3G安全", "2G安全", "核心网安全"],
}
可基于https://arxiv.org/abs/2607.10315 这篇信令攻击相关的论文，测试收集器是否能匹配收集到这篇论文。

生成的文章也可以单独用一个新的arxiv_output来展示。收集的起始时间是2026-01-01。
```

