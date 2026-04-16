from flask import Flask, request, jsonify, render_template
import sqlite3
import yfinance as yf
from datetime import datetime, timedelta
import pandas as pd
import os
import shutil
import gzip

app = Flask(__name__)

# Render 환경에서도 앱 디렉토리의 압축된 DB를 시드로 사용합니다.
APP_DIR = os.path.dirname(os.path.abspath(__file__))
SEED_GZ = os.path.join(APP_DIR, "stock_data.db.gz")

if os.environ.get('RENDER'):
    DB_NAME = "/tmp/stock_data.db"
else:
    DB_NAME = os.path.join(APP_DIR, "stock_data.db")

# ==========================================
# 1. 데이터베이스(SQLite) 초기화 설정
# ==========================================
def init_db():
    # Render 환경: 압축된 시드 DB를 /tmp로 해제 (최초 1회)
    if os.environ.get('RENDER') and os.path.exists(SEED_GZ) and not os.path.exists(DB_NAME):
        print(f"[INIT] 시드 DB 압축 해제 중: {SEED_GZ} -> {DB_NAME}")
        try:
            with gzip.open(SEED_GZ, 'rb') as f_in:
                with open(DB_NAME, 'wb') as f_out:
                    shutil.copyfileobj(f_in, f_out)
            print(f"[INIT] 완료! ({os.path.getsize(DB_NAME) / 1024 / 1024:.1f}MB)")
        except Exception as e:
            print(f"[INIT] 압축 해제 실패: {e}")

    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    # 가격 데이터를 저장할 테이블 (종목, 날짜, 종가)
    c.execute('''
        CREATE TABLE IF NOT EXISTS daily_prices (
            ticker TEXT,
            date TEXT,
            price REAL,
            UNIQUE(ticker, date)
        )
    ''')
    # 배당금 데이터를 저장할 테이블
    c.execute('''
        CREATE TABLE IF NOT EXISTS daily_dividends (
            ticker TEXT,
            date TEXT,
            dividend REAL,
            UNIQUE(ticker, date)
        )
    ''')
    # 종목 이름(회사명/ETF명)을 저장할 테이블 추가
    c.execute('''
        CREATE TABLE IF NOT EXISTS ticker_info (
            ticker TEXT UNIQUE,
            name TEXT
        )
    ''')
    # 인덱스 생성으로 검색 속도 최적화
    c.execute('CREATE INDEX IF NOT EXISTS idx_ticker_date ON daily_prices(ticker, date)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_div_ticker_date ON daily_dividends(ticker, date)')
    conn.commit()
    conn.close()

# ==========================================
# 2. 야후 파이낸스 -> 로컬 DB 다운로드 로직
# ==========================================
def fetch_and_save_data(ticker):
    print(f"[{ticker}] DB에 데이터가 없습니다. Yahoo Finance에서 다운로드를 시작합니다...")
    stock = yf.Ticker(ticker)
    df = stock.history(period="max") # 상장일부터 전체 데이터 다운로드

    if df.empty:
        raise ValueError(f"[{ticker}] 데이터를 찾을 수 없습니다. 상장폐지 또는 티커 오류입니다.")

    # 데이터베이스 삽입을 위한 리스트 변환 (Index 활용으로 파싱 오류 방어)
    price_records = []
    div_records = []
    for date_obj, row in df.iterrows():
        # 인덱스 객체를 직접 문자열로 포맷팅
        date_str = date_obj.strftime('%Y-%m-%d')
        # 야후 파이낸스의 간헐적인 결측치(NaN) 오류 방어
        if pd.isna(row['Close']):
            continue
        price = float(row['Close'])
        price_records.append((ticker, date_str, price))
        # 배당금 데이터 저장 (배당이 있는 날만)
        if 'Dividends' in row and not pd.isna(row['Dividends']) and float(row['Dividends']) > 0:
            div_records.append((ticker, date_str, float(row['Dividends'])))

    # DB에 일괄 저장 (DB Lock 방지를 위해 timeout 설정)
    conn = sqlite3.connect(DB_NAME, timeout=10)
    c = conn.cursor()
    c.executemany('''
        INSERT OR IGNORE INTO daily_prices (ticker, date, price)
        VALUES (?, ?, ?)
    ''', price_records)
    c.executemany('''
        INSERT OR IGNORE INTO daily_dividends (ticker, date, dividend)
        VALUES (?, ?, ?)
    ''', div_records)
    conn.commit()
    conn.close()
    print(f"[{ticker}] DB 저장 완료! (가격 {len(price_records)}일, 배당 {len(div_records)}건)")

# ==========================================
# 3. 백엔드 API 라우트
# ==========================================
@app.route('/api/backtest', methods=['GET'])
def get_backtest_data():
    target_str = request.args.get('target', '').upper()
    comp_str = request.args.get('comp', '').upper()
    period_str = request.args.get('period', '20')

    # 쉼표로 구분된 다중 티커 파싱
    targets = [t.strip() for t in target_str.split(',') if t.strip()]
    comps = [c.strip() for c in comp_str.split(',') if c.strip()]
    all_tickers = targets + comps

    if not targets or not comps:
        return jsonify({"error": "Target과 Comparison 티커를 각각 하나 이상 입력해주세요."}), 400

    years = int(period_str.replace('y', ''))
    start_date = (datetime.now() - timedelta(days=years*365)).strftime('%Y-%m-%d')

    result_data = {}

    # 1단계: 데이터 최신화 로직 (DB 락 방지를 위한 커넥션 분리)
    for ticker in all_tickers:
        conn = sqlite3.connect(DB_NAME, timeout=10)
        c = conn.cursor()
        # DB에 저장된 해당 종목의 가장 최근 날짜 확인
        c.execute("SELECT MAX(date) FROM daily_prices WHERE ticker=?", (ticker,))
        latest_date_str = c.fetchone()[0]
        conn.close()

        needs_update = False
        if latest_date_str is None:
            needs_update = True # 데이터가 아예 없는 경우 (최초 다운로드)
        else:
            # 가장 최근 데이터가 오늘 기준으로 2일 이상 지났다면 업데이트 (주말 고려)
            latest_date = datetime.strptime(latest_date_str, '%Y-%m-%d')
            if (datetime.now() - latest_date).days > 2:
                needs_update = True

        if needs_update:
            try:
                fetch_and_save_data(ticker)
            except Exception as e:
                return jsonify({"error": str(e)}), 400

    # 2단계: 실제 데이터를 DB에서 추출하여 프론트엔드로 전달
    conn = sqlite3.connect(DB_NAME, timeout=10)
    c = conn.cursor()

    # 종목 이름(회사명/ETF명) 가져오기 로직
    names = {}
    for ticker in all_tickers:
        c.execute("SELECT name FROM ticker_info WHERE ticker=?", (ticker,))
        name_row = c.fetchone()
        if name_row and name_row[0]:
            names[ticker] = name_row[0]
        else:
            try:
                # DB에 이름이 없으면 yfinance로 가져와서 저장
                info = yf.Ticker(ticker).info
                name = info.get('shortName') or info.get('longName') or ticker
            except:
                name = ticker
            c.execute("INSERT OR REPLACE INTO ticker_info (ticker, name) VALUES (?, ?)", (ticker, name))
            conn.commit()
            names[ticker] = name

    result_data['names'] = names
    result_data['targets'] = targets
    result_data['comps'] = comps

    for ticker in all_tickers:
        c.execute("SELECT date, price FROM daily_prices WHERE ticker=? AND date >= ? ORDER BY date ASC", (ticker, start_date))
        rows = c.fetchall()

        if len(rows) == 0:
            conn.close()
            return jsonify({"error": f"[{ticker}] {years}년 전의 과거 데이터가 존재하지 않습니다. (최근 상장 종목일 수 있음)"}), 400

        # 배당금 데이터도 함께 조회
        c.execute("SELECT date, dividend FROM daily_dividends WHERE ticker=? AND date >= ? ORDER BY date ASC", (ticker, start_date))
        div_rows = c.fetchall()
        div_map = {r[0]: r[1] for r in div_rows}

        result_data[ticker] = [{"date": r[0], "price": r[1], "dividend": div_map.get(r[0], 0)} for r in rows]

    conn.close()
    return jsonify(result_data)

# ==========================================
# 4. 프론트엔드 서빙
# ==========================================
@app.route('/')
def index():
    return render_template('index.html')

# Render 배포 시 gunicorn이 import하므로 모듈 로드 시점에 DB 초기화
init_db()

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    print("=========================================================")
    print(" 백테스트 서버가 준비되었습니다! ")
    print(f" http://127.0.0.1:{port} 으로 접속하세요.")
    print("=========================================================")
    app.run(host='0.0.0.0', port=port, debug=True)
