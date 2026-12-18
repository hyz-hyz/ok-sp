# 第三方组件与致谢

OK-SP 是独立维护的《白银之城》辅助工具。项目使用下列组件，相关代码、资源和许可归原作者或权利人所有。

| 组件 | 用途 | 来源与说明 |
| --- | --- | --- |
| [ok-script](https://ok-script.com/) | Windows 窗口采集 | 便携包的 `data/repo/ok` 中保留了所用的 Python 源文件。参见[上游项目](https://github.com/ok-oldking/ok-script)和[上游许可](ok-script-LICENSE.txt)。 |
| [sp-auto-coffee](https://github.com/Qian0318/sp-auto-coffee/tree/791d6eed83a13ca7440b05364acecd72e549517f) | 咖啡工坊识别与控制 | 保留[原说明](spcoffee/README.md)与 [MIT 许可](spcoffee/LICENSE)，调整包内导入，增加选中标记复核接口，窗口和输入由 `coffee.py` 接管。 |
| [PySide6](https://doc.qt.io/qtforpython-6/) 和 [Fluent Widgets](https://github.com/zhiyiYo/PyQt-Fluent-Widgets) | 桌面图形界面 | 使用 Python 绑定和可替换的独立动态库。 |
| [OpenCV](https://opencv.org/)、[NumPy](https://numpy.org/)、[OpenVINO](https://github.com/openvinotoolkit/openvino)、[OnnxOCR](https://pypi.org/project/onnxocr-ppocrv5/) | 图像处理、中文文字识别及本地推理 | 所用运行环境的版本记录在项目源码中的 `requirements.txt`，便携包的组件和随附许可保存在 `data/python`。 |
| [OK-WW](https://github.com/ok-oldking/ok-wuthering-waves) 和 [OK-NTE](https://github.com/ok-oldking/ok-nte) | 项目说明和任务组织参考 | 项目各自独立，发布、反馈及支持渠道互相独立。 |

界面中出现的游戏名称、角色和标志归相应权利人所有。识别模板用于定位游戏窗口中的控件。本仓库没有附带游戏客户端、账号数据或原始演示录像。

