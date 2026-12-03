import io
import math
from dataclasses import dataclass
from typing import List, Dict, Any

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

st.set_page_config(page_title="StockLab | 주식 백테스트", page_icon="📈", layout="wide")

CUSTOM_CSS = """
<style>
.block-container {padding-top: 1.5rem; padding-bottom: 3rem; max-width: 1440px;}
[data-testid="stMetric"] {background: rgba(128,128,128,.08); padding: 14px 16px; border-radius: 14px;}
.small-note {color: #8b949e; font-size: .88rem;}
</style>
"""
st.markdown(CUSTOM_CSS, unsafe_allow_html=True)

st.title("📈 StockLab")
st.caption("주식 전략 백테스트 · 분할매수/분할매도 · 성과 비교")
st.info("분석 도구용 시뮬레이터입니다. 실제 주문·체결을 보장하지 않으며 투자 권유가 아닙니다.")

REQUIRED = ["date", "open", "high", "low", "close"]

def normalize_data(raw: pd.DataFrame) -> pd.DataFrame:
    df = raw.copy()
    df.columns = [str(c).strip().lower() for c in df.columns]
    aliases = {"날짜":"date", "시가":"open", "고가":"high", "저가":"low", "종가":"close",
               "거래량":"volume", "거래대금가중평균":"vwap"}
    df = df.rename(columns=aliases)
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        raise ValueError("필수 열이 없습니다: " + ", ".join(missing) + " (date, open, high, low, close 필요)")
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    for c in ["open","high","low","close","volume","vwap","trades"]:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=REQUIRED).sort_values("date").drop_duplicates("date").reset_index(drop=True)
    df = df[(df["open"] > 0) & (df["high"] > 0) & (df["low"] > 0) & (df["close"] > 0)]
    return df

def max_drawdown(equity: pd.Series) -> float:
    if equity.empty:
        return 0.0
    peak = equity.cummax()
    dd = equity / peak - 1
    return float(dd.min())

def cagr(start_value: float, end_value: float, start_date, end_date) -> float:
    days = max((pd.Timestamp(end_date)-pd.Timestamp(start_date)).days, 1)
    years = days / 365.25
    if start_value <= 0 or end_value <= 0:
        return float("nan")
    return (end_value / start_value) ** (1 / years) - 1

def simulate_ladder(df: pd.DataFrame, seed_krw: float, initial_krw: float, lot_krw: float,
                    buy_drop_pct: float, take_profit_pct: float, fx: float,
                    fee_pct: float, start_date, end_date, max_deploy_pct: float = 100.0,
                    same_day_policy: str = "기존 보유분 매도 후 신규 매수 (신규 매수 당일 매도 금지)"):
    data = df[(df.date >= pd.Timestamp(start_date)) & (df.date <= pd.Timestamp(end_date))].copy()
    if data.empty:
        raise ValueError("선택한 기간에 데이터가 없습니다.")
    cash = float(seed_krw)
    lots: List[Dict[str, Any]] = []
    trades: List[Dict[str, Any]] = []
    equity_rows = []
    first = data.iloc[0]
    initial_price = float(first.open)
    if cash >= initial_krw * (1 + fee_pct/100):
        qty = initial_krw / (initial_price * fx)
        cost = initial_krw * (1 + fee_pct/100)
        cash -= cost
        lots.append({"buy_date": first.date, "buy_price": initial_price, "qty": qty, "invested": initial_krw,
                     "target": initial_price * (1 + take_profit_pct/100), "lot_no": 1})
        trades.append({"date": first.date, "side":"매수", "price":initial_price, "amount_krw":initial_krw,
                       "qty":qty, "lot_no":1, "realized_pnl":np.nan, "note":"최초 매수"})
    else:
        raise ValueError("초기 매수금과 수수료를 감당할 현금이 부족합니다.")
    next_buy_price = initial_price * (1 - buy_drop_pct/100)
    max_deploy = seed_krw * max_deploy_pct / 100
    peak_deployed = initial_krw
    for _, row in data.iterrows():
        date = row.date
        high, low, close = float(row.high), float(row.low), float(row.close)
        # Existing lots only: no same-day sell for lots opened today.
        if same_day_policy.startswith("기존 보유분"):
            sellable = [lot for lot in lots if lot["buy_date"] < date]
        else:
            sellable = list(lots)
        for lot in list(sellable):
            if high >= lot["target"]:
                sell_price = lot["target"]
                gross = lot["qty"] * sell_price * fx
                net = gross * (1 - fee_pct/100)
                pnl = net - lot["invested"] * (1 + fee_pct/100)
                cash += net
                trades.append({"date":date, "side":"매도", "price":sell_price, "amount_krw":gross,
                               "qty":lot["qty"], "lot_no":lot["lot_no"], "realized_pnl":pnl,
                               "note":f"매수가 대비 +{take_profit_pct:g}% 목표"})
                lots.remove(lot)
        # Add a lot for each buy threshold crossed, using exact threshold price.
        safety = 0
        while low <= next_buy_price and safety < 100:
            safety += 1
            required_cash = lot_krw * (1 + fee_pct/100)
            currently_deployed = sum(l["invested"] for l in lots)
            if currently_deployed + lot_krw > max_deploy + 1e-6 or cash < required_cash:
                break
            buy_price = next_buy_price
            qty = lot_krw / (buy_price * fx)
            cash -= required_cash
            lot_no = 1 + max([t["lot_no"] for t in trades], default=0)
            lots.append({"buy_date":date, "buy_price":buy_price, "qty":qty, "invested":lot_krw,
                         "target":buy_price * (1 + take_profit_pct/100), "lot_no":lot_no})
            trades.append({"date":date, "side":"매수", "price":buy_price, "amount_krw":lot_krw,
                           "qty":qty, "lot_no":lot_no, "realized_pnl":np.nan,
                           "note":f"직전 매수 기준 -{buy_drop_pct:g}%"})
            next_buy_price = buy_price * (1 - buy_drop_pct/100)
        current_value = sum(l["qty"] * close * fx for l in lots)
        equity = cash + current_value
        equity_rows.append({"date":date, "cash_krw":cash, "stock_value_krw":current_value,
                            "equity_krw":equity, "open_lots":len(lots), "close":close})
        peak_deployed = max(peak_deployed, sum(l["invested"] for l in lots))
    eq = pd.DataFrame(equity_rows)
    tr = pd.DataFrame(trades)
    final_stock = sum(l["qty"] * float(data.iloc[-1].close) * fx for l in lots)
    final_equity = cash + final_stock
    realized = tr.loc[tr.side=="매도","realized_pnl"].sum() if not tr.empty else 0
    return {"equity":eq, "trades":tr, "lots":lots, "cash":cash, "stock":final_stock,
            "final":final_equity, "realized":float(realized), "max_deployed":peak_deployed,
            "data":data, "initial_price":initial_price}

def simulate_buy_hold(df, seed_krw, fx, fee_pct, start_date, end_date):
    data=df[(df.date>=pd.Timestamp(start_date))&(df.date<=pd.Timestamp(end_date))].copy()
    if data.empty: raise ValueError("선택한 기간에 데이터가 없습니다.")
    p=float(data.iloc[0].open)
    qty=(seed_krw/(1+fee_pct/100))/(p*fx)
    eq=data[["date","close"]].copy()
    eq["cash_krw"]=0.0
    eq["stock_value_krw"]=eq["close"]*qty*fx
    eq["equity_krw"]=eq["stock_value_krw"]
    eq["open_lots"]=1
    return {"equity":eq,"final":float(eq.iloc[-1].equity_krw),"cash":0.0,
            "stock":float(eq.iloc[-1].stock_value_krw),"trades":pd.DataFrame(),
            "realized":0.0,"max_deployed":seed_krw,"lots":[],"data":data}

with st.sidebar:
    st.header("⚙️ 백테스트 설정")
    uploaded = st.file_uploader("주가 CSV 업로드", type=["csv"])
    default_path = "SOXL_day_adj_2010-03-11_2026-12-01.csv"
    if uploaded is not None:
        raw = pd.read_csv(uploaded)
        source_name = uploaded.name
    elif __import__("os").path.exists(default_path):
        raw = pd.read_csv(default_path)
        source_name = default_path
    else:
        raw = None
        source_name = "업로드 파일 없음"
    st.caption(f"데이터: {source_name}")
    symbol = st.text_input("종목명", "SOXL")
    seed = st.number_input("초기 시드 (원)", min_value=1000000, value=100000000, step=1000000)
    initial = st.number_input("최초 매수금 (원)", min_value=100000, value=10000000, step=100000)
    lot = st.number_input("추가 매수 단위 (원)", min_value=100000, value=1000000, step=100000)
    buy_drop = st.number_input("추가 매수 간격 (%)", min_value=0.1, max_value=90.0, value=10.0, step=0.5)
    take_profit = st.number_input("개별 매도 목표 (%)", min_value=0.1, max_value=500.0, value=10.0, step=0.5)
    fx = st.number_input("환율 (원/USD)", min_value=1.0, value=1400.0, step=10.0)
    fee = st.number_input("매매 수수료 (%)", min_value=0.0, max_value=5.0, value=0.0, step=0.01)
    max_deploy_pct = st.slider("최대 누적 매수금 한도 (% of seed)", 10, 100, 100, 5)
    policy = st.selectbox("일봉 내 체결 순서 가정",
        ["기존 보유분 매도 후 신규 매수 (신규 매수 당일 매도 금지)",
         "신규 매수도 당일 매도 가능 (낙관적 가정)"])
    if raw is not None:
        try:
            data = normalize_data(raw)
            min_date, max_date = data.date.min().date(), data.date.max().date()
        except Exception as e:
            st.error(str(e)); data=None
    else:
        data=None
        min_date, max_date = pd.Timestamp("2020-01-02").date(), pd.Timestamp.today().date()
    start = st.date_input("시작일", value=max(min_date, pd.Timestamp("2020-01-02").date()) if min_date else pd.Timestamp("2020-01-02").date())
    end = st.date_input("종료일", value=max_date if max_date else pd.Timestamp.today().date())

if data is None:
    st.warning("왼쪽 메뉴에서 date, open, high, low, close 열이 포함된 CSV를 업로드하세요.")
    st.stop()
if start > end:
    st.error("시작일은 종료일보다 앞서야 합니다."); st.stop()

try:
    result=simulate_ladder(data, seed, initial, lot, buy_drop, take_profit, fx, fee, start, end, max_deploy_pct, policy)
    hold=simulate_buy_hold(result["data"], seed, fx, fee, start, end)
except Exception as e:
    st.error(f"백테스트 오류: {e}"); st.stop()

years=max((pd.Timestamp(end)-pd.Timestamp(start)).days/365.25, 1/365.25)
ret=(result["final"]/seed-1)
annual=(1+ret)**(1/years)-1 if result["final"]>0 else -1
eq=result["equity"]
mdd=max_drawdown(eq["equity_krw"])
realized=result["realized"]
open_pnl=result["stock"]-sum(l["invested"] for l in result["lots"])
buy_count=int((result["trades"].side=="매수").sum())
sell_count=int((result["trades"].side=="매도").sum())

st.subheader(f"{symbol.upper()} · 분할매수/개별 분할매도 백테스트")
st.caption(f"{pd.Timestamp(start).date()} ~ {pd.Timestamp(end).date()} · {len(result['data']):,} 거래일 · {source_name}")
c1,c2,c3,c4=st.columns(4)
c1.metric("최종 총자산", f"₩{result['final']:,.0f}", f"{ret*100:+.2f}%")
c2.metric("최종 현금", f"₩{result['cash']:,.0f}")
c3.metric("보유 주식 평가액", f"₩{result['stock']:,.0f}")
c4.metric("최대 낙폭 (MDD)", f"{mdd*100:.2f}%")
c5,c6,c7,c8=st.columns(4)
c5.metric("연환산 수익률 (CAGR)", f"{annual*100:.2f}%")
c6.metric("매수 횟수", f"{buy_count:,}회")
c7.metric("매도 횟수", f"{sell_count:,}회")
c8.metric("최대 누적 매수 원금", f"₩{result['max_deployed']:,.0f}")

tab1,tab2,tab3,tab4=st.tabs(["📊 자산 추이","🔁 매매 내역","📦 보유 물량","🧪 전략 비교"])
with tab1:
    fig=go.Figure()
    fig.add_trace(go.Scatter(x=eq.date,y=eq.equity_krw,name="전략 총자산",mode="lines"))
    fig.add_trace(go.Scatter(x=hold["equity"]["date"],y=hold["equity"]["equity_krw"],name="동일 시드 Buy & Hold",mode="lines",line=dict(dash="dash")) )
    fig.update_layout(height=430, yaxis_title="원화 가치 (KRW)", hovermode="x unified", legend=dict(orientation="h"))
    st.plotly_chart(fig,use_container_width=True)
    d1,d2=st.columns(2)
    with d1:
        st.write("**현금 / 주식 평가액 구성**")
        fig2=go.Figure()
        fig2.add_trace(go.Scatter(x=eq.date,y=eq.cash_krw,name="현금",stackgroup="one"))
        fig2.add_trace(go.Scatter(x=eq.date,y=eq.stock_value_krw,name="주식 평가액",stackgroup="one"))
        fig2.update_layout(height=330,hovermode="x unified")
        st.plotly_chart(fig2,use_container_width=True)
    with d2:
        st.write("**연도별 연말 자산**")
        annual_df=eq.assign(year=eq.date.dt.year).groupby("year").tail(1)[["year","equity_krw"]]
        annual_df["연말 자산(원)"]=annual_df.pop("equity_krw").round(0).astype("int64")
        st.dataframe(annual_df,use_container_width=True,hide_index=True)
with tab2:
    if not result["trades"].empty:
        trades=result["trades"].copy()
        trades["date"]=pd.to_datetime(trades["date"]).dt.strftime("%Y-%m-%d")
        st.dataframe(trades.rename(columns={"date":"날짜","side":"구분","price":"체결가(USD)","amount_krw":"거래금액(원)","qty":"수량","lot_no":"회차","realized_pnl":"실현손익(원)","note":"비고"}),use_container_width=True,hide_index=True)
        st.download_button("매매 내역 CSV 다운로드",trades.to_csv(index=False).encode("utf-8-sig"),"stocklab_trades.csv","text/csv")
    else:
        st.info("표시할 매매 내역이 없습니다.")
with tab3:
    if result["lots"]:
        lots=pd.DataFrame(result["lots"])
        lots["target"]=lots["target"].round(4)
        lots=lots.rename(columns={"lot_no":"회차","buy_date":"매수일","buy_price":"매수가(USD)","qty":"보유수량","invested":"매수원금(원)","target":"매도목표가(USD)"})
        st.dataframe(lots,use_container_width=True,hide_index=True)
    else:
        st.success("현재 미매도 물량이 없습니다.")
    st.write(f"누적 실현손익: **₩{realized:,.0f}**")
    st.write(f"미실현손익(단순 평가): **₩{open_pnl:,.0f}**")
with tab4:
    compare=pd.DataFrame([
        {"전략":"10% 하락 매수 / 개별 +10% 매도","최종 자산(원)":result["final"],"수익률(%)":ret*100,"MDD(%)":mdd*100},
        {"전략":"동일 시드 Buy & Hold","최종 자산(원)":hold["final"],"수익률(%)":(hold["final"]/seed-1)*100,"MDD(%)":max_drawdown(hold["equity"]["equity_krw"])*100}
    ])
    st.dataframe(compare,use_container_width=True,hide_index=True)
    st.caption("라오어 무한매수법·VR은 공식 규칙을 별도로 정확히 구현한 뒤 비교해야 하며, 이 버전에서는 임의로 동일시하지 않습니다.")

with st.expander("계산 가정 및 한계"):
    st.markdown("""
    - 주가 CSV의 OHLC 가격을 사용합니다. 데이터가 액면분할 조정 가격인지 확인하세요.
    - 매수·매도는 목표가격에 정확히 체결된 것으로 가정합니다.
    - 원화 매수금액을 고정 환율로 USD 주식 수량으로 환산하며 소수점 주식을 허용합니다.
    - 수수료 입력값은 매수·매도 각각 적용됩니다. 세금, 환전 스프레드, 슬리피지, 배당은 별도 반영하지 않습니다.
    - 일봉만으로는 장중 고가·저가의 실제 선후관계를 알 수 없습니다. 기본값은 기존 보유분 매도 후 신규 매수, 신규 매수 당일 매도 금지입니다.
    - 매수 기준은 직전 매수 체결가격에서 설정한 하락률만큼 낮아지는 연속 가격 단계입니다. 매도된 회차가 재매수 대기열을 재설정하지는 않습니다.
    - 백테스트 결과는 실제 체결 결과와 다를 수 있으며 미래 성과를 보장하지 않습니다.
    """)

st.divider()
st.caption("StockLab · 개인/공개 배포용 초기 버전 · 데이터 제공 및 계산 가정에 따라 결과가 달라질 수 있습니다.")
