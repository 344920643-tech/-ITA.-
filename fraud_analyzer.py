#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=============================================================================
  上市公司财务舞弊标准化分析引擎  v2.0
  Standardized Financial Fraud Detection Engine
=============================================================================

功能:
  1. 自动发现并加载 A 股标准财务报表 CSV
  2. 灵活时间段: 年份范围、精确季度、最近N期
  3. 单公司 / 多公司批量对比
  4. 12 个分析维度: M-Score、现金流质量、存贷双高、盈利持续性、
     资产质量、收入真实性、营运资金、商誉风险、递延税异常、审计意见...
  5. 10 种标准化图表 + 结构化审计报告

用法:
  python fraud_analyzer.py                          # 默认 auto, 全部年份
  python fraud_analyzer.py --year 2016-2018         # auto + 指定年份
  python fraud_analyzer.py --code 600518 --year 2020-2022
  python fraud_analyzer.py --code 600518,600519 --name 康美,茅台 --year 2019-2021

  from fraud_analyzer import FraudAnalyzer
  r = FraudAnalyzer().run(period=('2016','2018'))
  print(r.summary())   # 结构化结果
"""

import pandas as pd
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import seaborn as sns
import os, sys, argparse, textwrap, json, glob
from datetime import datetime
from dataclasses import dataclass, field
from typing import List, Tuple, Dict, Optional, Union
import warnings
warnings.filterwarnings('ignore')

# ============================================================
# 全局样式 & 常量
# ============================================================
plt.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei', 'DejaVu Sans']
plt.rcParams['axes.unicode_minus'] = False
plt.rcParams['figure.dpi'] = 150
plt.rcParams['savefig.dpi'] = 150
plt.rcParams['savefig.bbox'] = 'tight'
if sys.platform == 'win32':
    try: sys.stdout.reconfigure(encoding='utf-8')
    except: pass

PALETTE = ['#E74C3C','#2980B9','#27AE60','#F39C12','#8E44AD','#1ABC9C','#E67E22','#2C3E50']

THRESHOLDS = {
    'mscore': -1.78, 'mscore_grey': -2.22, 'mscore_extreme': -1.49,
    'tata': 0.018, 'receivables_ratio': 0.3, 'debt_ratio': 0.6,
    'debt_ratio_warn': 0.5, 'current_ratio': 1.0, 'quick_ratio': 0.8,
    'ocf_to_np': 0.5, 'cash_to_revenue': 0.8, 'gross_margin_change': 0.3,
    'cash_debt_gap': 3.0,   # 货币资金/有息负债 < 3 为存贷双高
    'goodwill_ratio': 0.2,  # 商誉/净资产 > 20% 为高风险
}

# ============================================================
# 数据结构
# ============================================================
@dataclass
class CompanyConfig:
    code: str; name: str
    income_path: str; balance_path: str; cashflow_path: str

@dataclass
class AnalysisConfig:
    period_start: Optional[str] = None
    period_end: Optional[str] = None
    period_quarters: Optional[List[str]] = None
    period_last_n: Optional[int] = None
    output_dir: str = 'output_analysis'
    generate_report: bool = True
    generate_csv: bool = True
    verbose: bool = True
    mscore_yoy: bool = True
    charts_to_generate: List[str] = field(default_factory=list)


class FraudReport:
    """结构化分析结果"""
    def __init__(self, metrics, mscore, risk, cf_quality, signals, config):
        self.metrics = metrics
        self.mscore = mscore
        self.risk = risk
        self.cf_quality = cf_quality
        self.signals = signals        # 舞弊信号汇总
        self.config = config
        self.companies = sorted(metrics['name'].unique()) if metrics is not None and len(metrics) > 0 else []

    def summary(self) -> str:
        """一行摘要"""
        if self.risk is None or len(self.risk) == 0: return '无数据'
        lines = []
        for _, r in self.risk.sort_values('period').groupby('code'):
            latest = r.iloc[-1]
            lines.append(f"{latest['name']}: 风险{latest['risk_score']:.0f}/100 {latest['risk_level']}")
        return ' | '.join(lines)

    def to_dict(self) -> dict:
        """完整结构化字典"""
        return {
            'companies': self.companies,
            'summary': self.summary(),
            'latest_risk': {r['name']: {'score': int(r['risk_score']), 'level': r['risk_level'],
                           'factors': r['risk_factors']}
                           for _, r in self.risk.sort_values('period').groupby('code') if len(r) > 0
                           for _, r in r.tail(1).iterrows()} if self.risk is not None else {},
            'mscore_avg': {row['name']: round(row['M_Score'], 2)
                          for _, row in self.mscore.iterrows()} if self.mscore is not None else {},
            'signal_counts': self.signals.groupby('name')['total_signals'].sum().to_dict() if self.signals is not None else {},
        }

    def __repr__(self):
        return f'<FraudReport: {self.summary()}>'


# ============================================================
# 核心引擎
# ============================================================
class FraudAnalyzer:
    """财务舞弊标准化分析引擎"""

    def __init__(self):
        self.companies: Dict[str, CompanyConfig] = {}
        self._data: dict = {}
        self._metrics: Optional[pd.DataFrame] = None
        self._mscore: Optional[pd.DataFrame] = None
        self._risk: Optional[pd.DataFrame] = None
        self._cf_quality: Optional[pd.DataFrame] = None
        self._signals: Optional[pd.DataFrame] = None
        self._config: Optional[AnalysisConfig] = None

    # ========== 数据加载 ==========

    def add_company(self, code: str, name: str, income: str, balance: str, cashflow: str):
        self.companies[code] = CompanyConfig(code, name, income, balance, cashflow)
        self._log(f'+ {name}({code})')

    def auto_discover(self, directory: str = '.', codes: List[str] = None):
        """自动发现目录下财务报表。可指定 codes 过滤。"""
        all_csv = glob.glob(os.path.join(directory, '*.csv'))
        income_kw = ['income', '利润表', '利润', '收入']
        exclude_kw = ['balance', 'cash', '资产负债', '现金流', '负债表', '现金']

        found_codes = set()
        for f in all_csv:
            basename = os.path.basename(f).lower()
            if any(kw in basename for kw in exclude_kw): continue
            if not any(kw in basename for kw in income_kw): continue
            stem = os.path.basename(f).replace('.csv', '')
            parts = stem.split('_')
            if len(parts[0]) == 6 and parts[0].isdigit():
                code = parts[0]
                if codes and code not in codes: continue
                name = parts[1] if len(parts) > 1 else code
                found_codes.add(code)

                # 匹配资产负债表
                bal = self._find_pair(directory, code, name, all_csv,
                                      ['balance_sheet', '资产负债表', 'balance', '负债表'])
                cf  = self._find_pair(directory, code, name, all_csv,
                                      ['cash_flow', '现金流量表', 'cash', '现金流'])
                if bal and cf:
                    self.add_company(code, name, f, bal, cf)

        self._log(f'自动发现 {len(self.companies)} 家公司')

    def _find_pair(self, directory, code, name, all_csv, keywords):
        for kw in keywords:
            for f in all_csv:
                basename = os.path.basename(f).lower()
                if basename.startswith(code) and kw in basename:
                    return f
            # 也试带 name 的路径
            candidate = os.path.join(directory, f'{code}_{name}_{kw}.csv')
            if os.path.exists(candidate):
                return candidate
        return None

    # ========== 主流程 ==========

    def run(self, period=None, output_dir: str = 'output_analysis',
            charts: List[str] = None, **kwargs) -> FraudReport:
        """
        period 支持:
          - None / 'all'        → 全部
          - '2016-2018'         → 年份范围
          - ('2016','2018')     → 年份范围元组
          - ['2016Q1',...]      → 精确季度
          - '2016Q1,2017Q2,...' → 逗号分隔季度
          - 8                   → 最近N季度
        """
        if not self.companies:
            self.auto_discover()
        if not self.companies:
            raise ValueError('未找到任何公司数据。请检查目录下的 CSV 文件命名。')

        ps, pe, pq = self._parse_period(period)
        self._config = AnalysisConfig(
            period_start=ps, period_end=pe, period_quarters=pq,
            output_dir=output_dir, charts_to_generate=charts or [], **kwargs
        )
        os.makedirs(output_dir, exist_ok=True)

        self._log(f'\n{"="*55}\n  舞弊分析: {", ".join(c.name for c in self.companies.values())}')
        self._log(f'  期间: {ps or "起始"} ~ {pe or "末尾"} | 输出: {output_dir}\n{"="*55}')

        self._load_all_data()
        self._filter_by_period()
        self._extract_metrics()
        self._log(f'  [1/4] 指标提取: {len(self._metrics)} 条记录')

        self._calc_mscore()
        self._calc_cashflow_quality()
        self._calc_signals()
        self._assess_risk()
        self._log(f'  [2/4] M-Score + 现金流 + 信号: 完成')

        self._log(f'  [3/4] 生成图表 ({len(self._config.charts_to_generate) if self._config.charts_to_generate else 10}张)...')
        self._generate_all_charts()
        self._log(f'  [4/4] 报告 & 导出...')
        if self._config.generate_report:
            self._generate_report()
        if self._config.generate_csv:
            self._export_csv()

        self._log(f'\n  ✓ 完成 → {output_dir}/\n')
        return FraudReport(self._metrics, self._mscore, self._risk,
                          self._cf_quality, self._signals, self._config)

    # ========== 指标提取 (12大维度) ==========

    def _extract_metrics(self):
        records = []
        for code in self.companies:
            inc_df = self._data[code]['income']
            bal_df = self._data[code]['balance']
            cf_df  = self._data[code]['cashflow']

            for _, inc in inc_df.iterrows():
                p = inc['报告日']
                b_rows = bal_df[bal_df['报告日']==p]
                c_rows = cf_df[cf_df['报告日']==p]
                if b_rows.empty or c_rows.empty: continue
                b = b_rows.iloc[0]; c = c_rows.iloc[0]

                rev   = self._sf(inc.get('营业收入',0)) or 1
                npv   = self._sf(inc.get('净利润',0))
                ta    = self._sf(b.get('资产总计',0)) or 1
                cl    = self._sf(b.get('流动负债合计',0)) or 1
                ocf   = self._sf(c.get('经营活动产生的现金流量净额',0))
                icf   = self._sf(c.get('投资活动产生的现金流量净额',0))

                # 基础字段
                r = {
                    'code':code, 'name':self.companies[code].name, 'period':p,
                    # 利润表
                    'revenue':rev, 'operating_cost':self._sf(inc.get('营业成本',0)),
                    'selling_expense':self._sf(inc.get('销售费用',0)),
                    'admin_expense':self._sf(inc.get('管理费用',0)),
                    'rd_expense':self._sf(inc.get('研发费用',0)),
                    'financial_expense':self._sf(inc.get('财务费用',0)),
                    'investment_income':self._sf(inc.get('投资收益',0)),
                    'operating_profit':self._sf(inc.get('营业利润',0)),
                    'total_profit':self._sf(inc.get('利润总额',0)),
                    'income_tax':self._sf(inc.get('所得税费用',0)),
                    'net_profit':npv, 'eps':self._sf(inc.get('基本每股收益',0)),
                    'parent_np':self._sf(inc.get('归属于母公司所有者的净利润',0)),
                    'asset_impairment':self._sf(inc.get('资产减值损失',0)) + self._sf(inc.get('信用减值损失',0)),
                    # 资产负债表
                    'cash':self._sf(b.get('货币资金',0)),
                    'receivables':self._sf(b.get('应收账款',0)) + self._sf(b.get('应收票据',0)),
                    'other_receivables':self._sf(b.get('其他应收款',0)) + self._sf(b.get('其他应收款(合计)',0)),
                    'inventory':self._sf(b.get('存货',0)),
                    'current_assets':self._sf(b.get('流动资产合计',0)),
                    'fixed_assets':self._sf(b.get('固定资产净额',0)),
                    'intangible_assets':self._sf(b.get('无形资产',0)),
                    'goodwill':self._sf(b.get('商誉',0)),
                    'total_assets':ta, 'current_liabilities':cl,
                    'short_debt':self._sf(b.get('短期借款',0)),
                    'long_debt':self._sf(b.get('长期借款',0)),
                    'total_liabilities':self._sf(b.get('负债合计',0)),
                    'total_equity':self._sf(b.get('所有者权益(或股东权益)合计',0)),
                    'retained_earnings':self._sf(b.get('未分配利润',0)),
                    'paid_capital':self._sf(b.get('实收资本(或股本)',0)),
                    'deferred_tax_asset':self._sf(b.get('递延所得税资产',0)),
                    # 现金流量表
                    'ocf':ocf, 'icf':icf,
                    'fcf_fin':self._sf(c.get('筹资活动产生的现金流量净额',0)),
                    'sales_cash':self._sf(c.get('销售商品、提供劳务收到的现金',0)),
                    'cash_end':self._sf(c.get('期末现金及现金等价物余额',0)),
                    # 审计意见
                    'audited': 1 if str(inc.get('是否审计','')).strip() in ('是','1','yes','true') else 0,
                }

                eq = r['total_equity'] or 1
                tl = r['total_liabilities'] or 1
                # === 维度1: 盈利能力 ===
                r['gross_margin']      = (rev - r['operating_cost']) / rev
                r['net_margin']        = npv / rev
                r['roa']               = npv / ta
                r['roe']               = npv / eq
                r['ebit_margin']       = (r['total_profit'] + r['financial_expense']) / rev

                # === 维度2: 收入质量 ===
                r['cash_to_revenue']   = r['sales_cash'] / rev
                r['receivables_ratio'] = r['receivables'] / rev
                r['revenue_quality']   = min(r['cash_to_revenue'], 1.5) * (1 - min(r['receivables_ratio'], 0.8))

                # === 维度3: 盈利现金含量 ===
                r['ocf_to_np']  = ocf / npv if abs(npv) > 1e6 else np.nan
                r['tata']       = (npv - ocf) / ta
                r['fcf']        = ocf + icf  # 企业自由现金流
                r['fcf_to_np']  = r['fcf'] / npv if abs(npv) > 1e6 else np.nan

                # === 维度4: 存贷双高 ===
                interest_debt = r['short_debt'] + r['long_debt']
                r['cash_debt_ratio'] = r['cash'] / max(interest_debt, 1)
                r['financial_cost_pct'] = abs(r['financial_expense']) / max(r['cash'], 1)
                r['double_high_score'] = (1 if r['cash_debt_ratio'] < THRESHOLDS['cash_debt_gap'] else 0) + \
                                        (1 if r['financial_cost_pct'] > 0.03 else 0)

                # === 维度5: 负债结构 ===
                r['debt_ratio']        = r['total_liabilities'] / ta
                r['current_ratio']     = r['current_assets'] / cl
                qa = max(r['current_assets'] - r['inventory'], 0)
                r['quick_ratio']       = qa / cl if qa > 0 else 0
                r['equity_ratio']      = eq / ta
                r['short_debt_ratio']  = r['short_debt'] / max(interest_debt, 1)

                # === 维度6: 营运效率 ===
                r['asset_turnover']    = rev / ta
                r['inventory_ratio']   = r['inventory'] / rev
                r['inventory_turnover'] = r['operating_cost'] / max(r['inventory'], 1)
                r['fixed_asset_turnover'] = rev / max(r['fixed_assets'], 1)

                # === 维度7: 商誉风险 ===
                r['goodwill_ratio']    = r['goodwill'] / max(eq, 1)

                # === 维度8: 其他应收款风险 (关联方资金占用代理变量) ===
                r['other_recv_ratio']  = r['other_receivables'] / ta

                # === 维度9: 递延所得税异常 ===
                r['deferred_tax_ratio'] = r['deferred_tax_asset'] / ta

                # === 维度10: 资产减值异常 ===
                r['impairment_ratio']  = abs(r['asset_impairment']) / max(abs(r['operating_profit']), 1)

                # === 维度11: Altman Z-Score ===
                wc = r['current_assets'] - r['current_liabilities']
                x1 = (wc / ta) * 100
                x2 = (r['retained_earnings'] / ta) * 100
                x3 = ((r['total_profit'] + r['financial_expense']) / ta) * 100
                x4 = (eq / tl) * 100 if tl > 0 else 100
                x5 = rev / ta
                r['altman_z'] = 0.012*x1 + 0.014*x2 + 0.033*x3 + 0.006*x4 + 0.999*x5

                # === 维度12: 盈利持续性 (波动率, 需跨期计算, 先占位) ===
                r['profit_volatility'] = np.nan

                records.append(r)

        self._metrics = pd.DataFrame(records).sort_values(['code','period']).reset_index(drop=True)

        # 计算盈利持续性 (滚动4期标准差)
        for code in self.companies:
            mask = self._metrics['code'] == code
            idxs = self._metrics[mask].index
            np_series = self._metrics.loc[mask, 'net_profit'].values
            vol = pd.Series(np_series, index=idxs).rolling(4, min_periods=2).std()
            for idx in idxs:
                if idx in vol.index and not pd.isna(vol[idx]):
                    avg_np = abs(self._metrics.loc[mask, 'net_profit']).mean() or 1
                    self._metrics.at[idx, 'profit_volatility'] = vol[idx] / avg_np

    # ========== M-Score ==========

    def _calc_mscore(self):
        results = []
        for code in self.companies:
            sub = self._metrics[self._metrics['code']==code].sort_values('period')
            for _, t in sub.iterrows():
                p = t['period']
                if len(p) < 8: continue
                prev_p = f"{int(p[:4])-1}{p[4:]}"
                prev = sub[sub['period']==prev_p]
                if prev.empty: continue
                t1 = prev.iloc[0]
                rev, rev1 = max(abs(t['revenue']),1), max(abs(t1['revenue']),1)
                ta_t, ta1 = max(abs(t['total_assets']),1), max(abs(t1['total_assets']),1)
                dsri = ((t['receivables']/rev)/(t1['receivables']/rev1)) if t1['receivables']>0 else 1.0
                gm, gm1 = (rev-t['operating_cost'])/rev, (rev1-t1['operating_cost'])/rev1
                gmi = gm1/gm if gm!=0 else 1.0
                nc, nc1 = ta_t-t['current_assets'], ta1-t1['current_assets']
                aqi = (nc/ta_t)/(nc1/ta1) if nc1>0 else 1.0
                sgi = rev/rev1
                dep_t, dep_t1 = t['operating_cost']+t['admin_expense'], t1['operating_cost']+t1['admin_expense']
                denom = max(abs(t['fixed_assets']+t['operating_cost']),1)
                denom1 = max(abs(t1['fixed_assets']+t1['operating_cost']),1)
                depi = (dep_t1/denom1)/(dep_t/denom) if dep_t>0 else 1.0; depi = max(min(depi,3),0.3)
                sga, sga1 = t['selling_expense']+t['admin_expense'], t1['selling_expense']+t1['admin_expense']
                sgai = (sga/rev)/(sga1/rev1) if sga1>0 else 1.0
                lev, lev1 = t['total_liabilities']/ta_t, t1['total_liabilities']/ta1
                lvgi = lev/lev1 if lev1!=0 else 1.0
                tata = (t['net_profit']-t['ocf'])/ta_t
                ms = (-4.84 + 0.92*dsri + 0.528*gmi + 0.404*aqi + 0.892*sgi
                      + 0.115*depi - 0.172*sgai + 4.679*tata - 0.327*lvgi)
                results.append({
                    'code':code, 'name':t['name'], 'period':p,
                    'DSRI':round(dsri,4), 'GMI':round(gmi,4), 'AQI':round(aqi,4),
                    'SGI':round(sgi,4), 'DEPI':round(depi,4), 'SGAI':round(sgai,4),
                    'LVGI':round(lvgi,4), 'TATA':round(tata,4),
                    'M_Score':round(ms,4), 'fraud_flag': 1 if ms > THRESHOLDS['mscore'] else 0,
                })
        self._mscore = pd.DataFrame(results)

    # ========== 现金流质量 ==========

    def _calc_cashflow_quality(self):
        records = []
        for _, r in self._metrics.iterrows():
            o2n = r['ocf_to_np']
            if pd.isna(o2n): q = 'N/A'
            elif o2n >= 1.0: q = '优秀'
            elif o2n >= 0.5: q = '良好'
            elif o2n >= 0: q = '一般'
            else: q = '警示'
            records.append({
                'code':r['code'], 'name':r['name'], 'period':r['period'],
                'net_profit':r['net_profit'], 'ocf':r['ocf'],
                'ocf_ratio':o2n, 'cash_sales_ratio':r['cash_to_revenue'],
                'free_cash_flow':r['fcf'], 'quality':q,
            })
        self._cf_quality = pd.DataFrame(records)

    # ========== 舞弊信号汇总 ==========

    def _calc_signals(self):
        """12维度舞弊信号汇总"""
        records = []
        for _, r in self._metrics.iterrows():
            signals = {}
            # 每个维度 0-2 分
            signals['存贷双高']        = min(r['double_high_score'], 2)
            signals['OCF_NP背离']     = 2 if (not pd.isna(r['ocf_to_np']) and r['ocf_to_np'] < 0) else (1 if (not pd.isna(r['ocf_to_np']) and r['ocf_to_np'] < 0.3) else 0)
            signals['TATA过高']       = 2 if r['tata'] > 0.036 else (1 if r['tata'] > 0.018 else 0)
            signals['应收占比高']      = 2 if r['receivables_ratio'] > 0.6 else (1 if r['receivables_ratio'] > 0.3 else 0)
            signals['收入收现比低']    = 2 if r['cash_to_revenue'] < 0.7 else (1 if r['cash_to_revenue'] < 0.85 else 0)
            signals['负债率过高']      = 2 if r['debt_ratio'] > 0.8 else (1 if r['debt_ratio'] > 0.6 else 0)
            signals['流动比率低']      = 2 if r['current_ratio'] < 0.8 else (1 if r['current_ratio'] < 1.0 else 0)
            signals['商誉风险']        = 2 if r['goodwill_ratio'] > 0.3 else (1 if r['goodwill_ratio'] > 0.2 else 0)
            signals['其他应收异常']    = 2 if r['other_recv_ratio'] > 0.1 else (1 if r['other_recv_ratio'] > 0.05 else 0)
            signals['减值异常']        = 2 if r['impairment_ratio'] > 0.5 else (1 if r['impairment_ratio'] > 0.2 else 0)
            signals['Z_Score风险']    = 2 if r['altman_z'] < 1.81 else (1 if r['altman_z'] < 2.99 else 0)
            signals['未审计']          = 1 if r['audited'] == 0 else 0

            total = sum(signals.values())
            max_score = len(signals) * 2
            records.append({
                'code':r['code'], 'name':r['name'], 'period':r['period'],
                'total_signals': total, 'max_signals': max_score,
                'signal_pct': total / max_score,
                **{f'sig_{k}': v for k, v in signals.items()},
            })
        self._signals = pd.DataFrame(records)

    # ========== 综合风险评估 ==========

    def _assess_risk(self):
        records = []
        for code in self.companies:
            sub = self._metrics[self._metrics['code']==code].sort_values('period')
            ms_sub = self._mscore[self._mscore['code']==code] if self._mscore is not None else pd.DataFrame()
            sig_sub = self._signals[self._signals['code']==code] if self._signals is not None else pd.DataFrame()

            for _, r in sub.iterrows():
                score, factors = 0, []
                # M-Score (0-30)
                mr = ms_sub[ms_sub['period']==r['period']]
                if len(mr) > 0:
                    ms = mr.iloc[0]['M_Score']
                    if ms > THRESHOLDS['mscore_extreme']: score += 30; factors.append(f'M-Score极高({ms:.2f})')
                    elif ms > THRESHOLDS['mscore']: score += 20; factors.append(f'M-Score偏高({ms:.2f})')
                    elif ms > THRESHOLDS['mscore_grey']: score += 8; factors.append(f'M-Score灰色({ms:.2f})')

                # 信号分 (0-30)
                sr = sig_sub[sig_sub['period']==r['period']]
                if len(sr) > 0:
                    sig_score = min(sr.iloc[0]['total_signals'] / max(sr.iloc[0]['max_signals'], 1) * 30, 30)
                    score += sig_score
                    if sr.iloc[0]['total_signals'] >= 6:
                        factors.append(f'多维度信号异常({sr.iloc[0]["total_signals"]}项)')

                # 盈利质量 (0-15)
                if abs(r['net_profit']) > 1e6 and not pd.isna(r['ocf_to_np']):
                    if r['ocf_to_np'] < 0: score += 15; factors.append('OCF/NP背离')
                    elif r['ocf_to_np'] < 0.3: score += 10
                    elif r['ocf_to_np'] < 0.7: score += 4

                # 负债 (0-10)
                if r['debt_ratio'] > 0.8: score += 10; factors.append(f'负债率极高({r["debt_ratio"]:.0%})')
                elif r['debt_ratio'] > 0.6: score += 5

                # 应收 (0-10)
                if r['receivables_ratio'] > 1.0: score += 10; factors.append(f'应收极高({r["receivables_ratio"]:.1f})')
                elif r['receivables_ratio'] > 0.5: score += 5

                # 毛利率波动 (0-5)
                prev = sub[sub['period'] < r['period']]
                if len(prev) > 0:
                    pg = prev.iloc[-1]['gross_margin']
                    if pg != 0 and abs(r['gross_margin']-pg)/abs(pg) > 0.3:
                        score += 5; factors.append(f'毛利率异常波动')

                level = ('🔴 高风险' if score >= 55 else '🟠 中高风险' if score >= 30
                        else '🟡 中等风险' if score >= 12 else '🟢 低风险')

                records.append({
                    'code':code, 'name':r['name'], 'period':r['period'],
                    'risk_score': min(int(score), 100), 'risk_level': level,
                    'risk_factors': '; '.join(factors) if factors else '无明显风险信号',
                    'debt_ratio': r['debt_ratio'], 'net_margin': r['net_margin'],
                    'ocf_to_profit': r['ocf_to_np'],
                })
        self._risk = pd.DataFrame(records)

    # ========== 可视化 (10张图) ==========

    def _colors(self): return {c: PALETTE[i%len(PALETTE)] for i,c in enumerate(self.companies)}

    def _generate_all_charts(self):
        charts = [
            ('01_mscore_trend', self._plt_mscore),
            ('02_mscore_heatmap', self._plt_mscore_heatmap),
            ('03_profit_vs_cashflow', self._plt_profit_cf),
            ('04_cashflow_quality', self._plt_cf_quality),
            ('05_double_high', self._plt_double_high),
            ('06_financial_ratios', self._plt_ratios),
            ('07_debt_structure', self._plt_debt),
            ('08_risk_heatmap', self._plt_risk_heatmap),
            ('09_signal_radar', self._plt_signal_radar),
            ('10_dashboard', self._plt_dashboard),
        ]
        cfg = self._config
        need = set(cfg.charts_to_generate) if cfg.charts_to_generate else set()
        for name, func in charts:
            short = name[3:]  # strip 'XX_'
            if not need or short in need:
                try:
                    func(os.path.join(cfg.output_dir, f'{name}.png'))
                    self._log(f'    ✓ {name}.png')
                except Exception as e:
                    self._log(f'    ✗ {name}: {e}')

    def _plt_mscore(self, path):
        fig, ax = plt.subplots(figsize=(14,7))
        colors = self._colors()
        for code in self.companies:
            s = self._mscore[self._mscore['code']==code].sort_values('period')
            if s.empty: continue
            ax.plot(s['period'],s['M_Score'],'o-',color=colors[code],lw=2.5,ms=8,label=s.iloc[0]['name'])
            ax.fill_between(range(len(s)),s['M_Score'],alpha=0.08,color=colors[code])
        ax.axhline(y=THRESHOLDS['mscore'],color='#C0392B',ls='--',lw=2,alpha=0.7,label=f'操纵阈值({THRESHOLDS["mscore"]})')
        ax.axhline(y=THRESHOLDS['mscore_grey'],color='#F39C12',ls=':',lw=1.5,alpha=0.5)
        ax.set_xlabel('报告期'); ax.set_ylabel('M-Score')
        ax.set_title('Beneish M-Score 趋势',fontsize=14,fontweight='bold')
        ax.legend(); ax.grid(True,alpha=0.3); ax.tick_params(axis='x',rotation=45)
        plt.tight_layout(); plt.savefig(path,dpi=150,facecolor='white'); plt.close()

    def _plt_mscore_heatmap(self, path):
        inds = ['DSRI','GMI','AQI','SGI','DEPI','SGAI','LVGI','TATA']
        n = len(self.companies)
        fig, axes = plt.subplots(1,max(n,1),figsize=(8*n+4,7))
        if n==1: axes=[axes]
        colors = self._colors()
        for idx,code in enumerate(self.companies):
            s = self._mscore[self._mscore['code']==code].sort_values('period')
            if s.empty: continue
            m = np.clip(s[inds].values.T,0,3)
            axes[idx].imshow(m,aspect='auto',cmap='RdYlGn_r',vmin=0.5,vmax=2.0)
            axes[idx].set_xticks(range(len(s))); axes[idx].set_xticklabels([p[:6] for p in s['period']],rotation=45,fontsize=8)
            axes[idx].set_yticks(range(len(inds))); axes[idx].set_yticklabels(inds)
            axes[idx].set_title(s.iloc[0]['name'],fontweight='bold')
            for i in range(len(inds)):
                for j in range(len(s)):
                    v=m[i,j]; axes[idx].text(j,i,f'{v:.2f}',ha='center',va='center',fontsize=6,
                        color='white' if v>1.5 or v<0.7 else 'black',fontweight='bold')
        fig.suptitle('M-Score 八大指标热力图',fontsize=14,fontweight='bold')
        plt.tight_layout(); plt.savefig(path,dpi=150,facecolor='white'); plt.close()

    def _plt_profit_cf(self, path):
        n = len(self.companies)
        fig, axes = plt.subplots(1,max(n,1),figsize=(8*n,6))
        if n==1: axes=[axes]
        colors = self._colors()
        for idx,code in enumerate(self.companies):
            ax=axes[idx]; s=self._metrics[self._metrics['code']==code].sort_values('period')
            x=range(len(s)); npb=s['net_profit'].values/1e8; ocb=s['ocf'].values/1e8
            ax.fill_between(x,0,npb,alpha=0.3,color=colors[code],label='净利润')
            ax.plot(x,npb,'o-',color=colors[code],lw=2)
            ax.fill_between(x,0,ocb,alpha=0.5,color=PALETTE[3],label='经营CF')
            ax.plot(x,ocb,'s-',color=PALETTE[3],lw=2)
            ax.axhline(y=0,color='black',lw=0.5)
            ax.set_xticks(x); ax.set_xticklabels([p[:6] for p in s['period']],rotation=45,fontsize=7)
            ax.set_ylabel('亿元'); ax.set_title(s.iloc[0]['name'],fontweight='bold')
            ax.legend(fontsize=9); ax.grid(True,alpha=0.3)
        fig.suptitle('净利润 vs 经营现金流',fontsize=14,fontweight='bold')
        plt.tight_layout(); plt.savefig(path,dpi=150,facecolor='white'); plt.close()

    def _plt_cf_quality(self, path):
        fig, axes = plt.subplots(1,3,figsize=(20,6))
        colors=self._colors()
        for ax,col,title,threshold in [
            (axes[0],'ocf_to_np','OCF/净利润',1.0),
            (axes[1],'cash_to_revenue','销售收现比',1.0),
            (axes[2],'tata','TATA (应计/总资产)',THRESHOLDS['tata'])]:
            for code in self.companies:
                s=self._metrics[self._metrics['code']==code].sort_values('period')
                vals=s[col].values
                if col=='ocf_to_np': vals=np.clip(vals,-3,5)
                ax.plot(range(len(s)),vals,'o-',color=colors[code],lw=2,ms=6,label=s.iloc[0]['name'])
            if threshold: ax.axhline(y=threshold,color='#C0392B' if col!='cash_to_revenue' else '#27AE60',ls='--',lw=1.5,alpha=0.7)
            ax.set_xticks(range(len(s))); ax.set_xticklabels([p[:6] for p in s['period']],rotation=45,fontsize=7)
            ax.set_title(title,fontweight='bold'); ax.legend(fontsize=8); ax.grid(True,alpha=0.3)
        fig.suptitle('现金流质量三维分析',fontsize=14,fontweight='bold')
        plt.tight_layout(); plt.savefig(path,dpi=150,facecolor='white'); plt.close()

    def _plt_double_high(self, path):
        """存贷双高专项图"""
        n=len(self.companies)
        fig,axes=plt.subplots(1,max(n,1),figsize=(8*n,6))
        if n==1: axes=[axes]
        colors=self._colors()
        for idx,code in enumerate(self.companies):
            ax=axes[idx]; s=self._metrics[self._metrics['code']==code].sort_values('period')
            x=range(len(s))
            cash_b=s['cash'].values/1e8
            debt_b=(s['short_debt'].values+s['long_debt'].values)/1e8
            ax.fill_between(x,0,cash_b,alpha=0.3,color=colors[code],label='货币资金')
            ax.plot(x,cash_b,'o-',color=colors[code],lw=2.5,ms=7)
            ax.plot(x,debt_b,'s--',color=PALETTE[0],lw=2,ms=6,alpha=0.7,label='有息负债')
            for i in range(len(s)):
                if s.iloc[i]['double_high_score']>=2:
                    ax.annotate('🚨',(i,max(cash_b[i],debt_b[i])),fontsize=14,ha='center')
            ax.set_xticks(x); ax.set_xticklabels([p[:6] for p in s['period']],rotation=45,fontsize=7)
            ax.set_ylabel('亿元'); ax.set_title(f'{s.iloc[0]["name"]} 存贷双高检测',fontweight='bold')
            ax.legend(fontsize=9); ax.grid(True,alpha=0.3)
        fig.suptitle('存贷双高分析 (现金+借款双高 = 舞弊红旗)',fontsize=14,fontweight='bold')
        plt.tight_layout(); plt.savefig(path,dpi=150,facecolor='white'); plt.close()

    def _plt_ratios(self, path):
        ratios=[('gross_margin','毛利率'),('net_margin','净利率'),('roe','ROE'),
                ('debt_ratio','资产负债率'),('current_ratio','流动比率'),('receivables_ratio','应收/营收')]
        fig,axes=plt.subplots(3,2,figsize=(15,14))
        colors=self._colors()
        for idx,(col,title) in enumerate(ratios):
            ax=axes[idx//2,idx%2]
            for code in self.companies:
                s=self._metrics[self._metrics['code']==code].sort_values('period')
                ax.plot(range(len(s)),s[col],'o-',color=colors[code],lw=2,ms=6,label=s.iloc[0]['name'])
            ax.set_xticks(range(len(s))); ax.set_xticklabels([p[:6] for p in s['period']],rotation=45,fontsize=7)
            ax.set_title(title,fontweight='bold'); ax.legend(fontsize=8); ax.grid(True,alpha=0.3)
        fig.suptitle('关键财务比率',fontsize=14,fontweight='bold')
        plt.tight_layout(); plt.savefig(path,dpi=150,facecolor='white'); plt.close()

    def _plt_debt(self, path):
        n=len(self.companies)
        fig,axes=plt.subplots(1,max(n,1),figsize=(8*n,6))
        if n==1: axes=[axes]
        colors=self._colors()
        for idx,code in enumerate(self.companies):
            ax=axes[idx]; s=self._metrics[self._metrics['code']==code].sort_values('period')
            x=range(len(s)); w=0.35
            eq=s['total_equity'].values/1e8; liab=s['total_liabilities'].values/1e8
            ax.bar(x,eq,w,label='权益',color='#27AE60',alpha=0.8,edgecolor='white')
            ax.bar(x,liab,w,bottom=eq,label='负债',color='#E74C3C',alpha=0.8,edgecolor='white')
            for i in range(len(s)):
                ax.text(i,eq[i]+liab[i],f'{s.iloc[i]["debt_ratio"]:.0%}',ha='center',fontsize=7,fontweight='bold')
            ax.set_xticks(x); ax.set_xticklabels([p[:6] for p in s['period']],rotation=45,fontsize=7)
            ax.set_title(s.iloc[0]['name'],fontweight='bold'); ax.legend()
        fig.suptitle('资产负债结构',fontsize=14,fontweight='bold')
        plt.tight_layout(); plt.savefig(path,dpi=150,facecolor='white'); plt.close()

    def _plt_risk_heatmap(self, path):
        if self._risk is None or self._risk.empty: return
        pivot={}
        for code in self.companies:
            s=self._risk[self._risk['code']==code].sort_values('period')
            pivot[self.companies[code].name]=s.set_index('period')['risk_score']
        pv=pd.DataFrame(pivot)
        annual=[p for p in pv.index if len(p)>=6 and p[4:6]=='12']
        if len(annual)<2: annual=[p for i,p in enumerate(pv.index) if i%4==0]
        pv=pv.loc[[p for p in annual if p in pv.index]]; data=pv.values.T
        if data.size==0: return
        fig,ax=plt.subplots(figsize=(12,5))
        im=ax.imshow(data,aspect='auto',cmap='RdYlGn_r',vmin=0,vmax=100)
        ax.set_xticks(range(data.shape[1])); ax.set_xticklabels([p[:4] for p in pv.index])
        ax.set_yticks(range(data.shape[0])); ax.set_yticklabels(pv.columns,fontweight='bold')
        for i in range(data.shape[0]):
            for j in range(data.shape[1]):
                if not np.isnan(data[i,j]):
                    ax.text(j,i,f'{data[i,j]:.0f}',ha='center',va='center',fontweight='bold',
                           color='white' if data[i,j]>50 else 'black')
        plt.colorbar(im,ax=ax,shrink=0.85).set_label('风险评分')
        ax.set_title('综合舞弊风险评估',fontsize=14,fontweight='bold')
        plt.tight_layout(); plt.savefig(path,dpi=150,facecolor='white'); plt.close()

    def _plt_signal_radar(self, path):
        """12维度信号雷达图"""
        if self._signals is None: return
        sig_cols = [c for c in self._signals.columns if c.startswith('sig_')]
        labels = [c[4:] for c in sig_cols]
        n_angles = len(labels)
        angles = np.linspace(0,2*np.pi,n_angles,endpoint=False).tolist()
        angles += angles[:1]

        fig,ax=plt.subplots(figsize=(10,10),subplot_kw=dict(polar=True))
        colors=self._colors()
        for code in self.companies:
            s=self._signals[self._signals['code']==code]
            if s.empty: continue
            latest=s.sort_values('period').iloc[-1]
            vals=[latest[c] for c in sig_cols]
            vals += vals[:1]
            ax.fill(angles,vals,alpha=0.15,color=colors[code])
            ax.plot(angles,vals,'o-',lw=2,ms=6,color=colors[code],label=latest['name'])
        ax.set_xticks(angles[:-1]); ax.set_xticklabels(labels,fontsize=9)
        ax.set_ylim(0,2.5); ax.set_title('12维度舞弊信号雷达图\n(0=正常, 2=严重)',fontsize=14,fontweight='bold',pad=20)
        ax.legend(loc='upper right',bbox_to_anchor=(1.3,1.1))
        plt.tight_layout(); plt.savefig(path,dpi=150,facecolor='white'); plt.close()

    def _plt_dashboard(self, path):
        n=len(self.companies)
        fig=plt.figure(figsize=(20,6+4*n))
        gs=fig.add_gridspec(2+n,3,hspace=0.4,wspace=0.35)
        colors=self._colors()

        ax1=fig.add_subplot(gs[0,:2])
        for code in self.companies:
            s=self._mscore[self._mscore['code']==code].sort_values('period')
            if s.empty: continue
            ax1.plot(s['period'],s['M_Score'],'o-',color=colors[code],lw=2,ms=7,label=s.iloc[0]['name'])
        ax1.axhline(y=THRESHOLDS['mscore'],color='#C0392B',ls='--',lw=2,alpha=0.7)
        ax1.set_title('M-Score',fontweight='bold'); ax1.legend(fontsize=8); ax1.grid(True,alpha=0.3); ax1.tick_params(axis='x',rotation=45,labelsize=7)

        ax2=fig.add_subplot(gs[0,2])
        risks={}
        for code in self.companies:
            s=self._risk[self._risk['code']==code].sort_values('period')
            if not s.empty: risks[self.companies[code].name]=s.iloc[-1]['risk_score']
        ax2.barh(range(len(risks)),list(risks.values()),color=[colors[c] for c in self.companies],height=0.4,edgecolor='white')
        ax2.set_yticks(range(len(risks))); ax2.set_yticklabels(list(risks.keys()))
        ax2.set_xlim(0,100); ax2.set_title('风险评分',fontweight='bold')
        for i,(n,sc) in enumerate(risks.items()): ax2.text(sc+2,i,f'{sc:.0f}',va='center',fontweight='bold')

        ax3=fig.add_subplot(gs[1,:2])
        for code in self.companies:
            s=self._metrics[self._metrics['code']==code].sort_values('period')
            ax3.plot(range(len(s)),s['net_profit']/1e8,'o-',color=colors[code],lw=2,ms=5,alpha=0.7,label=f'{s.iloc[0]["name"]}-NP')
            ax3.plot(range(len(s)),s['ocf']/1e8,'s--',color=colors[code],lw=1.5,ms=5,alpha=0.4,label=f'{s.iloc[0]["name"]}-OCF')
        ax3.axhline(y=0,color='black',lw=0.5)
        ax3.set_title('净利润 vs 经营CF (亿元)',fontweight='bold'); ax3.legend(fontsize=7,ncol=2); ax3.grid(True,alpha=0.3)

        ax4=fig.add_subplot(gs[1,2])
        for code in self.companies:
            s=self._metrics[self._metrics['code']==code].sort_values('period')
            ax4.plot(s['period'],[d*100 for d in s['debt_ratio']],'o-',color=colors[code],lw=2,ms=5,label=s.iloc[0]['name'])
        ax4.axhline(y=60,color='#F39C12',ls='--',alpha=0.6)
        ax4.set_title('资产负债率 (%)',fontweight='bold'); ax4.legend(fontsize=8); ax4.grid(True,alpha=0.3); ax4.tick_params(axis='x',rotation=45,labelsize=7)

        ax5=fig.add_subplot(gs[2:,:]); ax5.axis('off')
        tdata=[]
        for code in self.companies:
            s=self._metrics[self._metrics['code']==code].sort_values('period')
            ms_s=self._mscore[self._mscore['code']==code]
            if s.empty: continue
            lt=s.iloc[-1]; ml=ms_s[ms_s['period']==lt['period']]
            mv=f'{ml.iloc[0]["M_Score"]:.2f}' if len(ml)>0 else 'N/A'
            mf=ml.iloc[0]['fraud_flag'] if len(ml)>0 else 0
            ocn=f'{lt["ocf_to_np"]:.2f}' if not pd.isna(lt.get('ocf_to_np',np.nan)) else 'N/A'
            tdata.append([lt['name'],f'{lt["revenue"]/1e8:.0f}亿',f'{lt["gross_margin"]:.1%}',f'{lt["net_margin"]:.1%}',
                         f'{lt["debt_ratio"]:.1%}',f'{lt["current_ratio"]:.2f}',f'{lt["receivables_ratio"]:.2f}',
                         ocn,mv,'⚠️' if mf==1 else '✓'])
        cols=['公司','营收','毛利率','净利率','负债率','流动比','应收/营收','OCF/NP','M-Score','警报']
        tbl=ax5.table(cellText=tdata,colLabels=cols,cellLoc='center',loc='center',colColours=['#2C3E50']*len(cols))
        tbl.auto_set_font_size(False); tbl.set_fontsize(9); tbl.scale(1.0,1.5)
        for k,c in tbl.get_celld().items():
            c.set_edgecolor('#BDC3C7')
            if k[0]==0: c.set_text_props(color='white',fontweight='bold'); c.set_facecolor('#2C3E50')
            elif k[1]==9 and '⚠️' in str(c.get_text()): c.set_facecolor('#FADBD8')
            elif k[0]%2==1: c.set_facecolor('#FDEBD0')
        fig.suptitle('综合分析大屏',fontsize=16,fontweight='bold',y=0.995)
        plt.tight_layout()
        plt.savefig(path,dpi=200,facecolor='white'); plt.close()

    # ========== 报告 & 导出 ==========

    def _generate_report(self):
        path = os.path.join(self._config.output_dir, 'audit_report.txt')
        B = '='*68; L = '-'*68
        with open(path, 'w', encoding='utf-8') as f:
            f.write(f'{B}\n')
            f.write(f'  上市公司财务舞弊审计报告\n')
            f.write(f'{B}\n\n')
            f.write(f'生成时间: {datetime.now().strftime("%Y-%m-%d %H:%M")}\n')
            f.write(f'分析公司: {len(self.companies)} 家 (')
            f.write(', '.join(f'{c.name}({c.code})' for c in self.companies.values()))
            f.write(')\n')
            if self._config.period_start:
                f.write(f'分析期间: {self._config.period_start} ~ {self._config.period_end}\n')
            f.write(f'数据记录: {len(self._metrics)} 条\n')
            # 各公司期间
            for code in self.companies:
                s = self._metrics[self._metrics['code']==code]
                if len(s) > 0:
                    periods = sorted(s['period'].unique())
                    f.write(f'  {s.iloc[0]["name"]}: {periods[0]} ~ {periods[-1]} ({len(periods)}期)\n')
            f.write('\n')

            # ---- 一、Beneish M-Score ----
            f.write(f'{L}\n一、Beneish M-Score 财务操纵检测\n{L}\n\n')
            f.write('模型: M-Score = -4.84 + 0.92*DSRI + 0.528*GMI + 0.404*AQI\n')
            f.write('       + 0.892*SGI + 0.115*DEPI - 0.172*SGAI + 4.679*TATA - 0.327*LVGI\n')
            f.write('判定: M-Score > -1.78 = 操纵嫌疑 | > -1.49 = 严重嫌疑 | < -2.22 = 安全\n\n')

            for code in self.companies:
                s = self._mscore[self._mscore['code']==code]
                if s.empty:
                    f.write(f'  [{self.companies[code].name}] 无 M-Score 数据 (需要至少2年同比数据)\n\n')
                    continue
                name = s.iloc[0]['name']; fl = s['fraud_flag'].sum()
                avg_ms = s['M_Score'].mean()
                level = ('严重嫌疑' if avg_ms > THRESHOLDS['mscore_extreme'] else
                        '操纵嫌疑' if avg_ms > THRESHOLDS['mscore'] else
                        '灰色区域' if avg_ms > THRESHOLDS['mscore_grey'] else '安全')
                f.write(f'  [{name}] ({code})\n')
                f.write(f'    M-Score 均值: {avg_ms:.2f} ({level})\n')
                f.write(f'    操纵警报: {fl}/{len(s)} 期 ({fl/len(s):.0%})\n')
                f.write(f'    M-Score 范围: {s["M_Score"].min():.2f} ~ {s["M_Score"].max():.2f}\n')
                if fl > 0:
                    f.write(f'    警报明细:\n')
                    for _, row in s[s['fraud_flag']==1].iterrows():
                        f.write(f'      {row["period"]}: M-Score={row["M_Score"]:.2f}')
                        # 标注哪个指标主要驱动
                        drivers = []
                        if row['DSRI'] > 1.031: drivers.append(f'DSRI={row["DSRI"]:.2f}')
                        if row['TATA'] > 0.018: drivers.append(f'TATA={row["TATA"]:.3f}')
                        if row['SGI'] > 1.134: drivers.append(f'SGI={row["SGI"]:.2f}')
                        if row['AQI'] > 1.039: drivers.append(f'AQI={row["AQI"]:.2f}')
                        if drivers: f.write(f'  (驱动: {", ".join(drivers)})')
                        f.write('\n')
                f.write('\n')

            # ---- 二、现金流质量 ----
            f.write(f'{L}\n二、现金流质量分析\n{L}\n\n')
            f.write('核心逻辑: 利润可操纵, 现金流难以造假。OCF/NP 比率反映利润含金量。\n')
            f.write('健康企业: OCF/NP >= 1.0 | 销售收现比 >= 1.0 | 自由现金流 > 0\n\n')

            for code in self.companies:
                s = self._cf_quality[self._cf_quality['code']==code]
                if s.empty: continue
                name = s.iloc[0]['name']
                warn_count = (s['quality']=='警示').sum()
                good_count = (s['quality'].isin(['优秀','良好'])).sum()
                ocf_vals = s['ocf_ratio'].dropna()
                ocf_vals = ocf_vals[np.abs(ocf_vals) < 10]
                avg_ocf = ocf_vals.mean() if len(ocf_vals) > 0 else float('nan')
                avg_cash_sales = s['cash_sales_ratio'].mean()
                fcf_pos = (s['free_cash_flow'] > 0).sum()
                neg_ocf = (s['ocf'] < 0).sum()

                f.write(f'  [{name}] ({code})\n')
                f.write(f'    现金流质量分布: 优秀/良好 {good_count}期 | 一般 {(s["quality"]=="一般").sum()}期 | 警示 {warn_count}期\n')
                f.write(f'    OCF/净利润 均值: {avg_ocf:.2f} ' +
                       ('(优秀)' if avg_ocf >= 1.0 else '(良好)' if avg_ocf >= 0.5 else '(偏低)' if avg_ocf >= 0 else '(背离!)'))
                f.write(f'\n')
                f.write(f'    销售收现比均值: {avg_cash_sales:.2f} ' +
                       ('(收入真实)' if avg_cash_sales >= 1.0 else '(需关注)'))
                f.write(f'\n')
                f.write(f'    经营现金流为负: {neg_ocf}/{len(s)} 期\n')
                f.write(f'    自由现金流 > 0: {fcf_pos}/{len(s)} 期\n')

                # 逐期明细表
                f.write(f'    逐期明细:\n')
                f.write(f'    {"期间":<10} {"净利润(亿)":>12} {"经营CF(亿)":>12} {"OCF/NP":>8} {"收现比":>8} {"质量":<6}\n')
                f.write(f'    {"-"*56}\n')
                for _, row in s.iterrows():
                    np_b = row['net_profit'] / 1e8
                    ocf_b = row['ocf'] / 1e8
                    o2n_str = f'{row["ocf_ratio"]:.2f}' if not pd.isna(row['ocf_ratio']) else 'N/A'
                    f.write(f'    {row["period"]:<10} {np_b:>12.1f} {ocf_b:>12.1f} {o2n_str:>8} {row["cash_sales_ratio"]:>8.2f} {row["quality"]:<6}\n')
                f.write('\n')

            # ---- 三、舞弊信号 ----
            f.write(f'{L}\n三、舞弊信号汇总 (12维度检测)\n{L}\n\n')
            f.write('每维度 0-2 分 (0=正常, 2=严重异常), 满分 24 分\n\n')

            sig_labels = {
                '存贷双高': '货币资金与有息借款同时高企 (虚假现金的经典信号)',
                'OCF_NP背离': '经营现金流与净利润方向或增速不一致 (利润含水分)',
                'TATA过高': '总应计项目/总资产偏高 (依赖会计估计而非现金)',
                '应收占比高': '应收账款增速超过营收增速 (虚增收入或放宽信用)',
                '收入收现比低': '销售回款速度慢 (收入可能虚构)',
                '负债率过高': '资产负债率过高 (财务压力, 操纵动机强)',
                '流动比率低': '短期偿债能力不足 (流动性危机)',
                '商誉风险': '商誉/净资产过高 (并购溢价减值风险)',
                '其他应收异常': '其他应收款占比高 (关联方资金占用代理变量)',
                '减值异常': '大额资产减值 (前期虚增资产的一次性出清)',
                'Z_Score风险': 'Altman Z-Score 低于安全阈值 (破产风险)',
                '未审计': '财报未经审计 (数据可靠性存疑)',
            }

            for code in self.companies:
                s = self._signals[self._signals['code']==code].sort_values('period')
                if s.empty: continue
                lt = s.iloc[-1]
                sig_cols = [c for c in s.columns if c.startswith('sig_')]
                f.write(f'  [{lt["name"]}] ({code})\n')
                f.write(f'    总信号: {int(lt["total_signals"])}/{int(lt["max_signals"])} ({lt["signal_pct"]:.0%})\n')
                # 列出所有维度得分
                for col in sig_cols:
                    label = col[4:]
                    score = int(lt[col])
                    bar = '!!' if score == 2 else ('! ' if score == 1 else '  ')
                    desc = sig_labels.get(label, '')
                    f.write(f'    [{bar}] {label:<10} ({score}/2)  {desc}\n')
                f.write('\n')

            # ---- 四、综合评估 ----
            f.write(f'{L}\n四、综合风险评估与审计结论\n{L}\n\n')
            f.write('评分维度: M-Score(0-30) + 12维信号(0-30) + 盈利质量(0-15)\n')
            f.write('         + 负债风险(0-10) + 应收风险(0-10) + 毛利率异常(0-5)\n')
            f.write('等级: >=55 高风险 | >=30 中高风险 | >=12 中等 | <12 低风险\n\n')

            for code in self.companies:
                sub = self._risk[self._risk['code']==code].sort_values('period')
                if sub.empty: continue
                # 第一个和最后一个对比
                first = sub.iloc[0]; last = sub.iloc[-1]
                trend = '上升' if last['risk_score'] > first['risk_score'] * 1.2 else \
                        ('下降' if last['risk_score'] < first['risk_score'] * 0.8 else '平稳')
                f.write(f'  [{last["name"]}] ({code})\n')
                f.write(f'    综合风险评分: {last["risk_score"]:.0f}/100  {last["risk_level"]}\n')
                f.write(f'    风险趋势: {trend} ({first["risk_score"]:.0f} -> {last["risk_score"]:.0f})\n')
                f.write(f'    风险因素: {last["risk_factors"]}\n')
                # 核心指标快照
                met = self._metrics[self._metrics['code']==code].sort_values('period')
                if len(met) > 0:
                    ml = met.iloc[-1]
                    f.write(f'    核心指标: 营收{ml["revenue"]/1e8:.1f}亿 | 毛利率{ml["gross_margin"]:.1%}')
                    f.write(f' | 净利率{ml["net_margin"]:.1%} | 负债率{ml["debt_ratio"]:.1%}')
                    f.write(f' | 应收/营收{ml["receivables_ratio"]:.2f}')
                    o2n = ml['ocf_to_np']
                    f.write(f' | OCF/NP {o2n:.2f}' if not pd.isna(o2n) else ' | OCF/NP N/A')
                    f.write('\n')
                f.write('\n')

            f.write(f'{B}\n')
            f.write('免责声明: 本报告为自动化统计分析结果，可能存在误判。\n')
            f.write('不构成投资建议。实际舞弊判断需结合行业背景、公司治理、审计意见等因素。\n')
            f.write(f'{B}\n')
        return path

    def _export_csv(self):
        d=self._config.output_dir
        for df,name in [(self._metrics,'metrics'),(self._mscore,'mscore'),(self._risk,'risk'),
                         (self._cf_quality,'cashflow_quality'),(self._signals,'fraud_signals')]:
            if df is not None: df.to_csv(os.path.join(d,f'{name}.csv'),index=False,encoding='utf-8-sig')

    # ========== 工具 ==========

    def _parse_period(self, period):
        if period is None or period == 'all': return None,None,None
        if isinstance(period, int): return None,None,None
        if isinstance(period, str):
            if '-' in period and 'Q' not in period.upper():
                p=period.split('-'); return p[0],p[1],None
            if ',' in period:
                return None,None,[self._norm_q(q.strip()) for q in period.split(',')]
            if 'Q' in period.upper(): return None,None,[self._norm_q(period)]
            return period,period,None
        if isinstance(period,(list,tuple)):
            if len(period)==2 and all(isinstance(p,str) and len(p)==4 and p.isdigit() for p in period):
                return str(period[0]),str(period[1]),None
            return None,None,[self._norm_q(p) for p in period]
        return None,None,None

    @staticmethod
    def _norm_q(q):
        q=q.strip().upper()
        if 'Q' not in q: return q
        y,qt=q.split('Q')
        end_map = {'1':'0331','2':'0630','3':'0930','4':'1231'}
        return f'{y}{end_map.get(qt,"1231")}'

    def _load_all_data(self):
        self._data={}
        for code,comp in self.companies.items():
            inc=pd.read_csv(comp.income_path); inc['报告日']=inc['报告日'].astype(str).str.strip()
            bal=pd.read_csv(comp.balance_path); bal['报告日']=bal['报告日'].astype(str).str.strip()
            cf=pd.read_csv(comp.cashflow_path); cf['报告日']=cf['报告日'].astype(str).str.strip()
            self._data[code]={'income':inc,'balance':bal,'cashflow':cf}
            self._log(f'  ✓ {comp.name}: {len(inc)}/{len(bal)}/{len(cf)}期')

    def _filter_by_period(self):
        cfg=self._config
        if cfg.period_quarters: target=set(cfg.period_quarters)
        elif cfg.period_start and cfg.period_end:
            target=set()
            for y in range(int(cfg.period_start),int(cfg.period_end)+1):
                for q in ['0331','0630','0930','1231']: target.add(f'{y}{q}')
        else: return
        for code in self._data:
            for stmt in ['income','balance','cashflow']:
                df=self._data[code][stmt]
                self._data[code][stmt]=df[df['报告日'].isin(target)].copy()

    @staticmethod
    def _sf(val):
        try: return float(val) if pd.notna(val) else 0.0
        except: return 0.0

    def _log(self,msg):
        if self._config is None or self._config.verbose: print(msg)


# ============================================================
# 工具函数
# ============================================================
def _resolve_name_from_dir(directory, code):
    for f in glob.glob(os.path.join(directory,f'{code}_*.csv')):
        parts=os.path.basename(f).replace('.csv','').split('_')
        if len(parts)>=2 and parts[0]==code:
            n=parts[1]
            if n not in ('income','balance','cash','利润表','资产负债表','现金流量表'):
                return n
    return code


# ============================================================
# 命令行
# ============================================================
def main():
    p=argparse.ArgumentParser(description='上市公司财务舞弊标准化分析引擎 v2.0',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent('''\
        示例:
          python fraud_analyzer.py                                    # 自动发现, 全部分析
          python fraud_analyzer.py --year 2016-2018                   # auto + 年份
          python fraud_analyzer.py --code 600518 --year 2020-2022     # 单公司
          python fraud_analyzer.py --code 600518,600519 --year 2019-2021  # 多公司对比
          python fraud_analyzer.py --auto --period 8                  # 最近8季度
        '''))
    p.add_argument('--auto',action='store_true',help='自动发现目录下所有公司 (默认行为)')
    p.add_argument('--code',type=str,help='股票代码, 逗号分隔 (如 600518,600519)')
    p.add_argument('--name',type=str,help='公司名称, 逗号分隔 (可选, 不传则自动匹配文件名)')
    p.add_argument('--year',type=str,help='年份范围, 如 2016-2018 (推荐)')
    p.add_argument('--period',type=str,help='灵活期间: "2016-2018" 或 "2016Q1,2018Q4" 或 8(最近N季)')
    p.add_argument('--data-dir',type=str,default='.',help='财务报表目录 (默认当前)')
    p.add_argument('--output',type=str,default='output_analysis',help='输出目录')
    p.add_argument('--charts',type=str,help='指定图表 (逗号分隔)')
    p.add_argument('--no-report',action='store_true',help='不生成文本报告')
    p.add_argument('--qoq',action='store_true',help='M-Score环比(默认同比)')
    p.add_argument('--config',type=str,help='JSON配置文件路径')
    args=p.parse_args()

    if args.config:
        with open(args.config,'r',encoding='utf-8') as f:
            for k,v in json.load(f).items():
                if hasattr(args,k): setattr(args,k,v)

    a=FraudAnalyzer()

    # 决定加载方式
    if args.code:
        codes=[c.strip() for c in args.code.split(',')]
        user_names=args.name.split(',') if args.name else None
        for i,code in enumerate(codes):
            name=user_names[i].strip() if user_names and i<len(user_names) else _resolve_name_from_dir(args.data_dir,code)
            a.add_company(code,name,
                income=os.path.join(args.data_dir,f'{code}_{name}_income_statement.csv'),
                balance=os.path.join(args.data_dir,f'{code}_{name}_balance_sheet.csv'),
                cashflow=os.path.join(args.data_dir,f'{code}_{name}_cash_flow.csv'))
    else:
        # 默认: auto discover
        codes_filter=[c.strip() for c in args.code.split(',')] if args.code else None
        a.auto_discover(args.data_dir,codes=codes_filter)

    # 期间
    period=args.year or args.period or None

    # 图表
    charts=None
    if args.charts: charts=[c.strip() for c in args.charts.split(',')]

    a.run(period=period, output_dir=args.output, charts=charts or [],
          generate_report=not args.no_report, mscore_yoy=not args.qoq)


if __name__=='__main__':
    main()
