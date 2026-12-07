# 三工具接入

App 执行入口 video_tools.py；队列 video_tool_jobs；MediaCrawler 调用在 mediacrawler_adapter.py。Skill 文档、来源与许可随本目录保存。Skill 真源仍在用户 GitHub 的 skills 文件夹。

MediaCrawler 按用户明确确认的个人非商业学习研究用途启用；仅指定作品，每条最多 10 条一级评论，不读回复。临时独立浏览器由本人扫码/验证，不复制系统浏览器 Cookie，不保存登录态，不自动破解验证码。定时任务不弹登录窗口；需要验证时点“采集这条视频”继续。商业用途需另行核对许可，本地使用本身不等于非商业。

ShareXtract 提供公开元数据，不提供完整评论和临时媒体流。Whisper 优先使用 faster-whisper small，必要时用已缓存的官方 Whisper base；不自动下载模型。有字幕则复用，没有媒体则明确等待，不把标题当逐字稿。

依赖复用本机 Application Support/AzuVideoBreakdown 与 TzFilmDouyin。电脑需要开机联网，现有 launchd 每 30 分钟也会继续队列。
