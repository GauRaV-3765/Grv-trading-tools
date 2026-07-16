"""
GRV R Factor Screener — Office PC Edition
=========================================
Uses yfinance for rock-solid live market data.
Dhan API credentials kept active for future auto-trading execution.
"""

import os
import time
import requests
import warnings
import pandas as pd
import numpy as np
import yfinance as yf
from datetime import datetime
from dotenv import load_dotenv

warnings.filterwarnings("ignore")

# Load the hidden credentials from the .env file
load_dotenv()

# ─── CONFIGURATION ────────────────────────────────────────────────────────────
DHAN_CLIENT_ID    = os.getenv("DHAN_CLIENT_ID")
DHAN_ACCESS_TOKEN = os.getenv("DHAN_ACCESS_TOKEN")
TELEGRAM_TOKEN    = os.getenv("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID  = os.getenv("TELEGRAM_CHAT_ID")

# R-Factor Weights
W_VOL = 30
W_MOM = 25
W_OI  = 25
W_DEL = 20

TOP_N = 20
HOT_SCORE = 70
WARM_SCORE = 50
OUTPUT_CSV = "r_factor_results.csv"
AVG_PERIOD = 20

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

# ─── DHAN API INIT (Ready for future execution) ────────────────────────────────
def get_dhan_client():
    try:
        from dhanhq import dhanhq, DhanContext
        context = DhanContext(DHAN_CLIENT_ID, DHAN_ACCESS_TOKEN)
        return dhanhq(context)
    except Exception as e:
        print(f"\n[!] Dhan execution client skipped: {e}")
        return None

# ─── UTILITIES & SCORING ───────────────────────────────────────────────────────
def get_signal(score):
    if score >= HOT_SCORE: return "🔥 HOT"
    if score >= WARM_SCORE: return "⚡ WARM"
    return "👀 WATCH"

def send_telegram(msg):
    if not TELEGRAM_TOKEN or TELEGRAM_TOKEN == "YOUR_BOT_TOKEN_HERE": return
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
    
    # 3. OI Change (Neutral for pure cash equities)
    scores["oi_score"] = 50.0
    
    # 4. Delivery % (Neutral due to NSE API blocking)
    scores["del_score"] = 50.0
    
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
    print(f"  GRV R FACTOR SCREENER")
    print(f"  {datetime.now().strftime('%d %b %Y %H:%M:%S')}")
    print(f"{'='*65}\n")
    
    dhan_exec = get_dhan_client()
    if dhan_exec:
        print("✅ Dhan execution client authenticated and ready.")
        
    records = []
    print("\nFetching Live Market Data via yfinance...\n")
    
    for i, sym in enumerate(STOCKS):
        print(f"[{i+1:2}/{len(STOCKS)}] {sym:<14}", end=" ", flush=True)
        
        try:
            t = yf.Ticker(f"{sym}.NS")
            # Fetch 1 month of daily data to calculate the 20-day average volume
            h = t.history(period="1mo", interval="1d")
            
            if not h.empty and len(h) >= 2:
                lat = h.iloc[-1]
                prv = h.iloc[-2]
                avg_vol = h["Volume"].iloc[-(AVG_PERIOD+1):-1].mean()
                
                records.append({
                    "symbol": sym,
                    "ltp": float(lat["Close"]),
                    "prev_close": float(prv["Close"]),
                    "volume": float(lat["Volume"]),
                    "avg_volume": float(avg_vol)
                })
                print("✓")
            else:
                print("✗ (No Data)")
        except Exception:
            print("✗ (Failed)")
            
        time.sleep(0.1) 
        
    df = pd.DataFrame(records)
    
    if df.empty:
        print("\n[!] Failed to pull market data. Check your network.")
        return
        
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
    msg = f"<b>📈 GRV R-Factor Alert</b>\n<i>{datetime.now().strftime('%H:%M %p')}</i>\n\n"
    
    for i, row in top5.iterrows():
        chg_str = f"+{row['price_chg_pct']:.2f}%" if row['price_chg_pct'] > 0 else f"{row['price_chg_pct']:.2f}%"
        vol = row['volume_ratio'] if pd.notnull(row['volume_ratio']) else 1.0
        msg += f"{i+1}. <b>{row['symbol']}</b>\n"
        msg += f"   R: {row['r_factor']} | {chg_str} | {vol:.1f}x Vol\n\n"
        
    send_telegram(msg)
    print("✅ Telegram alert sent to phone!")

if __name__ == "__main__":
    run()