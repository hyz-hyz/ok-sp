# sp-auto-coffee

**白银之城咖啡工坊自动化**

一个基于屏幕视觉识别的 Windows 自动化脚本，用于自动完成咖啡工坊玩法中的咖啡豆、杯型、配料、火候和牛奶打发流程。

> [!WARNING]
> 本项目是非官方的第三方自动化工具，与游戏开发商、发行商及任何官方平台无关。使用自动化可能违反游戏服务条款，并可能导致账号警告、限制、封禁或数据丢失。本项目仅供学习、技术研究与个人测试使用；使用前请阅读文末[免责声明](#免责声明)。

## 功能

- 启动时识别咖啡工坊菜单，支持日常营业与峰值营业两种「开始制作」按钮样式，不切换当前营业模式。
- 自动识别并循环处理 Step1 至 Step4：
  - Step1：咖啡豆与杯型；
  - Step2：基础配料、糖浆与雪顶；
  - Step3：按住 / 松开 Space 控制火候；
  - Step4：根据箭头与色块时机完成牛奶打发。
- Step1 会记录当前订单整行图标；Step2 从记录取目标，订单行尚未上移时也不会漏选。
- 只处理当前订单，不操作排队订单；结束后也不会自动领取奖励或重新挑战。

## 环境要求

- Windows 10 / 11
- Python 3.10 或更高版本
- 管理员权限：游戏和脚本需要相同权限级别，`run.bat` 会自动请求 UAC。
- 游戏为 16:9 全屏画面，仅使用主显示器。
- 运行期间保持游戏窗口在前台；脚本只会在启动时自动切换一次窗口。

## 安装依赖

在项目目录执行：

```powershell
pip install opencv-python-headless mss pyautogui numpy psutil
```

如果本机有多个 Python，建议使用与 `run.bat` 相同的解释器：

```powershell
python -m pip install opencv-python-headless mss pyautogui numpy psutil
```

依赖清单也保存在 [`requirements.txt`](requirements.txt) 中。

## 使用

1. 启动游戏，确认游戏为 16:9 全屏，并处于主显示器。
2. 进入咖啡工坊，手动选关后停留在选关画面。
3. 双击或以管理员身份运行 [`run.bat`](run.bat)。首次启动会弹出 UAC，请选择“是”。
4. 脚本会自动完成当前流程并循环；按 `Esc` 可随时停止。
5. 到达结算界面后程序退出，不会点击「领取奖励」「重新挑战」或「跳过」按钮。

`run.bat` 默认使用 `PATH` 中的本机 `python`。如果需要指定解释器，可设置 `PYTHON_EXE` 环境变量，或修改 [`run.bat`](run.bat) 中的默认值。

## 配置

[`config.json`](config.json) 保存基准分辨率、目标槽位、模板路径、阈值、点击坐标和步骤配置。游戏 UI、比例或分辨率发生变化时，需要重新校准对应区域和阈值。

- 模板文件位于 [`assets/signatures/`](assets/signatures/)。

## 项目结构

```text
.
├── README.md            # 项目说明
├── main.py              # 命令行入口
├── coffee_bot.py        # 配置、视觉识别、点击与循环状态机
├── game_window.py       # 游戏窗口查找、前台切换与权限检查
├── config.json          # 步骤、模板、阈值和坐标配置
├── run.bat              # Windows 一键启动脚本
├── requirements.txt     # 依赖清单
├── assets/
│   └── signatures/      # SIFT 特征模板
└── LICENSE              # MIT License
```

## 已知限制

- 仅支持 Windows 主显示器的 16:9 全屏画面；窗口化、超宽屏或 4:3 会报错。
- 依赖当前游戏 UI 的特征和坐标；游戏更新、主题变化或分辨率变化可能导致识别失败，需要重新校准。
- 当前只在有限的关卡和营业模式下做过实机验证，不保证所有关卡、模式和账号环境都能通过。
- 不切换关卡、不切换日常/峰值营业模式，也不自动领取结算奖励。
- 如果从 Step2 直接启动而没有 Step1 的识别队列，Step2 会回退到第一行实时识别，仍可能在订单行过渡时漏识别。
- 自动化行为的账号合规风险由使用者自行确认；作者不保证不会触发游戏的风控或处罚机制。

## 免责声明

- 本项目是个人开发的开源项目，为**非官方**工具，未获得游戏开发商、发行商或任何官方平台的授权、认可或背书，也不代表其立场。
- 本项目仅用于学习、技术研究与个人自动化测试。请勿将其用于代练、商业代打、破坏游戏公平性、绕过游戏机制，或任何违反法律法规及游戏用户协议 / 服务条款的用途。
- 使用本项目可能导致游戏账号被警告、限制、封禁，或造成游戏数据丢失；使用本项目产生的一切风险由使用者自行承担。
- 游戏画面、角色、图标、UI、标识、截图等内容的版权及其他权利归原权利人所有。脚本使用的 UI 特征模板仅用于功能识别，不表示对其拥有任何权利；如权利人提出要求，相关内容会被移除。
- 本项目按“现状（AS IS）”提供，不作任何明示或默示担保，包括但不限于可用性、准确性、无错误、不侵权、适销性或特定用途适用性。
- 在任何情况下，作者或贡献者均不对因使用或无法使用本项目而产生的任何直接、间接、附带、特殊、惩罚性或后果性损害承担责任。
- 根目录的 [`LICENSE`](LICENSE)（MIT License）仅适用于本项目原创的代码和文档，不授予游戏截图、UI 素材、商标或其他第三方内容的任何使用权。
- 使用本项目或其任何部分，即表示你已阅读、理解并同意上述免责声明；如不同意，请勿使用或分发。

### English Disclaimer

This is an unofficial, fan-made automation project and is not affiliated with, endorsed by, or sponsored by the game's developer, publisher, or any official platform. It is intended for learning, technical research, and personal testing only. Using automation may violate the game's Terms of Service and may lead to account warnings, restrictions, bans, or data loss; you use this project entirely at your own risk. Game assets, screenshots, trademarks, and other third-party content remain the property of their respective owners. The software is provided "AS IS", without warranty of any kind. The MIT License applies only to the original source code and documentation in this repository and does not grant any rights to game assets or trademarks.

## License

[MIT License](LICENSE) © 2026 千
