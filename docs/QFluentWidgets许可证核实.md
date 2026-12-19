# QFluentWidgets 许可证核实记录

- 核实日期：2026-12-20
- 核实来源：PyPI 项目页 `PyQt-Fluent-Widgets 1.11.3`（https://pypi.org/project/PyQt-Fluent-Widgets/），作者 zhiyiYo（GitHub: zhiyiYo/PyQt-Fluent-Widgets，官网 https://qfluentwidgets.com/ ）。

## 原文关键条款（License 章节）

> PyQt-Fluent-Widgets is licensed under **GPLv3** for non-commercial project. For commercial use, please purchase a commercial license (https://qfluentwidgets.com/price).

- PyPI 元数据 License 字段：`GNU General Public License v3 (GPLv3)`；
- 同一项目家族的 C++ 版 QFluentWidgets 需在官网购买商业授权。

## 结论

| 场景 | 是否可用 GPLv3 版 qfluentwidgets |
| --- | --- |
| 个人学习 / 非商业开源项目 | 可以（需遵守 GPLv3） |
| **闭源商业发布** | **不可以**，必须购买商业授权 |

本软件定位为可闭源商业发布的桌面产品，因此 **GPLv3 不适合**。

## 采取的措施（符合任务要求）

1. 不安装、不 import `qfluentwidgets` / `PyQt-Fluent-Widgets` 包；
2. 未复制任何 QFluentWidgets 源码、QSS 或资源文件；
3. 使用 PySide6 原生控件 + 自绘 QPainter 实现同等 Fluent Design 视觉（深色/浅色主题、圆角卡片、按钮/滑块/数值框/开关/下拉/分段控件/颜色选择器/折叠卡片/Toast/导航栏/状态栏/自绘 SVG 图标），全部代码为本项目原创（`app/theme.py`、`app/icons.py`、`app/widgets.py`、`app/shell.py` 等）；
4. 在“软件设置 → 关于与许可”页面向用户明示上述核实结论。

## 其它第三方依赖许可（供商业合规参考）

| 依赖 | 许可 | 用途 |
| --- | --- | --- |
| PySide6 (Qt for Python) | LGPLv3 / Qt 商业许可 | GUI 与 OpenGL |
| numpy | BSD-3-Clause | 数值计算 |
| shapely | BSD-3-Clause | 二维布尔与偏移 |
| fontTools | MIT | 字形轮廓解析 |
| skia-pathops | BSD-3-Clause | 轮廓非零环绕清理 |
| mapbox-earcut | ISC | 备用三角化（回退路径） |
| manifold3d | Apache-2.0 | 实体内核拉伸与并集 |
| trimesh | MIT | 仅用于外部 3MF 兼容性辅助验证（可选） |
