# namer-plus

汉化整理刮削一体化工具，基于 [ThePornDatabase/namer](https://github.com/ThePornDatabase/namer)（MIT）二次开发，保留上游出处与 license。监控文件夹、感知哈希识别、按 ThePornDB 元数据整理改名，产出对齐 mdcng。

## 功能

- **全汉化**：Web 界面、设置项、配置注释、关键日志中文；设置页可编辑保存，敏感项掩码。
- **mdcng 式产出**：文件夹/文件同名 `站点.YY.MM.DD`，同目录 `同名.nfo` 全字段（标题/中文剧情+英文 originalplot/演员/片商/系列/发行/标签/发行日期/时长/封面/官网/num）+ `poster.jpg`、`fanart.jpg`、`thumb.jpg`。
- **字幕跟随**：同名字幕随视频一起整理改名（可关）。
- **重复处置**：已整理已有同名则跳过并进失败列表，不覆盖不删除。
- **翻译**：OpenAI 兼容接口可配任意第三方（Base URL / API Key / 模型下拉自动读取 / 刷新列表 / 测试连接），翻译模式下拉（不翻译/只标题/只简介/标题和简介，默认只译简介），引擎可选 OpenAI 兼容或谷歌免费；失败回退英文，不阻塞整理，结果缓存。
- **开关**：演员头像、预告片、mp4 内嵌标签默认关，设置里可开。
- Emby 内刮削交给现有 MetaTube / ThePornDB 插件，namer-plus 管整理落地与 nfo/图片。

## 部署（NAS / Docker）

镜像只发布 `latest` 一种标签，更新拉 latest 即可：

```bash
docker pull ghcr.io/workroom2008/namer-plus:latest
```

仓库根目录 `compose.yaml` 即 NAS 现行布局：

- 持久化配置：`/vol1/1000/Docker/namer/` 挂到容器 `/config`（`namer.cfg` 在此）
- 监控/工作/失败：`/vol2/1000/XXX/namer/{watch,work,failed}` 挂到 `/data`
- 整理完成：`/vol2/1000/XXX/下载/已整理` 挂到 `/dest`
- Web：`http://<NAS-IP>:6980/`

首次使用把视频丢进 `watch`，识别成功进 `已整理/站点.YY.MM.DD/`，失败进 `failed` 并可在 Web 界面手动搜索匹配，每 12 小时自动重试。

## 配置

主要配置在 `namer.cfg`，也可在 Web 设置页编辑保存。关键项：

- `porndb_token`：ThePornDB API Token
- `new_relative_path_name`：整理命名模板，默认 `{number}/{number}.{ext}`（`{number}` = 站点.YY.MM.DD）
- `watch_dir/work_dir/failed_dir/dest_dir`：四个目录（容器内路径）
- `subtitle_follow`、`duplicate_policy`、`download_performer_images`、`download_trailer`、`enabled_tagging`
- `[translate]`：`translate_mode`、`translate_engine`、`translate_base_url`、`translate_api_key`、`translate_model` 等。默认 Base URL 示例 `http://192.168.1.250:8788/v1`、模型 `glm-5.4`，可换任意 OpenAI 兼容第三方；Key 只存配置文件，不要外发。

## 更新

```bash
docker compose pull && docker compose up -d
```

只拉 `latest`，不要钉版本标签；版本号看 Web 界面与 Release。

## 路线图

二期接 MetaTube 多源（JAV 等 provider），见 [docs/ROADMAP.md](docs/ROADMAP.md)。

## 致谢

上游 [ThePornDatabase/namer](https://github.com/ThePornDatabase/namer) 及 ThePornDB 数据服务；字段映射参考 MetaTube 模型与 mdcng 产出格式。
