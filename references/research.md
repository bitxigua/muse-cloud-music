# 同类项目如何处理点歌与云盘上传

从可查的公开文档看，有几个项目能处理这条流程的不同环节。此次没有找到明确覆盖“放屁网点歌、版本筛选、交给 Muse 上传到网易云音乐云盘”全流程的现成 Skill。以下比较来自项目文档，没有使用真实账号运行第三方项目。

| 项目 | 文档中已有的做法 | 本 Skill 采用的做法 |
| --- | --- | --- |
| [ClawHub · netease-cloud-music](https://clawhub.ai/mike47512/skills/netease-cloud-music) | 读取歌曲、歌手和歌单的公开信息，遇到人机验证时暂停 | 将公开检索独立成 `search`，把站点访问异常与无结果分开 |
| [netease-music-openclaw-skill](https://github.com/championeer/netease-music-openclaw-skill/blob/main/README.md) | 用 Skill 组织对话，Python 命令访问本机服务，管理搜索、歌单、喜欢等操作 | 由 Muse 理解点歌，脚本输出结构化状态。上传复用现有能力 |
| [cloud-music-porter 的本地文件导入](https://github.com/publieople/cloud-music-porter#6-可选导入本地已有的音频) | 递归扫描已有文件，支持先预览、按名称匹配、检查云盘再上传 | `plan` 与 `send` 分离，候选不唯一时要求先选版 |
| [NeteaseMusicCloudManager](https://github.com/zdxiaoda/NeteaseMusicCloudManager#5-核心命令) | 支持单文件上传、本地曲库比对，文档提示云盘列表可能延迟更新 | 同一任务只发一次，暂未核实记作 `pending`，后续只复查 |

## 实际接入中的两个问题

1. [放屁网的《晴天》搜索页](https://www.fangpiw.com/s/%E6%99%B4%E5%A4%A9) 同时列出相同歌手的多条结果、其他演唱者、串烧和伴奏。只靠搜索排名无法确定录音版本。本站查询不提供音频，个人文件用明确歌手、文件名和版本标记筛选。网站访问受限时可继续查询自己的文件。
2. 上传工具能读取的路径由部署方式决定。Muse 在容器里时，宿主机路径可能不可见。优先让 Muse 和原有工具通过相同私有挂载目录交接文件。如果用本机兼容服务，需先确认 [社区协议中记录的云盘接口](https://github.com/2061360308/NeteaseCloudMusic_PythonSDK/blob/main/ncm_funs.json) 和实际返回字段。接口变更、缺少 MD5、会话过期时不能保证能直接上传。
