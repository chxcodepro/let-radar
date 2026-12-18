# LET 优惠雷达

盯着 LowEndTalk 的 VPS 优惠，交给 AI 判断，是 VPS 折扣就弹 Windows 通知。一个 exe，缩在托盘里跑，可以开机自启。

## 用法

1. 从 [Releases](https://github.com/chxcodepro/let-radar/releases/latest) 下载，两种任选：
   - **安装版** `LetRadar-x.y.z-setup.exe`：只给当前用户装，不要管理员权限，安装位置可以自己选（比如 D 盘）；有开始菜单入口，能在「设置 → 应用」里卸载。升级时直接装新版覆盖，设置和记录都保留。
   - **便携版** `LetRadar.exe`：不用安装，放哪儿都能直接双击运行。
   - 第一次打开会弹出窗口。
   - 需要 Windows 10/11，窗口用系统自带的 WebView2。
   - exe 没有代码签名，第一次运行 Windows 可能提示“已保护你的电脑”，点「更多信息 → 仍要运行」。
2. 点「设置」，填 AI 接口，点「测试连通」试一下，再点「保存设置」：
   - **接口地址**：OpenAI 兼容的地址。只填域名（如 `https://api.deepseek.com`）会自动补 `/v1`；已经带路径的（如 `/api/paas/v4`）原样用；末尾加 `#` 就完全按你填的用。输入框下面会显示实际请求的地址。
   - **API Key**：你的 key。
   - **模型**：直接填，或者点「获取模型」从接口拿列表来选。
   - 「测试连通」只发一句话测接口和模型；「用 Offers 最新一帖试分析」会拿真帖子跑一遍完整判断。
3. 在设置里勾上要推送的类型（默认是 VPS、NAT VPS、存储 VPS、VDS），需要的话再勾上「开机自动启动」。
4. 关窗口只是缩到右下角托盘。要退出，右键托盘图标选「退出」。

窗口里：
- **优惠**：AI 判断是优惠的都在这里。可以按类型（VPS、NAT VPS、存储 VPS、独服……）筛，按折算成年付的美元价格筛（月付×12，欧元、英镑、人民币按大致汇率换算），按最新或最便宜排序，也可以只看推送过的。
- **排除**：没弹通知的都在这里，按原因分组：AI 判断不是优惠、是优惠但类型没勾选、没价格、太旧、分析出错。点开能看原文和理由，觉得判错了可以让 AI 再判断。
- 右边监控卡底部可以直接改检查间隔（30 秒到 30 分钟）。

第一次运行只会记下论坛上现有的帖子，不推送。之后的新帖子和新回复才会交给 AI 分析，判断是优惠就推送。点通知会唤起程序主窗口；程序已退出时会重新启动。

## AI 额度不足怎么办

AI 接口返回余额或额度不足时，程序会发一条 Windows 通知。只要还没恢复，重启也不会重复提醒。论坛监控和库存复查照常运行，监控卡会显示待分析的数量。

有待分析的内容时，程序会在至少 5 分钟后的下一轮检查中，用一条帖子或回复重试。补充额度后可以点「立即检查」，也可以在设置里换成可用的接口并保存。分析成功后，程序会继续处理队列，仍按你选择的类型、库存和推送时限筛选。

从旧版升级时，因额度不足而分析失败、尚未推送且仍在时限内的记录也会自动回到队列。时限按原发布时间计算，默认 24 小时。

## 盯哪些地方

- **Offers 分区的新帖**：RSS 带正文，列表页带回复数，按帖子编号判断哪些是新帖。
- **楼主在自己帖子里的新回复**：比如补货、加码、限时码。回复数涨了就去取新回复，只看楼主发的。
- **Megathread 里商家或管理员发的回复**：标题匹配 `mega thread`，只看带 Provider 或管理员身份的人。

规则过滤在 AI 之前，只有带价格的回复才交给 AI；太旧的帖子（默认超过 24 小时）不推送。AI 判断不是优惠的、被规则拦下的帖子都列在「排除」里，方便你确认没漏掉。

一个老帖子如果之前没记录过，后来有人回复把它顶到列表上，程序会翻到最后一页，把上次检查之后的楼主回复或商家回复拿出来照常判断，不会漏。

## 库存核实

AI 判断是优惠后，程序会打开帖子里的下单链接看有没有货（判断规则从旧版移植，WHMCS 的行为在真实站点上验证过）：

- **有货**：WHMCS 把套餐加进了购物车，或分组页写着还剩 N 个。
- **已售罄**：页面写着 Out of Stock，或分组页显示 0 个。这种不推送，24 小时内每 30 分钟复查一次，补货了再推一条「补货了」。
- **疑似有货**：到了下单页，没看到缺货提示，但这个面板确认不了数量。
- **库存未知**：被 Cloudflare 拦住、页面靠脚本加载、要登录，或者帖子里没有下单链接。这种照推，免得漏掉。

被 Cloudflare 拦住的下单页，交给**内置的过盾服务**处理：

- 这个服务就是 [sarperavci/CloudflareBypassForScraping](https://github.com/sarperavci/CloudflareBypassForScraping)（MIT 许可，许可证放在 `licenses/` 里），已经打包进 exe。
- 程序启动时，它在后台线程里跟着启动，只监听本机的一个空闲端口。
- 它用本机已装的浏览器（Brave、Chrome、Edge 都行，Windows 10/11 自带 Edge），无窗口运行，用自己的临时配置目录（`cfb-brave-…`），不碰你平时用的浏览器。
- 程序正常退出时，它会关掉自己开的浏览器。如果程序是崩溃退出的，下次启动时会清掉上次留下的那个。
- 这类核实在后台做，几十秒后更新结果，不耽误推送。

想用别处跑的过盾服务，在「设置 → 库存核实」里填「外部过盾服务」地址（和口令），填了就不再用内置的。不想用过盾服务，就关掉「用内置的过盾服务」，被拦住的下单页会标「库存未知」。

## 数据放在哪

- 位置：程序旁边的 `data` 文件夹（安装版在安装目录里，便携版在 `LetRadar.exe` 旁边）。程序装在哪个盘，数据就在哪个盘，不往 C 盘的 `%APPDATA%` 写。
- 里面有设置 `config.json`、状态库 `state.db`、日志 `letradar.log`、窗口缓存 `webview` 和临时文件 `tmp`（内置过盾服务的浏览器临时配置也放这里）。
- 程序目录写不进去时（比如放在要管理员权限的文件夹里），退回 `%APPDATA%\LetRadar`。
- 2.0.1 及更早的版本把数据放在 `%APPDATA%\LetRadar`：新版第一次启动时会自动把设置和记录复制过来，旧文件夹原样保留，确认没问题后可以自己删掉。
- 卸载安装版时会问要不要连 `data` 一起删。
- 便携版是单个 exe，每次启动要先把自己解压到系统临时目录（一般在 C 盘，退出时自动删掉）；安装版没有这一步，完全不碰 C 盘的话用安装版。
- 设置界面里有「打开数据文件夹」按钮。
- 想换个位置，设环境变量 `LETRADAR_HOME`。

## 从源码运行和打包

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt
.venv/Scripts/pythonw run.pyw          # 运行
.venv/Scripts/python -m pytest tests   # 测试
.venv/Scripts/python tools/build.py    # 打包便携版 → dist/LetRadar.exe
.venv/Scripts/python tools/build.py --onedir   # 打包文件夹版（安装包用）→ dist/LetRadar/
```

安装包用 [Inno Setup](https://jrsoftware.org/isinfo.php) 7 编译，脚本是 `installer/LetRadar.iss`。不用在本机装 Inno Setup，GitHub Actions 会编译（`.github/workflows/release.yml`）：

- 在 Actions 页面手动运行「打包和发布」：跑测试、打便携版和安装包，结果在这次运行的 Artifacts 里下载，不发布。
- 推送 `v` 开头的 tag（比如 `v2.0.2`，要和 `letradar/__init__.py` 里的版本号一致）：同样打包，然后自动发布 Release，附上安装版、便携版和 SHA256。

- `tools/preview.py`：用假数据在浏览器里预览界面（http://127.0.0.1:18920），改样式时用。
- `tools/make_icon.py`：重画图标。
- `tools/subset_font.py`：重做标题字体的子集。

## 目录

| 路径 | 内容 |
|---|---|
| `letradar/watcher.py` | 监控循环：发现新帖、新回复，交给 AI，推送 |
| `letradar/fetch.py`, `lethtml.py` | 访问论坛（curl_cffi 模拟 Chrome）和解析页面 |
| `letradar/ai.py` | 提示词、调用 OpenAI 兼容接口、解析结果 |
| `letradar/app.py`, `tray.py`, `notify.py` | 窗口（pywebview / WebView2）、托盘、Windows 通知 |
| `letradar/webapi.py`, `web/` | 窗口里的界面和给它的接口 |
| `letradar/paths.py` | 数据目录在哪、旧版数据的迁移 |
| `installer/LetRadar.iss` | 安装包脚本（Inno Setup 7） |
| `.github/workflows/release.yml` | GitHub Actions：测试、打包、编译安装包、发布 |

## 许可证

本项目用 [MIT 许可证](LICENSE)。

用到的第三方内容：

- 界面字体 Noto Serif SC：SIL OFL 1.1，许可证在 `letradar/web/fonts/OFL.txt`。
- 内置的过盾服务 [sarperavci/CloudflareBypassForScraping](https://github.com/sarperavci/CloudflareBypassForScraping)：MIT，许可证在 `licenses/`。
