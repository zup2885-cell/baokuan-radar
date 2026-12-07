# Whisper 适配

官方：https://github.com/openai/whisper

独立环境：`~/Library/Application Support/AzuVideoBreakdown/venv/bin/python`。
固定 `openai-whisper==20250625`，源码在同级 `sources/whisper`，保留 MIT 许可。

脚本以 argv 调用 `python -m whisper`，默认中文、base、CPU、fp16=False，输出 JSON/SRT/VTT/TXT。模型缓存为同级 `models`。没有模型时用官方机制下载；运行 Skill 时不安装或升级软件。

小模型先跑通，车型名、人名、数字和无声段要复核。ASR 时间轴不是逐帧视觉证据。完整字幕已足够时不重复转写；没有媒体时标等待媒体。
