<div align="center">
  <h1><img src="figure/title-en.svg" width="432" alt="Trustworthy LLM"></h1>
  <strong>可信大模型</strong>
  <p>Zhikun Zhang, Yunjun Gao, and coauthors</p>
  <p><a href="README.md">中文</a> · <strong>English</strong></p>

  <p>
    <a href="book/model/中文版/可信大模型之模型篇.pdf"><img src="https://img.shields.io/badge/Chinese_edition-PDF-176B99" alt="Chinese edition (PDF)"></a>
    <a href="https://trustaid.net/"><img src="https://img.shields.io/badge/Research_group-TrustAID-245678" alt="TrustAID research group"></a>
    <a href="https://trustllm.trustaid.net/model/"><img src="https://img.shields.io/badge/Book_website-TrustLLM-167E82" alt="TrustLLM book website"></a>
  </p>

  <p>
    <a href="LICENSE-CC-BY-NC-ND"><img src="https://img.shields.io/badge/Textbook-CC_BY--NC--ND_4.0-176B99" alt="Textbook CC BY-NC-ND 4.0"></a>
    <a href="LICENSE-APACHE"><img src="https://img.shields.io/badge/Toolkit-Apache_2.0-167E82" alt="Toolkit Apache 2.0"></a>
  </p>

  <p>The Model volume is now available. Stay tuned for <strong>Agents</strong> and <strong>Embodied AI</strong>!<br>⭐ Star this repository to find it easily when you check back for updates.</p>

  <a href="book/model/中文版/可信大模型之模型篇.pdf">
    <img src="figure/cover.jpg" alt="Cover of Trustworthy LLM · Model, Chinese edition" width="260">
  </a>
</div>

*Trustworthy LLM · Model* is a guide to LLM safety and trustworthiness. It introduces the risks that arise when training and using large language models (LLMs). It explains how to analyze those risks, how current safeguards work, and where they fall short.

The seven chapters are **LLM Fundamentals and Risks**, **Data Copyright Protection**, **Jailbreak Attacks**, **Safety Alignment**, **Layered Defenses**, **Hallucination Detection and Mitigation**, and **Tracing the Origin of Generated Content**.

Each of the seven marine creatures on the cover represents a chapter. The book draws on their behavior and habitats to explain technical concepts. The first chapter uses the size of a **whale** to illustrate the parameter scale of **large language models** and introduces the risks associated with model architecture, training, and inference. A **school of fish** represents the volume of data these models use, introducing the question of how **dataset watermarks** can reveal whether specific data was used during training or inference. The hunting behavior of a **shark** illustrates how **jailbreak attacks** exploit weaknesses in model safeguards through carefully crafted prompts. Interactions between **dolphins** and humans illustrate the goal of **safety alignment**, which uses supervised learning, reinforcement learning, and preference optimization to bring model behavior in line with human safety requirements. The shell of a **sea turtle** introduces the concept of **layered defense** through machine unlearning, interventions during generation, and safety guardrails. The transparency of a **jellyfish** illustrates why **hallucinations** can be difficult to detect and motivates methods for identifying and reducing responses that contradict facts or context. Finally, the camouflage of a **cuttlefish** illustrates the limits of attributing text by style alone and explains how embedding and detecting **text watermarks** can help trace the origin of generated text.

## Contents

| Chapter | Sections | Companion toolkits |
| --- | --- | --- |
| 1. LLM Fundamentals and Risks | 1.1 The Evolution of LLMs<br>1.2 LLM Architectures<br>1.3 Training LLMs<br>1.4 LLM Inference and Applications<br>1.5 LLM Risks and a Framework for Trustworthiness<br>1.6 Organization of the Book | — |
| 2. Data Copyright Protection | 2.1 Fundamentals of Data Copyright Protection<br>2.2 Types of Dataset Watermarking<br>2.3 Training-Time Dataset Watermarks<br>2.4 Inference-Time Dataset Watermarks<br>2.5 Practice and Applications | [DataMark](https://github.com/ZJU-TrustAID/DataMark) |
| 3. Jailbreak Attacks | 3.1 Fundamentals of Jailbreak Attacks<br>3.2 Types of Jailbreak Attacks<br>3.3 Human-Designed Jailbreaks<br>3.4 Model-Generated Jailbreaks<br>3.5 Optimization-Based Jailbreaks<br>3.6 Internal Mechanisms of Jailbreak Attacks<br>3.7 Practice and Applications | [JailLLM](https://github.com/ZJU-TrustAID/JailLLM) |
| 4. Safety Alignment | 4.1 Fundamentals of Safety Alignment<br>4.2 Types of Safety Alignment Methods<br>4.3 Supervised Learning<br>4.4 Reinforcement Learning<br>4.5 Preference Optimization<br>4.6 A Unified Perspective and Limitations<br>4.7 Practice and Applications | [AlignLLM](https://github.com/ZJU-TrustAID/AlignLLM) |
| 5. Layered Defenses | 5.1 A Layered Defense Framework<br>5.2 Machine Unlearning<br>5.3 Interventions During Generation<br>5.4 Safety Guardrails<br>5.5 Practice and Applications | [UnlearnLLM](https://github.com/ZJU-TrustAID/UnlearnLLM)<br>[GuardLLM](https://github.com/ZJU-TrustAID/GuardLLM) |
| 6. Hallucination Detection and Mitigation | 6.1 Fundamentals of Hallucinations<br>6.2 Types of Hallucination Mitigation Methods<br>6.3 Data-Level Mitigation<br>6.4 Training-Time Mitigation<br>6.5 Inference-Time Mitigation<br>6.6 Practice and Applications | [HalluLLM](https://github.com/ZJU-TrustAID/HalluLLM) |
| 7. Tracing the Origin of Generated Content | 7.1 Fundamentals of Content Provenance<br>7.2 Types of Text Watermarking for LLMs<br>7.3 Watermarking at the Scoring Stage<br>7.4 Watermarking at the Probability Stage<br>7.5 Watermarking at the Sampling Stage<br>7.6 Multi-Bit Watermarks<br>7.7 Attacks on LLM Watermarks<br>7.8 Practice and Applications | [MarkSec](https://github.com/ZJU-TrustAID/MarkSec) |

## Companion toolkits

The seven companion toolkits let you try the methods described in the book. Each toolkit supports two ways to run experiments.

- **Command line or Python** — Run methods from the command line or import the Python package to write experiment scripts and process batches of prompts.
- **Browser demos** — Replay preset examples or run a model live. Choose a method, adjust its parameters, and inspect the responses and results.

[TrustLLM Demo Hub](hub) brings all seven toolkits’ demos together in one interface. You can configure models and devices, switch between chapters, and review experiment results. To run a toolkit independently, follow the installation and usage instructions in its repository’s README. The table above links to each repository.

![TrustLLM Demo Hub showing model and runtime settings and the seven chapter toolkits](figure/overview.en.png)

### Installation and startup

Install Git and Conda, then run the commands below. The Hub itself runs without a GPU. Model weights and external datasets are available separately.

```bash
git clone https://github.com/ZJU-TrustAID/TrustLLM.git
cd TrustLLM
conda create -n hub python=3.11 -y
conda activate hub
python -m pip install -e ./hub
python hub/start.py
```

Open <http://127.0.0.1:8680/?lang=en> and select a chapter in the sidebar. If the workspace does not open automatically, click **Start**. The first launch requires an internet connection so the Hub can download the chapter code and set up its environment.

[Hub guide (Chinese)](hub/README.md) · [Changelog (Chinese)](hub/CHANGELOG.md)

## Errata and feedback

Please use [GitHub Issues](https://github.com/ZJU-TrustAID/TrustLLM/issues) to report errors or suggest improvements. For corrections to the book, include the chapter, page number, and relevant passage.

## Licensing

- **Textbook** — The [textbook](book/) is licensed under [CC BY-NC-ND 4.0](LICENSE-CC-BY-NC-ND). You may share unmodified copies for noncommercial purposes with attribution and a link to the license. The license does not permit sharing adapted versions.
- **Software** — Hub and the accompanying toolkit code are distributed under [Apache License 2.0](LICENSE-APACHE), subject to the exceptions in each repository.

See the [license scope](LICENSE) and each toolkit’s notices. Third-party code, models and datasets retain their own licenses.

## Citation

```bibtex
@book{zhang2027trustworthy,
  author = {Zhang, Zhikun and Zhang, Yuyang and Ren, Xiao and Zhang, Jiachang and Fang, Ce and Zhu, Ying and Li, Kairong and Gao, Yunjun},
  title  = {Trustworthy Large Language Model: Model},
  year   = {2027},
  url    = {https://github.com/ZJU-TrustAID/TrustLLM}
}
```
