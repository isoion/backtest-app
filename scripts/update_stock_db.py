import sqlite3
import yfinance as yf
import pandas as pd
import time
import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)
DB_PATH = os.path.join(PROJECT_DIR, "stock_data.db")

SLEEP_SECONDS = 1.0 # 증분 업데이트는 데이터양이 적어 딜레이를 약간 줄여도 됨

def update_db():
    if not os.path.exists(DB_PATH):
        print(f"Error: DB not found at {DB_PATH}")
        sys.exit(1)
        
    conn = sqlite3.connect(DB_PATH, timeout=30)
    c = conn.cursor()
    
    # 1. DB에 있는 모든 종목의 가장 최근 날짜 가져오기
    c.execute("SELECT ticker, MAX(date) FROM daily_prices GROUP BY ticker")
    ticker_dates = c.fetchall()
    
    total = len(ticker_dates)
    print(f"Starting incremental update for {total} tickers...")
    
    success_cnt, skip_cnt, fail_cnt = 0, 0, 0
    
    for i, (ticker, last_date) in enumerate(ticker_dates):
        print(f"[{i+1}/{total}] {ticker} (since {last_date}) ... ", end="")
        
        try:
            stock = yf.Ticker(ticker)
            df = stock.history(start=last_date)
            
            # 야후가 start date 당일 또는 그 약간 이전 데이터부터 내려줄 수 있으므로
            # 새로운 날짜만 걸러내는게 안전함 (다만 DB에 UNIQUE 제약조건+IGNORE가 있어서 안전)
            if df.empty:
                print("No new data.")
                skip_cnt += 1
                continue
                
            price_records = []
            div_records = []
            for date_obj, row in df.iterrows():
                date_str = date_obj.strftime('%Y-%m-%d')
                if pd.isna(row['Close']):
                    continue
                # 이미 있는 날짜면 무시되므로 안전
                price_records.append((ticker, date_str, float(row['Close'])))
                if 'Dividends' in row and not pd.isna(row['Dividends']) and float(row['Dividends']) > 0:
                    div_records.append((ticker, date_str, float(row['Dividends'])))
                    
            c.executemany('INSERT OR IGNORE INTO daily_prices (ticker, date, price) VALUES (?, ?, ?)', price_records)
            c.executemany('INSERT OR IGNORE INTO daily_dividends (ticker, date, dividend) VALUES (?, ?, ?)', div_records)
            
            conn.commit()
            print(f"OK (Added)")
            success_cnt += 1
            
        except Exception as e:
            print(f"FAIL: {str(e)}")
            fail_cnt += 1
            
        time.sleep(SLEEP_SECONDS)
        
    print("Vacuuming database to save space...")
    c.execute("VACUUM")
    conn.close()
    
    print("\n" + "="*40)
    print(f"UPDATE DONE. Processed: {success_cnt}, No new data: {skip_cnt}, Failed: {fail_cnt}")

if __name__ == "__main__":
    update_db()
