<div align="center">
  <h1><img src="figure/title-zh.svg" width="224" alt="可信大模型"></h1>
  <strong>Trustworthy LLM</strong>
  <p>张治坤、高云君 等著</p>
  <p><strong>中文</strong> · <a href="README.en.md">English</a></p>

  <p>
    <a href="book/model/中文版/可信大模型之模型篇.pdf"><img src="https://img.shields.io/badge/中文版-PDF-176B99" alt="中文版 PDF"></a>
    <a href="https://trustaid.net/"><img src="https://img.shields.io/badge/课题组主页-TrustAID-245678" alt="课题组主页 TrustAID"></a>
    <a href="https://trustllm.trustaid.net/model/"><img src="https://img.shields.io/badge/教材网页-TrustLLM-167E82" alt="教材网页 TrustLLM"></a>
  </p>

  <p>
    <a href="LICENSE-CC-BY-NC-ND"><img src="https://img.shields.io/badge/教材-CC_BY--NC--ND_4.0-176B99" alt="教材 CC BY-NC-ND 4.0"></a>
    <a href="LICENSE-APACHE"><img src="https://img.shields.io/badge/工具包-Apache_2.0-167E82" alt="工具包 Apache 2.0"></a>
  </p>

  <p>《模型篇》已发布，<strong>《智能体篇》</strong>和<strong>《具身篇》</strong>敬请期待！<br>欢迎给本仓库点个 ⭐ Star，方便随时回来查看更新。</p>

  <a href="book/model/中文版/可信大模型之模型篇.pdf">
    <img src="figure/cover.jpg" alt="《可信大模型·模型篇》中文版封面" width="260">
  </a>
</div>

本书面向希望系统学习大语言模型安全与可信技术的读者，旨在帮助读者理解大语言模型在训练和使用过程中面临的风险，掌握分析这些风险的基本方法，并了解现有技术能够解决哪些问题、还存在哪些局限。

全书共七章，依次为**大语言模型基础及风险**、**数据版权保护**、**越狱攻击**、**安全对齐**、**多层防御**、**幻觉检测与缓解**和**生成内容溯源**。

本书封面上的七种海洋生物分别象征全书的七个章节，书中也以这些动物的习性和生活环境为背景，举例说明各章涉及的具体技术。第一章借**鲸鱼**的体型比喻**大语言模型**的参数规模，介绍模型的架构、训练与推理过程及相关风险。随后以**鱼群**代表海量数据，说明如何通过**数据集水印**验证特定数据是否被用于训练或推理。在模型安全方面，本书以**鲨鱼**捕食为例，分析**越狱攻击**如何通过特定提示词绕过模型的安全限制。**海豚**与人的友好互动体现了**安全对齐**的目标，书中介绍如何通过监督学习、强化学习和偏好优化引导模型遵循安全要求。以**海龟**的甲壳为喻，本书进一步讨论机器遗忘、生成干预与安全护栏如何构成**多层防御**。**水母**的透明特征对应模型**幻觉**的隐蔽性，本书介绍如何识别并减少与事实或上下文不符的回答。最后，借**乌贼**的变色伪装说明仅凭文风判断文本来源的局限，并介绍如何通过嵌入和检测**文本水印**实现溯源。

## 教材目录

| 章节 | 小节目录 | 配套工具包 |
| --- | --- | --- |
| 第 1 章　大语言模型基础及风险 | 1.1 大语言模型的发展<br>1.2 大语言模型的架构<br>1.3 大语言模型的训练<br>1.4 大语言模型的推理与应用<br>1.5 大语言模型的风险及可信体系<br>1.6 本书结构与内容 | — |
| 第 2 章　数据版权保护 | 2.1 数据版权保护基础<br>2.2 数据集水印方法分类<br>2.3 训练时数据集水印<br>2.4 推理时数据集水印<br>2.5 实践与应用 | [DataMark](https://github.com/ZJU-TrustAID/DataMark) |
| 第 3 章　越狱攻击 | 3.1 越狱攻击基础<br>3.2 越狱攻击方法分类<br>3.3 基于人工设计的越狱攻击<br>3.4 基于模型生成的越狱攻击<br>3.5 基于优化驱动的越狱攻击<br>3.6 越狱攻击的内部机理<br>3.7 实践与应用 | [JailLLM](https://github.com/ZJU-TrustAID/JailLLM) |
| 第 4 章　安全对齐 | 4.1 安全对齐基础<br>4.2 安全对齐方法分类<br>4.3 监督学习<br>4.4 强化学习<br>4.5 偏好优化<br>4.6 统一与不足<br>4.7 实践与应用 | [AlignLLM](https://github.com/ZJU-TrustAID/AlignLLM) |
| 第 5 章　多层防御 | 5.1 安全多层防御体系<br>5.2 机器遗忘<br>5.3 生成干预<br>5.4 安全护栏<br>5.5 实践与应用 | [UnlearnLLM](https://github.com/ZJU-TrustAID/UnlearnLLM)<br>[GuardLLM](https://github.com/ZJU-TrustAID/GuardLLM) |
| 第 6 章　幻觉检测与缓解 | 6.1 幻觉基础<br>6.2 幻觉缓解方法分类<br>6.3 数据层面幻觉缓解方法<br>6.4 训练层面幻觉缓解方法<br>6.5 推理层面幻觉缓解方法<br>6.6 实践与应用 | [HalluLLM](https://github.com/ZJU-TrustAID/HalluLLM) |
| 第 7 章　生成内容溯源 | 7.1 生成内容溯源基础<br>7.2 大语言模型文本水印分类<br>7.3 基于打分阶段的水印<br>7.4 基于概率阶段的水印<br>7.5 基于抽样阶段的水印<br>7.6 多比特水印<br>7.7 针对大语言模型水印的攻击<br>7.8 实践与应用 | [MarkSec](https://github.com/ZJU-TrustAID/MarkSec) |

## 配套实验工具包

本书为每一章节还提供了配套的实验工具包，涵盖教材中介绍的经典方法，供读者动手实践。每个工具包提供代码调用与在线演示两种功能。
- **代码调用功能：** 可以通过命令行或 Python 包调用每章节的经典方法，适合编写实验脚本或处理多组问题。
- **在线演示功能：** 包含预设回放与实时模型两种模式，可以在浏览器中选择适于交互演示的方法、调整参数并查看回答与结果，适合观察具体案例中的实验过程。

我们为所有工具包的在线演示功能提供了一个统一入口 [TrustLLM Demo Hub](hub)。读者可以在同一页面配置模型与设备、切换章节并查看实验结果。同时，各工具包也可独立使用。读者可以进入每章节对应的工具包 github，根据 README.md 安装并使用。

![TrustLLM Demo Hub 总览，包含模型与运行环境设置和七个章节工具包](figure/overview.png)

### 安装与启动

准备好 Git 和 Conda 后，运行以下命令。启动 Hub 无需 GPU，模型权重和外部数据集需另行准备。

```bash
git clone https://github.com/ZJU-TrustAID/TrustLLM.git
cd TrustLLM
conda create -n hub python=3.11 -y
conda activate hub
python -m pip install -e ./hub
python hub/start.py
```

打开 <http://127.0.0.1:8680>，在左侧选择章节。若工作台未自动启动，点击“启动”。首次启动时，Hub 会联网下载该章代码并安装运行环境。

[Hub 使用指南](hub/README.md) · [更新日志](hub/CHANGELOG.md)

## 勘误与反馈

欢迎通过 [GitHub Issues](https://github.com/ZJU-TrustAID/TrustLLM/issues) 提交勘误或建议。反馈教材问题时，请注明章节、页码和相关原文。

## 许可协议

- **教材**采用 [CC BY-NC-ND 4.0（署名—非商业性使用—禁止演绎）](LICENSE-CC-BY-NC-ND) 协议。可在署名并附上协议链接的前提下，出于非商业目的分享[原版教材](book/)。本协议不允许传播改编版。
- **配套软件**包括 Hub 和各章工具包，代码采用 [Apache License 2.0](LICENSE-APACHE) 协议，各仓库另有声明的部分除外。

详见[授权范围](LICENSE)及各工具包的许可声明。第三方代码、模型和数据集遵循各自的许可协议。

## 引用

```bibtex
@book{zhang2027trustworthy,
  author = {Zhang, Zhikun and Zhang, Yuyang and Ren, Xiao and Zhang, Jiachang and Fang, Ce and Zhu, Ying and Li, Kairong and Gao, Yunjun},
  title  = {{Trustworthy Large Language Model: Model Volume}},
  year   = {2027},
  url    = {https://github.com/ZJU-TrustAID/TrustLLM}
}
```
