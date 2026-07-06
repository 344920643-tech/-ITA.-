[README.md](https://github.com/user-attachments/files/29684339/README.md)
# Fraud Analyzer — 上市公司财务舞弊标准化分析引擎

> **ITA Case Study 2026 | 选题四：自动化审计工具的应用现状与趋势**

[![Python](https://img.shields.io/badge/Python-3.8%2B-blue)](https://www.python.org/)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Pandas](https://img.shields.io/badge/pandas-2.0%2B-orange)](https://pandas.pydata.org/)

## 📌 项目简介

**Fraud Analyzer** 是一款基于 Python 开源生态构建的上市公司财务舞弊标准化分析引擎，专为审计数据分析、财务尽调和学术研究设计。本项目对标主流商用审计软件 **ACL (Galvanize/Diligent)** 与 **IDEA (CaseWare)**，通过「统计引擎 + 规则引擎」双检测架构，系统性地实现了财务舞弊识别、异常检测和风险量化等核心审计能力。

### 核心目标

- **功能对标**：复现 ACL/IDEA 约 **80%** 核心审计分析功能
- **零成本**：完全开源，无需任何许可费用（对比 ACL 年费约 5.8 万元 / IDEA 年费约 1.3 万元）
- **双语适配**：内置中英文会计科目映射，同时兼容 A 股（CAS）与美股（GAAP）财务报表
- **一键分析**：支持单公司深度审计与多公司批量对比，自动生成结构化报告与可视化图表

---

## 🛠️ 技术栈

| 类别 | 技术选型 | 用途 |
|------|---------|------|
| 数据处理 | `pandas`, `numpy` | 财务数据清洗、指标计算、批量分析 |
| 可视化 | `matplotlib`, `seaborn` | 10+ 种标准化审计图表生成 |
| 统计分析 | `scipy.stats` | Benford 定律、假设检验、分布分析 |
| 异常检测 | `scipy` + 自定义算法 | Z-Score、IQR、Isolation Forest |
| 数据结构 | `dataclasses` | 配置管理与结构化结果封装 |

---

## 📦 功能特性

### 一、核心分析模块

| 模块 | 功能说明 | 对标商用工具 |
|------|---------|------------|
| **Beneish M-Score** | 基于 8 项财务指标的操纵概率评分模型（DSRI/GMI/AQI/SGI/DEPI/SGAI/LVGI/TATA） | ACL: SmartAnalyzer |
| **现金流质量评估** | OCF/净利润比率、销售收现比、自由现金流三维综合评级 | IDEA: Cash Flow Analysis |
| **12 维度舞弊信号** | 存贷双高、OCF/NP 背离、TATA 过高、应收占比、负债率、商誉风险、Z-Score 等 | ACL: Risk Assessment |
| **综合风险评分** | 基于 M-Score + 信号分 + 盈利质量的 100 分制加权评分体系 | — |
| **Benford 定律检验** | 首位数字自然分布偏离度检测（MAD 指标） | ACL: Benford Test |
| **异常值检测** | Z-Score / IQR 双算法离群值识别 | IDEA: Outlier Detection |
| **完整性审计** | 缺失数据、异常区间、逻辑断点检测 | IDEA: Gap Analysis |
| **分层审计** | 按金额区间分层统计，识别异常集中层 | ACL: Stratification |
| **MUS 抽样** | 货币单位抽样，支持置信度和重要性水平设定 | ACL: MUS Sampling |

### 二、12 维度舞弊信号体系

每维度按严重程度评分 **0-2 分**（0=正常，1=关注，2=严重异常），满分 24 分：

1. **存贷双高** — 货币资金/有息负债 < 3
2. **OCF/NP 背离** — 经营现金流与净利润严重不匹配
3. **TATA 过高** — 总应计额/总资产异常偏高
4. **应收占比高** — 应收账款/总资产 > 30%
5. **收入收现比低** — 销售收现/营业收入 < 85%
6. **负债率过高** — 资产负债率 > 60%
7. **流动比率低** — 流动比率 < 1.0
8. **商誉风险** — 商誉/净资产 > 20%
9. **其他应收异常** — 其他应收款占比异常
10. **减值异常** — 资产减值损失占比异常
11. **Z-Score 风险** — Altman Z-Score < 2.99
12. **未审计** — 财报未经审计

### 三、自动化输出

- **结构化文本报告**（`audit_report.txt`）：M-Score 分析、现金流质量、12 维信号汇总、综合风险评估、关键指标表
- **10+ 种标准化图表**（PNG，150 DPI）：
  1. M-Score 趋势图
  2. M-Score 八大指标热力图
  3. 净利润 vs 经营现金流对比
  4. 现金流质量评级分布
  5. 存贷双高分析图
  6. 关键财务比率时序图
  7. 资产负债结构图
  8. 综合风险热力图
  9. 12 维度舞弊信号雷达图
  10. 综合仪表盘（Dashboard）
  11. Benford 定律分布图
  12. 异常值箱线图
  13. 分层统计图
- **数据导出**（CSV）：全部中间计算指标、信号明细、风险评分

---

## 🚀 快速开始

### 环境要求

- Python >= 3.8
- pip >= 21.0

### 安装依赖

```bash
# 克隆仓库
git clone https://github.com/your-org/fraud-analyzer.git
cd fraud-analyzer

# 创建虚拟环境（推荐）
python -m venv venv
source venv/bin/activate  # Linux/Mac
# venv\Scripts\activate   # Windows

# 安装依赖
pip install pandas numpy matplotlib seaborn scipy
```

### 数据准备

将财务报表 CSV 文件按以下命名规则放置于同一目录：

```
data/
├── 600518_康美药业_income_statement.csv   # 利润表
├── 600518_康美药业_balance_sheet.csv       # 资产负债表
├── 600518_康美药业_cash_flow.csv           # 现金流量表
├── 600519_贵州茅台_income_statement.csv
├── 600519_贵州茅台_balance_sheet.csv
└── 600519_贵州茅台_cash_flow.csv
```

> **支持中英文表头**：系统内置 `COLUMN_MAP` 自动识别 A 股中文报表和美股英文报表（GAAP）的常用列名。

### 命令行使用

```bash
# 自动发现目录下所有公司，全部分析
python fraud_analyzer.py

# 指定年份范围
python fraud_analyzer.py --year 2016-2018

# 单公司深度分析
python fraud_analyzer.py --code 600518 --year 2020-2022

# 多公司对比分析
python fraud_analyzer.py --code 600518,600519 --name 康美,茅台 --year 2019-2021

# 最近 N 季度
python fraud_analyzer.py --auto --period 8

# 指定输出目录
python fraud_analyzer.py --code 600518 --output ./my_report

# 仅生成指定图表
python fraud_analyzer.py --code 600518 --charts mscore_trend,risk_heatmap,signal_radar

# 环比分析（默认同比）
python fraud_analyzer.py --code 600518 --qoq

# 使用 JSON 配置文件
python fraud_analyzer.py --config analysis_config.json
```

### Python API 使用

```python
from fraud_analyzer import FraudAnalyzer

# 初始化分析器
analyzer = FraudAnalyzer()

# 自动发现当前目录下的财务报表
analyzer.auto_discover(directory='./data')

# 或手动添加公司
analyzer.add_company(
    code='600518',
    name='康美药业',
    income='data/600518_康美药业_income_statement.csv',
    balance='data/600518_康美药业_balance_sheet.csv',
    cashflow='data/600518_康美药业_cash_flow.csv'
)

# 运行分析
result = analyzer.run(
    period=('2016', '2022'),      # 年份范围
    output_dir='output_analysis', # 输出目录
    generate_report=True,         # 生成文本报告
    generate_csv=True,            # 导出 CSV
    charts_to_generate=[]         # 空列表=生成全部图表
)

# 查看摘要
print(result.summary())
# 输出: 康美药业: 风险78/100 高危

# 获取结构化字典
report_dict = result.to_dict()
```

### 命令行参数说明

| 参数 | 说明 | 示例 |
|------|------|------|
| `--auto` | 自动发现目录下所有公司（默认） | `--auto` |
| `--code` | 股票代码，逗号分隔 | `--code 600518,600519` |
| `--name` | 公司名称，逗号分隔（可选） | `--name 康美,茅台` |
| `--year` | 年份范围 | `--year 2016-2018` |
| `--period` | 灵活期间（年/季/最近N期） | `--period 2016Q1,2018Q4` 或 `--period 8` |
| `--data-dir` | 财务报表目录 | `--data-dir ./data` |
| `--output` | 输出目录 | `--output ./report` |
| `--charts` | 指定图表（逗号分隔） | `--charts mscore_trend,risk_heatmap` |
| `--no-report` | 不生成文本报告 | `--no-report` |
| `--qoq` | M-Score 环比分析（默认同比） | `--qoq` |
| `--config` | JSON 配置文件路径 | `--config config.json` |

---

## 📊 案例验证

本项目基于 **96 家境内外上市企业**（舞弊/正常 1:1 配比）的财务数据进行验证，涵盖三大经典舞弊案例：

| 案例 | 年份 | 舞弊手法 | 核心检测指标 |
|------|------|---------|------------|
| **安然 (Enron)** | 2001 | SPV 表外隐匿负债 | 净利润 vs 经营现金流背离、M-Score |
| **世通 (WorldCom)** | 2002 | 费用资本化造假 | Benford 定律偏离、TATA 异常 |
| **康美 (Kangmei)** | 2018 | 系统性数据编造 | 存贷双高、12 维度信号雷达图、Z-Score |

### 验证结果摘要

- **M-Score 检测**：舞弊企业平均 M-Score 显著高于 -1.78 操纵阈值
- **12 维信号**：康美药业在多个维度同时触发严重异常（信号总分接近满分）
- **现金流背离**：安然和世通均出现净利润增长但经营现金流为负的典型背离模式
- **全量分析耗时**：单公司全维度分析 < 5 秒（含图表生成）

---

## 📁 输出目录结构

```
output_analysis/
├── audit_report.txt              # 结构化审计文本报告
├── summary_report.txt            # 多公司对比摘要报告
├── summary_metrics.csv           # 汇总指标表
├── summary_mscore.csv            # M-Score 汇总
├── summary_risk.csv              # 风险评分汇总
├── summary_signals.csv           # 舞弊信号汇总
├── 600518_康美药业/
│   ├── metrics.csv               # 单公司指标明细
│   ├── mscore.csv                # M-Score 计算明细
│   ├── risk.csv                  # 风险评估明细
│   ├── signals.csv               # 12 维信号明细
│   ├── cashflow_quality.csv      # 现金流质量评级
│   └── charts/
│       ├── 01_mscore_trend.png
│       ├── 02_mscore_heatmap.png
│       ├── 03_profit_vs_cashflow.png
│       ├── 04_cashflow_quality.png
│       ├── 05_double_high.png
│       ├── 06_financial_ratios.png
│       ├── 07_debt_structure.png
│       ├── 08_risk_heatmap.png
│       ├── 09_signal_radar.png
│       ├── 10_dashboard.png
│       ├── 11_benford.png
│       ├── 12_outliers.png
│       └── 13_stratify.png
└── 600519_贵州茅台/
    └── ...
```

---

## 🔧 核心算法说明

### Beneish M-Score 模型

```
M-Score = -4.84 + 0.92×DSRI + 0.528×GMI + 0.404×AQI + 0.892×SGI
          + 0.115×DEPI - 0.172×SGAI + 4.679×TATA - 0.327×LVGI
```

| 阈值 | 判定 |
|------|------|
| M-Score > -1.49 | 严重操纵嫌疑 |
| M-Score > -1.78 | 操纵嫌疑 |
| M-Score > -2.22 | 灰色区域 |
| M-Score ≤ -2.22 | 安全 |

### 现金流质量评级

| OCF/净利润 | 评级 | 说明 |
|------------|------|------|
| ≥ 1.0 | 优秀 | 利润含金量高 |
| ≥ 0.5 | 良好 | 利润基本可验证 |
| ≥ 0 | 一般 | 需关注经营质量 |
| < 0 | 警示 | 严重背离，舞弊风险高 |

### 综合风险评分体系

| 维度 | 权重 | 说明 |
|------|------|------|
| M-Score | 0-30 | 操纵概率量化 |
| 12 维信号 | 0-30 | 多维度异常汇总 |
| 盈利质量 | 0-15 | OCF/NP 背离程度 |
| 偿债压力 | 0-10 | 负债率与流动比率 |
| 资产质量 | 0-10 | 商誉、减值、应收占比 |
| **总分** | **0-100** | **≥70: 高危 / 50-69: 中危 / <50: 低危** |

---

## 📈 与商业工具对比

| 维度 | ACL | IDEA | Fraud Analyzer |
|------|-----|------|----------------|
| **采购成本** | ~5.8 万元/年 | ~1.3 万元/年 | **0 元（开源）** |
| **M-Score 分析** | ✅ SmartAnalyzer | ❌ | ✅ 完整 8 指标 + 热力图 |
| **现金流质量** | ⚠️ 基础 | ⚠️ 基础 | ✅ 三维评级 + 逐期明细 |
| **多维度信号** | ⚠️ 预置规则 | ❌ | ✅ 12 维度自定义评分 |
| **Benford 检验** | ✅ | ❌ | ✅ MAD + 分布图 |
| **双语财报适配** | ❌ | ❌ | ✅ 中文/英文自动识别 |
| **多公司对比** | ✅ | ⚠️ | ✅ 批量对比 + 热力图 |
| **报告生成** | ✅ PDF | ✅ Word | ✅ TXT + CSV + PNG |
| **AI/ML 扩展** | ❌ | ❌ | ✅ Python 生态原生支持 |

---

## 🔮 未来展望

1. **大模型集成**：探索 LangChain + LLM 的自然语言审计查询 Agent
2. **实时持续监控（CCM）**：基于流处理的 7×24 小时财务数据异常监控
3. **Web 可视化界面**：基于 Streamlit 的交互式审计分析平台
4. **PDF/Word 报告模板**：支持一键生成符合审计准则的标准化工作底稿

---

## 🤝 贡献指南

欢迎提交 Issue 和 Pull Request！请确保：

- 代码遵循 PEP 8 规范
- 新增分析维度需包含对应的单元测试
- 提交信息描述清晰（中文或英文均可）

---

## 📄 许可证

本项目基于 [MIT License](LICENSE) 开源协议发布。

---

## 📚 参考文献

- Beneish, M. D. (1999). The Detection of Earnings Manipulation. *Financial Analysts Journal*, 55(5), 24-36.
- Altman, E. I. (1968). Financial Ratios, Discriminant Analysis and the Prediction of Corporate Bankruptcy. *The Journal of Finance*, 23(4), 589-609.
- Nigrini, M. J. (2012). *Benford's Law: Applications for Forensic Accounting, Auditing, and Fraud Detection*. Wiley.
- 中国证监会行政处罚决定书〔2018〕108号（康美药业）
- SEC v. Enron Corp. (2004); SEC v. WorldCom (2003)

---

> **⚠️ 声明**：本工具仅供学术研究、教育实训和内部审计参考使用，不构成专业审计意见。在实际审计工作中，请遵循相关法律法规、审计准则和职业道德规范。

