import sqlite3
import yfinance as yf
import pandas as pd
import json
import time
import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)
DB_PATH = os.path.join(PROJECT_DIR, "stock_data.db")
TICKER_JSON_PATH = os.path.join(SCRIPT_DIR, "ticker_list.json")
FAILED_LOG_PATH = os.path.join(SCRIPT_DIR, "failed_tickers.log")

SLEEP_SECONDS = 2.5 # 야후 파이낸스 Rate Limit 방어를 위한 필수 딜레이

def setup_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('''
        CREATE TABLE IF NOT EXISTS daily_prices (
            ticker TEXT, date TEXT, price REAL, UNIQUE(ticker, date)
        )
    ''')
    c.execute('''
        CREATE TABLE IF NOT EXISTS daily_dividends (
            ticker TEXT, date TEXT, dividend REAL, UNIQUE(ticker, date)
        )
    ''')
    c.execute('''
        CREATE TABLE IF NOT EXISTS ticker_info (
            ticker TEXT UNIQUE, name TEXT
        )
    ''')
    c.execute('CREATE INDEX IF NOT EXISTS idx_ticker_date ON daily_prices(ticker, date)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_div_ticker_date ON daily_dividends(ticker, date)')
    conn.commit()
    conn.close()

def main():
    if not os.path.exists(TICKER_JSON_PATH):
        print("Error: ticker_list.json not found. Run build_ticker_list.py first.")
        sys.exit(1)
        
    with open(TICKER_JSON_PATH, "r") as f:
        data = json.load(f)
    all_tickers = data.get("all_tickers", [])
    
    setup_db()
    
    conn = sqlite3.connect(DB_PATH, timeout=30)
    c = conn.cursor()
    
    # 1. 이미 다운로드된 티커 목록 확인 (Resume 기능)
    c.execute("SELECT DISTINCT ticker FROM daily_prices")
    existing_tickers = set(row[0] for row in c.fetchall())
    
    success_cnt, skip_cnt, fail_cnt = 0, 0, 0
    failed_tickers = []
    
    total = len(all_tickers)
    print(f"Total tickers to process: {total}")
    
    for i, ticker in enumerate(all_tickers):
        print(f"[{i+1}/{total}] {ticker} ... ", end="")
        
        if ticker in existing_tickers:
            print("SKIP (already exists)")
            skip_cnt += 1
            continue
            
        try:
            stock = yf.Ticker(ticker)
            # 데이터를 1985년 이후로 제한하여 DB 용량 최후 방어
            df = stock.history(start="1985-01-01")
            
            if df.empty:
                raise ValueError("No data returned")
                
            price_records = []
            div_records = []
            for date_obj, row in df.iterrows():
                date_str = date_obj.strftime('%Y-%m-%d')
                if pd.isna(row['Close']):
                    continue
                price_records.append((ticker, date_str, float(row['Close'])))
                if 'Dividends' in row and not pd.isna(row['Dividends']) and float(row['Dividends']) > 0:
                    div_records.append((ticker, date_str, float(row['Dividends'])))
                    
            c.executemany('INSERT OR IGNORE INTO daily_prices (ticker, date, price) VALUES (?, ?, ?)', price_records)
            c.executemany('INSERT OR IGNORE INTO daily_dividends (ticker, date, dividend) VALUES (?, ?, ?)', div_records)
            
            try:
                info = stock.info
                name = info.get('shortName') or info.get('longName') or ticker
                c.execute("INSERT OR REPLACE INTO ticker_info (ticker, name) VALUES (?, ?)", (ticker, name))
            except:
                c.execute("INSERT OR IGNORE INTO ticker_info (ticker, name) VALUES (?, ?)", (ticker, ticker))
                
            conn.commit()
            print(f"OK ({len(price_records)} prices, {len(div_records)} divs)")
            success_cnt += 1
            
        except Exception as e:
            print(f"FAIL: {str(e)}")
            fail_cnt += 1
            failed_tickers.append(ticker)
            
        # 야후 파이낸스 서버 차단 방지 (필수)
        time.sleep(SLEEP_SECONDS)
        
    # DB 최적화 (여유 공간 회수)
    print("Vacuuming database to save space...")
    c.execute("VACUUM")
    conn.close()
    
    print("\n" + "="*40)
    print(f"DONE. Success: {success_cnt}, Skipped: {skip_cnt}, Failed: {fail_cnt}")
    
    if failed_tickers:
        with open(FAILED_LOG_PATH, "w") as f:
            f.write("\n".join(failed_tickers))
        print(f"Check {FAILED_LOG_PATH} for failed tickers.")

if __name__ == "__main__":
    main()
