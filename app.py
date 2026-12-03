import io
import math
from typing import Dict, Any

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import requests
import yfinance as yf
import streamlit as st

st.set_page_config(page_title="StockLab | 수익금 재투자 백테스트", page_icon="📈", layout="wide")

st.markdown("""
<style>
.block-container {padding-top:1.2rem; padding-bottom:3rem; max-width:1500px;}
[data-testid="stMetric"] {background:rgba(128,128,128,.08); padding:12px 15px; border-radius:12px;}
.small-note {color:#888;font-size:.85rem;}
</style>
""", unsafe_allow_html=True)

st.title("📈 StockLab")
st.caption("SOXL·TQQQ 수익금 재투자형 분할매매 · 가격 위치별 매수 · VIX")
st.info("시뮬레이션 도구입니다. 실제 체결·수익을 보장하지 않으며 투자 권유가 아닙니다.")

REQUIRED = ["date", "open", "high", "low", "close"]
VIX_URL = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"
FG_URL = "https://raw.githubusercontent.com/whit3rabbit/fear-greed-data/main/fear-greed.csv"

def normalize_price(raw: pd.DataFrame) -> pd.DataFrame:
    df = raw.copy()
    df.columns = [str(c).strip().lower() for c in df.columns]
    aliases = {"날짜":"date", "시가":"open", "고가":"high", "저가":"low", "종가":"close",
               "거래량":"volume", "거래대금가중평균":"vwap"}
    df = df.rename(columns=aliases)
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        raise ValueError("주가 CSV 필수 열 누락: " + ", ".join(missing))
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    for c in ["open","high","low","close"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=REQUIRED).sort_values("date").drop_duplicates("date")
    return df[(df.open > 0) & (df.high > 0) & (df.low > 0) & (df.close > 0)].reset_index(drop=True)

@st.cache_data(ttl=3600, show_spinner=False)
def load_vix_online():
    r = requests.get(VIX_URL, timeout=20, headers={"User-Agent":"Mozilla/5.0"})
    r.raise_for_status()
    d = pd.read_csv(io.BytesIO(r.content))
    d.columns = [str(c).strip().lower() for c in d.columns]
    date_col = "date" if "date" in d.columns else d.columns[0]
    close_col = "close" if "close" in d.columns else d.columns[-1]
    out = d[[date_col, close_col]].rename(columns={date_col:"date", close_col:"vix"})
    out["date"] = pd.to_datetime(out.date, errors="coerce")
    out["vix"] = pd.to_numeric(out.vix, errors="coerce")
    return out.dropna().sort_values("date").drop_duplicates("date")

@st.cache_data(ttl=3600, show_spinner=False)
def load_fg_online():
    r = requests.get(FG_URL, timeout=20, headers={"User-Agent":"Mozilla/5.0"})
    r.raise_for_status()
    d = pd.read_csv(io.BytesIO(r.content))
    d.columns = [str(c).strip().lower() for c in d.columns]
    date_col = "date"
    score_col = next((c for c in ["fear greed","fear_greed","score","value"] if c in d.columns), None)
    if score_col is None:
        raise ValueError("공포·탐욕 CSV에서 점수 열을 찾지 못했습니다.")
    out = d[[date_col, score_col]].rename(columns={date_col:"date", score_col:"fear_greed"})
    out["date"] = pd.to_datetime(out.date, errors="coerce")
    out["fear_greed"] = pd.to_numeric(out.fear_greed, errors="coerce")
    return out.dropna().sort_values("date").drop_duplicates("date")


@st.cache_data(ttl=3600, show_spinner=False)
def load_ticker_online(ticker: str):
    hist = yf.download(ticker, start="2010-01-01", auto_adjust=True, progress=False)
    if hist.empty:
        raise ValueError(f"{ticker} 가격 데이터를 가져오지 못했습니다.")
    if isinstance(hist.columns, pd.MultiIndex):
        hist.columns = hist.columns.get_level_values(0)
    hist = hist.reset_index()
    hist.columns = [str(c).lower() for c in hist.columns]
    hist = hist.rename(columns={"date":"date"})
    return normalize_price(hist[["date","open","high","low","close"]])

def parse_won(text):
    cleaned = str(text).replace(",", "").replace("원", "").strip()
    if not cleaned:
        return 0
    return int(float(cleaned))

def won_input(label, default, key, min_value=0):
    raw = st.text_input(label, value=f"{default:,}", key=key, help="천 단위 쉼표를 포함해 입력할 수 있습니다.")
    try:
        value = parse_won(raw)
        if value < min_value:
            st.error(f"{label}: {min_value:,}원 이상 입력해 주세요.")
            return default
        return value
    except Exception:
        st.error(f"{label}: 숫자만 입력해 주세요. 예: 10,000,000")
        return default

def normalize_indicator_upload(raw, kind):
    d = raw.copy()
    d.columns = [str(c).strip().lower() for c in d.columns]
    date_col = next((c for c in ["date","날짜"] if c in d.columns), None)
    if date_col is None:
        raise ValueError("날짜 열(date)이 필요합니다.")
    if kind == "vix":
        value_col = next((c for c in ["close","vix","종가"] if c in d.columns), None)
        name = "vix"
    else:
        value_col = next((c for c in ["fear greed","fear_greed","score","value","공포탐욕지수"] if c in d.columns), None)
        name = "fear_greed"
    if value_col is None:
        raise ValueError("지수 값 열을 찾지 못했습니다.")
    d = d[[date_col,value_col]].rename(columns={date_col:"date",value_col:name})
    d["date"] = pd.to_datetime(d.date, errors="coerce")
    d[name] = pd.to_numeric(d[name], errors="coerce")
    return d.dropna().sort_values("date").drop_duplicates("date")

def merge_indicators(prices, vix_df, fg_df):
    d = prices.copy()
    if vix_df is not None and not vix_df.empty:
        d = pd.merge_asof(d.sort_values("date"), vix_df.sort_values("date"), on="date", direction="backward")
    else:
        d["vix"] = np.nan
    if fg_df is not None and not fg_df.empty:
        d = pd.merge_asof(d.sort_values("date"), fg_df.sort_values("date"), on="date", direction="backward")
    else:
        d["fear_greed"] = np.nan
    return d

def simulate_reinvest(df, seed, initial, sell_up_pct, buy_down_pct, sell_qty_pct,
                      fx, fee_pct, start_date, end_date, lookback_years,
                      low_multiplier, high_multiplier):
    data = df[(df.date >= pd.Timestamp(start_date)) & (df.date <= pd.Timestamp(end_date))].copy()
    if data.empty:
        raise ValueError("선택한 기간에 주가 데이터가 없습니다.")
    if initial > seed:
        raise ValueError("최초 매수금은 초기 시드보다 클 수 없습니다.")
    data["rolling_high"] = data["high"].rolling(f"{lookback_years*365}D", on="date", min_periods=1).max().values
    data["rolling_low"] = data["low"].rolling(f"{lookback_years*365}D", on="date", min_periods=1).min().values
    cash = float(seed - initial)
    shares = 0.0
    initial_price = float(data.iloc[0].open)
    first_buy_cost = float(initial)
    shares = (first_buy_cost / (1 + fee_pct/100)) / (initial_price * fx)
    cash -= first_buy_cost
    anchor_price = initial_price
    state = "SELL"  # initial buy has been made; next wait for rise and partial sale
    pending_rebuy_cash = 0.0
    trades = [{
        "date": data.iloc[0].date, "side":"매수", "price":initial_price,
        "amount_krw":first_buy_cost, "qty":shares, "shares_pct":100.0,
        "cash_after":cash, "shares_after":shares, "vix":data.iloc[0].get("vix",np.nan),
        "fear_greed":data.iloc[0].get("fear_greed",np.nan), "realized_pnl":np.nan,
        "note":"최초 매수"
    }]
    rows=[]
    max_deployed = initial
    cycle=0
    for _, row in data.iterrows():
        date = row.date
        high, low, close = float(row.high), float(row.low), float(row.close)
        vix = row.get("vix", np.nan)
        fg = row.get("fear_greed", np.nan)
        event_done = False
        if date == data.iloc[0].date:
            pass  # 최초 매수 당일에는 당일 고가로 즉시 매도하지 않음
        elif state == "SELL":
            trigger = anchor_price * (1 + sell_up_pct/100)
            if high >= trigger and shares > 1e-12:
                sell_qty = shares * sell_qty_pct / 100
                gross = sell_qty * trigger * fx
                net = gross * (1-fee_pct/100)
                shares -= sell_qty
                cash += net
                pending_rebuy_cash = net  # A: reinvest full sale proceeds
                old_anchor = anchor_price
                anchor_price = trigger
                state = "BUY"
                cycle += 1
                trades.append({
                    "date":date,"side":"부분매도","price":trigger,"amount_krw":gross,
                    "qty":sell_qty,"shares_pct":sell_qty_pct,"cash_after":cash,
                    "shares_after":shares,"vix":vix,"fear_greed":fg,
                    "realized_pnl":np.nan,
                    "note":f"기준가 {old_anchor:.4f} 대비 +{sell_up_pct:g}% · 매도대금 전액 재매수 대기"
                })
                event_done = True
        elif state == "BUY":
            trigger = anchor_price * (1 - buy_down_pct/100)
            if low <= trigger and pending_rebuy_cash > 0:
                # Use the entire net sale proceeds for the repurchase.
                # 가격이 최근 고점에 가까우면 재매수 축소, 최근 저점에 가까우면 확대
                rolling_high = float(row["rolling_high"])
                rolling_low = float(row["rolling_low"])
                if rolling_high > rolling_low:
                    position = min(1.0, max(0.0, (trigger - rolling_low) / (rolling_high - rolling_low)))
                else:
                    position = 0.5
                buy_multiplier = low_multiplier + (high_multiplier - low_multiplier) * position
                desired_spend = pending_rebuy_cash * buy_multiplier
                spend = min(desired_spend, cash)
                net_spend = spend / (1 + fee_pct/100)
                buy_qty = net_spend / (trigger * fx)
                cash -= spend
                shares += buy_qty
                pending_rebuy_cash = 0.0
                old_anchor = anchor_price
                anchor_price = trigger
                state = "SELL"
                trades.append({
                    "date":date,"side":"재매수","price":trigger,"amount_krw":net_spend,
                    "qty":buy_qty,"shares_pct":np.nan,"cash_after":cash,
                    "shares_after":shares,"vix":vix,"fear_greed":fg,
                    "realized_pnl":np.nan,
                    "note":f"직전 매도가 대비 -{buy_down_pct:g}% · {lookback_years}년 가격위치 {position*100:.1f}% · 매수배율 {buy_multiplier:.2f}배"
                })
                event_done = True
        stock_value = shares * close * fx
        equity = cash + stock_value
        rows.append({
            "date":date,"cash_krw":cash,"stock_value_krw":stock_value,
            "equity_krw":equity,"shares":shares,"close":close,
            "vix":vix,"fear_greed":fg,"state":"상승 시 부분매도 대기" if state=="SELL" else "하락 시 재매수 대기",
            "pending_rebuy_krw":pending_rebuy_cash,
            "rolling_high":float(row["rolling_high"]),
            "rolling_low":float(row["rolling_low"])
        })
        max_deployed = max(max_deployed, seed-cash)
    eq=pd.DataFrame(rows)
    tr=pd.DataFrame(trades)
    final_stock=shares*float(data.iloc[-1].close)*fx
    final=cash+final_stock
    return {"equity":eq,"trades":tr,"cash":cash,"stock":final_stock,"final":final,
            "shares":shares,"pending":pending_rebuy_cash,"max_deployed":max_deployed,
            "data":data,"initial_price":initial_price,"state":state,"cycles":cycle}

def max_drawdown(s):
    if len(s)==0: return 0.0
    return float((s/s.cummax()-1).min())

with st.sidebar:
    st.header("⚙️ 전략 설정")
    ticker_choice = st.selectbox("종목 선택", ["SOXL", "TQQQ"])
    uploaded = st.file_uploader("주가 CSV 업로드 (선택)", type=["csv"])
    if uploaded:
        raw = pd.read_csv(uploaded)
        source_name = uploaded.name
    else:
        try:
            raw = load_ticker_online(ticker_choice)
            source_name = f"{ticker_choice} Yahoo Finance 자동 조회"
        except Exception as e:
            if ticker_choice == "SOXL" and __import__("os").path.exists("SOXL_day_adj_2010-03-11_2026-12-01.csv"):
                raw = pd.read_csv("SOXL_day_adj_2010-03-11_2026-12-01.csv")
                source_name = "SOXL 기본 CSV (자동조회 실패 대체)"
            else:
                raw = None
                source_name = f"{ticker_choice} 자동 조회 실패: {e}"
    st.caption(f"주가 데이터: {source_name}")
    symbol = ticker_choice
    seed = won_input("초기 시드 (원)", 100_000_000, "seed_won", 1_000_000)
    initial = won_input("최초 매수금 (원)", 10_000_000, "initial_won", 100_000)
    st.divider()
    st.subheader("매수·매도 규칙")
    sell_up = st.number_input("상승 시 매도 조건 (%)", min_value=0.1, max_value=500.0, value=30.0, step=0.5)
    sell_qty = st.number_input("보유 주식 매도 비율 (%)", min_value=0.1, max_value=100.0, value=30.0, step=0.5)
    buy_down = st.number_input("매도 후 하락 시 재매수 조건 (%)", min_value=0.1, max_value=90.0, value=7.5, step=0.5)
    st.caption("재매수 기준금액은 직전 매도대금이며, 가격 위치에 따라 실제 투입 배율을 조절합니다.")
    st.subheader("장기 가격 위치별 매수 조절")
    lookback_years = st.selectbox("고점·저점 계산 기간", [1, 3, 5], index=1)
    low_multiplier = st.number_input("최근 최저점 근처 매수 배율", min_value=0.1, max_value=5.0, value=2.0, step=0.1)
    high_multiplier = st.number_input("최근 최고점 근처 매수 배율", min_value=0.1, max_value=5.0, value=0.5, step=0.1)
    st.caption("최근 최저점에 가까우면 매수 확대, 최근 최고점에 가까우면 매수 축소. 추가 매수는 현금 잔액을 초과하지 않습니다.")
    fx = st.number_input("환율 (원/USD)", min_value=1.0, value=1400.0, step=10.0)
    fee = st.number_input("매매 수수료 (%)", min_value=0.0, max_value=5.0, value=0.0, step=0.01)
    st.divider()
    st.subheader("시장 심리 데이터")
    vix_upload = st.file_uploader("VIX CSV (선택)", type=["csv"], key="vix")
    fg_upload = st.file_uploader("공포·탐욕지수 CSV (선택)", type=["csv"], key="fg")
    st.caption("CSV를 올리지 않으면 공개 데이터 원본에서 자동으로 불러옵니다.")
    st.divider()
    st.subheader("기간")
    start_default = pd.Timestamp("2020-01-02").date()
    end_default = pd.Timestamp("2026-12-01").date()

try:
    if raw is None:
        st.warning("주가 CSV를 업로드하거나 앱 폴더에 기본 CSV를 넣어주세요."); st.stop()
    price=normalize_price(raw)
    min_date,max_date=price.date.min().date(),price.date.max().date()
    start=st.sidebar.date_input("시작일",value=max(min_date,start_default))
    end=st.sidebar.date_input("종료일",value=min(max_date,end_default))
    if vix_upload:
        vix_df=normalize_indicator_upload(pd.read_csv(vix_upload),"vix")
        vix_source="사용자 업로드"
    else:
        try:
            vix_df=load_vix_online(); vix_source="Cboe 공식 일별 데이터"
        except Exception as e:
            vix_df=None; vix_source=f"자동 조회 실패 ({type(e).__name__})"
    if fg_upload:
        fg_df=normalize_indicator_upload(pd.read_csv(fg_upload),"fg")
        fg_source="사용자 업로드"
    else:
        try:
            fg_df=load_fg_online(); fg_source="공개 과거 데이터셋"
        except Exception as e:
            fg_df=None; fg_source=f"자동 조회 실패 ({type(e).__name__})"
    combined=merge_indicators(price,vix_df,fg_df)
    if start>end:
        st.error("시작일은 종료일보다 앞서야 합니다."); st.stop()
    result=simulate_reinvest(combined,seed,initial,sell_up,buy_down,sell_qty,fx,fee,start,end,
                             lookback_years,low_multiplier,high_multiplier)
except Exception as e:
    st.error(f"데이터 또는 계산 오류: {e}"); st.stop()

eq=result["equity"]
tr=result["trades"]
ret=result["final"]/seed-1
mdd=max_drawdown(eq.equity_krw)
days=max((pd.Timestamp(end)-pd.Timestamp(start)).days,1)
cagr=(result["final"]/seed)**(365.25/days)-1 if result["final"]>0 else -1

st.subheader(f"{symbol.upper()} · 수익금 재투자형 부분매매")
st.caption(f"{pd.Timestamp(start).date()} ~ {pd.Timestamp(end).date()} · {len(result['data']):,} 거래일 · {source_name}")
m1,m2,m3,m4=st.columns(4)
m1.metric("최종 총자산",f"₩{result['final']:,.0f}",f"{ret*100:+.2f}%")
m2.metric("최종 현금",f"₩{result['cash']:,.0f}")
m3.metric("보유 주식 평가액",f"₩{result['stock']:,.0f}")
m4.metric("최대 낙폭 (MDD)",f"{mdd*100:.2f}%")
m5,m6,m7,m8=st.columns(4)
m5.metric("연환산 수익률 (CAGR)",f"{cagr*100:.2f}%")
m6.metric("부분매도 횟수",f"{int((tr.side=='부분매도').sum())}회")
m7.metric("재매수 횟수",f"{int((tr.side=='재매수').sum())}회")
m8.metric("매도 후 재매수 대기금",f"₩{result['pending']:,.0f}")

with st.sidebar:
    st.divider()
    st.subheader("현재 시장 심리")
    latest=eq.iloc[-1]
    if pd.notna(latest.vix): st.metric("최근 VIX",f"{latest.vix:.2f}")
    else: st.warning("VIX 데이터 없음 — CSV 업로드 가능")
    if pd.notna(latest.fear_greed):
        fgval=float(latest.fear_greed)
        label="극단적 공포" if fgval<25 else "공포" if fgval<45 else "중립" if fgval<55 else "탐욕" if fgval<75 else "극단적 탐욕"
        st.metric("공포·탐욕지수",f"{fgval:.1f}/100",label)
    else: st.warning("공포·탐욕 데이터 없음 — CSV 업로드 가능")
    st.caption(f"VIX 출처: {vix_source}")
    st.caption(f"공포·탐욕 출처: {fg_source}")

tabs=st.tabs(["📊 자산 추이","🔁 매매 내역","📦 보유·대기 상태","🌡️ VIX·공포탐욕"])
with tabs[0]:
    fig=go.Figure()
    fig.add_trace(go.Scatter(x=eq.date,y=eq.equity_krw,name="전략 총자산",mode="lines"))
    fig.add_trace(go.Scatter(x=eq.date,y=eq.cash_krw,name="현금",mode="lines"))
    fig.add_trace(go.Scatter(x=eq.date,y=eq.stock_value_krw,name="주식 평가액",mode="lines"))
    fig.update_layout(height=450,hovermode="x unified",yaxis_title="원화 (KRW)")
    st.plotly_chart(fig,use_container_width=True)
    st.write("**연도별 연말 자산**")
    yearly=eq.assign(year=eq.date.dt.year).groupby("year").tail(1)[["year","equity_krw"]]
    yearly["연말 자산(원)"]=yearly.pop("equity_krw").round().astype("int64")
    st.dataframe(yearly,use_container_width=True,hide_index=True)
with tabs[1]:
    if not tr.empty:
        view=tr.copy()
        view["date"]=pd.to_datetime(view.date).dt.strftime("%Y-%m-%d")
        view=view.rename(columns={"date":"날짜","side":"구분","price":"체결가(USD)","amount_krw":"거래금액(원)",
            "qty":"수량","shares_pct":"보유수량 대비 매도비율(%)","cash_after":"체결 후 현금(원)",
            "shares_after":"체결 후 보유수량","vix":"VIX","fear_greed":"공포·탐욕지수","realized_pnl":"실현손익(원)","note":"설명"})
        st.dataframe(view,use_container_width=True,hide_index=True)
        st.download_button("매매 내역 CSV 다운로드",tr.to_csv(index=False).encode("utf-8-sig"),"stocklab_reinvest_trades.csv","text/csv")
    else: st.info("매매 내역이 없습니다.")
with tabs[2]:
    st.metric("현재 보유 주식 수량",f"{result['shares']:,.6f}")
    st.metric("현재 전략 상태", "상승 시 부분매도 대기" if result["state"]=="SELL" else "하락 시 재매수 대기")
    st.metric("직전 매도대금 재투자 대기액",f"₩{result['pending']:,.0f}")
    st.caption(f"최근 {lookback_years}년 가격 범위 기준: 저점 {low_multiplier:.1f}배 ↔ 고점 {high_multiplier:.1f}배")
    st.caption("A 방식: 부분매도 체결로 발생한 순매도대금 전액을 다음 하락 조건에서 재매수합니다.")
    st.dataframe(eq.tail(20)[["date","close","cash_krw","stock_value_krw","shares","pending_rebuy_krw","state"]],use_container_width=True,hide_index=True)
with tabs[3]:
    ind=eq[["date","close","vix","fear_greed"]].copy()
    st.write("**주가와 시장 심리 데이터**")
    fig2=go.Figure()
    fig2.add_trace(go.Scatter(x=ind.date,y=ind.vix,name="VIX",mode="lines"))
    fig2.update_layout(height=300,yaxis_title="VIX",hovermode="x unified")
    st.plotly_chart(fig2,use_container_width=True)
    fig3=go.Figure()
    fig3.add_trace(go.Scatter(x=ind.date,y=ind.fear_greed,name="공포·탐욕지수",mode="lines"))
    fig3.add_hrect(y0=0,y1=25,opacity=.10,line_width=0)
    fig3.add_hrect(y0=75,y1=100,opacity=.10,line_width=0)
    fig3.update_layout(height=300,yaxis=dict(range=[0,100],title="0~100"),hovermode="x unified")
    st.plotly_chart(fig3,use_container_width=True)
    st.dataframe(ind.tail(30),use_container_width=True,hide_index=True)
    st.caption("VIX는 Cboe 일별 종가, 공포·탐욕지수는 공개된 과거 데이터셋을 사용합니다. 공포·탐욕 데이터는 공급처별 과거 구간의 산출 방식이 다를 수 있습니다.")

with st.expander("매매 규칙 및 계산 가정"):
    st.markdown(f"""
    - 최초 거래일 시가에 최초 매수금 {initial:,.0f}원을 투입합니다.
    - 매수 기준가 대비 +{sell_up:g}%에 도달하면 당시 보유 주식 수량의 {sell_qty:g}%를 부분 매도합니다.
    - 부분매도 순대금 전액을 재매수 대기금으로 보관합니다(A 방식).
    - 직전 부분매도가 대비 -{buy_down:g}%에 도달하면 대기금 전액을 재매수합니다.
    - 재매수 체결가를 새로운 기준가로 삼아 다음 부분매도 조건을 계산합니다.
    - 매수·매도 체결은 설정된 목표가격에서 이뤄진 것으로 가정합니다. 환율은 고정값입니다.
    - 일봉 데이터만으로 장중 고가·저가의 선후관계를 알 수 없어 하루 최대 1회 신호만 체결하며, 최초 매수 당일 추가 매매는 금지합니다.
    - 수수료는 매수·매도 각각 적용합니다. 세금, 환전 스프레드, 슬리피지, 배당은 미반영입니다.
    - VIX는 Cboe 원본, 공포·탐욕은 제3자 역사 데이터셋으로, 누락일은 직전 관측값을 사용합니다.
    """)
st.divider()
st.caption("StockLab · 수익금 재투자형 전략 · 데이터 제공처 및 계산 가정에 따라 결과가 달라질 수 있습니다.")
