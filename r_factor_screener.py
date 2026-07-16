"""
R Factor Screener — Dhan API + NSE Edition
====================================
Scores every NSE stock on 4 factors:
  1. Volume Spike     — current volume vs 20-day average (Dhan API)
  2. Price Momentum   — intraday % change from prev close (Dhan API)
  3. OI Change        — open interest % change (Dhan API)
  4. Delivery %       — delivery-to-traded volume ratio (nsepython)
"""

import os
import time
import requests
import warnings
import pandas as pd
import numpy as np
from datetime import datetime, timedelta

warnings.filterwarnings("ignore")

# ─── CONFIGURATION (PASTE YOUR CREDENTIALS HERE) ──────────────────────────────
DHAN_CLIENT_ID    = "1101492570"
DHAN_ACCESS_TOKEN = "eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzUxMiJ9.eyJpc3MiOiJkaGFuIiwicGFydG5lcklkIjoiIiwiZXhwIjoxNzgzMjQ3NDI3LCJpYXQiOjE3ODMxNjEwMjcsInRva2VuQ29uc3VtZXJUeXBlIjoiU0VMRiIsIndlYmhvb2tVcmwiOiIiLCJkaGFuQ2xpZW50SWQiOiIxMTAxNDkyNTcwIn0.nHTFZ08q6UloTydPKwzZMIfXU6_dyMYSyGXlD4XaG6dG-s4Od4HT1T2EivDquCl7NuUD9c5CqvpS3g61wDqcfQ"
TELEGRAM_TOKEN    = "8811046877:AAE8iJQ1G-7rAo5_JSjU7W21R5bcwiad_W4"
TELEGRAM_CHAT_ID  = "845545711"

# R-Factor Weights
W_VOL = 30
W_MOM = 25
W_OI  = 25
W_DEL = 20

TOP_N = 20
HOT_SCORE = 70
WARM_SCORE = 50
OUTPUT_CSV = "r_factor_results.csv"

# ─── STOCK LIST ────────────────────────────────────────────────────────────────
STOCKS = [
    "RELIANCE", "TCS", "HDFCBANK", "INFY", "ICICIBANK", "HINDUNILVR", "ITC",
    "SBIN", "BHARTIARTL", "KOTAKBANK", "LT", "AXISBANK", "ASIANPAINT",
    "MARUTI", "TITAN", "SUNPHARMA", "ULTRACEMCO", "WIPRO", "NTPC", "POWERGRID",
    "BAJFINANCE", "BAJAJFINSV", "HCLTECH", "ADANIENT", "ADANIPORTS",
    "JSWSTEEL", "TATASTEEL", "TATAMOTORS", "M&M", "HEROMOTOCO",
    "DIVISLAB", "DRREDDY", "CIPLA", "EICHERMOT", "COALINDIA",
    "ONGC", "BPCL", "GRASIM", "TECHM", "INDUSINDBK",
    "SBILIFE", "HDFCLIFE", "ICICIGI", "UPL", "TATACONSUM",
    "BRITANNIA", "APOLLOHOSP", "NESTLEIND", "DABUR", "PIDILITIND"
]

# ─── DHAN API HELPERS ──────────────────────────────────────────────────────────
def get_dhan_client():
    try:
        from dhanhq import dhanhq
        return dhanhq(DHAN_CLIENT_ID, DHAN_ACCESS_TOKEN)
    except Exception as e:
        print(f"\n[ERROR] Dhan client init failed: {e}")
        return None

def fetch_dhan_quote(dhan, symbol):
    """Fetch LTP, volume, prev close, and OI from Dhan."""
    try:
        resp = dhan.get_market_feed_scrip("NSE_EQ", symbol)
        if resp and resp.get("status") == "success":
            data = resp["data"]
            return {
                "symbol": symbol,
                "ltp": float(data.get("last_price", 0)),
                "prev_close": float(data.get("prev_close", 0)),
                "volume": int(data.get("volume", 0)),
                "oi": int(data.get("oi", 0)),
                "prev_oi": int(data.get("prev_oi", 0)),
            }
    except Exception:
        pass
    return None

def fetch_dhan_historical_volume(dhan, symbol, days=21):
    """Fetch average volume over the last 20 days."""
    try:
        to_date   = datetime.today().strftime("%Y-%m-%d")
        from_date = (datetime.today() - timedelta(days=days+5)).strftime("%Y-%m-%d")
        resp = dhan.historical_daily_data(
            security_id=symbol,
            exchange_segment="NSE_EQ",
            instrument_type="EQUITY",
            from_date=from_date,
            to_date=to_date,
        )
        if resp and resp.get("status") == "success":
            df = pd.DataFrame(resp["data"])
            if "volume" in df.columns and len(df) >= 2:
                avg_vol = df["volume"].iloc[:-1].tail(20).mean()
                return float(avg_vol)
    except Exception:
        pass
    return None

# ─── NSEPYTHON HELPERS ─────────────────────────────────────────────────────────
def fetch_delivery_pct(symbol):
    """Fetch delivery % from NSE."""
    try:
        from nsepython import nsefetch
        url = f"https://www.nseindia.com/api/quote-equity?symbol={symbol}&section=trade_info"
        data = nsefetch(url)
        trade_info = data.get("marketDeptOrderBook", {}).get("tradeInfo", {})
        return float(trade_info.get("deliveryToTradedQuantity", 0))
    except Exception:
        return None

def fetch_nse_bulk_quote(symbol):
    """Fallback if Dhan fails for a specific symbol."""
    try:
        from nsepython import nsefetch
        url = f"https://www.nseindia.com/api/quote-equity?symbol={symbol}"
        data = nsefetch(url)
        pd_data = data.get("priceInfo", {})
        return {
            "ltp": float(pd_data.get("lastPrice", 0)),
            "prev_close": float(pd_data.get("previousClose", 0)),
            "volume": int(data.get("marketDeptOrderBook", {})
                            .get("tradeInfo", {})
                            .get("totalTradedVolume", 0) or 0),
        }
    except Exception:
        return None

# ─── UTILITIES & SCORING ───────────────────────────────────────────────────────
def get_signal(score):
    if score >= HOT_SCORE: return "🔥 HOT"
    if score >= WARM_SCORE: return "⚡ WARM"
    return "👀 WATCH"

def send_telegram(msg):
    if TELEGRAM_TOKEN == "YOUR_BOT_TOKEN_HERE": return
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
        payload = {"chat_id": TELEGRAM_CHAT_ID, "text": msg, "parse_mode": "HTML"}
        requests.post(url, json=payload, timeout=10)
    except Exception:
        pass

def minmax_scale(series, clip_upper=None):
    s = pd.Series(series).astype(float)
    if s.dropna().empty: return pd.Series([50.0] * len(s))
    if clip_upper: s = s.clip(upper=np.percentile(s.dropna(), clip_upper))
    s_min, s_max = s.min(), s.max()
    if s_max == s_min: return pd.Series([50.0] * len(s))
    return (s - s_min) / (s_max - s_min) * 100

def compute_r_factor(df):
    scores = pd.DataFrame(index=df.index)
    
    # 1. Volume Spike
    df["volume_ratio"] = df["volume"] / df["avg_volume"].replace(0, np.nan)
    scores["vol_score"] = minmax_scale(df["volume_ratio"], clip_upper=95)
    
    # 2. Price Momentum
    df["price_chg_pct"] = ((df["ltp"] - df["prev_close"]) / df["prev_close"]) * 100
    scores["mom_score"] = minmax_scale(df["price_chg_pct"].abs(), clip_upper=95)
    
    # 3. OI Change
    df["oi_chg_pct"] = ((df["oi"] - df["prev_oi"]) / df["prev_oi"].replace(0, np.nan)) * 100
    scores["oi_score"] = minmax_scale(df["oi_chg_pct"].abs().fillna(50.0), clip_upper=95)
    
    # 4. Delivery %
    scores["del_score"] = minmax_scale(df["delivery_pct"].fillna(50.0))
    
    total_w = W_VOL + W_MOM + W_OI + W_DEL
    df["r_factor"] = (
        scores["vol_score"] * W_VOL +
        scores["mom_score"] * W_MOM +
        scores["oi_score"]  * W_OI +
        scores["del_score"] * W_DEL
    ) / total_w
    
    df["r_factor"] = df["r_factor"].round(2)
    return df.sort_values("r_factor", ascending=False).reset_index(drop=True)

# ─── MAIN EXECUTION ────────────────────────────────────────────────────────────
def run():
    print(f"\n{'='*65}")
    print(f"  GRV R FACTOR SCREENER (DHAN API + NSE)")
    print(f"  {datetime.now().strftime('%d %b %Y %H:%M:%S')}")
    print(f"{'='*65}\n")
    
    dhan = get_dhan_client()
    if not dhan: return
    
    records = []
    print("Fetching Live Institutional Data...\n")
    
    for i, sym in enumerate(STOCKS):
        row = {"symbol": sym, "ltp": None, "prev_close": None,
               "volume": None, "avg_volume": None,
               "oi": 0, "prev_oi": 0, "delivery_pct": None}
               
        print(f"[{i+1:2}/{len(STOCKS)}] {sym:<14}", end=" ", flush=True)
        
        # 1. Dhan Quote
        q = fetch_dhan_quote(dhan, sym)
        if q:
            row.update(q)
            avg_vol = fetch_dhan_historical_volume(dhan, sym)
            if avg_vol: row["avg_volume"] = avg_vol
            print("Dhan✓", end=" ")
        else:
            print("Dhan✗", end=" ")
            
        # 2. NSE Fallback
        if row["ltp"] is None:
            q2 = fetch_nse_bulk_quote(sym)
            if q2: 
                row.update(q2)
                print("NSE-Q✓", end=" ")
                
        # 3. NSE Delivery %
        del_pct = fetch_delivery_pct(sym)
        if del_pct is not None:
            row["delivery_pct"] = del_pct
            print("Del✓", end=" ")
            
        print()
        records.append(row)
        time.sleep(0.3) # Prevent API Rate limits
        
    df = pd.DataFrame(records)
    df = df.dropna(subset=["ltp", "prev_close"])
    
    if df.empty:
        print("\n[!] Failed to pull market data. Check API limits or network.")
        return
        
    # Fill missing average volume with median
    df["avg_volume"] = df["avg_volume"].fillna(df["volume"].median())
    
    # Calculate Scores
    df = compute_r_factor(df)
    
    # --- TERMINAL OUTPUT ---
    print(f"\n{'─'*70}")
    print(f"  GRV R FACTOR RANKINGS")
    print(f"{'─'*70}")
    print(f"{'#':<4}{'Symbol':<14}{'R-Score':>8}{'Chg%':>8}{'Vol X':>8}   {'Signal'}")
    print(f"{'─'*70}")
    
    for i, row in df.head(TOP_N).iterrows():
        chg = f"+{row['price_chg_pct']:.2f}" if row['price_chg_pct'] > 0 else f"{row['price_chg_pct']:.2f}"
        vol = row['volume_ratio'] if pd.notnull(row['volume_ratio']) else 1.0
        print(f"{i+1:<4}{row['symbol']:<14}{row['r_factor']:>8.1f}{chg:>8}{vol:>7.2f}x   {get_signal(row['r_factor'])}")
    print(f"{'─'*70}\n")
    
    # --- SAVE TO CSV ---
    df.to_csv(OUTPUT_CSV, index=False)
    print(f"✅ Full results saved to {OUTPUT_CSV}")
    
    # --- SEND TELEGRAM ALERT ---
    top5 = df.head(5)
    msg = f"<b>📈 GRV R-Factor Alert</b> (Dhan Live)\n<i>{datetime.now().strftime('%H:%M %p')}</i>\n\n"
    
    for i, row in top5.iterrows():
        chg_str = f"+{row['price_chg_pct']:.2f}%" if row['price_chg_pct'] > 0 else f"{row['price_chg_pct']:.2f}%"
        vol = row['volume_ratio'] if pd.notnull(row['volume_ratio']) else 1.0
        msg += f"{i+1}. <b>{row['symbol']}</b>\n"
        msg += f"   R: {row['r_factor']} | {chg_str} | {vol:.1f}x Vol\n\n"
        
    send_telegram(msg)
    print("✅ Telegram alert sent to phone!")

if __name__ == "__main__":
    run()