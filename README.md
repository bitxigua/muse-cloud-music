# Muse 下载测试分支

这个分支用于测试服务器能否从互联网下载文件并按路径交接，**不下载放屁网音频**。不需要配置上传工具。

```sh
git clone --depth 1 --branch download-test https://github.com/bitxigua/muse-cloud-music.git muse-download-test
cd muse-download-test
python3 scripts/muse.py test-download
python3 scripts/muse.py test-download --version live
```

命令从 GitHub 固定提交读取测试目录，按歌名和版本选出一份自制的静音 WAV。只有 HTTPS 获取成功、长度和 SHA-256 一致、第二个进程能按路径打开并读出正确时长时，命令才返回 `probe_passed`。原版 64,044 字节，模拟现场版 32,044 字节。默认自动清除，指定 `--keep` 才保留副本并输出路径。

要独立检查网站可用性，可运行 `python3 scripts/muse.py search --title '晴天' --artist '周杰伦'`。这个命令只查公开曲目。两个来源的结果不能相互替代。

下方原有安装命令指向主版本 v1.0.0，不包含测试命令。

---

# Muse 点歌助手

把“帮我把阿海的《白帆》原版传到网易云音乐云盘”变成一次可核验的文件入库。适合在云服务器运行的 Muse、OpenClaw 和其他支持 `SKILL.md` 与 Python 命令的助手。

**曲目和文件分开处理。** 放屁网只用于查歌名、歌手和候选版本。音频来自你自己的服务器目录、已连接的个人云盘或发给 Muse 的附件。只有网页搜索结果时，助手会告诉你缺少文件，不会从该网站下载歌曲。

## 把这段话发给 Muse

> 请阅读 https://github.com/bitxigua/muse-cloud-music 的 SKILL.md 和 scripts，检查后把 v1.0.0 安装到你当前的技能目录。先运行 doctor 和离线测试，确认你能访问我的个人曲库，以及你现有的网易云音乐云盘工具能否查重、接收文件、核验结果。先不要上传，告诉我还有哪一项没接通。不要把任何凭据发到聊天里。

### 手动安装

支持从 Git 安装的 OpenClaw 版本可在目标工作区运行下列命令，详见 [OpenClaw 官方技能说明](https://docs.openclaw.ai/tools/skills)。

```sh
openclaw skills install git:bitxigua/muse-cloud-music@v1.0.0
openclaw skills list
```

也可在工作区根目录直接克隆。两种安装方式选一种即可。其他框架将仓库放入实际技能目录，再读取 [SKILL.md](SKILL.md)。

```sh
git clone --branch v1.0.0 --depth 1 https://github.com/bitxigua/muse-cloud-music.git skills/muse-cloud-music
cd skills/muse-cloud-music
python3 scripts/muse.py doctor
python3 -B -m unittest discover -s tests -v
```

## 接上自己的文件

Python 3.9+，适用于 Linux 和 macOS。默认模式无需安装 Python 依赖。把 `MUSE_LIBRARY` 设为 Muse 可见的音乐目录，或者配置 `MUSE_RCLONE` 读取已有的个人云盘连接。没有曲库也可以先搜索，之后再给 Muse 发自己的音频附件。

```sh
export MUSE_LIBRARY=/srv/muse/music
python3 scripts/muse.py plan --artist '阿海' --title '白帆'
```

| 你说的话 | Muse 会做什么 |
| --- | --- |
| “在放屁网查一下《白帆》有哪些版本” | 只读公开曲目信息。遇到访问限制时报告原因 |
| “看看我有没有阿海唱的《白帆》” | 预览个人曲库中的匹配文件，不上传 |
| “把阿海的《白帆》现场版传到网易云音乐云盘” | 匹配现场版，查重，提交一次，核实云盘中的记录 |
| “上次那首传好了吗” | 查询待核验任务，避免因列表更新延迟而重复上传 |

默认 `native` 模式把文件交给 **Muse 已有的上传工具**，脚本返回 `handoff` 只表示备好文件。已有兼容服务时可选 `ncm` 自动查重、提交和复查。需要宿主提供已登录的工具或本机接口。详见 [服务器配置与接口要求](references/server.md)。

## 验证与设计依据

测试使用本地静音样本、模拟网页和回环 HTTP 服务，不会登录你的账号。装有 rclone 时，会用临时目录模拟个人云盘并测试文件交接。放屁网可能对服务器请求返回 HTTP 403，不影响个人库匹配。真实账号上传需在 Muse 的运行环境中验证。

[同类项目调研](references/research.md) 记录了检索、版本选择、查重和上传方式的差异。
