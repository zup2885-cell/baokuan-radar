# MediaCrawler 适配

官方：https://github.com/NanmiCoder/MediaCrawler

源码：`~/Library/Application Support/AzuVideoBreakdown/sources/MediaCrawler`。这是框架，不是官方免费 Skill；不复制 Pro 付费功能。

根许可证 **NON-COMMERCIAL LEARNING LICENSE 1.1** 限制商业使用，原文在 `MediaCrawler-LICENSE.txt`。默认不在阿祖内容业务启动采集器，保留已有获授权数据源；未取得书面许可不把其代码打包进商业 App。

非商业学习请求才启用：核对 README、`cmd_arg/arg.py`、`config/base_config.py`，独立环境、`dy/detail`、指定单条作品、有限评论、并发 1。登录与验证由本人完成，不导出系统浏览器 Cookie，不绕过访问限制。下载源码不代表依赖、登录、采集已验证。

组合脚本已接通实际执行：`bundle --crawl --crawler-purpose noncommercial-learning --video-id <作品ID> --out <材料目录>`。此用途参数只能在任务本身或用户回答已确定为非商业学习时使用。不能用参数绕过真实用途判断。

桥接器在独立运行环境调用标准 CLI，不修改上游代码。设为 `dy/detail`、一次 1–5 条明确作品、并发 1、每条最多 10 条一级评论、不开回复、下载媒体。关闭 CDP 和登录态保存，使用临时独立浏览器，扫码或验证需本人完成。不会复用系统浏览器 Cookie。

MediaCrawler 依赖在其源码目录的 `.venv`，与 ShareXtract / Whisper 环境分开。`doctor` 会检查依赖和 Chromium；不自动安装依赖。安装或修复是单独的环境准备工作，不能当成采集成功。

`bundle --crawler-export <JSON>` 仍可归档指定导出。保留作品和评论 ID、原话、点赞、回复数、来源时间。播放量和完播率以真实数据源实际返回为准，不能承诺本程序提供。进程正常退出但没有对应作品数据时标失败，部分作品有结果时标 partial；只把实际下载的音视频交给 Whisper。

## 已授权账号读取适配（2026-11-22）

`scripts/creator_bridge.py <request.json>` 供本地工作台按用户明确提交的账号读取资料：仅一个抖音账号、每次一页、最多保存 5 条作品；不调用上游无界的 get_all_user_aweme_posts，不抓评论或下载媒体。分页游标保留页内偏移，不跳过未保存的作品。请求必须包含已确认的 `noncommercial-learning` 用途。仍使用临时独立浏览器和人工验证，不保存登录态，不导出 Cookie。它不是关键词搜索，也不能取得未公开的完播/留存指标。不要由定时巡检自动弹出登录窗口。
